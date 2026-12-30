from __future__ import annotations

from dataclasses import dataclass

from app.db.repositories import VoiceProfileRecord, VoiceRepository
from app.models.voice import VoiceProfileOut
from app.services.language import normalize_language_tag
from app.services.runtime_settings import RuntimeSettings
from app.services.tts.edge_voices import is_edge_voice_id
from app.services.tts.router import TTSEngineRouter, TTSResolution
from app.services.voice_profiles import find_preset


class VoiceNotFoundError(LookupError):
    """Requested voice id is unknown or currently disabled."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "VOICE_NOT_FOUND"


@dataclass(frozen=True, slots=True)
class VoiceSelection:
    """Resolved voice route plus the profile needed for clone synthesis."""

    resolution: TTSResolution
    record: VoiceProfileRecord | None
    preset: VoiceProfileOut | None


async def resolve_voice_selection(
    *,
    voice_id: str,
    language: str | None,
    runtime: RuntimeSettings,
    repo: VoiceRepository,
    tts_router: TTSEngineRouter,
) -> VoiceSelection:
    """Look up a preset or imported voice and resolve its synthesis route.

    Shared by the fixed-greeting preview and arbitrary-text TTS endpoints so both
    enforce identical cloning, fallback, and language rules.
    """
    preset = find_preset(voice_id, edge_enabled=runtime.edge_tts_enabled)
    record = None if preset is not None else await repo.get_profile(voice_id)
    if record is None and preset is None:
        if is_edge_voice_id(voice_id) and not runtime.edge_tts_enabled:
            raise VoiceNotFoundError(
                "Edge TTS is disabled; enable it in Settings first"
            )
        raise VoiceNotFoundError(f"Voice '{voice_id}' not found")

    requested_language = normalize_language_tag(language) if language else ""
    if not requested_language or requested_language == "und":
        requested_language = (
            record.language if record is not None else (preset.language if preset else "en-US")
        )

    resolution = tts_router.resolve(
        voice_id=voice_id,
        profile=record,
        target_language=requested_language,
        preferred_engine=runtime.tts_preferred_engine,
        fallback_mode=runtime.voice_fallback_mode,
        edge_tts_enabled=runtime.edge_tts_enabled,
        remote_tts_enabled=runtime.remote_tts_configured(),
    )
    return VoiceSelection(resolution=resolution, record=record, preset=preset)
