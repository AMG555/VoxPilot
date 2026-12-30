from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import Response

from app.auth import require_access_token
from app.db.repositories import VoiceRepository
from app.models.tts import TTSRequest
from app.services.tts.base import (
    TTSEngineError,
    TTSEngineUnavailableError,
    VoiceFallbackBlockedError,
    pcm16_to_wav_bytes,
)
from app.services.tts.router import TTSEngineRouter
from app.services.tts.voice_requests import VoiceNotFoundError, resolve_voice_selection

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/tts",
    tags=["tts"],
    dependencies=[Depends(require_access_token)],
)


def _header_safe(value: str) -> str:
    """Starlette requires latin-1 response headers; normalize arbitrary voice ids."""
    return value.encode("latin-1", "replace").decode("latin-1")


@router.post("", response_class=Response)
async def synthesize_speech(
    body: TTSRequest,
    request: Request,
) -> Response:
    """Synthesize arbitrary text with any configured preset or imported clone voice.

    Runs through the same routing, clone-consent, and fallback rules as chat turns.
    Returns mono 16-bit PCM WAV audio. Cloned reference audio is only ever passed to
    local clone engines; preset/remote fallbacks receive the text only.
    """
    runtime = request.app.state.runtime_settings
    repo = VoiceRepository(request.app.state.db.connection)
    tts_router: TTSEngineRouter = request.app.state.tts_router
    voice_id = body.voice_id or runtime.default_voice_id

    try:
        selection = await resolve_voice_selection(
            voice_id=voice_id,
            language=body.language,
            runtime=runtime,
            repo=repo,
            tts_router=tts_router,
        )
    except VoiceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except VoiceFallbackBlockedError as exc:
        logger.warning("TTS blocked for voice %s: %s", voice_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "VOICE_FALLBACK_BLOCKED", "message": str(exc)},
        ) from exc
    except TTSEngineUnavailableError as exc:
        logger.warning("TTS unavailable for voice %s: %s", voice_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "TTS_UNAVAILABLE", "message": str(exc)},
        ) from exc

    resolution = selection.resolution
    pcm_parts: list[bytes] = []
    sample_rate = 24000
    try:
        async for chunk in tts_router.synthesize_resolved(
            body.text,
            resolution=resolution,
            profile=selection.record,
            rate=body.rate,
        ):
            if chunk.pcm16:
                pcm_parts.append(chunk.pcm16)
                sample_rate = chunk.sample_rate
    except (TTSEngineUnavailableError, VoiceFallbackBlockedError) as exc:
        logger.warning("TTS synthesis unavailable for voice %s: %s", voice_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "TTS_UNAVAILABLE", "message": str(exc)},
        ) from exc
    except TTSEngineError as exc:
        logger.warning("TTS synthesis failed for voice %s: %s", voice_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "TTS_SYNTHESIS_FAILED", "message": str(exc)},
        ) from exc
    except Exception as exc:
        logger.error("TTS synthesis failed for voice %s: %s", voice_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "TTS_SYNTHESIS_FAILED", "message": "Speech synthesis failed"},
        ) from exc

    pcm16 = b"".join(pcm_parts)
    if not pcm16:
        logger.warning("TTS synthesized empty audio for voice %s", voice_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "TTS_EMPTY_AUDIO",
                "message": "The selected engine returned no audio",
            },
        )

    wav_bytes = pcm16_to_wav_bytes(pcm16, sample_rate=sample_rate)
    audio_seconds = (len(pcm16) / 2) / max(1, sample_rate)
    headers = {
        "Cache-Control": "no-store",
        "Content-Disposition": 'inline; filename="voxpilot-tts.wav"',
        "X-VoxPilot-Requested-Voice": _header_safe(resolution.requested_voice_id),
        "X-VoxPilot-Resolved-Voice": _header_safe(resolution.resolved_voice_id),
        "X-VoxPilot-Engine": _header_safe(resolution.engine_id),
        "X-VoxPilot-Voice-Mode": resolution.mode,
        "X-VoxPilot-Language": _header_safe(resolution.language),
        "X-VoxPilot-Uses-Network": "true" if resolution.uses_network else "false",
        "X-VoxPilot-Audio-Seconds": f"{audio_seconds:.2f}",
    }
    if resolution.fallback_reason:
        headers["X-VoxPilot-Fallback-Reason"] = _header_safe(resolution.fallback_reason)
    return Response(content=wav_bytes, media_type="audio/wav", headers=headers)
