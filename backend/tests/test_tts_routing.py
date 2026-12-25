from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.repositories import VoiceProfileRecord
from app.main import create_app
from app.services.hardware import classify_hardware
from app.services.tts.base import (
    AudioChunk,
    SpeakerCacheManager,
    TTSEngine,
    TTSEngineUnavailableError,
    VoiceFallbackBlockedError,
    split_speakable_chunks,
)
from app.services.tts.router import TTSEngineRouter


def test_split_speakable_chunks_early_clause_and_sentences() -> None:
    buf = "Sure thing, let me check that right now. Next sentence follows."
    first, rem = split_speakable_chunks(buf, earliest=True)
    assert first == "Sure thing,"
    assert rem == "let me check that right now. Next sentence follows."

    # Non-earliest splits only at sentence boundaries >= min_chars.
    long_buf = "Here is a full explanation that crosses forty characters! And more words"
    chunk, tail = split_speakable_chunks(long_buf, earliest=False)
    assert chunk == "Here is a full explanation that crosses forty characters!"
    assert tail == "And more words"


def test_split_speakable_chunks_first_greeting_starts_tts_immediately() -> None:
    # A short first sentence must not wait for a longer clause/char threshold.
    first, rem = split_speakable_chunks("Hello! I can help with that.", earliest=True)
    assert first == "Hello!"
    assert rem == "I can help with that."


class _StubEngine(TTSEngine):
    def __init__(self, engine_id: str, supports_cloning: bool = False) -> None:
        self.engine_id = engine_id
        self.supports_cloning = supports_cloning
        self.calls: list[tuple[str, str | None, str | None]] = []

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
    ):
        self.calls.append((text, profile.id if profile else None, language))
        yield AudioChunk(pcm16=b"\x00\x01" * 240, sample_rate=24000)


def _profile(
    tmp_path: Path, *, voice_id: str, language: str, transcript: str = "Hello."
) -> VoiceProfileRecord:
    ref_wav = tmp_path / "voices" / voice_id / "ref.wav"
    ref_wav.parent.mkdir(parents=True, exist_ok=True)
    ref_wav.write_bytes(b"RIFFdemo")
    return VoiceProfileRecord(
        id=voice_id,
        name=voice_id.title(),
        source="voxpersona",
        engine_id="qwen3-tts",
        language=language,
        gender="male",
        description=None,
        reference_wav_path=str(ref_wav),
        reference_transcript=transcript,
        embedding=None,
        metadata={},
        created_at="2026-01-01T00:00:00Z",
    )


def test_tts_router_v2_clone_routing_language_scope_and_fallback(tmp_path: Path) -> None:
    tier2 = classify_hardware(8, 8192, cuda_available=False, vram_mb=0, simd={"avx2": True})
    tier3 = classify_hardware(8, 16384, cuda_available=True, vram_mb=4096)
    tier4 = classify_hardware(16, 32768, cuda_available=True, vram_mb=8192)
    assert tier2.tier == "tier_2_standard"
    assert tier3.tier == "tier_3_pro"
    assert tier4.tier == "tier_4_enterprise"

    cache = SpeakerCacheManager(tmp_path / "voices")
    en_profile = _profile(tmp_path, voice_id="alex-en", language="en-US")
    ml_profile = _profile(tmp_path, voice_id="anjali-ml", language="ml-IN")
    hi_profile = _profile(tmp_path, voice_id="arjun-hi", language="hi-IN")
    ar_profile = _profile(tmp_path, voice_id="layla-ar", language="ar-SA")

    pocket = _StubEngine("pocket-tts", supports_cloning=True)
    nano = _StubEngine("chatterbox-nano", supports_cloning=True)
    turbo = _StubEngine("chatterbox-turbo", supports_cloning=True)
    multi = _StubEngine("chatterbox-multilingual", supports_cloning=True)
    kokoro = _StubEngine("kokoro", supports_cloning=False)
    piper = _StubEngine("piper", supports_cloning=False)
    qwen3 = _StubEngine("qwen3-tts", supports_cloning=True)
    indic = _StubEngine("indicf5", supports_cloning=True)
    omni = _StubEngine("omnivoice", supports_cloning=True)
    edge = _StubEngine("edge-tts", supports_cloning=False)

    # Tier 2 CPU English clone prefers chatterbox-nano; pocket-tts uses preset path only
    # when no clone engine exists.
    cpu_router = TTSEngineRouter(
        hardware=tier2,
        engines={
            "pocket-tts": pocket,
            "chatterbox-nano": nano,
            "chatterbox-turbo": turbo,
            "qwen3-tts": qwen3,
            "kokoro": kokoro,
            "piper": piper,
        },
        speaker_cache=cache,
    )
    en_route = cpu_router.resolve(voice_id="alex-en", profile=en_profile, target_language="en-US")
    assert en_route.mode == "clone"
    assert en_route.engine_id == "chatterbox-nano"

    # Tier 3 4 GB GPU prefers qwen3-tts for English; turbo also fits.
    gpu_router = TTSEngineRouter(
        hardware=tier3,
        engines={
            "pocket-tts": pocket,
            "chatterbox-nano": nano,
            "chatterbox-turbo": turbo,
            "chatterbox-multilingual": multi,
            "qwen3-tts": qwen3,
            "indicf5": indic,
            "kokoro": kokoro,
            "piper": piper,
            "edge-tts": edge,
        },
        speaker_cache=cache,
    )
    gpu_route = gpu_router.resolve(
        voice_id="alex-en", profile=en_profile, target_language="en-US"
    )
    assert gpu_route.engine_id == "qwen3-tts"

    # Malayalam must never route to qwen3/chatterbox/pocket; IndicF5 wins when available.
    ml_route = gpu_router.resolve(
        voice_id="anjali-ml", profile=ml_profile, target_language="ml-IN"
    )
    assert ml_route.engine_id == "indicf5"
    assert ml_route.mode == "clone"
    guarded_router = TTSEngineRouter(
        hardware=tier3,
        engines={"qwen3-tts": qwen3, "chatterbox-turbo": turbo},
        speaker_cache=cache,
    )
    with pytest.raises(TTSEngineUnavailableError):
        guarded_router.resolve(
            voice_id="anjali-ml", profile=ml_profile, target_language="ml-IN"
        )

    # IndicF5 is preferred before restricted OmniVoice on Tier 4 as well.
    enterprise_router = TTSEngineRouter(
        hardware=tier4,
        engines={"indicf5": indic, "omnivoice": omni, "qwen3-tts": qwen3},
        speaker_cache=cache,
    )
    assert (
        enterprise_router.resolve(
            voice_id="anjali-ml", profile=ml_profile, target_language="ml-IN"
        ).engine_id
        == "indicf5"
    )
    # Hindi priority: indicf5 > chatterbox-multilingual > omnivoice.
    hi_router = TTSEngineRouter(
        hardware=tier3,
        engines={"indicf5": indic, "chatterbox-multilingual": multi},
        speaker_cache=cache,
    )
    assert (
        hi_router.resolve(
            voice_id="arjun-hi", profile=hi_profile, target_language="hi-IN"
        ).engine_id
        == "indicf5"
    )
    no_indic = TTSEngineRouter(
        hardware=tier3,
        engines={"chatterbox-multilingual": multi, "qwen3-tts": qwen3},
        speaker_cache=cache,
    )
    assert (
        no_indic.resolve(
            voice_id="arjun-hi", profile=hi_profile, target_language="hi-IN"
        ).engine_id
        == "chatterbox-multilingual"
    )
    assert (
        no_indic.resolve(
            voice_id="layla-ar", profile=ar_profile, target_language="ar-SA"
        ).engine_id
        == "chatterbox-multilingual"
    )

    # No clone engine installed -> visible fallback to Malayalam preset.
    fallback_router = TTSEngineRouter(
        hardware=tier3,
        engines={"piper": piper, "kokoro": kokoro},
        speaker_cache=cache,
    )
    fb = fallback_router.resolve(
        voice_id="anjali-ml", profile=ml_profile, target_language="ml-IN"
    )
    assert fb.mode == "fallback"
    assert fb.engine_id == "piper"
    assert fb.resolved_voice_id == "piper-ml-arjun"
    assert fb.fallback_reason == "no_clone_engine_installed"
    assert fb.notice is not None and "preset" in fb.notice

    # Strict mode blocks fallback.
    strict_router = TTSEngineRouter(
        hardware=tier3,
        engines={"piper": piper, "kokoro": kokoro},
        speaker_cache=cache,
        fallback_mode="strict",
    )
    with pytest.raises(VoiceFallbackBlockedError) as exc_blocked:
        strict_router.resolve(
            voice_id="anjali-ml", profile=ml_profile, target_language="ml-IN"
        )
    assert exc_blocked.value.reason == "no_clone_engine_installed"

    # Edge fallback is used only when explicitly enabled.
    edge_router = TTSEngineRouter(
        hardware=tier3,
        engines={"edge-tts": edge},
        speaker_cache=cache,
        edge_tts_enabled=True,
    )
    edge_route = edge_router.resolve(
        voice_id="anjali-ml", profile=ml_profile, target_language="ml-IN"
    )
    assert edge_route.mode == "fallback"
    assert edge_route.engine_id == "edge-tts"
    assert edge_route.resolved_voice_id.startswith("edge:ml-IN-")
    assert edge_route.uses_network is True
    assert edge_route.fallback_reason == "no_clone_engine_installed"

    disabled_edge = TTSEngineRouter(
        hardware=tier3, engines={"edge-tts": edge}, speaker_cache=cache, edge_tts_enabled=False
    )
    with pytest.raises(TTSEngineUnavailableError):
        disabled_edge.resolve(
            voice_id="anjali-ml", profile=ml_profile, target_language="ml-IN"
        )

    # Preset language mismatch falls back to a target-language preset, never silently
    # reading mismatched text.
    preset_fb = fallback_router.resolve(
        voice_id="kokoro-af_heart", profile=None, target_language="ml-IN"
    )
    assert preset_fb.mode == "fallback"
    assert preset_fb.fallback_reason == "preset_language_mismatch"
    assert preset_fb.engine_id == "piper"

    # Preset routes to its bound engine.
    preset_ok = gpu_router.resolve(
        voice_id="kokoro-af_heart", profile=None, target_language="en-US"
    )
    assert preset_ok.mode == "preset"
    assert preset_ok.engine_id == "kokoro"

    # Preferred engine overrides catalog priority when valid.
    preferred_router = TTSEngineRouter(
        hardware=tier3,
        engines={"qwen3-tts": qwen3, "chatterbox-turbo": turbo},
        speaker_cache=cache,
        preferred_engine="chatterbox-turbo",
    )
    assert (
        preferred_router.resolve(
            voice_id="alex-en", profile=en_profile, target_language="en-US"
        ).engine_id
        == "chatterbox-turbo"
    )

    # Cross-lingual clone passes the resolved target language to the engine.
    import asyncio

    async def _collect() -> None:
        route = gpu_router.resolve(
            voice_id="anjali-ml", profile=ml_profile, target_language="hi-IN"
        )
        assert route.mode == "clone"
        assert route.engine_id == "indicf5"
        chunks = [
            chunk
            async for chunk in gpu_router.synthesize_resolved(
                "Hello from a cloned voice", resolution=route, profile=ml_profile
            )
        ]
        assert len(chunks) == 1

    asyncio.run(_collect())
    assert indic.calls[-1][1] == "anjali-ml"
    assert indic.calls[-1][2] == "hi-IN"


def test_tts_router_raises_when_no_engine_available(tmp_path: Path) -> None:
    hw = classify_hardware(4, 4096, cuda_available=False, vram_mb=0)
    router = TTSEngineRouter(
        hardware=hw,
        engines={},
        speaker_cache=SpeakerCacheManager(tmp_path / "voices"),
    )
    with pytest.raises(TTSEngineUnavailableError):
        router.select_engine(voice_id="kokoro-af_heart", profile=None)


def test_voice_preview_endpoint_streams_wav_with_stub_engine(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        # Inject stub engine on app state to verify preview caching and WAV framing.
        stub = _StubEngine("kokoro", supports_cloning=False)
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": stub},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )
        resp = client.get("/api/voices/kokoro-af_heart/preview")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("audio/wav")
        assert resp.headers["X-VoxPilot-Engine"] == "kokoro"
        assert resp.headers["X-VoxPilot-Voice-Mode"] == "preset"
        assert resp.headers["X-VoxPilot-Language"] == "en-US"
        assert resp.content[:4] == b"RIFF"
        assert len(stub.calls) == 1

        # Second call hits LRU preview cache without re-invoking engine.
        resp2 = client.get("/api/voices/kokoro-af_heart/preview")
        assert resp2.status_code == 200
        assert len(stub.calls) == 1

        # Strict fallback returns 503 JSON for mismatched language.
        app.state.runtime_settings.voice_fallback_mode = "strict"
        app.state.tts_router.configure(fallback_mode="strict")
        blocked = client.get("/api/voices/kokoro-af_heart/preview?language=ml-IN")
        assert blocked.status_code == 503
        body = blocked.json()
        assert body["code"] == "VOICE_FALLBACK_BLOCKED"
