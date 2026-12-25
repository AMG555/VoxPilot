from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ProviderKind = Literal["openai_compatible", "anthropic"]
_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_BASE_URL_RE = re.compile(r"^https?://[^/\s]+", re.IGNORECASE)


def validate_base_url(value: str) -> str:
    cleaned = value.strip().rstrip("/")
    if not cleaned:
        raise ValueError("base_url must not be empty")
    if len(cleaned) > 2048:
        raise ValueError("base_url is too long")
    if "@" in cleaned.split("://", 1)[-1].split("/", 1)[0]:
        raise ValueError("base_url must not contain credentials")
    if not _BASE_URL_RE.match(cleaned):
        raise ValueError("base_url must be http:// or https://")
    return cleaned


def validate_api_key_env(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if not _ENV_RE.match(cleaned):
        raise ValueError("api_key_env must match ^[A-Z_][A-Z0-9_]*$")
    return cleaned


class ProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: ProviderKind = "openai_compatible"
    base_url: str
    api_key: str | None = None
    api_key_env: str | None = None
    supports_model_discovery: bool = True

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name must not be blank")
        return cleaned

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str) -> str:
        return validate_base_url(value)

    @field_validator("api_key_env")
    @classmethod
    def _check_env(cls, value: str | None) -> str | None:
        return validate_api_key_env(value)


class ProviderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    kind: ProviderKind | None = None
    base_url: str | None = None
    api_key: str | None = None
    api_key_env: str | None = None
    enabled: bool | None = None
    supports_model_discovery: bool | None = None

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str | None) -> str | None:
        return validate_base_url(value) if value is not None else None

    @field_validator("api_key_env")
    @classmethod
    def _check_env(cls, value: str | None) -> str | None:
        return validate_api_key_env(value)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name must not be blank")
        return cleaned


class ProviderOut(BaseModel):
    id: str
    name: str
    kind: ProviderKind
    base_url: str
    api_key_source: Literal["stored", "env", "none"] = "none"
    has_api_key: bool = False
    enabled: bool = True
    supports_model_discovery: bool = True
    created_at: str
    updated_at: str


class ModelCreate(BaseModel):
    model_id: str = Field(min_length=1, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)
    context_window: int | None = Field(default=None, ge=1)
    supports_tools: bool | None = None
    supports_vision: bool | None = None
    supports_streaming: bool = True
    supports_stream_usage: bool = True
    input_cost_per_1m: float | None = Field(default=None, ge=0)
    output_cost_per_1m: float | None = Field(default=None, ge=0)

    @field_validator("model_id")
    @classmethod
    def _strip_model_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("model_id must not be blank")
        return cleaned


class ModelUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    context_window: int | None = Field(default=None, ge=1)
    supports_tools: bool | None = None
    supports_vision: bool | None = None
    supports_streaming: bool | None = None
    supports_stream_usage: bool | None = None
    input_cost_per_1m: float | None = Field(default=None, ge=0)
    output_cost_per_1m: float | None = Field(default=None, ge=0)
    enabled: bool | None = None


class ModelOut(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    provider_id: str
    provider_name: str
    model_id: str
    display_name: str
    context_window: int | None = None
    supports_tools: bool | None = None
    supports_vision: bool | None = None
    supports_streaming: bool = True
    supports_stream_usage: bool = True
    input_cost_per_1m: float | None = None
    output_cost_per_1m: float | None = None
    source: Literal["discovered", "manual"] = "manual"
    enabled: bool = True
    available: bool = True


class Selection(BaseModel):
    provider_id: str | None = None
    model_id: str | None = None


class DefaultSelectionIn(BaseModel):
    provider_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)


class TestResult(BaseModel):
    ok: bool
    latency_ms: int | None = None
    model_count: int | None = None
    error: str | None = None


class VisionProbeResult(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    ok: bool
    provider_id: str
    model_id: str
    supports_vision: bool | None = None
    latency_ms: int
    response_preview: str | None = None
    error: str | None = None
    persisted: bool = False
