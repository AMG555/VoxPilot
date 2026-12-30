from __future__ import annotations

import asyncio
import contextlib
import logging
import struct
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import WebSocket

from app.routers.ws_session import SERVER_AUDIO_FRAME, _RealtimeSession, _send_notice
from app.services.tts.base import AudioChunk, TTSEngineUnavailableError
from app.services.tts.router import TTSEngineRouter, TTSResolution

logger = logging.getLogger(__name__)

# Local clone synthesis can be much slower than realtime on 4 GB GPUs
# (OmniVoice ~24 diffusion steps per sentence), so it needs a larger wall-clock
# cap than the 20 s limit that protects remote TTS calls.
LOCAL_CLONE_TTS_TIMEOUT_S = 180.0
_LOCAL_CLONE_ENGINES = frozenset(
    {
        "omnivoice",
        "indicf5",
        "chatterbox-multilingual",
        "chatterbox-turbo",
        "chatterbox-nano",
        "qwen3-tts",
        "pocket-tts",
        "pocket-tts-multilingual",
    }
)


def _tts_timeout_for_resolution(resolution: TTSResolution | None) -> float:
    """Local clone engines synthesize offline and can exceed the remote 20 s cap."""
    if resolution is not None and (
        resolution.mode == "clone" or resolution.engine_id in _LOCAL_CLONE_ENGINES
    ):
        return LOCAL_CLONE_TTS_TIMEOUT_S
    return 20.0


async def _discard_tts_task(task: asyncio.Future[Any]) -> None:
    """Cancel a pending synthesis step without ever blocking the worker.

    Some network clients ignore cancellation while tearing down a stuck socket.
    Waiting on that teardown would freeze the single TTS worker for every later
    turn, so give cancellation a short grace period and then let the task go.
    """
    if task.done():
        with contextlib.suppress(BaseException):
            task.exception()
        return
    task.cancel()
    done, _ = await asyncio.wait({task}, timeout=0.25)
    if not done:

        def _consume(finished: asyncio.Future[Any]) -> None:
            with contextlib.suppress(BaseException):
                finished.exception()

        task.add_done_callback(_consume)


async def _next_tts_chunk(
    iterator: AsyncIterator[AudioChunk],
    *,
    turn_id: int,
    session: _RealtimeSession,
    timeout_s: float = 20.0,
) -> AudioChunk | None:
    """Return the next chunk, aborting promptly if the turn was superseded.

    Remote TTS engines can stall for many seconds on a network request. Waiting
    for that request to finish after the user barged in would block every later
    turn on the single TTS worker, so poll the turn id, enforce a wall-clock
    cap, and cancel in-flight work without awaiting a stuck teardown.
    """
    next_task: asyncio.Future[AudioChunk] = asyncio.ensure_future(iterator.__anext__())
    deadline = time.monotonic() + timeout_s
    changed = session.turn_changed
    try:
        while not next_task.done():
            if turn_id != session.turn_id:
                await _discard_tts_task(next_task)
                return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                await _discard_tts_task(next_task)
                raise TimeoutError(f"TTS synthesis stalled for over {timeout_s:.0f}s")
            changed_wait: asyncio.Future[bool] = asyncio.ensure_future(changed.wait())
            wait_set: set[asyncio.Future[Any]] = {next_task, changed_wait}
            try:
                done, _ = await asyncio.wait(
                    wait_set,
                    timeout=remaining,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                if not changed_wait.done():
                    changed_wait.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await changed_wait
            if next_task in done:
                break
            if not done:
                await _discard_tts_task(next_task)
                raise TimeoutError(f"TTS synthesis stalled for over {timeout_s:.0f}s")
        try:
            return next_task.result()
        except StopAsyncIteration:
            return None
    except BaseException:
        if not next_task.done():
            await _discard_tts_task(next_task)
        raise


async def _tts_worker(
    websocket: WebSocket,
    tts_queue: asyncio.Queue[tuple[int, str | None]],
    session: _RealtimeSession,
) -> None:
    tts_router: TTSEngineRouter = websocket.app.state.tts_router
    degraded_turn: int | None = None
    empty_turn: int | None = None
    playback_end = 0.0

    while True:
        turn_id, chunk_text = await tts_queue.get()
        if turn_id != session.turn_id:
            playback_end = 0.0
            continue

        if chunk_text is None:
            # Keep ``assistant_speaking`` true until the client is estimated to have
            # finished playing the queued PCM, so VAD barge-in and the "speaking"
            # status cover actual playback rather than only synthesis time.
            remaining = max(0.0, playback_end - time.monotonic())
            while remaining > 0.0 and turn_id == session.turn_id:
                await asyncio.sleep(min(remaining, 0.05))
                remaining = playback_end - time.monotonic()
            playback_end = 0.0
            if turn_id != session.turn_id:
                continue
            session.assistant_speaking = False
            await websocket.send_json({"type": "status", "state": "idle"})
            await websocket.send_json({"type": "audio_complete", "turn_id": turn_id})
            continue

        entry = session.turn_routes.get(turn_id)
        if entry is None:
            continue
        resolution, profile = entry
        chunk_audio_sent = False
        try:
            if not session.assistant_speaking:
                session.assistant_speaking = True
                await websocket.send_json({"type": "status", "state": "speaking"})
            audio_iter = tts_router.synthesize_resolved(
                chunk_text,
                resolution=resolution,
                profile=profile,
                rate=session.rate,
            )
            try:
                tts_timeout_s = _tts_timeout_for_resolution(resolution)
                while True:
                    audio = await _next_tts_chunk(
                        audio_iter,
                        turn_id=turn_id,
                        session=session,
                        timeout_s=tts_timeout_s,
                    )
                    if audio is None or turn_id != session.turn_id:
                        break
                    if not audio.pcm16:
                        logger.warning(
                            "TTS engine %s returned empty audio for turn %s; skipping chunk",
                            resolution.engine_id,
                            turn_id,
                        )
                        continue
                    if "tts_first_audio" not in session.turn_timings and session.turn_timings.get(
                        "turn_start"
                    ):
                        session.turn_timings["tts_first_audio"] = time.monotonic()
                    header = struct.pack("<BII", SERVER_AUDIO_FRAME, turn_id, audio.sample_rate)
                    await websocket.send_bytes(header + audio.pcm16)
                    chunk_audio_sent = True
                    chunk_seconds = (len(audio.pcm16) / 2) / max(1, audio.sample_rate)
                    session.turn_speech_s[turn_id] = (
                        session.turn_speech_s.get(turn_id, 0.0) + chunk_seconds
                    )
                    playback_end = max(playback_end, time.monotonic()) + chunk_seconds
            finally:
                close_task: asyncio.Future[None] = asyncio.ensure_future(audio_iter.aclose())
                done, _ = await asyncio.wait({close_task}, timeout=0.25)
                if not done:
                    await _discard_tts_task(close_task)
                else:
                    with contextlib.suppress(Exception):
                        close_task.result()
            if (
                not chunk_audio_sent
                and turn_id == session.turn_id
                and empty_turn != turn_id
            ):
                empty_turn = turn_id
                logger.warning(
                    "TTS engine %s produced no audio for turn %s",
                    resolution.engine_id,
                    turn_id,
                )
                await _send_notice(
                    websocket,
                    code="TTS_EMPTY_AUDIO",
                    message="The speech engine returned no audio for this reply.",
                    turn_id=turn_id,
                )
        except TTSEngineUnavailableError as exc:
            logger.warning("TTS unavailable for voice %s: %s", session.voice_id, exc)
            if degraded_turn != turn_id:
                degraded_turn = turn_id
                await _send_notice(
                    websocket,
                    code="TTS_UNAVAILABLE",
                    message=str(exc),
                    turn_id=turn_id,
                )
        except Exception as exc:
            logger.error("TTS synthesis error: %s", exc, exc_info=True)
            if degraded_turn != turn_id:
                degraded_turn = turn_id
                await _send_notice(
                    websocket,
                    code="TTS_SYNTHESIS_FAILED",
                    message=(
                        "Speech output failed. Check the speech engine settings or "
                        "backend logs, then try again."
                    ),
                    turn_id=turn_id,
                )
