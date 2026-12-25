from __future__ import annotations

import io
import re
import wave
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app.db.repositories import VoiceProfileRecord

_SENTENCE_END = re.compile(r"[.!?\u2026][\"')\]]?\s")
_CLAUSE_END = re.compile(r"[,;:!?\u2026.][\"')\]]?\s")

FIRST_CHUNK_MIN_CHARS = 4
FIRST_CHUNK_MAX_CHARS = 36
MIN_CHUNK_CHARS = 45
MAX_CHUNK_CHARS = 240

TARGET_SAMPLE_RATE = 24000


class TTSEngineUnavailableError(RuntimeError):
    """Raised when no compatible local TTS engine or weight set is available."""


class TTSEngineError(RuntimeError):
    """Raised when an available TTS engine fails at runtime."""


class VoiceFallbackBlockedError(RuntimeError):
    """Raised in strict fallback mode when no compatible engine can speak the voice."""

    code = "VOICE_FALLBACK_BLOCKED"

    def __init__(self, message: str, *, reason: str | None = None) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class TTSCapabilities:
    """Declared capabilities for an engine (populated from the curated catalog)."""

    engine_id: str
    kind: Literal["local", "remote"] = "local"
    supports_cloning: bool = False
    cross_lingual: bool = False
    supports_streaming: bool = False
    requires_network: bool = False
    languages: tuple[str, ...] = ("*",)


@dataclass(slots=True)
class AudioChunk:
    pcm16: bytes
    sample_rate: int = 24000


def pcm16_to_wav_bytes(pcm16: bytes, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16)
    return buf.getvalue()


def split_speakable_chunks(
    buffer: str,
    *,
    earliest: bool = False,
    min_chars: int = MIN_CHUNK_CHARS,
    max_chars: int = MAX_CHUNK_CHARS,
) -> tuple[str | None, str]:
    """Extract the next complete speakable clause or sentence without cutting words."""
    if earliest:
        for match in _CLAUSE_END.finditer(buffer):
            if match.end() >= FIRST_CHUNK_MIN_CHARS:
                return buffer[: match.end()].strip(), buffer[match.end() :].lstrip()
        if len(buffer) >= FIRST_CHUNK_MAX_CHARS:
            cut = buffer.rfind(" ", 0, FIRST_CHUNK_MAX_CHARS)
            if cut >= FIRST_CHUNK_MIN_CHARS:
                return buffer[:cut].strip(), buffer[cut:].lstrip()
        return None, buffer

    matches = list(_SENTENCE_END.finditer(buffer))
    if matches:
        cut = matches[-1].end()
        if cut >= min_chars:
            return buffer[:cut].strip(), buffer[cut:].lstrip()

    if len(buffer) >= max_chars:
        cut = buffer.rfind(" ", 0, max_chars)
        if cut >= min_chars:
            return buffer[:cut].strip(), buffer[cut:].lstrip()

    return None, buffer


class SpeakerCacheManager:
    """Stores pre-encoded speaker conditioning artifacts per (profile_id, engine_id)."""

    def __init__(self, voices_dir: Path) -> None:
        self._root = voices_dir.resolve()

    def cache_path(self, profile_id: str, engine_id: str, ext: str = "pt") -> Path:
        safe_engine = re.sub(r"[^a-zA-Z0-9_-]", "-", engine_id)
        target_dir = (self._root / profile_id).resolve()
        if self._root not in target_dir.parents:
            raise ValueError(f"Unsafe profile cache path for {profile_id}")
        target_dir.mkdir(parents=True, exist_ok=True)
        return target_dir / f"speaker_cache_{safe_engine}.{ext}"

    def has_cache(self, profile_id: str, engine_id: str, ext: str = "pt") -> bool:
        try:
            return self.cache_path(profile_id, engine_id, ext=ext).is_file()
        except ValueError:
            return False


@dataclass
class TTSEngine(ABC):
    """Contract implemented by all TTS adapters (local, remote, and test stubs)."""

    engine_id: str = ""
    supports_cloning: bool = False
    capabilities: TTSCapabilities = field(
        default_factory=lambda: TTSCapabilities(engine_id="", languages=("*",))
    )

    @abstractmethod
    def is_available(self) -> bool:
        """Return True when runtime package and required weights can execute."""

    @abstractmethod
    def synthesize_stream(
        self,
        text: str,
        *,
        voice_id: str,
        profile: VoiceProfileRecord | None = None,
        rate: float = 1.0,
        language: str | None = None,
    ) -> AsyncIterator[AudioChunk]:
        """Yield mono 16-bit PCM audio chunks for the given text."""
