from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from app.db.repositories import VoiceProfileRecord
from app.services.attachments import AttachmentError, validate_attachments
from app.services.tts.router import TTSResolution

CLIENT_AUDIO_FRAME = 0x01
SERVER_AUDIO_FRAME = 0x02
LIVE_FRAME_TTL_S = 30.0
MAX_EPHEMERAL_FRAMES = 2
LIVE_FRAME_SOURCES = frozenset({"screen", "camera"})


class LanguageTagError(ValueError):
    """Raised when a language directive is not 'auto' or a valid BCP-47 tag."""


@dataclass
class _RealtimeSession:
    conversation_id: str
    voice_id: str
    rate: float = 1.0
    web_search: bool = True
    speak: bool = True
    language_directive: str = "auto"
    last_language: str = ""
    llm_provider_id: str | None = None
    llm_model: str | None = None
    model_reset_notice_sent: bool = False
    turn_id: int = 0
    assistant_speaking: bool = False
    reply_task: asyncio.Task[None] | None = None
    stt_task: asyncio.Task[None] | None = None
    prewarm_task: asyncio.Task[None] | None = None
    prewarm_key: str | None = None
    turn_timings: dict[str, float] = field(default_factory=dict)
    turn_changed: asyncio.Event = field(default_factory=asyncio.Event)
    turn_stt: dict[int, dict[str, Any]] = field(default_factory=dict)
    turn_speech_s: dict[int, float] = field(default_factory=dict)
    live_frame: tuple[str, dict[str, Any], float] | None = None
    turn_routes: dict[int, tuple[TTSResolution, VoiceProfileRecord | None]] = field(
        default_factory=dict
    )


async def _drain_queue(queue: asyncio.Queue[tuple[int, str | None]]) -> None:
    while True:
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            return


async def _cancel_reply(session: _RealtimeSession) -> None:
    task = session.reply_task
    if task is None or task.done():
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def _cancel_stt(session: _RealtimeSession) -> None:
    task = session.stt_task
    if task is None or task.done():
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    session.stt_task = None


async def _send_error(
    websocket: WebSocket,
    code: str,
    message: str,
    *,
    turn_id: int | None = None,
    **extra: Any,
) -> None:
    payload: dict[str, Any] = {"type": "error", "code": code, "message": message}
    if turn_id is not None:
        payload["turn_id"] = turn_id
    payload.update(extra)
    await websocket.send_json(payload)


async def _send_notice(
    websocket: WebSocket,
    *,
    code: str,
    message: str,
    level: str = "warn",
    turn_id: int | None = None,
) -> None:
    payload: dict[str, Any] = {
        "type": "notice",
        "level": level,
        "code": code,
        "message": message,
    }
    if turn_id is not None:
        payload["turn_id"] = turn_id
    await websocket.send_json(payload)


def _validate_ephemeral_frames(raw_frames: Any) -> tuple[list[dict[str, Any]], str | None]:
    if raw_frames is None:
        return [], None
    if not isinstance(raw_frames, list):
        raise AttachmentError("INVALID_ATTACHMENT", "ephemeral_frames must be a list")
    if len(raw_frames) > MAX_EPHEMERAL_FRAMES:
        raise AttachmentError(
            "INVALID_ATTACHMENT",
            f"Too many live frames: max {MAX_EPHEMERAL_FRAMES} per turn",
        )
    source: str | None = None
    for idx, item in enumerate(raw_frames, start=1):
        if not isinstance(item, dict):
            raise AttachmentError("INVALID_ATTACHMENT", f"Live frame {idx} is not an object")
        raw_src = str(item.get("source") or "screen").strip().lower()
        if raw_src not in LIVE_FRAME_SOURCES:
            raise AttachmentError(
                "INVALID_ATTACHMENT",
                f"Live frame {idx} source must be 'screen' or 'camera'",
            )
        source = source or raw_src
    validated = validate_attachments(raw_frames)
    for frame, raw_item in zip(validated, raw_frames, strict=True):
        frame["source"] = str(raw_item.get("source") or "screen").strip().lower()
    return validated, source
