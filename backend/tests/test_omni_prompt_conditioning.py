from __future__ import annotations

import math
import types
import wave
from pathlib import Path
from typing import Any

import numpy as np

from app.services.tts.base import SpeakerCacheManager
from app.services.tts.engines import OmniVoiceEngine
from app.services.tts.prompt_conditioning import (
    select_reference_segment,
    split_transcript_sentences,
)

SAMPLE_RATE = 16000
TRANSCRIPT = "ഇന്ന് മഴ പെയ്യുന്നു. പുസ്തകങ്ങൾ വായിക്കാം. ഇഷ്ടമായോ?"


def _write_reference(path: Path, parts: list[tuple[str, float]]) -> None:
    chunks: list[np.ndarray] = []
    for kind, seconds in parts:
        n = int(round(seconds * SAMPLE_RATE))
        if kind == "tone":
            times = np.arange(n, dtype=np.float32) / SAMPLE_RATE
            chunks.append(0.35 * np.sin(2 * math.pi * 220.0 * times))
        elif kind == "quiet":
            times = np.arange(n, dtype=np.float32) / SAMPLE_RATE
            chunks.append(0.02 * np.sin(2 * math.pi * 220.0 * times))
        else:
            chunks.append(np.zeros(n, dtype=np.float32))
    signal = np.concatenate(chunks)
    pcm = (np.clip(signal, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())


def test_split_transcript_sentences_keeps_punctuation() -> None:
    assert split_transcript_sentences(TRANSCRIPT) == [
        "ഇന്ന് മഴ പെയ്യുന്നു.",
        "പുസ്തകങ്ങൾ വായിക്കാം.",
        "ഇഷ്ടമായോ?",
    ]
    assert split_transcript_sentences("   ") == []
    assert split_transcript_sentences("no punctuation") == ["no punctuation"]


def test_select_reference_segment_trims_long_multi_sentence_reference(
    tmp_path: Path,
) -> None:
    wav = tmp_path / "long.wav"
    _write_reference(
        wav,
        [
            ("silence", 0.5),
            ("tone", 4.0),
            ("silence", 0.8),
            ("tone", 4.0),
            ("silence", 0.8),
            ("tone", 1.5),
            ("silence", 0.2),
        ],
    )
    segment = select_reference_segment(wav, TRANSCRIPT)
    assert segment is not None
    assert segment.transcript == "ഇന്ന് മഴ പെയ്യുന്നു."
    assert segment.sample_rate == SAMPLE_RATE
    assert 4.0 <= segment.duration_s <= 4.5
    assert 0.3 <= segment.start_s <= 0.5
    assert 4.4 <= segment.end_s <= 4.8
    assert 11.4 <= segment.source_duration_s <= 12.0
    assert segment.waveform.dtype == np.float32
    assert float(np.max(np.abs(segment.waveform))) > 0.1


def _write_tones(path: Path, parts: list[tuple[float, float]]) -> None:
    chunks: list[np.ndarray] = []
    for frequency, seconds in parts:
        n = int(round(seconds * SAMPLE_RATE))
        if frequency > 0:
            times = np.arange(n, dtype=np.float32) / SAMPLE_RATE
            chunks.append(0.35 * np.sin(2 * math.pi * frequency * times))
        else:
            chunks.append(np.zeros(n, dtype=np.float32))
    signal = np.concatenate(chunks)
    pcm = (np.clip(signal, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())


def test_select_reference_segment_prefers_slice_matching_full_reference_voice(
    tmp_path: Path,
) -> None:
    wav = tmp_path / "two-pitches.wav"
    _write_tones(
        wav,
        [
            (0.0, 0.3),
            (320.0, 4.0),
            (0.0, 0.8),
            (180.0, 4.0),
            (0.0, 0.8),
            (180.0, 1.5),
            (0.0, 0.2),
        ],
    )
    segment = select_reference_segment(wav, TRANSCRIPT)
    assert segment is not None
    assert segment.transcript == "പുസ്തകങ്ങൾ വായിക്കാം."
    assert 4.8 <= segment.start_s <= 5.2
    assert 8.8 <= segment.end_s <= 9.3


def test_select_reference_segment_ignores_leading_low_level_noise(tmp_path: Path) -> None:
    wav = tmp_path / "breath.wav"
    _write_reference(
        wav,
        [
            ("quiet", 0.4),
            ("silence", 0.8),
            ("tone", 4.0),
            ("silence", 0.8),
            ("tone", 4.0),
            ("silence", 0.8),
            ("tone", 1.5),
            ("silence", 0.2),
        ],
    )
    segment = select_reference_segment(wav, TRANSCRIPT)
    assert segment is not None
    assert segment.transcript.startswith("ഇന്ന്")
    assert 1.0 <= segment.start_s <= 1.4
    assert 5.0 <= segment.end_s <= 5.5
    assert 4.0 <= segment.duration_s <= 4.5


def test_select_reference_segment_skips_too_short_sentence(tmp_path: Path) -> None:
    wav = tmp_path / "short-first.wav"
    _write_reference(
        wav,
        [
            ("silence", 0.3),
            ("tone", 1.0),
            ("silence", 0.8),
            ("tone", 4.5),
            ("silence", 0.8),
            ("tone", 4.0),
            ("silence", 0.2),
        ],
    )
    segment = select_reference_segment(wav, TRANSCRIPT)
    assert segment is not None
    assert segment.transcript == "പുസ്തകങ്ങൾ വായിക്കാം."
    assert 4.5 <= segment.duration_s <= 4.9
    assert 1.9 <= segment.start_s <= 2.3


def test_select_reference_segment_rejects_misaligned_segments(tmp_path: Path) -> None:
    wav = tmp_path / "mismatch.wav"
    _write_reference(
        wav,
        [
            ("silence", 0.3),
            ("tone", 4.5),
            ("silence", 0.8),
            ("tone", 5.5),
            ("silence", 0.2),
        ],
    )
    assert select_reference_segment(wav, TRANSCRIPT) is None


def test_select_reference_segment_keeps_short_reference(tmp_path: Path) -> None:
    wav = tmp_path / "already-short.wav"
    _write_reference(
        wav,
        [
            ("silence", 0.3),
            ("tone", 2.3),
            ("silence", 0.8),
            ("tone", 2.3),
            ("silence", 0.2),
        ],
    )
    assert select_reference_segment(wav, "First one. Second one.") is None


def test_engine_prompt_uses_trimmed_slice_and_caches(tmp_path: Path) -> None:
    wav = tmp_path / "long.wav"
    _write_reference(
        wav,
        [
            ("silence", 0.5),
            ("tone", 4.0),
            ("silence", 0.8),
            ("tone", 4.0),
            ("silence", 0.8),
            ("tone", 1.5),
            ("silence", 0.2),
        ],
    )
    profile = types.SimpleNamespace(
        id="profile-trim",
        reference_wav_path=str(wav),
        reference_transcript=TRANSCRIPT,
        metadata={},
    )

    class _FakeModel:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def create_voice_clone_prompt(
            self,
            *,
            ref_audio: Any,
            ref_text: str,
            preprocess_prompt: bool,
        ) -> object:
            self.calls.append(
                {
                    "ref_audio": ref_audio,
                    "ref_text": ref_text,
                    "preprocess_prompt": preprocess_prompt,
                }
            )
            return object()

    model = _FakeModel()
    engine = OmniVoiceEngine(
        "cpu",
        SpeakerCacheManager(tmp_path / "voices"),
        tmp_path / "models",
        restricted_acknowledged=True,
    )
    first = engine._get_prompt(model, profile)  # type: ignore[arg-type]
    second = engine._get_prompt(model, profile)  # type: ignore[arg-type]
    assert first is second
    assert len(model.calls) == 1
    call = model.calls[0]
    assert isinstance(call["ref_audio"], tuple)
    waveform, sample_rate = call["ref_audio"]
    assert isinstance(waveform, np.ndarray)
    assert sample_rate == SAMPLE_RATE
    assert call["ref_text"] == "ഇന്ന് മഴ പെയ്യുന്നു."
    assert call["preprocess_prompt"] is True


def test_engine_prompt_falls_back_when_reference_slice_fails(tmp_path: Path) -> None:
    missing = tmp_path / "missing.wav"
    profile = types.SimpleNamespace(
        id="profile-missing",
        reference_wav_path=str(missing),
        reference_transcript="One sentence. Two sentence.",
        metadata={},
    )

    class _FakeModel:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def create_voice_clone_prompt(
            self,
            *,
            ref_audio: Any,
            ref_text: str,
            preprocess_prompt: bool,
        ) -> object:
            self.calls.append(
                {
                    "ref_audio": ref_audio,
                    "ref_text": ref_text,
                    "preprocess_prompt": preprocess_prompt,
                }
            )
            return object()

    model = _FakeModel()
    engine = OmniVoiceEngine(
        "cpu",
        SpeakerCacheManager(tmp_path / "voices"),
        tmp_path / "models",
        restricted_acknowledged=True,
    )
    engine._get_prompt(model, profile)  # type: ignore[arg-type]
    assert model.calls[0]["ref_audio"] == str(missing)
    assert model.calls[0]["ref_text"] == "One sentence. Two sentence."
