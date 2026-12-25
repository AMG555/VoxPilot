from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SUPPORTED_PERSONA_FORMAT_VERSION = 1
MAX_ADDITIONAL_REFERENCE_AUDIO = 8


class DirectorProsody(BaseModel):
    """VoxForge 5-axis Director AI prosody defaults (-1.0 to 1.0, unclamped)."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    energy: float = 0.0
    emotion: float = 0.0
    pace: float = 0.0
    intimacy: float = 0.0
    formality: float = 0.0


class VoxPersonaBundle(BaseModel):
    """Portable voice profile exported by VoxForge (.voxpersona JSON).

    Accepts both the canonical nested VoxForge ``PersonaBundle`` envelope
    (``format_version`` + ``profile`` + ``prosody_defaults`` + ``avatar_base64``)
    and the legacy flat profile shape.
    """

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    format_version: int = SUPPORTED_PERSONA_FORMAT_VERSION
    id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    engine_id: str = Field(default="qwen3-tts", max_length=64)
    description: str | None = Field(default=None, max_length=500)
    language: str = Field(default="en-US", min_length=2, max_length=24)
    gender: str | None = Field(default=None, max_length=32)
    reference_audio_base64: str | None = Field(default=None, min_length=8, validate_default=True)
    reference_transcript: str | None = Field(default=None, max_length=8000)
    embedding: list[float] | None = None
    clone_capabilities: list[str] | None = None
    similarity_score: float | None = None
    sample_count: int = Field(default=1, ge=0)
    version: int = Field(default=1, ge=0)
    metadata: dict[str, str] = Field(default_factory=dict)
    prosody_defaults: DirectorProsody = Field(default_factory=DirectorProsody)
    avatar_base64: str | None = Field(default=None, max_length=4_000_000)
    additional_reference_audio_base64: list[str] = Field(
        default_factory=list, max_length=MAX_ADDITIONAL_REFERENCE_AUDIO
    )
    created_at: str | None = None
    refined_at: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _unwrap_canonical_persona_bundle(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        profile = payload.get("profile")
        if isinstance(profile, dict):
            merged = dict(profile)
            for key in (
                "format_version",
                "prosody_defaults",
                "avatar_base64",
                "additional_reference_audio_base64",
            ):
                if key in payload and payload[key] is not None:
                    merged[key] = payload[key]
            payload = merged
        for key in ("prosody_defaults", "metadata", "format_version"):
            if payload.get(key) is None:
                payload.pop(key, None)
        if payload.get("additional_reference_audio_base64") is None:
            payload.pop("additional_reference_audio_base64", None)
        return payload

    @field_validator("format_version")
    @classmethod
    def _check_format_version(cls, value: int) -> int:
        if value != SUPPORTED_PERSONA_FORMAT_VERSION:
            raise ValueError(
                f"Unsupported .voxpersona format_version {value}; "
                f"this build supports {SUPPORTED_PERSONA_FORMAT_VERSION}"
            )
        return value

    @field_validator("reference_audio_base64")
    @classmethod
    def _require_inline_audio(cls, value: str | None) -> str:
        if value is None or not value.strip():
            raise ValueError(
                "Bundle must inline reference audio as reference_audio_base64; "
                "path-only bundles are not portable"
            )
        return value.strip()

    @field_validator("gender")
    @classmethod
    def _normalize_gender(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        return cleaned or None

    @field_validator("additional_reference_audio_base64")
    @classmethod
    def _check_additional_audio(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            stripped = item.strip()
            if len(stripped) < 8:
                raise ValueError("additional_reference_audio_base64 entries must be non-empty")
            cleaned.append(stripped)
        return cleaned


class VoiceProfileOut(BaseModel):
    """API response schema representing a selectable voice in VoxPilot."""

    id: str
    name: str
    source: Literal["voxpersona", "preset"]
    engine_id: str
    language: str
    gender: str | None = None
    description: str | None = None
    reference_transcript: str | None = None
    has_embedding: bool = False
    compatible_engines: list[str] = Field(default_factory=list)
    available_engines: list[str] = Field(default_factory=list)
    fallback_only: bool = False
    ready: bool = True
    created_at: str


class VoiceListResponse(BaseModel):
    default_voice_id: str
    voices: list[VoiceProfileOut]
