from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_TTS_TEXT_CHARS = 4000
MIN_TTS_RATE = 0.75
MAX_TTS_RATE = 1.5


class TTSRequest(BaseModel):
    """Arbitrary-text speech synthesis request for /api/tts."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_TTS_TEXT_CHARS)
    voice_id: str | None = Field(default=None, max_length=200)
    language: str | None = Field(default=None, max_length=24)
    rate: float = Field(default=1.0, ge=MIN_TTS_RATE, le=MAX_TTS_RATE)
    format: Literal["wav"] = "wav"

    @field_validator("text")
    @classmethod
    def _require_speakable_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("text must contain at least one non-whitespace character")
        return cleaned

    @field_validator("voice_id")
    @classmethod
    def _normalize_voice_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("language")
    @classmethod
    def _normalize_optional_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None
