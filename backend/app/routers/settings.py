from __future__ import annotations

import logging
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.auth import require_access_token
from app.services.engine_catalog import get_engine_spec
from app.services.language import normalize_language_directive
from app.services.runtime_settings import normalize_omnivoice_num_step

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/settings",
    tags=["settings"],
    dependencies=[Depends(require_access_token)],
)


class RemoteTTSIn(BaseModel):
    enabled: bool | None = None
    base_url: str | None = None
    model: str | None = None
    voice_map: dict[str, str] | None = None
    timeout_s: float | None = Field(default=None, ge=1, le=120)
    api_key: str | None = None


class RemoteSTTIn(BaseModel):
    enabled: bool | None = None
    base_url: str | None = None
    model: str | None = None
    timeout_s: float | None = Field(default=None, ge=1, le=120)
    api_key: str | None = None


class STTRemoteRescueIn(BaseModel):
    enabled: bool | None = None
    min_audio_seconds: float | None = Field(default=None, ge=0, le=10)


class SettingsPatch(BaseModel):
    language_directive: str | None = None
    voice_fallback_mode: Literal["language_fallback", "strict"] | None = None
    tts_preferred_engine: str | None = None
    edge_tts_enabled: bool | None = None
    omnivoice_num_step: int | None = None
    remote_tts: RemoteTTSIn | None = None
    remote_stt: RemoteSTTIn | None = None
    stt_remote_rescue: STTRemoteRescueIn | None = None


def _validate_base_url(value: str) -> str:
    cleaned = value.strip().rstrip("/")
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_BASE_URL", "message": "base_url must be http:// or https://"},
        )
    if parsed.username or parsed.password:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_BASE_URL",
                "message": "base_url must not contain credentials",
            },
        )
    if len(cleaned) > 2048:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_BASE_URL", "message": "base_url is too long"},
        )
    return cleaned


def _settings_payload(request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime_settings
    has_tts_key = bool(getattr(request.app.state, "remote_tts_api_key", None))
    has_stt_key = bool(getattr(request.app.state, "remote_stt_api_key", None))
    return {
        "language_directive": runtime.language_directive,
        "voice_fallback_mode": runtime.voice_fallback_mode,
        "tts_preferred_engine": runtime.tts_preferred_engine,
        "edge_tts_enabled": runtime.edge_tts_enabled,
        "omnivoice_num_step": runtime.omnivoice_num_step,
        "default_voice_id": runtime.default_voice_id,
        "remote_tts": {
            "enabled": runtime.remote_tts.enabled,
            "base_url": runtime.remote_tts.base_url,
            "model": runtime.remote_tts.model,
            "voice_map": runtime.remote_tts.voice_map,
            "timeout_s": runtime.remote_tts.timeout_s,
            "has_api_key": has_tts_key,
        },
        "remote_stt": {
            "enabled": runtime.remote_stt.enabled,
            "base_url": runtime.remote_stt.base_url,
            "model": runtime.remote_stt.model,
            "timeout_s": runtime.remote_stt.timeout_s,
            "has_api_key": has_stt_key,
        },
        "stt_remote_rescue": {
            "enabled": runtime.stt_remote_rescue.enabled,
            "min_audio_seconds": runtime.stt_remote_rescue.min_audio_seconds,
        },
        "has_remote_tts_key": has_tts_key,
        "has_remote_stt_key": has_stt_key,
        "edge_tts_disclosure": (
            "Edge TTS uses Microsoft neural preset voices over the network. It cannot "
            "clone voices, is preset/fallback only, requires network access, and text "
            "leaves this host."
        ),
        "remote_tts_disclosure": (
            "Remote TTS sends reply text to the configured endpoint. It cannot clone "
            "voices and is preset/fallback only."
        ),
        "remote_stt_disclosure": (
            "Audio from uncertain turns is sent to the configured STT endpoint."
        ),
    }


def _apply_router_config(request: Request) -> None:
    runtime = request.app.state.runtime_settings
    tts_router = getattr(request.app.state, "tts_router", None)
    if tts_router is not None:
        tts_router.configure(
            preferred_engine=runtime.tts_preferred_engine,
            fallback_mode=runtime.voice_fallback_mode,
            edge_tts_enabled=runtime.edge_tts_enabled,
            remote_tts_enabled=runtime.remote_tts_configured(),
            omnivoice_acknowledged=runtime.is_restricted_acknowledged("omnivoice"),
            omnivoice_num_step=runtime.omnivoice_num_step,
        )
        remote_adapter = getattr(tts_router, "_engines", {}).get("openai-compatible-tts")
        if remote_adapter is not None and hasattr(remote_adapter, "configure"):
            remote_adapter.configure(
                base_url=runtime.remote_tts.base_url,
                model=runtime.remote_tts.model,
                voice_map=runtime.remote_tts.voice_map,
                timeout_s=runtime.remote_tts.timeout_s,
                enabled=runtime.remote_tts.enabled,
            )


@router.get("")
async def get_settings(request: Request) -> dict[str, Any]:
    return _settings_payload(request)


@router.patch("")
async def patch_settings(request: Request, body: SettingsPatch) -> dict[str, Any]:
    runtime = request.app.state.runtime_settings
    vault = request.app.state.secrets
    data = body.model_dump(exclude_unset=True)

    if "language_directive" in data and data["language_directive"] is not None:
        normalized = normalize_language_directive(str(data["language_directive"]))
        if normalized is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "INVALID_LANGUAGE_TAG",
                    "message": "language_directive must be 'auto' or a valid BCP-47 tag",
                },
            )
        runtime.language_directive = normalized
        await runtime.set("language_directive", normalized)

    if "voice_fallback_mode" in data and data["voice_fallback_mode"] is not None:
        mode = str(data["voice_fallback_mode"])
        runtime.voice_fallback_mode = "strict" if mode == "strict" else "language_fallback"
        await runtime.set("voice_fallback_mode", runtime.voice_fallback_mode)

    if "tts_preferred_engine" in data and data["tts_preferred_engine"] is not None:
        raw_engine = str(data["tts_preferred_engine"]).strip()
        if raw_engine.lower() in {"", "auto"}:
            normalized_engine = "auto"
        elif get_engine_spec(raw_engine) is not None:
            normalized_engine = get_engine_spec(raw_engine).id  # type: ignore[union-attr]
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "INVALID_ENGINE",
                    "message": f"Unknown TTS engine '{raw_engine}'",
                },
            )
        runtime.tts_preferred_engine = normalized_engine
        await runtime.set("tts_preferred_engine", normalized_engine)

    if "edge_tts_enabled" in data and data["edge_tts_enabled"] is not None:
        runtime.edge_tts_enabled = bool(data["edge_tts_enabled"])
        await runtime.set("edge_tts_enabled", runtime.edge_tts_enabled)

    if "omnivoice_num_step" in data and data["omnivoice_num_step"] is not None:
        normalized_steps = normalize_omnivoice_num_step(data["omnivoice_num_step"])
        if normalized_steps is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "INVALID_OMNIVOICE_NUM_STEP",
                    "message": (
                        "omnivoice_num_step must be 0 (bundle default) or an "
                        "integer from 4 to 64"
                    ),
                },
            )
        runtime.omnivoice_num_step = normalized_steps
        await runtime.set("omnivoice_num_step", normalized_steps)

    if "remote_tts" in data and data["remote_tts"] is not None:
        incoming = data["remote_tts"]
        current = runtime.remote_tts
        if incoming.get("base_url") is not None:
            current.base_url = _validate_base_url(str(incoming["base_url"]))
        if incoming.get("model") is not None:
            current.model = str(incoming["model"]).strip()
        if incoming.get("enabled") is not None:
            current.enabled = bool(incoming["enabled"])
        if incoming.get("voice_map") is not None:
            current.voice_map = {
                str(k).strip(): str(v).strip()
                for k, v in dict(incoming["voice_map"]).items()
                if str(k).strip() and str(v).strip()
            }
        if incoming.get("timeout_s") is not None:
            current.timeout_s = float(incoming["timeout_s"])
        api_key = incoming.get("api_key")
        if api_key is not None:
            if api_key == "":
                await vault.delete_secret("remote_tts")
                request.app.state.remote_tts_api_key = None
            else:
                await vault.set_secret("remote_tts", api_key)
                request.app.state.remote_tts_api_key = api_key
        await runtime.set(
            "remote_tts",
            {
                "enabled": current.enabled,
                "base_url": current.base_url,
                "model": current.model,
                "voice_map": current.voice_map,
                "timeout_s": current.timeout_s,
            },
        )

    if "remote_stt" in data and data["remote_stt"] is not None:
        incoming = data["remote_stt"]
        current_stt = runtime.remote_stt
        if incoming.get("base_url") is not None:
            current_stt.base_url = _validate_base_url(str(incoming["base_url"]))
        if incoming.get("model") is not None:
            current_stt.model = str(incoming["model"]).strip() or "whisper-1"
        if incoming.get("enabled") is not None:
            current_stt.enabled = bool(incoming["enabled"])
        if incoming.get("timeout_s") is not None:
            current_stt.timeout_s = float(incoming["timeout_s"])
        api_key = incoming.get("api_key")
        if api_key is not None:
            if api_key == "":
                await vault.delete_secret("remote_stt")
                request.app.state.remote_stt_api_key = None
            else:
                await vault.set_secret("remote_stt", api_key)
                request.app.state.remote_stt_api_key = api_key
        await runtime.set(
            "remote_stt",
            {
                "enabled": current_stt.enabled,
                "base_url": current_stt.base_url,
                "model": current_stt.model,
                "timeout_s": current_stt.timeout_s,
            },
        )

    if "stt_remote_rescue" in data and data["stt_remote_rescue"] is not None:
        incoming = data["stt_remote_rescue"]
        current_rescue = runtime.stt_remote_rescue
        if incoming.get("enabled") is not None:
            current_rescue.enabled = bool(incoming["enabled"])
        if incoming.get("min_audio_seconds") is not None:
            current_rescue.min_audio_seconds = float(incoming["min_audio_seconds"])
        await runtime.set(
            "stt_remote_rescue",
            {
                "enabled": current_rescue.enabled,
                "min_audio_seconds": current_rescue.min_audio_seconds,
            },
        )

    _apply_router_config(request)
    return _settings_payload(request)
