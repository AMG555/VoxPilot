"""Reference-audio conditioning helpers for clone TTS engines.

OmniVoice recommends 3-10 s reference clips; passing a much longer reference
slows every iterative decoding step and degrades cloning quality. Imported
``.voxpersona`` bundles may carry a longer reference with a multi-sentence
transcript. This module derives a sentence-aligned 3-10 s conditioning slice
at prompt-build time without mutating the stored profile or reference WAV.
"""

from __future__ import annotations

import logging
import re
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

MIN_PROMPT_SECONDS = 3.0
MAX_PROMPT_SECONDS = 10.0
MIN_GAP_SECONDS = 0.45
SILENCE_PAD_SECONDS = 0.10


@dataclass(frozen=True, slots=True)
class ReferenceSegment:
    """Derived reference slice that matches one sentence of the transcript."""

    waveform: np.ndarray
    sample_rate: int
    transcript: str
    start_s: float
    end_s: float
    source_duration_s: float

    @property
    def duration_s(self) -> float:
        return len(self.waveform) / self.sample_rate


def split_transcript_sentences(transcript: str) -> list[str]:
    """Split a transcript on sentence-final punctuation, keeping punctuation."""
    cleaned = " ".join((transcript or "").split())
    if not cleaned:
        return []
    return [
        part.strip()
        for part in re.split(r"(?<=[.!?।॥])\s+", cleaned)
        if part.strip()
    ]


def _read_mono_f32(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        sample_rate = wav.getframerate()
        frames = wav.getnframes()
        if width != 2:
            raise ValueError(f"unsupported sample width {width} bytes")
        raw = wav.readframes(frames)
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, sample_rate


def _frame_signal(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    frame = int(sample_rate * 0.025)
    hop = int(sample_rate * 0.01)
    if len(samples) < frame or frame <= 0 or hop <= 0:
        return np.zeros((0, frame), dtype=np.float32)
    count = 1 + (len(samples) - frame) // hop
    index = np.arange(frame)[None, :] + hop * np.arange(count)[:, None]
    return np.asarray(samples[index], dtype=np.float32)


def _median_f0(samples: np.ndarray, sample_rate: int) -> float:
    frames = _frame_signal(samples, sample_rate)
    if len(frames) == 0:
        return 0.0
    rms = np.sqrt(np.mean(frames**2, axis=1))
    voiced = frames[rms > max(0.006, float(rms.max()) * 0.15)]
    if len(voiced) == 0:
        return 0.0
    min_lag = max(1, int(sample_rate / 400.0))
    max_lag = int(sample_rate / 60.0)
    values: list[float] = []
    for frame in voiced:
        centered = frame - frame.mean()
        ac = np.correlate(centered, centered, mode="full")[len(centered) - 1 :]
        if ac[0] <= 1e-9 or len(ac) <= max_lag + 1:
            continue
        segment = ac[min_lag : max_lag + 1]
        if len(segment) == 0 or segment.max() <= 0:
            continue
        lag = int(np.argmax(segment)) + min_lag
        if ac[lag] <= 0:
            continue
        strength = float(ac[lag] / ac[0])
        if strength <= 0.25:
            continue
        lag_f = float(lag)
        if 1 <= lag < len(ac) - 1:
            a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
            denom = a - 2 * b + c
            if abs(denom) > 1e-9:
                lag_f = lag + 0.5 * (a - c) / denom
        if lag_f > 0:
            values.append(sample_rate / lag_f)
    return float(np.median(values)) if values else 0.0


def _spectral_centroid(samples: np.ndarray, sample_rate: int) -> float:
    if len(samples) < 256:
        return 0.0
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    freqs = np.fft.rfftfreq(len(samples), 1.0 / sample_rate)
    total = float(np.sum(spectrum))
    return float(np.sum(freqs * spectrum) / total) if total > 0 else 0.0


def _voice_signature(samples: np.ndarray, sample_rate: int) -> tuple[float, float]:
    return _median_f0(samples, sample_rate), _spectral_centroid(samples, sample_rate)


def _speech_segments(
    samples: np.ndarray,
    sample_rate: int,
    *,
    min_gap_s: float = MIN_GAP_SECONDS,
) -> list[tuple[float, float]]:
    """Return (start_s, end_s) speech runs separated by >= ``min_gap_s`` silence."""
    frame = int(sample_rate * 0.02)
    hop = int(sample_rate * 0.01)
    if len(samples) < frame or frame <= 0 or hop <= 0:
        return []
    count = 1 + (len(samples) - frame) // hop
    index = np.arange(frame)[None, :] + hop * np.arange(count)[:, None]
    rms = np.sqrt(np.mean(samples[index] ** 2, axis=1))
    noise_floor = float(np.percentile(rms, 10))
    speech_level = float(np.percentile(rms, 95))
    threshold = max(0.003, noise_floor * 4.0, speech_level * 0.10)
    voiced = rms >= threshold
    voiced_idx = np.flatnonzero(voiced)
    if len(voiced_idx) == 0:
        return []
    first = int(voiced_idx[0])
    last = int(voiced_idx[-1])
    min_gap_frames = max(1, int(round(min_gap_s / 0.01)))
    segments: list[tuple[int, int]] = []
    run_start = first
    quiet_run = 0
    for i in range(first, last + 1):
        if voiced[i]:
            if quiet_run >= min_gap_frames:
                segments.append((run_start, i - quiet_run))
                run_start = i
            quiet_run = 0
        else:
            quiet_run += 1
    segments.append((run_start, last))
    duration_s = len(samples) / sample_rate
    result: list[tuple[float, float]] = []
    for start_i, end_i in segments:
        start_s = max(0.0, start_i * 0.01)
        end_s = min(duration_s, end_i * 0.01 + frame / sample_rate)
        if end_s > start_s:
            result.append((start_s, end_s))
    return result


def select_reference_segment(
    reference_wav_path: str | Path,
    transcript: str,
    *,
    min_seconds: float = MIN_PROMPT_SECONDS,
    max_seconds: float = MAX_PROMPT_SECONDS,
) -> ReferenceSegment | None:
    """Pick the sentence-aligned slice whose voice signature best matches the full reference.

    Upstream recommends 3-10 s reference clips; scoring candidate segments
    against the full reference pitch/spectrum keeps speaker identity while
    avoiding the cost of iterative decoding over a multi-sentence prompt.
    Returns ``None`` when the reference already fits the recommended window,
    when transcript sentences and long internal pauses do not align 1:1, or
    when no sentence-level segment fits the window. Callers should then keep
    the full reference and transcript.
    """
    path = Path(reference_wav_path)
    samples, sample_rate = _read_mono_f32(path)
    source_duration = len(samples) / sample_rate if sample_rate > 0 else 0.0
    if source_duration <= max_seconds:
        return None
    sentences = split_transcript_sentences(transcript)
    if len(sentences) < 2:
        logger.debug(
            "OmniVoice reference trim skipped: %.2fs reference but %d transcript sentence(s)",
            source_duration,
            len(sentences),
        )
        return None
    segments = _speech_segments(samples, sample_rate)
    if len(segments) != len(sentences):
        logger.debug(
            "OmniVoice reference trim skipped: %d speech segments vs %d transcript sentences",
            len(segments),
            len(sentences),
        )
        return None
    reference_f0, reference_centroid = _voice_signature(samples, sample_rate)
    best: ReferenceSegment | None = None
    best_score = float("inf")
    for (start_s, end_s), sentence in zip(segments, sentences, strict=True):
        speech_s = end_s - start_s
        if not (min_seconds <= speech_s <= max_seconds):
            continue
        clip_start = max(0.0, start_s - SILENCE_PAD_SECONDS)
        clip_end = min(source_duration, end_s + SILENCE_PAD_SECONDS)
        waveform = np.ascontiguousarray(
            samples[int(round(clip_start * sample_rate)) : int(round(clip_end * sample_rate))],
            dtype=np.float32,
        )
        if waveform.size == 0:
            continue
        seg_f0, seg_centroid = _voice_signature(waveform, sample_rate)
        score = 0.0
        if reference_f0 > 0 and seg_f0 > 0:
            score += abs(seg_f0 - reference_f0) / reference_f0
        if reference_centroid > 0 and seg_centroid > 0:
            score += abs(seg_centroid - reference_centroid) / reference_centroid
        if best is None or score < best_score:
            best_score = score
            best = ReferenceSegment(
                waveform=waveform,
                sample_rate=sample_rate,
                transcript=sentence,
                start_s=clip_start,
                end_s=clip_end,
                source_duration_s=source_duration,
            )
    return best
