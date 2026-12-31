from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from app.db.repositories import VoiceProfileRecord
from app.models.voice import VoiceProfileOut
from app.services.engine_catalog import (
    EngineSpec,
    capabilities_for_spec,
    clone_priority,
    get_engine_spec,
    normalize_engine_id,
    tier_rank,
)
from app.services.hardware import HardwareProfile
from app.services.language import (
    base_language,
    language_display_name,
    language_matches,
    normalize_language_tag,
)
from app.services.tts.base import (
    AudioChunk,
    SpeakerCacheManager,
    TTSCapabilities,
    TTSEngine,
    TTSEngineUnavailableError,
    VoiceFallbackBlockedError,
)
from app.services.tts.edge_tts import EdgeTTSEngine
from app.services.tts.edge_voices import (
    EDGE_VOICE_PREFIX,
    edge_voice_for_language,
    find_edge_voice,
    is_edge_voice_id,
)
from app.services.tts.engines import (
    ChatterboxMultilingualEngine,
    ChatterboxNanoEngine,
    ChatterboxTurboEngine,
    IndicF5Engine,
    KokoroEngine,
    OmniVoiceEngine,
    PiperEngine,
    PocketMultilingualEngine,
    PocketTTSEngine,
    Qwen3TTSEngine,
)
from app.services.tts.openai_compatible_tts import OpenAICompatibleTTSEngine

logger = logging.getLogger(__name__)

_DEFAULT_REGION_HINT = "en-US"


@dataclass(frozen=True)
class TTSResolution:
    requested_voice_id: str
    resolved_voice_id: str
    engine_id: str
    mode: Literal["clone", "preset", "fallback"]
    language: str
    fallback_reason: str | None
    uses_network: bool
    notice: str | None

    def to_route_payload(self, turn_id: int) -> dict[str, Any]:
        return {
            "type": "voice_route",
            "turn_id": turn_id,
            "requested_voice_id": self.requested_voice_id,
            "resolved_voice_id": self.resolved_voice_id,
            "engine_id": self.engine_id,
            "mode": self.mode,
            "language": self.language,
            "fallback_reason": self.fallback_reason,
            "uses_network": self.uses_network,
            "notice": self.notice,
        }


def _caps_for(engine: TTSEngine) -> TTSCapabilities:
    spec = get_engine_spec(engine.engine_id)
    if spec is not None:
        return capabilities_for_spec(spec)
    caps = getattr(engine, "capabilities", None)
    if isinstance(caps, TTSCapabilities):
        return caps
    return TTSCapabilities(
        engine_id=engine.engine_id,
        supports_cloning=bool(engine.supports_cloning),
        languages=("*",),
    )


def _spec_for(engine: TTSEngine) -> EngineSpec | None:
    return get_engine_spec(engine.engine_id)


def _supports_cloning(engine: TTSEngine) -> bool:
    spec = _spec_for(engine)
    if spec is not None:
        return spec.supports_cloning
    return bool(engine.supports_cloning) or _caps_for(engine).supports_cloning


def _supports_language(engine: TTSEngine, language: str) -> bool:
    caps = _caps_for(engine)
    return any(language_matches(tag, language) for tag in caps.languages)


def _supports_cross_lingual(engine: TTSEngine) -> bool:
    spec = _spec_for(engine)
    if spec is not None:
        return spec.cross_lingual
    return _caps_for(engine).cross_lingual


def _requires_network(engine: TTSEngine) -> bool:
    spec = _spec_for(engine)
    if spec is not None:
        return spec.requires_network
    return _caps_for(engine).requires_network


class TTSEngineRouter:
    """Language-aware TTS router supporting imported .voxpersona voices and presets."""

    def __init__(
        self,
        *,
        hardware: HardwareProfile,
        engines: dict[str, TTSEngine],
        speaker_cache: SpeakerCacheManager,
        preferred_engine: str = "auto",
        fallback_mode: Literal["language_fallback", "strict"] = "language_fallback",
        edge_tts_enabled: bool = False,
        remote_tts_enabled: bool = False,
    ) -> None:
        self._hardware = hardware
        self._engines = engines
        self._speaker_cache = speaker_cache
        self._preferred_engine = preferred_engine
        self._fallback_mode = fallback_mode
        self._edge_tts_enabled = edge_tts_enabled
        self._remote_tts_enabled = remote_tts_enabled
        self._local_synthesis_locks: dict[str, asyncio.Lock] = {}

    def configure(
        self,
        *,
        preferred_engine: str | None = None,
        fallback_mode: Literal["language_fallback", "strict"] | None = None,
        edge_tts_enabled: bool | None = None,
        remote_tts_enabled: bool | None = None,
        omnivoice_acknowledged: bool | None = None,
        omnivoice_num_step: int | None = None,
    ) -> None:
        if preferred_engine is not None:
            self._preferred_engine = preferred_engine
        if fallback_mode is not None:
            self._fallback_mode = fallback_mode
        if edge_tts_enabled is not None:
            self._edge_tts_enabled = edge_tts_enabled
        if remote_tts_enabled is not None:
            self._remote_tts_enabled = remote_tts_enabled
        if omnivoice_acknowledged is not None:
            engine = self._engines.get("omnivoice")
            setter = getattr(engine, "set_restricted_acknowledged", None)
            if setter is not None:
                setter(omnivoice_acknowledged)
        if omnivoice_num_step is not None:
            engine = self._engines.get("omnivoice")
            setter = getattr(engine, "set_num_step_override", None)
            if setter is not None:
                setter(omnivoice_num_step)

    @property
    def fallback_mode(self) -> str:
        return self._fallback_mode

    @property
    def edge_tts_enabled(self) -> bool:
        return self._edge_tts_enabled

    @property
    def remote_tts_enabled(self) -> bool:
        return self._remote_tts_enabled

    @property
    def omnivoice_num_step(self) -> int:
        engine = self._engines.get("omnivoice")
        value = getattr(engine, "_num_step_override", 0)
        return int(value) if isinstance(value, int) else 0

    def _engine_available(self, engine_id: str) -> bool:
        engine = self._engines.get(engine_id)
        if engine is None:
            return False
        try:
            if not engine.is_available():
                return False
        except Exception as exc:  # pragma: no cover - defensive runtime guard
            logger.warning("TTS engine availability probe failed for %s: %s", engine_id, exc)
            return False
        spec = _spec_for(engine)
        if spec is not None:
            if tier_rank(self._hardware.tier) < tier_rank(spec.min_tier):
                return False
            if spec.min_vram_mb > 0 and self._hardware.vram_mb < spec.min_vram_mb:
                return False
        return True

    def available_engine_ids(self) -> set[str]:
        return {engine_id for engine_id in self._engines if self._engine_available(engine_id)}

    def _effective_preferred(self, preferred_engine: str | None) -> str | None:
        raw = preferred_engine if preferred_engine is not None else self._preferred_engine
        return normalize_engine_id(raw)

    def _effective_fallback_mode(
        self, fallback_mode: str | None
    ) -> Literal["language_fallback", "strict"]:
        value = fallback_mode if fallback_mode is not None else self._fallback_mode
        return "strict" if value == "strict" else "language_fallback"

    def _effective_edge(self, edge_enabled: bool | None) -> bool:
        return self._edge_tts_enabled if edge_enabled is None else edge_enabled

    def _effective_remote(self, remote_enabled: bool | None) -> bool:
        return self._remote_tts_enabled if remote_enabled is None else remote_enabled

    def _is_remote_enabled(self, engine_id: str, edge_enabled: bool, remote_enabled: bool) -> bool:
        if engine_id == "edge-tts" and not edge_enabled:
            return False
        return not (engine_id == "openai-compatible-tts" and not remote_enabled)

    def _find_language_preset(
        self,
        *,
        target_language: str,
        gender: str | None,
        preferred_engine: str | None,
        edge_enabled: bool,
        remote_enabled: bool,
        exclude_voice_id: str | None = None,
    ) -> tuple[str, str, bool] | None:
        from app.services.voice_profiles import BUILTIN_PRESETS

        preferred = self._effective_preferred(preferred_engine)
        candidates: list[tuple[int, int, VoiceProfileOut]] = []
        gender_norm = gender.lower() if gender else None
        for index, preset in enumerate(BUILTIN_PRESETS):
            if preset.id == exclude_voice_id:
                continue
            if not language_matches(preset.language, target_language):
                continue
            engine_id = normalize_engine_id(preset.engine_id) or preset.engine_id
            if engine_id not in self._engines:
                continue
            if not self._engine_available(engine_id):
                continue
            if not _supports_language(self._engines[engine_id], target_language):
                continue
            pref_rank = 0 if preferred and engine_id == preferred else 1
            gender_rank = (
                0
                if gender_norm and preset.gender and preset.gender.lower() == gender_norm
                else 1
            )
            candidates.append((pref_rank, gender_rank * 1000 + index, preset))
        if candidates:
            candidates.sort(key=lambda item: (item[0], item[1]))
            chosen = candidates[0][2]
            engine_id = normalize_engine_id(chosen.engine_id) or chosen.engine_id
            return chosen.id, engine_id, False

        if edge_enabled and self._engine_available("edge-tts"):
            edge_voice = edge_voice_for_language(target_language, gender=gender_norm)
            if edge_voice is not None:
                return (
                    f"{EDGE_VOICE_PREFIX}{edge_voice.short_name}",
                    "edge-tts",
                    True,
                )

        if remote_enabled and self._engine_available("openai-compatible-tts"):
            return "remote:openai-compatible-tts", "openai-compatible-tts", True

        # (d) Any other available preset engine that supports the target language.
        if preferred and preferred in self._engines:
            engine = self._engines[preferred]
            if (
                self._engine_available(preferred)
                and not _supports_cloning(engine)
                and _supports_language(engine, target_language)
                and self._is_remote_enabled(preferred, edge_enabled, remote_enabled)
            ):
                remote_net = _requires_network(engine)
                return f"preset:{preferred}", preferred, remote_net
        return None

    def _clone_candidates(
        self,
        *,
        profile: VoiceProfileRecord,
        target_language: str,
        preferred_engine: str | None,
    ) -> list[str]:
        cross = base_language(target_language) != base_language(profile.language)
        preferred = self._effective_preferred(preferred_engine)
        priority = clone_priority(target_language, self._hardware.tier)
        rank = {engine_id: idx for idx, engine_id in enumerate(priority)}
        candidates: list[tuple[int, int, int, str]] = []
        for engine_id, engine in self._engines.items():
            if not _supports_cloning(engine):
                continue
            if not self._engine_available(engine_id):
                continue
            if not _supports_language(engine, target_language):
                continue
            if cross and not _supports_cross_lingual(engine):
                continue
            pref_rank = 0 if preferred and engine_id == preferred else 1
            prio_rank = rank.get(engine_id, 1000)
            same_base = base_language(profile.language) == base_language(target_language)
            exact_rank = 0 if same_base else 1
            candidates.append((pref_rank, prio_rank, exact_rank, engine_id))
        candidates.sort()
        return [engine_id for _, _, _, engine_id in candidates]

    def _any_cloning_engine_available(self) -> bool:
        return any(
            _supports_cloning(engine) and self._engine_available(engine_id)
            for engine_id, engine in self._engines.items()
        )

    def _resolve_clone(
        self,
        *,
        voice_id: str,
        profile: VoiceProfileRecord,
        target_language: str,
        preferred_engine: str | None,
        fallback_mode: Literal["language_fallback", "strict"],
        edge_enabled: bool,
        remote_enabled: bool,
    ) -> TTSResolution:
        candidates = self._clone_candidates(
            profile=profile,
            target_language=target_language,
            preferred_engine=preferred_engine,
        )
        if candidates:
            engine_id = candidates[0]
            return TTSResolution(
                requested_voice_id=voice_id,
                resolved_voice_id=voice_id,
                engine_id=engine_id,
                mode="clone",
                language=target_language,
                fallback_reason=None,
                uses_network=_requires_network(self._engines[engine_id]),
                notice=None,
            )

        reason = (
            "no_clone_engine_for_language"
            if self._any_cloning_engine_available()
            else "no_clone_engine_installed"
        )
        if fallback_mode == "strict":
            raise VoiceFallbackBlockedError(
                f"Cloned voice '{profile.name}' has no compatible clone engine for "
                f"{target_language} and strict fallback mode is enabled.",
                reason=reason,
            )

        preset = self._find_language_preset(
            target_language=target_language,
            gender=profile.gender,
            preferred_engine=preferred_engine,
            edge_enabled=edge_enabled,
            remote_enabled=remote_enabled,
        )
        if preset is None:
            raise TTSEngineUnavailableError(
                f"Cloned voice '{profile.name}' has no compatible clone engine for "
                f"{target_language}, and no preset fallback is available for that language "
                "(install a clone engine or enable Edge/remote TTS)."
            )
        resolved_voice_id, engine_id, uses_network = preset
        language_name = language_display_name(target_language)
        notice = (
            f"Cloned voice '{profile.name}' has no compatible clone engine for "
            f"{target_language}; using {language_name} preset voice '{resolved_voice_id}'."
        )
        return TTSResolution(
            requested_voice_id=voice_id,
            resolved_voice_id=resolved_voice_id,
            engine_id=engine_id,
            mode="fallback",
            language=target_language,
            fallback_reason=reason,
            uses_network=uses_network,
            notice=notice,
        )

    def _resolve_preset(
        self,
        *,
        voice_id: str,
        preset: VoiceProfileOut,
        target_language: str,
        preferred_engine: str | None,
        fallback_mode: Literal["language_fallback", "strict"],
        edge_enabled: bool,
        remote_enabled: bool,
    ) -> TTSResolution:
        engine_id = normalize_engine_id(preset.engine_id) or preset.engine_id
        language_ok = language_matches(preset.language, target_language)
        engine = self._engines.get(engine_id)
        remote_toggle_ok = self._is_remote_enabled(engine_id, edge_enabled, remote_enabled)
        engine_ok = (
            engine is not None
            and remote_toggle_ok
            and self._engine_available(engine_id)
            and _supports_language(engine, target_language)
        )
        if engine_ok and language_ok:
            return TTSResolution(
                requested_voice_id=voice_id,
                resolved_voice_id=voice_id,
                engine_id=engine_id,
                mode="preset",
                language=target_language,
                fallback_reason=None,
                uses_network=_requires_network(self._engines[engine_id]),
                notice=None,
            )

        if not language_ok:
            reason = "preset_language_mismatch"
            detail = (
                f"Preset voice '{preset.name}' is bound to {preset.language} and cannot "
                f"speak {target_language}"
            )
        elif engine_id == "edge-tts" and not edge_enabled:
            reason = "edge_disabled"
            detail = f"Edge TTS is disabled, so preset voice '{preset.name}' is unavailable"
        else:
            reason = "preset_engine_unavailable"
            detail = (
                f"Preset voice '{preset.name}' engine '{engine_id}' is unavailable"
            )

        if fallback_mode == "strict":
            raise VoiceFallbackBlockedError(
                f"{detail}; strict fallback mode is enabled.", reason=reason
            )

        fallback = self._find_language_preset(
            target_language=target_language,
            gender=preset.gender,
            preferred_engine=preferred_engine,
            edge_enabled=edge_enabled,
            remote_enabled=remote_enabled,
            exclude_voice_id=voice_id,
        )
        if fallback is None:
            raise TTSEngineUnavailableError(
                f"{detail}, and no preset fallback is available for {target_language}."
            )
        resolved_voice_id, fallback_engine_id, uses_network = fallback
        language_name = language_display_name(target_language)
        return TTSResolution(
            requested_voice_id=voice_id,
            resolved_voice_id=resolved_voice_id,
            engine_id=fallback_engine_id,
            mode="fallback",
            language=target_language,
            fallback_reason=reason,
            uses_network=uses_network,
            notice=(
                f"{detail}; using {language_name} preset voice "
                f"'{resolved_voice_id}'."
            ),
        )

    def resolve(
        self,
        *,
        voice_id: str,
        profile: VoiceProfileRecord | None,
        target_language: str | None = None,
        preferred_engine: str | None = None,
        fallback_mode: str | None = None,
        edge_tts_enabled: bool | None = None,
        remote_tts_enabled: bool | None = None,
    ) -> TTSResolution:
        """Resolve requested voice + target language to an engine/route (SPEC-V2 §8)."""
        from app.services.voice_profiles import find_preset

        edge_enabled = self._effective_edge(edge_tts_enabled)
        remote_enabled = self._effective_remote(remote_tts_enabled)
        mode = self._effective_fallback_mode(fallback_mode)
        requested = voice_id

        if profile is not None and profile.source == "voxpersona":
            target = normalize_language_tag(
                target_language or profile.language or _DEFAULT_REGION_HINT
            )
            resolution = self._resolve_clone(
                voice_id=voice_id,
                profile=profile,
                target_language=target,
                preferred_engine=preferred_engine,
                fallback_mode=mode,
                edge_enabled=edge_enabled,
                remote_enabled=remote_enabled,
            )
            logger.info(
                "TTS route requested=%s resolved=%s engine=%s mode=%s language=%s reason=%s",
                resolution.requested_voice_id,
                resolution.resolved_voice_id,
                resolution.engine_id,
                resolution.mode,
                resolution.language,
                resolution.fallback_reason,
            )
            return resolution

        preset = find_preset(voice_id, edge_enabled=edge_enabled)
        if preset is None and is_edge_voice_id(voice_id):
            edge_voice = find_edge_voice(voice_id)
            if edge_voice is not None:
                preset = VoiceProfileOut(
                    id=voice_id,
                    name=edge_voice.name,
                    source="preset",
                    engine_id="edge-tts",
                    language=edge_voice.locale,
                    gender=edge_voice.gender,
                    description=edge_voice.description,
                    compatible_engines=["edge-tts"],
                    ready=True,
                    created_at="2026-01-01T00:00:00Z",
                )
        if preset is None:
            raise TTSEngineUnavailableError(
                f"Voice '{voice_id}' is not a built-in preset and no imported profile was found."
            )
        target = normalize_language_tag(
            target_language or preset.language or _DEFAULT_REGION_HINT
        )
        resolution = self._resolve_preset(
            voice_id=requested,
            preset=preset,
            target_language=target,
            preferred_engine=preferred_engine,
            fallback_mode=mode,
            edge_enabled=edge_enabled,
            remote_enabled=remote_enabled,
        )
        logger.info(
            "TTS route requested=%s resolved=%s engine=%s mode=%s language=%s reason=%s",
            resolution.requested_voice_id,
            resolution.resolved_voice_id,
            resolution.engine_id,
            resolution.mode,
            resolution.language,
            resolution.fallback_reason,
        )
        return resolution

    def select_engine(
        self, *, voice_id: str, profile: VoiceProfileRecord | None
    ) -> TTSEngine:
        """Compatibility helper returning the resolved engine instance."""
        resolution = self.resolve(voice_id=voice_id, profile=profile)
        engine = self._engines.get(resolution.engine_id)
        if engine is None:
            raise TTSEngineUnavailableError(
                f"Resolved engine '{resolution.engine_id}' is not registered"
            )
        return engine

    async def _stream_engine(
        self,
        engine: TTSEngine,
        text: str,
        *,
        resolution: TTSResolution,
        profile: VoiceProfileRecord | None,
        rate: float,
    ) -> AsyncGenerator[AudioChunk, None]:
        synthesis_profile = profile if resolution.mode == "clone" else None
        kwargs: dict[str, Any] = {
            "voice_id": resolution.resolved_voice_id,
            "profile": synthesis_profile,
            "rate": rate,
            "language": resolution.language,
        }
        params = inspect.signature(engine.synthesize_stream).parameters
        accepts_kwargs = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
        if not accepts_kwargs:
            kwargs = {k: v for k, v in kwargs.items() if k in params or k == "text"}
        stream = engine.synthesize_stream(text, **kwargs)
        try:
            async for chunk in stream:
                yield chunk
        finally:
            close = getattr(stream, "aclose", None)
            if callable(close):
                await close()

    async def synthesize_resolved(
        self,
        text: str,
        *,
        resolution: TTSResolution,
        profile: VoiceProfileRecord | None,
        rate: float = 1.0,
    ) -> AsyncGenerator[AudioChunk, None]:
        engine = self._engines.get(resolution.engine_id)
        if engine is None:
            raise TTSEngineUnavailableError(
                f"Resolved TTS engine '{resolution.engine_id}' is not registered"
            )
        # Local engines hold model weights in-process and many (CUDA/ONNX/zero-shot)
        # are not safe for concurrent calls. Serialize local synthesis per engine so
        # overlapping WS turns and /api/tts requests cannot race or exhaust VRAM.
        if not resolution.uses_network:
            lock = self._local_synthesis_locks.setdefault(
                resolution.engine_id, asyncio.Lock()
            )
            async with lock, contextlib.aclosing(
                self._stream_engine(
                    engine, text, resolution=resolution, profile=profile, rate=rate
                )
            ) as stream:
                async for chunk in stream:
                    yield chunk
            return
        async with contextlib.aclosing(
            self._stream_engine(
                engine, text, resolution=resolution, profile=profile, rate=rate
            )
        ) as stream:
            async for chunk in stream:
                yield chunk

    def resolution_streams_audio(self, resolution: TTSResolution) -> bool:
        """Whether the resolved engine yields incremental audio while synthesizing."""
        engine = self._engines.get(resolution.engine_id)
        if engine is None:
            return True
        return bool(_caps_for(engine).supports_streaming)

    def resolution_supports_prewarm(self, resolution: TTSResolution) -> bool:
        engine = self._engines.get(resolution.engine_id)
        return callable(getattr(engine, "prewarm", None))

    async def prewarm_resolution(
        self,
        resolution: TTSResolution,
        profile: VoiceProfileRecord | None = None,
    ) -> None:
        """Warm remote pools or local clone weights before the first turn."""
        engine = self._engines.get(resolution.engine_id)
        prewarm = getattr(engine, "prewarm", None)
        if prewarm is None:
            return
        try:
            params = inspect.signature(prewarm).parameters
            accepts_profile = "profile" in params or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            if accepts_profile:
                await prewarm(profile=profile)
            else:
                await prewarm()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - best-effort warmup
            logger.warning("TTS prewarm failed for %s: %s", resolution.engine_id, exc)

    async def aclose(self) -> None:
        for engine in self._engines.values():
            closer = getattr(engine, "aclose", None)
            if closer is None:
                continue
            try:
                await closer()
            except Exception as exc:  # pragma: no cover - shutdown guard
                logger.debug("TTS engine close failed for %s: %s", engine.engine_id, exc)

    async def synthesize_stream(
        self,
        text: str,
        *,
        voice_id: str,
        profile: VoiceProfileRecord | None,
        rate: float = 1.0,
        language: str | None = None,
    ) -> AsyncIterator[AudioChunk]:
        target = language or (profile.language if profile is not None else None)
        resolution = self.resolve(
            voice_id=voice_id,
            profile=profile,
            target_language=target,
        )
        async with contextlib.aclosing(
            self.synthesize_resolved(
                text, resolution=resolution, profile=profile, rate=rate
            )
        ) as stream:
            async for chunk in stream:
                yield chunk


def build_default_tts_router(
    hardware: HardwareProfile,
    voices_dir: Path,
    models_dir: Path,
    preferred_engine: str = "auto",
    *,
    fallback_mode: Literal["language_fallback", "strict"] = "language_fallback",
    edge_tts_enabled: bool = False,
    remote_tts_enabled: bool = False,
    omnivoice_acknowledged: bool = False,
    omnivoice_num_step: int = 0,
    remote_tts_base_url: str = "",
    remote_tts_model: str = "",
    remote_tts_voice_map: dict[str, str] | None = None,
    remote_tts_api_key_getter: Any = None,
) -> TTSEngineRouter:
    cache = SpeakerCacheManager(voices_dir)
    remote_tts = OpenAICompatibleTTSEngine(
        base_url=remote_tts_base_url,
        model=remote_tts_model,
        voice_map=remote_tts_voice_map or {},
        api_key_getter=remote_tts_api_key_getter,
        enabled=remote_tts_enabled,
    )
    engines: dict[str, TTSEngine] = {
        "pocket-tts": PocketTTSEngine(cache=cache, models_dir=models_dir),
        "pocket-tts-multilingual": PocketMultilingualEngine(
            cache=cache, models_dir=models_dir
        ),
        "chatterbox-nano": ChatterboxNanoEngine(
            device=hardware.tts_device, cache=cache, models_dir=models_dir
        ),
        "chatterbox-turbo": ChatterboxTurboEngine(
            device=hardware.tts_device, cache=cache, models_dir=models_dir
        ),
        "chatterbox-multilingual": ChatterboxMultilingualEngine(
            device=hardware.tts_device, cache=cache, models_dir=models_dir
        ),
        "qwen3-tts": Qwen3TTSEngine(
            device=hardware.tts_device, cache=cache, models_dir=models_dir
        ),
        "indicf5": IndicF5Engine(
            device=hardware.tts_device, cache=cache, models_dir=models_dir
        ),
        "omnivoice": OmniVoiceEngine(
            device=hardware.tts_device,
            cache=cache,
            models_dir=models_dir,
            restricted_acknowledged=omnivoice_acknowledged,
            num_step_override=omnivoice_num_step,
        ),
        "kokoro": KokoroEngine(models_dir=models_dir),
        "piper": PiperEngine(models_dir=models_dir),
        "edge-tts": EdgeTTSEngine(),
        "openai-compatible-tts": remote_tts,
    }
    return TTSEngineRouter(
        hardware=hardware,
        engines=engines,
        speaker_cache=cache,
        preferred_engine=preferred_engine,
        fallback_mode=fallback_mode,
        edge_tts_enabled=edge_tts_enabled,
        remote_tts_enabled=remote_tts_enabled,
    )
