from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import Settings
from app.db.repositories import VoiceProfileRecord
from app.main import create_app
from app.services.hardware import classify_hardware
from app.services.tts.base import (
    AudioChunk,
    SpeakerCacheManager,
    TTSEngine,
    TTSEngineError,
)
from app.services.tts.router import TTSEngineRouter

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "voxforge_persona_bundle.voxpersona"


class _StubEngine(TTSEngine):
    def __init__(
        self,
        engine_id: str,
        *,
        supports_cloning: bool = False,
        chunk_bytes: bytes = b"\x00\x01" * 240,
        fail: bool = False,
        delay_s: float = 0.0,
    ) -> None:
        self.engine_id = engine_id
        self.supports_cloning = supports_cloning
        self._chunk_bytes = chunk_bytes
        self._fail = fail
        self._delay_s = delay_s
        self.calls: list[dict[str, Any]] = []
        self.active = 0
        self.max_active = 0

    def is_available(self) -> bool:
        return True

    async def synthesize_stream(
        self,
        text: str,
        *,
        voice_id: str,
        profile: VoiceProfileRecord | None = None,
        rate: float = 1.0,
        language: str | None = None,
    ) -> AsyncIterator[AudioChunk]:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.calls.append(
            {
                "text": text,
                "voice_id": voice_id,
                "profile_id": profile.id if profile is not None else None,
                "rate": rate,
                "language": language,
            }
        )
        try:
            if self._delay_s:
                await asyncio.sleep(self._delay_s)
            if self._fail:
                raise TTSEngineError("synthetic engine failure")
            if self._chunk_bytes:
                yield AudioChunk(pcm16=self._chunk_bytes, sample_rate=24000)
        finally:
            self.active -= 1


def _client_with_preset_router(
    tmp_path: Path, engine: _StubEngine
) -> tuple[Any, TestClient]:
    settings = Settings(data_dir=tmp_path, default_voice_id="kokoro-af_heart")
    app = create_app(settings=settings, probe_gpu=False)
    client = TestClient(app)
    client.__enter__()
    app.state.tts_router = TTSEngineRouter(
        hardware=app.state.hardware,
        engines={engine.engine_id: engine},
        speaker_cache=SpeakerCacheManager(settings.voices_dir),
    )
    return app, client


def test_tts_endpoint_synthesizes_arbitrary_text_wav(tmp_path: Path) -> None:
    engine = _StubEngine("kokoro")
    _app, client = _client_with_preset_router(tmp_path, engine)
    try:
        resp = client.post(
            "/api/tts",
            json={
                "text": "  Custom narration line from VoxPilot.  ",
                "voice_id": "kokoro-af_heart",
                "rate": 1.25,
            },
        )
        assert resp.status_code == 200, resp.text
        assert resp.headers["content-type"].startswith("audio/wav")
        assert resp.headers["cache-control"] == "no-store"
        assert resp.headers["X-VoxPilot-Engine"] == "kokoro"
        assert resp.headers["X-VoxPilot-Voice-Mode"] == "preset"
        assert resp.headers["X-VoxPilot-Language"] == "en-US"
        assert resp.headers["X-VoxPilot-Requested-Voice"] == "kokoro-af_heart"
        assert resp.headers["X-VoxPilot-Resolved-Voice"] == "kokoro-af_heart"
        assert resp.headers["X-VoxPilot-Uses-Network"] == "false"
        assert resp.headers["X-VoxPilot-Audio-Seconds"] == "0.01"
        assert resp.content[:4] == b"RIFF"
        assert resp.content[8:12] == b"WAVE"
        assert len(engine.calls) == 1
        assert engine.calls[0] == {
            "text": "Custom narration line from VoxPilot.",
            "voice_id": "kokoro-af_heart",
            "profile_id": None,
            "rate": 1.25,
            "language": "en-US",
        }

        # Arbitrary text is never cached (unlike the fixed preview clip).
        resp2 = client.post(
            "/api/tts",
            json={"text": "Custom narration line from VoxPilot.", "voice_id": "kokoro-af_heart"},
        )
        assert resp2.status_code == 200
        assert len(engine.calls) == 2
        assert engine.calls[1]["text"] == "Custom narration line from VoxPilot."
        assert engine.calls[1]["rate"] == 1.0
    finally:
        client.__exit__(None, None, None)


def test_tts_endpoint_uses_default_voice_when_omitted(tmp_path: Path) -> None:
    engine = _StubEngine("kokoro")
    _app, client = _client_with_preset_router(tmp_path, engine)
    try:
        resp = client.post("/api/tts", json={"text": "Use my default voice."})
        assert resp.status_code == 200, resp.text
        assert engine.calls[0]["voice_id"] == "kokoro-af_heart"
    finally:
        client.__exit__(None, None, None)


def test_tts_endpoint_validates_request_body(tmp_path: Path) -> None:
    engine = _StubEngine("kokoro")
    _app, client = _client_with_preset_router(tmp_path, engine)
    try:
        blank = client.post("/api/tts", json={"text": "   \n\t "})
        assert blank.status_code == 422
        empty = client.post("/api/tts", json={"text": ""})
        assert empty.status_code == 422
        too_long = client.post("/api/tts", json={"text": "a" * 4001})
        assert too_long.status_code == 422
        slow = client.post("/api/tts", json={"text": "hi", "rate": 0.5})
        assert slow.status_code == 422
        fast = client.post("/api/tts", json={"text": "hi", "rate": 2.0})
        assert fast.status_code == 422
        unsupported_format = client.post("/api/tts", json={"text": "hi", "format": "mp3"})
        assert unsupported_format.status_code == 422
        unknown_field = client.post("/api/tts", json={"text": "hi", "bogus": True})
        assert unknown_field.status_code == 422
        assert engine.calls == []
    finally:
        client.__exit__(None, None, None)


def test_tts_endpoint_maps_voice_and_transport_errors(tmp_path: Path) -> None:
    engine = _StubEngine("kokoro")
    app, client = _client_with_preset_router(tmp_path, engine)
    try:
        missing = client.post("/api/tts", json={"text": "hi", "voice_id": "no-such-voice"})
        assert missing.status_code == 404
        assert missing.json()["detail"]["code"] == "VOICE_NOT_FOUND"

        # Language mismatch in strict mode returns a structured 503.
        app.state.runtime_settings.voice_fallback_mode = "strict"
        app.state.tts_router.configure(fallback_mode="strict")
        blocked = client.post(
            "/api/tts",
            json={"text": "hi", "voice_id": "kokoro-af_heart", "language": "ml-IN"},
        )
        assert blocked.status_code == 503
        assert blocked.json()["detail"]["code"] == "VOICE_FALLBACK_BLOCKED"
    finally:
        client.__exit__(None, None, None)

    failing_engine = _StubEngine("kokoro", fail=True)
    _app2, client2 = _client_with_preset_router(tmp_path / "fail", failing_engine)
    try:
        failed = client2.post("/api/tts", json={"text": "hi"})
        assert failed.status_code == 503
        assert failed.json()["detail"]["code"] == "TTS_SYNTHESIS_FAILED"
    finally:
        client2.__exit__(None, None, None)

    empty_engine = _StubEngine("kokoro", chunk_bytes=b"")
    _app3, client3 = _client_with_preset_router(tmp_path / "empty", empty_engine)
    try:
        empty = client3.post("/api/tts", json={"text": "hi"})
        assert empty.status_code == 503
        assert empty.json()["detail"]["code"] == "TTS_EMPTY_AUDIO"
    finally:
        client3.__exit__(None, None, None)


def test_tts_endpoint_clone_route_passes_imported_profile(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        imported = client.post(
            "/api/voices/import",
            files={
                "file": (
                    "anjali.voxpersona",
                    FIXTURE_PATH.read_bytes(),
                    "application/json",
                )
            },
        )
        assert imported.status_code == 201, imported.text
        voice_id = imported.json()["id"]

        engine = _StubEngine("omnivoice", supports_cloning=True)
        hardware = classify_hardware(8, 16384, cuda_available=True, vram_mb=4096)
        app.state.tts_router = TTSEngineRouter(
            hardware=hardware,
            engines={"omnivoice": engine},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )

        text = "നമസ്കാരം, ഇത് ഒരു പരീക്ഷണമാണ്."
        resp = client.post("/api/tts", json={"text": text, "voice_id": voice_id})
        assert resp.status_code == 200, resp.text
        assert resp.headers["X-VoxPilot-Voice-Mode"] == "clone"
        assert resp.headers["X-VoxPilot-Engine"] == "omnivoice"
        assert resp.headers["X-VoxPilot-Language"] == "ml-IN"
        assert resp.headers["X-VoxPilot-Uses-Network"] == "false"
        assert engine.calls[-1]["profile_id"] == voice_id
        assert engine.calls[-1]["text"] == text
        assert engine.calls[-1]["language"] == "ml-IN"


def test_tts_endpoint_fallback_never_passes_clone_profile_or_reference(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        imported = client.post(
            "/api/voices/import",
            files={
                "file": (
                    "anjali.voxpersona",
                    FIXTURE_PATH.read_bytes(),
                    "application/json",
                )
            },
        )
        assert imported.status_code == 201, imported.text
        voice_id = imported.json()["id"]

        edge_engine = _StubEngine("edge-tts")
        app.state.runtime_settings.edge_tts_enabled = True
        app.state.tts_router = TTSEngineRouter(
            hardware=classify_hardware(8, 8192, cuda_available=False, vram_mb=0),
            engines={"edge-tts": edge_engine},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
            edge_tts_enabled=True,
        )

        resp = client.post(
            "/api/tts",
            json={"text": "Fallback must never see the clone reference.", "voice_id": voice_id},
        )
        assert resp.status_code == 200, resp.text
        assert resp.headers["X-VoxPilot-Voice-Mode"] == "fallback"
        assert resp.headers["X-VoxPilot-Engine"] == "edge-tts"
        assert resp.headers["X-VoxPilot-Language"] == "ml-IN"
        assert resp.headers["X-VoxPilot-Uses-Network"] == "true"
        assert (
            resp.headers["X-VoxPilot-Fallback-Reason"]
            == "no_clone_engine_installed"
        )
        assert edge_engine.calls[-1]["profile_id"] is None
        assert edge_engine.calls[-1]["text"] == "Fallback must never see the clone reference."


def test_tts_router_serializes_concurrent_local_synthesis(tmp_path: Path) -> None:
    engine = _StubEngine("omnivoice", supports_cloning=True, delay_s=0.03)
    hardware = classify_hardware(8, 16384, cuda_available=True, vram_mb=4096)
    ref_wav = tmp_path / "voices" / "clone-ml" / "ref.wav"
    ref_wav.parent.mkdir(parents=True, exist_ok=True)
    ref_wav.write_bytes(b"RIFFdemo")
    profile = VoiceProfileRecord(
        id="clone-ml",
        name="Clone ML",
        source="voxpersona",
        engine_id="omnivoice",
        language="ml-IN",
        gender=None,
        description=None,
        reference_wav_path=str(ref_wav),
        reference_transcript="നമസ്കാരം",
        embedding=None,
        metadata={},
        created_at="2026-01-01T00:00:00Z",
    )
    router = TTSEngineRouter(
        hardware=hardware,
        engines={"omnivoice": engine},
        speaker_cache=SpeakerCacheManager(tmp_path / "voices"),
    )
    resolution = router.resolve(
        voice_id="clone-ml", profile=profile, target_language="ml-IN"
    )

    async def _collect(text: str) -> list[AudioChunk]:
        return [
            chunk
            async for chunk in router.synthesize_resolved(
                text, resolution=resolution, profile=profile
            )
        ]

    async def _run() -> None:
        results = await asyncio.gather(_collect("ഒന്ന്"), _collect("രണ്ട്"))
        assert all(len(items) == 1 for items in results)

    asyncio.run(_run())
    assert len(engine.calls) == 2
    assert engine.max_active == 1


def test_tts_endpoint_requires_access_token_when_configured(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        default_voice_id="kokoro-af_heart",
        access_token="secret-token",
    )
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        stub = _StubEngine("kokoro")
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": stub},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )
        denied = client.post("/api/tts", json={"text": "hello"})
        assert denied.status_code == 401
        allowed = client.post(
            "/api/tts",
            json={"text": "hello"},
            headers={"Authorization": "Bearer secret-token"},
        )
        assert allowed.status_code == 200
        assert len(stub.calls) == 1
