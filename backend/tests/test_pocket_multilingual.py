from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import yaml

from app.db.repositories import VoiceProfileRecord
from app.routers.ws_tts import (
    LOCAL_CLONE_TTS_TIMEOUT_S,
    _tts_timeout_for_resolution,
)
from app.services.engine_catalog import (
    clone_priority,
    get_engine_spec,
    weights_installed,
)
from app.services.hardware import classify_hardware, detect_installed_engines
from app.services.tts.base import (
    AudioChunk,
    SpeakerCacheManager,
    TTSEngine,
    TTSEngineError,
)
from app.services.tts.engines import (
    PocketMultilingualEngine,
    _pocket_stream_pcm16,
    _resolve_pocket_config,
    _split_pocket_text_by_tokens,
)
from app.services.tts.router import TTSEngineRouter, TTSResolution


def _profile(tmp_path: Path) -> VoiceProfileRecord:
    ref_wav = tmp_path / "voices" / "ml-clone" / "ref.wav"
    ref_wav.parent.mkdir(parents=True, exist_ok=True)
    ref_wav.write_bytes(b"RIFFdemo")
    return VoiceProfileRecord(
        id="ml-clone",
        name="Malayalam Clone",
        source="voxpersona",
        engine_id="qwen3-tts",
        language="ml-IN",
        gender="male",
        description=None,
        reference_wav_path=str(ref_wav),
        reference_transcript=None,
        embedding=None,
        metadata={},
        created_at="2026-01-01T00:00:00Z",
    )


def _resolution(engine_id: str, *, mode: str = "clone") -> TTSResolution:
    return TTSResolution(
        requested_voice_id="ml-clone",
        resolved_voice_id="ml-clone",
        engine_id=engine_id,
        mode=mode,  # type: ignore[arg-type]
        language="ml-IN",
        fallback_reason=None,
        uses_network=False,
        notice=None,
    )


class _FakePocketModel:
    sample_rate = 24000

    def __init__(self, *, fail: bool = False, block_after_first: bool = False) -> None:
        self.fail = fail
        self.block_after_first = block_after_first
        self.stops: list[Any] = []
        self.ended = asyncio.Event()
        self.segments: list[str] = []
        self.flow_lm = SimpleNamespace(
            conditioner=SimpleNamespace(
                tokenizer=SimpleNamespace(
                    encode=lambda value: [ord(char) for char in value]
                )
            )
        )

    def generate_audio_stream(
        self, state: Any, segment: str, *, stop: Any = None
    ) -> Any:
        self.stops.append(stop)
        self.segments.append(segment)
        yield np.full(1920, 0.1, dtype=np.float32)
        if self.fail:
            raise RuntimeError("synthetic pocket failure")
        if self.block_after_first:
            deadline = time.monotonic() + 2.0
            while not stop.is_set() and time.monotonic() < deadline:
                time.sleep(0.005)
            self.ended.set()
            return
        yield np.full(1920, 0.05, dtype=np.float32)


class _StubPocketMultilingualEngine(PocketMultilingualEngine):
    def __init__(self, model: _FakePocketModel) -> None:
        super().__init__(
            cache=SpeakerCacheManager(Path("unused-voices")),
            models_dir=Path("unused-models"),
        )
        self.fake_model = model

    def is_available(self) -> bool:
        return True

    def _load(self) -> Any:
        return self.fake_model

    def _get_voice_state(self, model: Any, profile: VoiceProfileRecord) -> Any:
        return {"profile": profile.id}


def test_pocket_multilingual_catalog_entry_and_routing_order(tmp_path: Path) -> None:
    spec = get_engine_spec("pocket-tts-multilingual")
    assert spec is not None
    assert spec.kind == "local"
    assert spec.supports_cloning is True
    assert spec.cross_lingual is True
    assert spec.supports_streaming is True
    assert spec.requires_network is False
    assert "ml-IN" in spec.languages
    assert {"hi-IN", "mr-IN", "kn-IN", "ta-IN", "te-IN", "en-US"}.issubset(
        set(spec.languages)
    )
    assert spec.restricted is False
    assert spec.requires_ack is False
    assert spec.install_supported is True
    assert {weight.dest for weight in spec.weights} == {
        "config.yaml",
        "model.safetensors",
        "tokenizer.model",
    }
    assert all(not weight.gated for weight in spec.weights)
    assert all(weight.url.startswith("https://huggingface.co/") for weight in spec.weights)

    ml_priority = clone_priority("ml-IN", "tier_3_pro")
    assert ml_priority[:2] == ["indicf5", "omnivoice"]
    assert ml_priority.index("pocket-tts-multilingual") > ml_priority.index("omnivoice")

    assert weights_installed(spec, tmp_path) is False
    for weight in spec.weights:
        dest = tmp_path / spec.id / weight.dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x")
    assert weights_installed(spec, tmp_path) is True

    installed = detect_installed_engines()
    assert installed["pocket-tts-multilingual"] == installed["pocket-tts"]


def test_pocket_multilingual_local_clone_timeout() -> None:
    resolution = _resolution("pocket-tts-multilingual")
    assert _tts_timeout_for_resolution(resolution) == LOCAL_CLONE_TTS_TIMEOUT_S


def test_pocket_multilingual_routes_clone_when_only_clone_engine(tmp_path: Path) -> None:
    tier2 = classify_hardware(8, 8192, cuda_available=False, vram_mb=0, simd={"avx2": True})
    profile = _profile(tmp_path)
    cache = SpeakerCacheManager(tmp_path / "voices")
    pocket = _StubPocketMultilingualEngine(_FakePocketModel())
    router = TTSEngineRouter(
        hardware=tier2,
        engines={"pocket-tts-multilingual": pocket},
        speaker_cache=cache,
    )
    resolution = router.resolve(
        voice_id=profile.id, profile=profile, target_language="ml-IN"
    )
    assert resolution.mode == "clone"
    assert resolution.engine_id == "pocket-tts-multilingual"
    assert resolution.uses_network is False


def test_pocket_resolve_config_makes_paths_absolute(tmp_path: Path) -> None:
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    (model_dir / "model.safetensors").write_bytes(b"weights")
    (model_dir / "tokenizer.model").write_bytes(b"tokenizer")
    config = model_dir / "config.yaml"
    config.write_text(
        "\n".join(
            [
                "weights_path: model.safetensors",
                "weights_path_without_voice_cloning: model.safetensors",
                "flow_lm:",
                "  lookup_table:",
                "    tokenizer_path: tokenizer.model",
            ]
        ),
        encoding="utf-8",
    )

    resolved = _resolve_pocket_config(config, tmp_path / "resolved")
    assert resolved.is_file()
    raw = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    assert raw["weights_path"] == str((model_dir / "model.safetensors").resolve())
    assert raw["weights_path_without_voice_cloning"] == str(
        (model_dir / "model.safetensors").resolve()
    )
    assert raw["flow_lm"]["lookup_table"]["tokenizer_path"] == str(
        (model_dir / "tokenizer.model").resolve()
    )


@pytest.mark.parametrize(
    ("config_text", "message"),
    [
        ("weights_path: https://huggingface.co/x/model.safetensors\n", "remote"),
        ("weights_path: missing.safetensors\n", "missing file"),
        ("just a string\n", "not a mapping"),
    ],
)
def test_pocket_resolve_config_rejects_remote_missing_or_invalid(
    tmp_path: Path, config_text: str, message: str
) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(config_text, encoding="utf-8")
    with pytest.raises(TTSEngineError, match=message):
        _resolve_pocket_config(config, tmp_path / "resolved")


def _char_encode(value: str) -> list[int]:
    return [ord(char) for char in value]


def test_pocket_split_text_respects_token_budget_and_preserves_text() -> None:
    encode = _char_encode
    text = "First sentence is fairly long, and has a clause. Second sentence follows here!"
    chunks = _split_pocket_text_by_tokens(text, encode, max_tokens=20)
    assert len(chunks) > 1
    assert all(0 < len(encode(chunk)) <= 20 for chunk in chunks)
    assert " ".join(chunks) == text

    assert _split_pocket_text_by_tokens("  short   text  ", encode, max_tokens=20) == [
        "short text"
    ]
    with pytest.raises(ValueError, match="positive"):
        _split_pocket_text_by_tokens(text, encode, max_tokens=0)


def test_pocket_split_text_handles_single_long_word() -> None:
    chunks = _split_pocket_text_by_tokens(
        "abcdefghijklmnopqrstuvwxy", _char_encode, max_tokens=10
    )
    assert chunks == ["abcdefghij", "klmnopqrst", "uvwxy"]


def test_pocket_stream_pcm16_gain_and_ceiling() -> None:
    assert _pocket_stream_pcm16(np.zeros(0, dtype=np.float32)) == b""

    quiet = np.full(1920, 0.1, dtype=np.float32)
    pcm = np.frombuffer(_pocket_stream_pcm16(quiet), dtype=np.int16)
    assert np.mean(pcm.astype(np.float32)) == pytest.approx(0.18 * 32767, rel=0.01)

    loud = np.full(1920, 0.8, dtype=np.float32)
    capped = np.frombuffer(_pocket_stream_pcm16(loud), dtype=np.int16)
    assert int(np.max(np.abs(capped.astype(np.int32)))) <= int(0.95 * 32767) + 1


async def test_pocket_engine_streams_chunks_and_reports_errors(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    model = _FakePocketModel()
    engine = _StubPocketMultilingualEngine(model)
    try:
        chunks: list[AudioChunk] = []
        async for chunk in engine.synthesize_stream(
            "short text", voice_id=profile.id, profile=profile, language="ml-IN"
        ):
            chunks.append(chunk)
        assert len(chunks) == 2
        assert all(chunk.sample_rate == 24000 for chunk in chunks)
        assert sum(len(chunk.pcm16) for chunk in chunks) == 2 * 1920 * 2
        assert model.segments == ["short text"]
    finally:
        await engine.aclose()

    failing = _StubPocketMultilingualEngine(_FakePocketModel(fail=True))
    try:
        with pytest.raises(TTSEngineError, match="synthetic pocket failure"):
            async for _chunk in failing.synthesize_stream(
                "short text", voice_id=profile.id, profile=profile, language="ml-IN"
            ):
                pass
    finally:
        await failing.aclose()


async def test_pocket_engine_aclose_stops_background_synthesis(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    model = _FakePocketModel(block_after_first=True)
    engine = _StubPocketMultilingualEngine(model)
    stream = engine.synthesize_stream(
        "short text", voice_id=profile.id, profile=profile, language="ml-IN"
    )
    try:
        first = await anext(stream)
        assert first.sample_rate == 24000
        await stream.aclose()
        assert model.stops and model.stops[0].is_set()
        await asyncio.wait_for(model.ended.wait(), timeout=2.0)
    finally:
        await engine.aclose()


class _ClosingEngine(TTSEngine):
    engine_id = "pocket-tts-multilingual"
    supports_cloning = True

    def __init__(self) -> None:
        self.closed = asyncio.Event()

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
    ) -> Any:
        try:
            yield AudioChunk(pcm16=b"\x00\x00" * 240, sample_rate=24000)
            yield AudioChunk(pcm16=b"\x00\x00" * 240, sample_rate=24000)
        finally:
            self.closed.set()


async def test_router_aclose_propagates_to_engine_generator(tmp_path: Path) -> None:
    tier2 = classify_hardware(8, 8192, cuda_available=False, vram_mb=0, simd={"avx2": True})
    profile = _profile(tmp_path)
    engine = _ClosingEngine()
    router = TTSEngineRouter(
        hardware=tier2,
        engines={"pocket-tts-multilingual": engine},
        speaker_cache=SpeakerCacheManager(tmp_path / "voices"),
    )
    stream = router.synthesize_resolved(
        "hello",
        resolution=_resolution("pocket-tts-multilingual"),
        profile=profile,
    )
    first = await anext(stream)
    assert first.sample_rate == 24000
    assert not engine.closed.is_set()
    await stream.aclose()
    assert engine.closed.is_set()
