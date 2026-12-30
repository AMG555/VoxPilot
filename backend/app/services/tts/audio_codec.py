from __future__ import annotations

import io
import wave
from typing import cast

import numpy as np

from app.services.tts.base import TARGET_SAMPLE_RATE, TTSEngineError


def float_to_pcm16(samples: np.ndarray) -> bytes:
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return b""
    peak = float(np.max(np.abs(arr)))
    if peak > 1.0:
        arr = arr / peak
    return bytes(np.clip(arr * 32767.0, -32768, 32767).astype(np.int16).tobytes())


def resample_linear(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size <= 1 or src_rate <= 0 or src_rate == dst_rate:
        return arr
    new_len = max(1, int(round(arr.size * dst_rate / src_rate)))
    old_idx = np.linspace(0.0, 1.0, arr.size, dtype=np.float64)
    new_idx = np.linspace(0.0, 1.0, new_len, dtype=np.float64)
    return np.interp(new_idx, old_idx, arr).astype(np.float32)


def _decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data), "rb") as wf:
        channels = wf.getnchannels()
        width = wf.getsampwidth()
        rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    if width == 2:
        samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    elif width == 4:
        samples = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif width == 1:
        samples = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 3:
        raw = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3)
        ints = (
            raw[:, 0].astype(np.int32)
            | (raw[:, 1].astype(np.int32) << 8)
            | (raw[:, 2].astype(np.int8).astype(np.int32) << 16)
        )
        samples = ints.astype(np.float32) / 8388608.0
    else:
        raise TTSEngineError(f"Unsupported WAV sample width: {width * 8}-bit")
    if channels > 1 and samples.size:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, rate


def decode_audio_to_float(data: bytes) -> tuple[np.ndarray, int]:
    """Decode WAV/MP3/FLAC/OGG bytes into mono float32 samples + sample rate."""
    if not data:
        raise TTSEngineError("Audio payload is empty")
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        try:
            return _decode_wav(data)
        except wave.Error as exc:
            raise TTSEngineError(f"Invalid WAV audio payload: {exc}") from exc

    try:
        import soundfile as sf
    except ImportError as exc:
        raise TTSEngineError(
            "MP3/compressed audio decoding requires the optional 'soundfile' package "
            "(pip install -e '.[edge]')"
        ) from exc
    try:
        decoded, rate = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except Exception as exc:
        raise TTSEngineError(f"Unable to decode synthesized audio: {exc}") from exc
    mono = decoded.mean(axis=1) if decoded.shape[1] > 1 else decoded[:, 0]
    return cast(np.ndarray, mono.astype(np.float32)), int(rate)


def decode_audio_to_pcm16(data: bytes, *, target_rate: int = TARGET_SAMPLE_RATE) -> bytes:
    samples, rate = decode_audio_to_float(data)
    resampled = resample_linear(samples, rate, target_rate)
    return float_to_pcm16(resampled)
