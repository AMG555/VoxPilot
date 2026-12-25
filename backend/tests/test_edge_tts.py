from __future__ import annotations

import io
import time
import wave
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.repositories import VoiceProfileRecord
from app.main import create_app
from app.services.tts.base import TTSEngineError
from app.services.tts.edge_tts import (
    EDGE_IDLE_TTL_SECONDS,
    EdgeTTSEngine,
    _EdgeConnection,
)
from app.services.tts.edge_voices import (
    build_edge_presets,
    edge_voice_for_language,
    find_edge_voice,
    list_edge_voices,
    segment_mixed_script_text,
)


def _wav_pcm(samples: int = 240) -> bytes:
    buf = io.BytesIO()
    frames = b"\x10\x00" * samples
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(frames)
    return buf.getvalue()


def test_edge_catalog_and_presets_are_preset_only() -> None:
    voices = list_edge_voices()
    assert len(voices) > 100
    assert edge_voice_for_language("ml-IN") is not None
    assert find_edge_voice("ml-IN-MidhunNeural") is not None

    presets = build_edge_presets()
    assert presets
    assert all(p.id.startswith("edge:") for p in presets)
    assert all(p.engine_id == "edge-tts" for p in presets)
    assert all(p.source == "preset" for p in presets)
    assert all(p.fallback_only is False for p in presets)


def test_edge_mixed_script_segmentation_gender_matched() -> None:
    ml_voice = edge_voice_for_language("ml-IN", gender="Male")
    assert ml_voice is not None
    segments = segment_mixed_script_text("Hello നമസ്കാരം", ml_voice)
    assert len(segments) == 2
    latin_text, latin_voice = segments[0]
    ml_text, ml_short = segments[1]
    assert "Hello" in latin_text
    assert latin_voice != ml_voice.short_name
    assert ml_short == ml_voice.short_name
    assert "നമസ്കാരം" in ml_text
    english_voice = find_edge_voice(latin_voice)
    assert english_voice is not None
    assert english_voice.locale.startswith("en-")
    assert english_voice.gender == ml_voice.gender

    single = segment_mixed_script_text("Pure English", ml_voice)
    assert all(v != ml_voice.short_name for _, v in single)


@pytest.mark.asyncio
async def test_edge_adapter_synthesis_decode_and_clone_rejection() -> None:
    calls: list[tuple[str, str, str]] = []

    async def fake_synth(text: str, short_name: str, rate: str) -> bytes:
        calls.append((text, short_name, rate))
        return _wav_pcm(240)

    engine = EdgeTTSEngine(synthesizer=fake_synth)
    assert engine.is_available() is True
    assert engine.supports_cloning is False

    chunks = [
        chunk
        async for chunk in engine.synthesize_stream(
            "നമസ്കാരം Hello",
            voice_id="edge:ml-IN-MidhunNeural",
            rate=1.25,
            language="ml-IN",
        )
    ]
    assert len(chunks) >= 1
    assert chunks[0].sample_rate == 24000
    assert len(chunks[0].pcm16) == 480
    assert calls
    assert all(call[2] == "+25%" for call in calls)
    assert len({call[1] for call in calls}) >= 2

    profile = VoiceProfileRecord(
        id="clone-1",
        name="Clone",
        source="voxpersona",
        engine_id="indicf5",
        language="ml-IN",
        gender=None,
        description=None,
        reference_wav_path=None,
        reference_transcript=None,
        embedding=None,
        metadata={},
        created_at="2026-01-01T00:00:00Z",
    )
    with pytest.raises(TTSEngineError):
        async for _ in engine.synthesize_stream(
            "hi", voice_id="edge:ml-IN-MidhunNeural", profile=profile
        ):
            pass


@pytest.mark.asyncio
async def test_edge_adapter_network_failure_is_surfaced() -> None:
    async def failing(text: str, short_name: str, rate: str) -> bytes:
        raise RuntimeError("network down")

    engine = EdgeTTSEngine(synthesizer=failing)
    with pytest.raises(RuntimeError):
        async for _ in engine.synthesize_stream("hi", voice_id="edge:en-US-AriaNeural"):
            pass


class _FakeSocket:
    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class _FakeSession:
    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_edge_connection_pool_reuses_warm_connection_and_closes_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = EdgeTTSEngine()
    opened: list[_EdgeConnection] = []

    async def fake_open() -> _EdgeConnection:
        conn = _EdgeConnection(
            session=_FakeSession(), ws=_FakeSocket(), created_at=time.monotonic()
        )
        opened.append(conn)
        return conn

    monkeypatch.setattr(engine, "_open_connection", fake_open)
    monkeypatch.setattr(engine, "is_available", lambda: True)

    await engine.prewarm()
    assert len(opened) == 1
    assert len(engine._idle_connections) == 1

    first = await engine._acquire_connection()
    assert first is opened[0]
    assert engine._idle_connections == []
    await engine._release_connection(first)
    assert first.idle_since is not None

    second = await engine._acquire_connection()
    assert second is first
    assert len(opened) == 1
    await engine._release_connection(second)

    # Stale idle connections are closed and replaced instead of reused.
    stale = engine._idle_connections.pop()
    stale.idle_since = time.monotonic() - EDGE_IDLE_TTL_SECONDS - 1.0
    engine._idle_connections.append(stale)
    fresh = await engine._acquire_connection()
    assert fresh is not stale
    assert stale.ws.closed and stale.session.closed
    assert len(opened) == 2
    await engine._release_connection(fresh)

    await engine.aclose()
    assert engine._idle_connections == []
    assert fresh.ws.closed and fresh.session.closed


def test_edge_voices_hidden_until_enabled(tmp_path: Path, monkeypatch: Any) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        resp = client.get("/api/voices")
        assert resp.status_code == 200
        ids = {v["id"] for v in resp.json()["voices"]}
        assert not any(vid.startswith("edge:") for vid in ids)

        patched = client.patch("/api/settings", json={"edge_tts_enabled": True})
        assert patched.status_code == 200
        assert patched.json()["edge_tts_enabled"] is True

        resp2 = client.get("/api/voices")
        assert resp2.status_code == 200
        voices = resp2.json()["voices"]
        edge_voices = [v for v in voices if v["id"].startswith("edge:")]
        assert edge_voices
        assert all(v["source"] == "preset" for v in edge_voices)
        assert all(v["engine_id"] == "edge-tts" for v in edge_voices)
        assert all("edge-tts" in v["available_engines"] for v in edge_voices)

        # Default remains off on a fresh data dir.
        fresh = create_app(
            settings=Settings(data_dir=tmp_path / "fresh"), probe_gpu=False
        )
        with TestClient(fresh) as client2:
            assert client2.get("/api/settings").json()["edge_tts_enabled"] is False
