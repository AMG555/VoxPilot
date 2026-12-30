from __future__ import annotations

import json
import struct
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import Database
from app.db.repositories import ConversationRepository
from app.main import create_app
from app.services.hardware import classify_hardware
from app.services.orchestrator import AgentOrchestrator, OrchestratorResult
from app.services.search import WebSearchService
from app.services.tts.base import (
    AudioChunk,
    SpeakerCacheManager,
    TTSEngine,
)
from app.services.tts.router import TTSEngineRouter, TTSResolution
from app.services.vad import VoiceActivityDetector


def _resolve_stub(engine_id: str, *, mode: str = "clone") -> TTSResolution:
    return TTSResolution(
        requested_voice_id="voice-1",
        resolved_voice_id="voice-1",
        engine_id=engine_id,
        mode=mode,  # type: ignore[arg-type]
        language="ml-IN",
        fallback_reason=None,
        uses_network=False,
        notice=None,
    )


class _PrewarmEngine(TTSEngine):
    engine_id = "omnivoice"
    supports_cloning = True

    def __init__(self) -> None:
        self.profile_seen: Any = None
        self.calls = 0

    def is_available(self) -> bool:
        return True

    def prewarm(self, profile: Any = None) -> None:
        raise AssertionError("router must await async prewarm")

    async def prewarm_async(self, profile: Any = None) -> None:  # pragma: no cover - stub
        self.profile_seen = profile
        self.calls += 1

    async def synthesize_stream(
        self,
        text: str,
        *,
        voice_id: str,
        profile=None,
        rate: float = 1.0,
        language: str | None = None,
    ) -> AsyncIterator[AudioChunk]:
        yield AudioChunk(pcm16=b"\x01\x00" * 240, sample_rate=24000)


class _AsyncPrewarmEngine(_PrewarmEngine):
    async def prewarm(self, profile: Any = None) -> None:  # type: ignore[override]
        self.profile_seen = profile
        self.calls += 1


def _router_with(engine: TTSEngine, tmp_path: Path) -> TTSEngineRouter:
    hardware = classify_hardware(
        cpu_cores=6, ram_mb=16000, cuda_available=False, vram_mb=0
    )
    return TTSEngineRouter(
        hardware=hardware,
        engines={engine.engine_id: engine},
        speaker_cache=SpeakerCacheManager(tmp_path / "voices"),
    )


@pytest.mark.asyncio
async def test_router_prewarm_passes_profile_and_reports_streaming(tmp_path: Path) -> None:
    engine = _AsyncPrewarmEngine()
    router = _router_with(engine, tmp_path)
    resolution = _resolve_stub("omnivoice")
    profile = object()

    assert router.resolution_streams_audio(resolution) is False
    assert router.resolution_supports_prewarm(resolution) is True

    await router.prewarm_resolution(resolution, profile)  # type: ignore[arg-type]
    assert engine.calls == 1
    assert engine.profile_seen is profile


def test_silero_hash_mismatch_falls_back_to_energy(tmp_path: Path) -> None:
    bogus = tmp_path / "silero_vad.onnx"
    bogus.write_bytes(b"not the pinned model")
    vad = VoiceActivityDetector(silero_model_path=bogus)
    assert vad._scorer is None  # noqa: SLF001 - guard fallback state
    speech = struct.pack("<512h", *([8000] * 512))
    vad.process_frame(struct.pack("<512h", *([20] * 512)), assistant_speaking=False)
    saw_start = False
    for _ in range(4):
        events = vad.process_frame(speech, assistant_speaking=False)
        if any(ev.kind == "speech_start" for ev in events):
            saw_start = True
    assert saw_start


def _sse_bytes(events: list[dict[str, object]]) -> bytes:
    lines = [f"data: {json.dumps(ev)}\n\n" for ev in events]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


async def _run_orchestrator_chunks(
    tmp_path: Path, *, eager_speech_chunks: bool
) -> list[str]:
    def llm_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_bytes(
                [
                    {"choices": [{"delta": {"content": "Hello,"}}]},
                    {"choices": [{"delta": {"content": " world."}}]},
                    {
                        "choices": [{"delta": {}}],
                        "usage": {"prompt_tokens": 8, "completion_tokens": 3},
                    },
                ]
            ),
        )

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation("conv-chunks", title="New conversation")
        settings = Settings(
            data_dir=tmp_path,
            llm_provider="chat_completions",
            llm_base_url="https://llm.test/v1",
            llm_model="test-model",
            web_search_enabled=False,
        )
        orchestrator = AgentOrchestrator(
            settings=settings,
            search_service=WebSearchService(),
            transport=httpx.MockTransport(llm_handler),
        )
        spoken: list[str] = []

        async def on_spoken(chunk: str) -> None:
            spoken.append(chunk)

        await orchestrator.run_turn(
            repo=repo,
            conversation_id="conv-chunks",
            enable_web_search=False,
            on_spoken_chunk=on_spoken,
            eager_speech_chunks=eager_speech_chunks,
        )
        return spoken
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_orchestrator_non_streaming_engine_waits_for_full_sentence(
    tmp_path: Path,
) -> None:
    eager = await _run_orchestrator_chunks(tmp_path, eager_speech_chunks=True)
    sentence = await _run_orchestrator_chunks(tmp_path, eager_speech_chunks=False)
    assert eager[0] == "Hello,"
    assert sentence == ["Hello, world."]


class _EmptyTTSEngine(TTSEngine):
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
    ) -> AsyncIterator[AudioChunk]:
        yield AudioChunk(pcm16=b"", sample_rate=24000)


class _StubOrchestrator:
    def __init__(self) -> None:
        self.calls = 0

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
        self.calls += 1
        await on_delta("Hello there!")
        await on_spoken_chunk("Hello there!")
        saved = await repo.add_message(
            message_id=f"msg-empty-{self.calls}",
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


def test_ws_empty_tts_audio_is_skipped_and_reported(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        app.state.orchestrator = _StubOrchestrator()
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": _EmptyTTSEngine()},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-empty"}))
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
            events: list[dict[str, Any]] = []
            binary_frames = 0
            for _ in range(40):
                msg = ws.receive()
                if msg.get("bytes") is not None:
                    binary_frames += 1
                    continue
                data = json.loads(msg["text"])
                events.append(data)
                if data["type"] == "audio_complete":
                    break
            assert binary_frames == 0
            assert any(
                e.get("type") == "notice" and e.get("code") == "TTS_EMPTY_AUDIO"
                for e in events
            )


class _SlowStreamingEngine(TTSEngine):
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
    ) -> AsyncIterator[AudioChunk]:
        yield AudioChunk(pcm16=b"\x01\x00" * 480, sample_rate=24000)
        import asyncio

        await asyncio.sleep(30)
        yield AudioChunk(pcm16=b"\x02\x00" * 480, sample_rate=24000)


def test_ws_superseded_turn_emits_interrupted_and_drops_old_audio_complete(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        app.state.orchestrator = _StubOrchestrator()
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": _SlowStreamingEngine()},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-super"}))
            assert json.loads(ws.receive_text())["type"] == "session_ready"
            ws.send_text(
                json.dumps(
                    {"type": "text_turn", "text": "First", "web_search": False, "speak": True}
                )
            )
            events: list[dict[str, Any]] = []
            audio_turns: list[int] = []
            for _ in range(60):
                msg = ws.receive()
                if msg.get("bytes") is not None:
                    audio_turns.append(int.from_bytes(msg["bytes"][1:5], "little"))
                    break
                data = json.loads(msg["text"])
                events.append(data)
            assert audio_turns == [1]
            ws.send_text(
                json.dumps(
                    {"type": "text_turn", "text": "Second", "web_search": False, "speak": True}
                )
            )
            interrupted_at = None
            for _ in range(120):
                msg = ws.receive()
                if msg.get("bytes") is not None:
                    audio_turns.append(int.from_bytes(msg["bytes"][1:5], "little"))
                    continue
                data = json.loads(msg["text"])
                events.append(data)
                if data.get("type") == "interrupted" and interrupted_at is None:
                    interrupted_at = data
                if data.get("type") == "audio_complete" and data.get("turn_id") == 2:
                    break
            assert interrupted_at is not None
            assert interrupted_at.get("turn_id") == 1
            assert 2 in audio_turns
            assert not any(
                e.get("type") == "audio_complete" and e.get("turn_id") == 1
                for e in events
            )
            assert any(
                e.get("type") == "audio_complete" and e.get("turn_id") == 2
                for e in events
            )
