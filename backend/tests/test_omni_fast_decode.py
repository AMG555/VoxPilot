from __future__ import annotations

import logging
import threading
import time
import types
from pathlib import Path
from typing import Any

import numpy as np

from app.services.tts.base import SpeakerCacheManager
from app.services.tts.engines import OmniVoiceEngine
from app.services.tts.omnivoice_fast import OmniFastCancelled, OmniFastDecoder


def _profile(tmp_path: Path) -> Any:
    return types.SimpleNamespace(
        id="profile-fast",
        language="en-US",
        reference_wav_path=str(tmp_path / "ref.wav"),
        reference_transcript="Reference sentence.",
        metadata={"num_step": 12},
    )


class _FakeModel:
    def __init__(self) -> None:
        self.generate_calls: list[dict[str, Any]] = []

    def create_voice_clone_prompt(
        self, *, ref_audio: Any, ref_text: str, preprocess_prompt: bool
    ) -> object:
        return object()

    def generate(self, **kwargs: Any) -> list[np.ndarray]:
        self.generate_calls.append(kwargs)
        return [np.full(2400, 0.1, dtype=np.float32)]


class _FakeFastDecoder:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def generate(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.result


def _engine(tmp_path: Path) -> OmniVoiceEngine:
    return OmniVoiceEngine(
        "cpu",
        SpeakerCacheManager(tmp_path / "voices"),
        tmp_path / "models",
        restricted_acknowledged=True,
    )


def test_fast_decoder_skips_non_cuda_and_incomplete_models(tmp_path: Path) -> None:
    model = _FakeModel()
    decoder = OmniFastDecoder(model, "cpu")
    assert decoder.generate(
        text="hello",
        language="en",
        voice_clone_prompt=None,
        ref_audio=None,
        ref_text=None,
        num_step=12,
        speed=1.0,
    ) is None
    assert model.generate_calls == []

    class _BadLlm:
        config = types.SimpleNamespace(
            layer_types=["full_attention", "sliding_attention"],
            _attn_implementation="sdpa",
        )

    bad = types.SimpleNamespace(
        llm=_BadLlm(),
        audio_heads=None,
        _preprocess_all=None,
        _prepare_inference_inputs=None,
        _prepare_embed_inputs=None,
        _predict_tokens_with_scoring=None,
        _decode_and_post_process=None,
    )
    assert OmniFastDecoder(bad, "cuda")._can_use() is False


def test_engine_uses_fast_decoder_without_stock_generate(tmp_path: Path) -> None:
    model = _FakeModel()
    expected = np.full(4800, 0.2, dtype=np.float32)
    fast = _FakeFastDecoder(result=expected)
    engine = _engine(tmp_path)
    engine._model = model
    engine._fast_decoder = fast  # type: ignore[assignment]
    pcm, sr = engine._synth_sync("hello", _profile(tmp_path), "en-US", 1.0)
    assert sr == 24000
    assert len(pcm) == expected.size * 2
    assert model.generate_calls == []
    assert len(fast.calls) == 1
    call = fast.calls[0]
    assert call["text"] == "hello"
    assert call["num_step"] == 12
    assert call["language"] == "en"
    assert call["instruct"] is None
    assert call["voice_clone_prompt"] is not None


def test_engine_passes_regional_dialect_and_instruct(tmp_path: Path) -> None:
    model = _FakeModel()
    expected = np.full(4800, 0.2, dtype=np.float32)
    fast = _FakeFastDecoder(result=expected)
    engine = _engine(tmp_path)
    engine._model = model
    engine._fast_decoder = fast  # type: ignore[assignment]
    engine._synth_sync("hello", _profile(tmp_path), "en-IN", 1.0)
    call = fast.calls[0]
    assert call["language"] == "en"
    assert call["instruct"] == "indian accent"

    fast.calls.clear()
    engine._synth_sync("hello", _profile(tmp_path), "ar-EG", 1.0)
    call = fast.calls[0]
    assert call["language"] == "arz"
    assert call["instruct"] is None

    # The stock generate path receives the same dialect and instruct kwargs.
    engine._fast_decoder = None
    engine._synth_sync("hello", _profile(tmp_path), "en-GB", 1.0)
    stock = model.generate_calls[-1]
    assert stock["language"] == "en"
    assert stock["instruct"] == "british accent"


def test_engine_uses_stock_generate_when_fast_decoder_skips(tmp_path: Path) -> None:
    model = _FakeModel()
    fast = _FakeFastDecoder(result=None)
    engine = _engine(tmp_path)
    engine._model = model
    engine._fast_decoder = fast  # type: ignore[assignment]
    pcm, sr = engine._synth_sync("hello", _profile(tmp_path), "en-US", 1.0)
    assert sr == 24000
    assert len(pcm) > 0
    assert len(model.generate_calls) == 1
    assert len(fast.calls) == 1


def test_engine_falls_back_to_stock_generate_when_fast_decoder_raises(
    tmp_path: Path, caplog: Any
) -> None:
    model = _FakeModel()
    fast = _FakeFastDecoder(error=RuntimeError("graph capture exploded"))
    engine = _engine(tmp_path)
    engine._model = model
    engine._fast_decoder = fast  # type: ignore[assignment]
    with caplog.at_level(logging.WARNING, logger="app.services.tts.engines"):
        pcm, sr = engine._synth_sync("hello", _profile(tmp_path), "en-US", 1.0)
    assert sr == 24000
    assert len(pcm) > 0
    assert len(model.generate_calls) == 1
    assert engine._fast_decoder is None
    assert "falling back to full generate" in caplog.text


def test_engine_cancel_event_skips_synthesis(tmp_path: Path) -> None:
    model = _FakeModel()
    fast = _FakeFastDecoder(result=np.full(4800, 0.2, dtype=np.float32))
    engine = _engine(tmp_path)
    engine._model = model
    engine._fast_decoder = fast  # type: ignore[assignment]
    cancel_event = threading.Event()
    cancel_event.set()
    assert (
        engine._synth_sync("hello", _profile(tmp_path), "en-US", 1.0, cancel_event)
        is None
    )
    assert fast.calls == []
    assert model.generate_calls == []


def test_engine_fast_cancel_keeps_fast_decoder(tmp_path: Path) -> None:
    model = _FakeModel()
    fast = _FakeFastDecoder(error=OmniFastCancelled())
    engine = _engine(tmp_path)
    engine._model = model
    engine._fast_decoder = fast  # type: ignore[assignment]
    assert engine._synth_sync("hello", _profile(tmp_path), "en-US", 1.0) is None
    assert engine._fast_decoder is fast
    assert model.generate_calls == []


def test_engine_serializes_concurrent_synthesis(tmp_path: Path) -> None:
    class _SlowDecoder:
        def __init__(self) -> None:
            self.active = 0
            self.max_active = 0
            self.lock = threading.Lock()

        def generate(self, **kwargs: Any) -> np.ndarray:
            with self.lock:
                self.active += 1
                self.max_active = max(self.max_active, self.active)
            time.sleep(0.05)
            with self.lock:
                self.active -= 1
            return np.full(480, 0.2, dtype=np.float32)

    model = _FakeModel()
    fast = _SlowDecoder()
    engine = _engine(tmp_path)
    engine._model = model
    engine._fast_decoder = fast  # type: ignore[assignment]
    errors: list[BaseException] = []

    def run() -> None:
        try:
            engine._synth_sync("hello", _profile(tmp_path), "en-US", 1.0)
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert errors == []
    assert all(not thread.is_alive() for thread in threads)
    assert fast.max_active == 1
