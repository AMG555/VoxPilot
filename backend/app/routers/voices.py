from __future__ import annotations

import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from app.auth import require_access_token
from app.db.repositories import VoiceRepository
from app.models.voice import VoiceListResponse, VoiceProfileOut, VoxPersonaBundle
from app.services.language import normalize_language_tag, preview_greeting
from app.services.tts.base import (
    TTSEngineError,
    TTSEngineUnavailableError,
    VoiceFallbackBlockedError,
    pcm16_to_wav_bytes,
)
from app.services.tts.edge_voices import is_edge_voice_id
from app.services.tts.router import TTSEngineRouter
from app.services.voice_profiles import (
    PresetProtectedError,
    VoiceBundleError,
    delete_imported_voice,
    find_preset,
    import_voxpersona_bundle,
    list_all_voices,
)

logger = logging.getLogger(__name__)

MAX_VOXPERSONA_BYTES = 25 * 1024 * 1024

router = APIRouter(
    prefix="/api/voices",
    tags=["voices"],
    dependencies=[Depends(require_access_token)],
)


def _available_engine_ids(request: Request) -> set[str]:
    tts_router: TTSEngineRouter = request.app.state.tts_router
    return tts_router.available_engine_ids()


@router.get("", response_model=VoiceListResponse)
async def get_voices(request: Request) -> VoiceListResponse:
    repo = VoiceRepository(request.app.state.db.connection)
    runtime = request.app.state.runtime_settings
    voices = await list_all_voices(
        repo,
        available_engine_ids=_available_engine_ids(request),
        edge_enabled=runtime.edge_tts_enabled,
    )
    return VoiceListResponse(
        default_voice_id=runtime.default_voice_id,
        voices=voices,
    )


@router.post("/import", response_model=VoiceProfileOut, status_code=status.HTTP_201_CREATED)
async def import_voice(
    request: Request,
    file: Annotated[UploadFile | None, File()] = None,
) -> VoiceProfileOut:
    """Import a .voxpersona JSON bundle via multipart file upload or JSON request body."""
    if file is not None:
        raw = await file.read(MAX_VOXPERSONA_BYTES + 1)
        if len(raw) > MAX_VOXPERSONA_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail={
                    "code": "VOXPERSONA_TOO_LARGE",
                    "message": "Voice profile exceeds the 25 MB upload limit",
                },
            )
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "INVALID_VOXPERSONA", "message": "Uploaded file is not valid JSON"},
            ) from exc
    else:
        raw_body = await request.body()
        if len(raw_body) > MAX_VOXPERSONA_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail={
                    "code": "VOXPERSONA_TOO_LARGE",
                    "message": "Voice profile exceeds the 25 MB upload limit",
                },
            )
        try:
            data = json.loads(raw_body.decode("utf-8-sig"))
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "INVALID_JSON", "message": "Request body must be JSON or file"},
            ) from exc

    try:
        bundle = VoxPersonaBundle.model_validate(data)
    except ValidationError as exc:
        # Avoid echoing large request fields (e.g. avatar/audio) back in errors.
        raw_errors = json.loads(exc.json(include_url=False))
        details = [
            {"loc": item.get("loc", []), "msg": item.get("msg", ""), "type": item.get("type", "")}
            for item in raw_errors
        ]
        raise HTTPException(
            status_code=422,
            detail={
                "code": "VALIDATION_ERROR",
                "message": "Invalid .voxpersona fields",
                "details": details,
            },
        ) from exc

    repo = VoiceRepository(request.app.state.db.connection)
    try:
        return await import_voxpersona_bundle(
            bundle=bundle,
            repo=repo,
            voices_dir=request.app.state.settings.voices_dir,
            available_engine_ids=_available_engine_ids(request),
        )
    except VoiceBundleError as exc:
        logger.warning("Rejected .voxpersona import: %s", exc)
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_VOXPERSONA_AUDIO", "message": str(exc)},
        ) from exc


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_voice(profile_id: str, request: Request) -> None:
    repo = VoiceRepository(request.app.state.db.connection)
    try:
        deleted = await delete_imported_voice(
            profile_id=profile_id,
            repo=repo,
            voices_dir=request.app.state.settings.voices_dir,
        )
    except PresetProtectedError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "PRESET_PROTECTED", "message": str(exc)},
        ) from exc

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "VOICE_NOT_FOUND", "message": f"Voice '{profile_id}' not found"},
        )


@router.get("/{profile_id}/preview", response_model=None)
async def preview_voice(
    profile_id: str,
    request: Request,
    rate: float = 1.0,
    language: str | None = None,
) -> Response:
    """Synthesize and cache a short audio preview for any preset or .voxpersona voice."""
    runtime = request.app.state.runtime_settings
    repo = VoiceRepository(request.app.state.db.connection)
    preset = find_preset(profile_id, edge_enabled=runtime.edge_tts_enabled)
    record = None if preset is not None else await repo.get_profile(profile_id)
    if record is None and preset is None:
        if is_edge_voice_id(profile_id) and not runtime.edge_tts_enabled:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "VOICE_NOT_FOUND",
                    "message": "Edge TTS is disabled; enable it in Settings first",
                },
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "VOICE_NOT_FOUND", "message": f"Voice '{profile_id}' not found"},
        )

    clamped_rate = min(1.5, max(0.75, round(rate, 2)))
    requested_language = normalize_language_tag(language) if language else ""
    if not requested_language or requested_language == "und":
        requested_language = (
            record.language if record is not None else (preset.language if preset else "en-US")
        )

    router_tts: TTSEngineRouter = request.app.state.tts_router
    try:
        resolution = router_tts.resolve(
            voice_id=profile_id,
            profile=record,
            target_language=requested_language,
            preferred_engine=runtime.tts_preferred_engine,
            fallback_mode=runtime.voice_fallback_mode,
            edge_tts_enabled=runtime.edge_tts_enabled,
            remote_tts_enabled=runtime.remote_tts_configured(),
        )
    except VoiceFallbackBlockedError as exc:
        logger.warning("Preview blocked for voice %s: %s", profile_id, exc)
        return JSONResponse(
            {"code": "VOICE_FALLBACK_BLOCKED", "message": str(exc)},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    except TTSEngineUnavailableError as exc:
        logger.warning("Preview unavailable for voice %s: %s", profile_id, exc)
        return JSONResponse(
            {"code": "TTS_UNAVAILABLE", "message": str(exc)},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    version_tag = record.created_at if record is not None else "preset"
    cache_key = (
        profile_id,
        version_tag,
        clamped_rate,
        resolution.language,
        resolution.engine_id,
        resolution.resolved_voice_id,
    )
    cache: dict[tuple[Any, ...], tuple[bytes, dict[str, str]]] = request.app.state.preview_cache
    headers = {
        "Cache-Control": "public, max-age=86400",
        "X-VoxPilot-Engine": resolution.engine_id,
        "X-VoxPilot-Voice-Mode": resolution.mode,
        "X-VoxPilot-Language": resolution.language,
    }
    if resolution.fallback_reason:
        headers["X-VoxPilot-Fallback-Reason"] = resolution.fallback_reason

    if cache_key in cache:
        wav_bytes, cached_headers = cache[cache_key]
        return Response(content=wav_bytes, media_type="audio/wav", headers=cached_headers)

    voice_name = record.name if record is not None else (preset.name if preset else None)
    sample_text = preview_greeting(resolution.language, voice_name)
    pcm_parts: list[bytes] = []
    sample_rate = 24000
    try:
        async for chunk in router_tts.synthesize_resolved(
            sample_text,
            resolution=resolution,
            profile=record,
            rate=clamped_rate,
        ):
            pcm_parts.append(chunk.pcm16)
            sample_rate = chunk.sample_rate
    except (TTSEngineUnavailableError, TTSEngineError) as exc:
        logger.warning("Preview synthesis failed for voice %s: %s", profile_id, exc)
        return JSONResponse(
            {"code": "TTS_UNAVAILABLE", "message": str(exc)},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    except Exception as exc:
        logger.error("Preview synthesis failed for voice %s: %s", profile_id, exc, exc_info=True)
        return JSONResponse(
            {"code": "TTS_UNAVAILABLE", "message": "Voice preview failed"},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    wav_bytes = pcm16_to_wav_bytes(b"".join(pcm_parts), sample_rate=sample_rate)
    if len(cache) >= 64:
        cache.clear()
    cache[cache_key] = (wav_bytes, headers)
    return Response(content=wav_bytes, media_type="audio/wav", headers=headers)
