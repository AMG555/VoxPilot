from __future__ import annotations

import asyncio
import json
import struct
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.orchestrator import OrchestratorResult
from app.services.tts.base import AudioChunk, SpeakerCacheManager, TTSEngine
from app.services.tts.router import TTSEngineRouter


class _LongTTSEngine(TTSEngine):
    engine_id = "kokoro"
    supports_cloning = False

    def is_available(self) -> bool:
        return True

    async def synthesize_stream(
        self,
        text: str,
        *,
        voice_id: str,
        profile=None,
        rate: float = 1.0,
        language: str | None = None,
    ):
        # One second of 24 kHz mono PCM16: longer than the synthesis step so
        # the server must keep assistant_speaking active during playback.
        yield AudioChunk(pcm16=b"\x00\x40" * 24000, sample_rate=24000)


class _StubOrchestrator:
    async def run_turn(
        self,
        *,
        repo,
        conversation_id: str,
        enable_web_search: bool,
        on_delta,
        on_spoken_chunk,
        on_tool_event,
        language: str = "en-US",
        **kwargs: Any,
    ) -> OrchestratorResult:
        await on_delta("Hello there!")
        await on_spoken_chunk("Hello there!")
        saved = await repo.add_message(
            message_id="msg-barge-assistant",
            conversation_id=conversation_id,
            role="assistant",
            content="Hello there!",
            spoken_text="Hello there!",
            language=language,
            citations=[],
        )
        return OrchestratorResult(
            message_id=saved["id"],
            text="Hello there!",
            spoken_text="Hello there!",
            citations=[],
            usage={"prompt_tokens": 1, "completion_tokens": 1, "pricing_known": True},
            llm_provider_id="test-provider",
            llm_model="test-model",
            language=language,
        )


def test_ws_barge_in_during_client_playback_window(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        app.state.orchestrator = _StubOrchestrator()
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": _LongTTSEngine()},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )
        with client.websocket_connect("/ws") as ws:
            ws.send_text(
                json.dumps({"type": "start_session", "conversation_id": "conv-barge"})
            )
            assert json.loads(ws.receive_text())["type"] == "session_ready"
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "Hi",
                        "web_search": False,
                        "speak": True,
                    }
                )
            )

            saw_audio = False
            for _ in range(30):
                msg = ws.receive()
                if msg.get("bytes") is not None:
                    saw_audio = True
                    break
                data = json.loads(msg["text"])
                # Playback still pending: turn must not be marked complete yet.
                assert data["type"] != "audio_complete"
            assert saw_audio

            # Sustained loud voiced frames trigger barge-in while the assistant's
            # audio is still within its estimated client playback window.
            loud_pcm = struct.pack("<h", 12000) * 512
            for seq in range(1, 13):
                ws.send_bytes(struct.pack("<BI", 0x01, seq) + loud_pcm)

            events: list[dict[str, Any]] = []
            for _ in range(30):
                msg = ws.receive()
                if msg.get("text") is None:
                    continue
                data = json.loads(msg["text"])
                events.append(data)
                if data["type"] == "interrupted":
                    break

            interrupted = next(e for e in events if e["type"] == "interrupted")
            assert interrupted["turn_id"] == 1
            assert not any(e["type"] == "audio_complete" for e in events)


class _SlowFirstTTSEngine(TTSEngine):
    engine_id = "kokoro"
    supports_cloning = False

    def __init__(self) -> None:
        self.calls = 0
        self.cancelled = 0

    def is_available(self) -> bool:
        return True

    async def synthesize_stream(
        self,
        text: str,
        *,
        voice_id: str,
        profile=None,
        rate: float = 1.0,
        language: str | None = None,
    ):
        self.calls += 1
        call = self.calls
        if call == 1:
            try:
                await asyncio.sleep(3.0)
            except asyncio.CancelledError:
                self.cancelled += 1
                raise
        yield AudioChunk(pcm16=b"\x01\x00" * 240, sample_rate=24000)


def test_ws_interrupt_cancels_stalled_tts_before_next_turn(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    slow_engine = _SlowFirstTTSEngine()
    with TestClient(app) as client:
        app.state.orchestrator = _StubOrchestrator()
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": slow_engine},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )
        with client.websocket_connect("/ws") as ws:
            ws.send_text(
                json.dumps({"type": "start_session", "conversation_id": "conv-tts-cancel"})
            )
            assert json.loads(ws.receive_text())["type"] == "session_ready"
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "Slow turn",
                        "web_search": False,
                        "speak": True,
                    }
                )
            )
            for _ in range(20):
                data = json.loads(ws.receive_text())
                if data["type"] == "status" and data.get("state") == "speaking":
                    break
            else:
                raise AssertionError("TTS worker never entered speaking state")

            ws.send_text(json.dumps({"type": "interrupt"}))
            for _ in range(20):
                data = json.loads(ws.receive_text())
                if data["type"] == "interrupted":
                    break
            else:
                raise AssertionError("Server did not acknowledge interrupt")

            started = time.monotonic()
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "Fast turn",
                        "web_search": False,
                        "speak": True,
                    }
                )
            )
            got_audio = False
            for _ in range(40):
                msg = ws.receive()
                if msg.get("bytes") is not None:
                    got_audio = True
                    break
            elapsed = time.monotonic() - started
            assert got_audio
            assert slow_engine.cancelled == 1
            assert slow_engine.calls >= 2
            assert elapsed < 1.0, f"next turn audio stalled for {elapsed:.2f}s"


class _UncancellableIterator:
    """Simulates a network client whose cancellation path itself hangs."""

    async def __anext__(self) -> AudioChunk:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            await asyncio.sleep(60)
        raise StopAsyncIteration

    async def aclose(self) -> None:
        return None


async def test_next_tts_chunk_times_out_without_waiting_for_stuck_cancel() -> None:
    from app.routers.ws import _next_tts_chunk, _RealtimeSession

    session = _RealtimeSession(conversation_id="conv-stuck", voice_id="kokoro-af_heart")
    session.turn_id = 1
    started = time.monotonic()
    try:
        await asyncio.wait_for(
            _next_tts_chunk(
                _UncancellableIterator(),  # type: ignore[arg-type]
                turn_id=1,
                session=session,
                timeout_s=0.15,
            ),
            timeout=1.0,
        )
    except TimeoutError:
        pass
    else:
        raise AssertionError("stalled synthesis should raise TimeoutError")
    assert time.monotonic() - started < 1.0


async def test_next_tts_chunk_wakes_immediately_on_turn_change() -> None:
    from app.routers.ws import _next_tts_chunk, _RealtimeSession

    class _HangingIterator:
        async def __anext__(self) -> AudioChunk:
            await asyncio.sleep(60)
            raise StopAsyncIteration

        async def aclose(self) -> None:
            return None

    session = _RealtimeSession(conversation_id="conv-wake", voice_id="kokoro-af_heart")
    session.turn_id = 1
    started = time.monotonic()
    task = asyncio.ensure_future(
        _next_tts_chunk(
            _HangingIterator(),  # type: ignore[arg-type]
            turn_id=1,
            session=session,
            timeout_s=5.0,
        )
    )
    await asyncio.sleep(0.03)
    session.turn_id = 2
    session.turn_changed.set()
    session.turn_changed = asyncio.Event()

    result = await asyncio.wait_for(task, timeout=1.0)
    elapsed = time.monotonic() - started
    assert result is None
    assert elapsed < 0.5, f"turn change wake took {elapsed:.2f}s"
