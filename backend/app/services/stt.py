from __future__ import annotations

import asyncio
import gc
import io
import logging
import threading
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

UNCERTAIN_LOGPROB = -1.6
UNCERTAIN_NO_SPEECH = 0.62
RETRY_LOGPROB = -0.55
RETRY_MAX_SECONDS = 12.0


class STTUnavailableError(RuntimeError):
    """Raised when local STT backend is unavailable or fails initialization."""


def pcm16_to_wav_bytes(pcm16: bytes, sample_rate: int = 16000) -> bytes:
    """Wrap raw mono 16-bit PCM frames into an in-memory RIFF WAV stream."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16)
    return buf.getvalue()


@dataclass(slots=True)
class Transcript:
    text: str
    avg_logprob: float = 0.0
    no_speech_prob: float = 0.0
    audio_seconds: float = 0.0
    language: str = "en"
    language_probability: float = 1.0

    @property
    def is_uncertain(self) -> bool:
        if self.no_speech_prob >= UNCERTAIN_NO_SPEECH:
            return True
        return self.avg_logprob < UNCERTAIN_LOGPROB

    @property
    def is_empty(self) -> bool:
        return not self.text.strip()


class STTService:
    """Hardware-tiered local Faster-Whisper transcriber decoding from memory."""

    def __init__(
        self,
        *,
        model_name: str = "small",
        device: str = "cpu",
        idle_unload_seconds: int = 600,
        loader: Callable[[str, str], Any] | None = None,
    ) -> None:
        self._model_name = model_name
        self._device = device
        self._idle_unload_seconds = idle_unload_seconds
        self._custom_loader = loader
        self._model: Any = None
        self._last_used_at = 0.0
        self._active = 0
        self._load_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._missing_reason: str | None = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _ensure_model(self) -> Any:
        if self._missing_reason:
            raise STTUnavailableError(self._missing_reason)
        with self._load_lock:
            if self._model is not None:
                return self._model
            if self._custom_loader is not None:
                self._model = self._custom_loader(self._model_name, self._device)
                return self._model

            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                self._missing_reason = (
                    "faster-whisper is not installed. Install optional speech extras: "
                    "pip install -e '.[speech]'"
                )
                raise STTUnavailableError(self._missing_reason) from exc

            compute_type = "float16" if self._device == "cuda" else "int8"
            logger.info(
                "Loading Faster-Whisper model=%s device=%s compute_type=%s",
                self._model_name,
                self._device,
                compute_type,
            )
            self._model = WhisperModel(
                self._model_name,
                device=self._device,
                compute_type=compute_type,
            )
            return self._model

    def _decode_pass(
        self,
        model: Any,
        wav_bytes: bytes,
        *,
        beam_size: int,
        language: str | None,
    ) -> Transcript:
        stream = io.BytesIO(wav_bytes)
        segments, info = model.transcribe(
            stream,
            language=language,
            beam_size=beam_size,
            condition_on_previous_text=False,
            vad_filter=False,
            temperature=[0.0, 0.2, 0.4] if beam_size > 1 else 0.0,
        )
        pieces: list[str] = []
        logprobs: list[float] = []
        no_speech: list[float] = []
        for seg in segments:
            pieces.append(seg.text)
            logprobs.append(float(seg.avg_logprob))
            no_speech.append(float(seg.no_speech_prob))

        return Transcript(
            text=" ".join(pieces).strip(),
            avg_logprob=round(sum(logprobs) / len(logprobs), 3) if logprobs else 0.0,
            no_speech_prob=round(max(no_speech), 3) if no_speech else 0.0,
            audio_seconds=round(float(getattr(info, "duration", 0.0)), 2),
            language=str(getattr(info, "language", "en") or "en"),
            language_probability=round(float(getattr(info, "language_probability", 1.0)), 3),
        )

    def _transcribe_sync(self, pcm16: bytes, language: str | None) -> Transcript:
        global_model = self._ensure_model()
        wav_bytes = pcm16_to_wav_bytes(pcm16, sample_rate=16000)

        with self._state_lock:
            self._last_used_at = time.monotonic()

        result = self._decode_pass(global_model, wav_bytes, beam_size=1, language=language)
        if 0 < result.audio_seconds <= RETRY_MAX_SECONDS and result.avg_logprob < RETRY_LOGPROB:
            retry = self._decode_pass(
                global_model,
                wav_bytes,
                beam_size=5,
                language=None if result.language == "en" else result.language,
            )
            if retry.avg_logprob > result.avg_logprob + 0.05:
                result = retry

        with self._state_lock:
            self._last_used_at = time.monotonic()
        return result

    async def transcribe_pcm16(
        self, pcm16: bytes, *, language: str | None = None
    ) -> Transcript:
        if not pcm16:
            return Transcript(text="")
        with self._state_lock:
            self._active += 1
        try:
            return await asyncio.to_thread(self._transcribe_sync, pcm16, language)
        except STTUnavailableError:
            raise
        except Exception as exc:
            logger.error("STT transcription error: %s", exc, exc_info=True)
            raise STTUnavailableError(f"Transcription failed: {exc}") from exc
        finally:
            with self._state_lock:
                self._active -= 1

    def unload_if_idle(self) -> bool:
        with self._state_lock:
            idle_for = time.monotonic() - self._last_used_at if self._last_used_at else 0.0
            busy = self._active > 0
        if (
            self._model is None
            or busy
            or not self._last_used_at
            or idle_for < self._idle_unload_seconds
        ):
            return False
        if not self._load_lock.acquire(timeout=2):
            return False
        try:
            if self._model is None:
                return False
            logger.info("Unloading idle STT model after %ds", int(idle_for))
            self._model = None
            gc.collect()
            return True
        finally:
            self._load_lock.release()
