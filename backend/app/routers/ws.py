from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.auth import extract_bearer_token, is_authorized_token
from app.db.repositories import ConversationRepository, VoiceRepository
from app.routers.ws_session import (
    CLIENT_AUDIO_FRAME,
    LIVE_FRAME_SOURCES,
    LIVE_FRAME_TTL_S,
    MAX_EPHEMERAL_FRAMES,
    SERVER_AUDIO_FRAME,
    LanguageTagError,
    _cancel_reply,
    _cancel_stt,
    _drain_queue,
    _RealtimeSession,
    _send_error,
    _send_notice,
    _validate_ephemeral_frames,
)
from app.routers.ws_tts import _discard_tts_task, _next_tts_chunk, _tts_worker
from app.services.attachments import AttachmentError, validate_attachments
from app.services.language import normalize_language_directive, resolve_language
from app.services.llm_registry import ProviderError
from app.services.orchestrator import LLMUpstreamError
from app.services.stt import STTService, STTUnavailableError, Transcript
from app.services.stt_remote import RemoteSTTClient
from app.services.tts.base import (
    TTSEngineUnavailableError,
    VoiceFallbackBlockedError,
)
from app.services.tts.router import TTSEngineRouter, TTSResolution
from app.services.vad import FRAME_BYTES, VoiceActivityDetector

logger = logging.getLogger(__name__)

router = APIRouter(tags=["realtime"])

__all__ = [
    "CLIENT_AUDIO_FRAME",
    "SERVER_AUDIO_FRAME",
    "LIVE_FRAME_TTL_S",
    "MAX_EPHEMERAL_FRAMES",
    "LIVE_FRAME_SOURCES",
    "LanguageTagError",
    "_RealtimeSession",
    "_discard_tts_task",
    "_next_tts_chunk",
    "_tts_worker",
    "router",
]


def _effective_directive(websocket: WebSocket, session: _RealtimeSession) -> str:
    if session.language_directive != "auto":
        return session.language_directive
    runtime = websocket.app.state.runtime_settings
    return str(getattr(runtime, "language_directive", "auto") or "auto")


def _ensure_prewarm_task(
    session: _RealtimeSession,
    tts_router: TTSEngineRouter,
    resolution: TTSResolution,
    profile: Any,
) -> None:
    """Start (or reuse) a best-effort engine warmup for the selected voice."""
    if not tts_router.resolution_supports_prewarm(resolution):
        return
    key = f"{resolution.engine_id}:{resolution.resolved_voice_id}:{resolution.language}"
    if (
        session.prewarm_key == key
        and session.prewarm_task is not None
        and not session.prewarm_task.done()
    ):
        return
    if session.prewarm_task is not None and not session.prewarm_task.done():
        session.prewarm_task.cancel()
    session.prewarm_key = key
    session.prewarm_task = asyncio.create_task(
        tts_router.prewarm_resolution(resolution, profile)
    )


async def _schedule_prewarm(
    websocket: WebSocket,
    session: _RealtimeSession,
    *,
    language: str | None = None,
) -> None:
    """Resolve the active voice route and warm its engine before the first turn."""
    if not session.speak:
        return
    tts_router: TTSEngineRouter = websocket.app.state.tts_router
    runtime = websocket.app.state.runtime_settings
    try:
        voice_repo = VoiceRepository(websocket.app.state.db.connection)
        profile = await voice_repo.get_profile(session.voice_id)
        target_language = language
        if target_language is None:
            directive = _effective_directive(websocket, session)
            if directive != "auto":
                target_language = directive
            elif session.last_language:
                target_language = session.last_language
        resolution = tts_router.resolve(
            voice_id=session.voice_id,
            profile=profile,
            target_language=target_language,
            preferred_engine=runtime.tts_preferred_engine,
            fallback_mode=runtime.voice_fallback_mode,
            edge_tts_enabled=runtime.edge_tts_enabled,
            remote_tts_enabled=runtime.remote_tts_configured(),
        )
    except (VoiceFallbackBlockedError, TTSEngineUnavailableError) as exc:
        logger.debug("TTS prewarm skipped for %s: %s", session.voice_id, exc)
        return
    _ensure_prewarm_task(session, tts_router, resolution, profile)


async def _resolve_model_state(
    websocket: WebSocket, session: _RealtimeSession
) -> tuple[str | None, str | None]:
    registry = websocket.app.state.llm_registry
    try:
        selection = await registry.resolve_selection(
            conversation_provider_id=session.llm_provider_id,
            conversation_model_id=session.llm_model,
        )
    except ProviderError as exc:
        logger.warning("No LLM model available: %s", exc.message)
        return None, None
    return selection.provider_id, selection.model_id


async def _resolve_active_model_selection(
    websocket: WebSocket, session: _RealtimeSession
) -> Any | None:
    registry = websocket.app.state.llm_registry
    repo = ConversationRepository(websocket.app.state.db.connection)
    conv = await repo.get_conversation(session.conversation_id)
    conv_provider = (conv or {}).get("llm_provider_id") or session.llm_provider_id
    conv_model = (conv or {}).get("llm_model") or session.llm_model
    try:
        return await registry.resolve_selection(
            conversation_provider_id=conv_provider,
            conversation_model_id=conv_model,
        )
    except ProviderError:
        return None


async def _run_assistant_turn(
    websocket: WebSocket,
    session: _RealtimeSession,
    tts_queue: asyncio.Queue[tuple[int, str | None]],
    turn_id: int,
    language: str,
    language_source: str,
    stt_info: dict[str, Any],
    ephemeral_frames: list[dict[str, Any]] | None = None,
    ephemeral_frame_source: str | None = None,
    voice_mode: bool = False,
) -> None:
    orchestrator = websocket.app.state.orchestrator
    repo = ConversationRepository(websocket.app.state.db.connection)
    settings = websocket.app.state.settings
    runtime = websocket.app.state.runtime_settings
    registry = websocket.app.state.llm_registry

    await websocket.send_json({"type": "status", "state": "thinking"})

    # ---- Model selection (conversation override > global default > env seed) ----
    provider = None
    model = None
    try:
        conv = await repo.get_conversation(session.conversation_id)
        conv_provider = (conv or {}).get("llm_provider_id") or None
        conv_model = (conv or {}).get("llm_model") or None
        selection = await registry.resolve_selection(
            conversation_provider_id=conv_provider,
            conversation_model_id=conv_model,
        )
        provider = selection.provider
        model = selection.model
        if selection.notice and not session.model_reset_notice_sent:
            session.model_reset_notice_sent = True
            await _send_notice(
                websocket,
                code="MODEL_SELECTION_RESET",
                message=selection.notice,
                turn_id=turn_id,
            )
            if conv_provider or conv_model:
                await repo.update_conversation(
                    session.conversation_id, clear_llm_selection=True
                )
                session.llm_provider_id = None
                session.llm_model = None
    except ProviderError as exc:
        logger.warning("LLM selection unavailable: %s", exc.message)
        await _send_error(
            websocket,
            "LLM_MODEL_UNAVAILABLE",
            exc.message,
            turn_id=turn_id,
        )
        await websocket.send_json({"type": "status", "state": "idle"})
        await websocket.send_json({"type": "audio_complete", "turn_id": turn_id})
        return

    # ---- TTS route resolution (before any synthesis/audio) ----
    resolution: TTSResolution | None = None
    voice_route_payload: dict[str, Any] | None = None
    speak_turn = session.speak
    if speak_turn:
        tts_router: TTSEngineRouter = websocket.app.state.tts_router
        voice_repo = VoiceRepository(websocket.app.state.db.connection)
        profile = await voice_repo.get_profile(session.voice_id)
        try:
            resolution = tts_router.resolve(
                voice_id=session.voice_id,
                profile=profile,
                target_language=language,
                preferred_engine=runtime.tts_preferred_engine,
                fallback_mode=runtime.voice_fallback_mode,
                edge_tts_enabled=runtime.edge_tts_enabled,
                remote_tts_enabled=runtime.remote_tts_configured(),
            )
        except VoiceFallbackBlockedError as exc:
            speak_turn = False
            logger.warning("Strict voice fallback blocked for turn %s: %s", turn_id, exc)
            voice_route_payload = {
                "blocked": True,
                "code": "VOICE_FALLBACK_BLOCKED",
                "requested_voice_id": session.voice_id,
                "resolved_voice_id": None,
                "engine_id": None,
                "mode": None,
                "language": language,
                "fallback_reason": exc.reason,
                "uses_network": False,
                "notice": str(exc),
            }
            await _send_error(
                websocket,
                "VOICE_FALLBACK_BLOCKED",
                str(exc),
                turn_id=turn_id,
                fallback_reason=exc.reason,
                language=language,
            )
        except TTSEngineUnavailableError as exc:
            speak_turn = False
            logger.warning("TTS unavailable for turn %s: %s", turn_id, exc)
            voice_route_payload = {
                "blocked": True,
                "code": "TTS_UNAVAILABLE",
                "requested_voice_id": session.voice_id,
                "resolved_voice_id": None,
                "engine_id": None,
                "mode": None,
                "language": language,
                "fallback_reason": None,
                "uses_network": False,
                "notice": str(exc),
            }
            await _send_notice(
                websocket,
                code="TTS_UNAVAILABLE",
                message=str(exc),
                turn_id=turn_id,
            )
        if resolution is not None:
            session.turn_routes[turn_id] = (resolution, profile)
            voice_route_payload = resolution.to_route_payload(turn_id)
            await websocket.send_json(voice_route_payload)
            _ensure_prewarm_task(session, tts_router, resolution, profile)

    turn_ephemeral = list(ephemeral_frames or [])
    turn_frame_source = ephemeral_frame_source
    if not turn_ephemeral and session.live_frame is not None:
        lf_source, lf_att, lf_captured = session.live_frame
        if time.monotonic() - lf_captured > LIVE_FRAME_TTL_S:
            session.live_frame = None
        elif model is not None and model.supports_vision is True:
            turn_ephemeral = [{**lf_att, "source": lf_source}]
            turn_frame_source = lf_source
        else:
            session.live_frame = None
            await _send_notice(
                websocket,
                level="info",
                code="SCREEN_SHARE_STOPPED",
                message=(
                    "Live screen/camera sharing stopped because the active model "
                    "does not have verified vision support."
                ),
                turn_id=turn_id,
            )

    session.turn_stt[turn_id] = stt_info
    first_token_recorded = False

    async def on_delta(delta: str) -> None:
        nonlocal first_token_recorded
        if turn_id != session.turn_id:
            return
        if not first_token_recorded and session.turn_timings.get("turn_start"):
            session.turn_timings["llm_first_token"] = time.monotonic()
            first_token_recorded = True
        await websocket.send_json(
            {"type": "assistant_delta", "turn_id": turn_id, "delta": delta}
        )

    async def on_spoken(chunk: str) -> None:
        if turn_id != session.turn_id or not speak_turn:
            return
        await tts_queue.put((turn_id, chunk))

    async def on_tool(ev: dict[str, object]) -> None:
        if turn_id != session.turn_id:
            return
        if ev.get("status") == "running":
            await websocket.send_json(
                {
                    "type": "status",
                    "state": "searching",
                    "detail": str(ev.get("query") or ""),
                }
            )
        elif ev.get("status") == "done":
            await websocket.send_json({"type": "status", "state": "thinking"})
        await websocket.send_json(ev)

    async def on_notice(ev: dict[str, object]) -> None:
        if turn_id != session.turn_id:
            return
        payload: dict[str, Any] = {"type": "notice", "level": "warn"}
        payload.update(ev)
        payload.setdefault("type", "notice")
        await websocket.send_json(payload)

    eager_speech_chunks = (
        resolution is None
        or websocket.app.state.tts_router.resolution_streams_audio(resolution)
    )
    try:
        result = await orchestrator.run_turn(
            repo=repo,
            conversation_id=session.conversation_id,
            enable_web_search=session.web_search,
            on_delta=on_delta,
            on_spoken_chunk=on_spoken,
            on_tool_event=on_tool,
            on_notice=on_notice,
            language=language,
            language_source=language_source,
            provider=provider,
            model=model,
            llm_registry=registry,
            voice_route=voice_route_payload,
            ephemeral_frames=turn_ephemeral or None,
            eager_speech_chunks=eager_speech_chunks,
            voice_mode=voice_mode,
        )
        if turn_id != session.turn_id:
            return

        await websocket.send_json(
            {
                "type": "assistant_done",
                "turn_id": turn_id,
                "message_id": result.message_id,
                "text": result.text,
                "language": result.language or language,
                "citations": [c.to_dict() for c in result.citations],
            }
        )

        start = session.turn_timings.get("turn_start", time.monotonic())
        timings_ms = {
            k: round((v - start) * 1000)
            for k, v in session.turn_timings.items()
            if k != "turn_start"
        }
        if stt_info.get("stt_ms") is not None:
            timings_ms["stt_ms"] = int(stt_info["stt_ms"])
        if result.usage.get("search_ms"):
            timings_ms["search_ms"] = int(result.usage["search_ms"])
        speech_audio_s = round(
            float(session.turn_speech_s.get(turn_id, 0.0))
            + float(stt_info.get("stt_audio_s") or 0.0),
            2,
        )
        pricing_known = bool(
            result.usage.get(
                "pricing_known", result.llm_provider_id is None and provider is None
            )
        )
        metrics: dict[str, Any] = {
            "type": "metrics",
            "turn_id": turn_id,
            "ms": timings_ms,
            "usage": result.usage,
            "model": result.llm_model or settings.llm_model,
            "llm_provider_id": result.llm_provider_id,
            "llm_model": result.llm_model,
            "pricing_known": pricing_known,
            "language": language,
            "language_source": language_source,
            "stt_engine": stt_info.get("stt_engine"),
            "stt_remote_rescue": bool(stt_info.get("stt_remote_rescue", False)),
            "tts_engine": resolution.engine_id if resolution is not None else None,
            "voice_mode": resolution.mode if resolution is not None else None,
            "voice_fallback_reason": (
                resolution.fallback_reason if resolution is not None else None
            ),
            "tts_uses_network": (
                resolution.uses_network if resolution is not None else False
            ),
            "voice_route": voice_route_payload,
            "ephemeral_frame_source": turn_frame_source,
            "speech_audio_seconds": speech_audio_s,
        }
        await websocket.send_json(metrics)

        if speak_turn and resolution is not None:
            await tts_queue.put((turn_id, None))
        else:
            await websocket.send_json({"type": "status", "state": "idle"})
            await websocket.send_json({"type": "audio_complete", "turn_id": turn_id})
    except asyncio.CancelledError:
        raise
    except LLMUpstreamError as exc:
        logger.error("Turn %s LLM upstream failure: %s", turn_id, exc, exc_info=True)
        await _send_error(
            websocket,
            "LLM_UPSTREAM_ERROR",
            str(exc),
            turn_id=turn_id,
        )
        await websocket.send_json({"type": "status", "state": "idle"})
        await websocket.send_json({"type": "audio_complete", "turn_id": turn_id})
    except Exception as exc:
        logger.error("Turn %s failed: %s", turn_id, exc, exc_info=True)
        await _send_error(
            websocket,
            "TURN_FAILED",
            str(exc),
            turn_id=turn_id,
        )
        await websocket.send_json({"type": "status", "state": "idle"})
        await websocket.send_json({"type": "audio_complete", "turn_id": turn_id})


async def _start_turn(
    websocket: WebSocket,
    session: _RealtimeSession,
    tts_queue: asyncio.Queue[tuple[int, str | None]],
    *,
    user_text: str,
    language: str,
    language_source: str,
    turn_started: float,
    stt_info: dict[str, Any] | None = None,
    attachments: list[dict[str, Any]] | None = None,
    ephemeral_frames: list[dict[str, Any]] | None = None,
    ephemeral_frame_source: str | None = None,
    voice_mode: bool = False,
) -> None:
    prev_turn = session.turn_id
    superseded_active = (
        (session.reply_task is not None and not session.reply_task.done())
        or session.assistant_speaking
        or not tts_queue.empty()
    )
    if prev_turn > 0 and superseded_active:
        await websocket.send_json({"type": "interrupted", "turn_id": prev_turn})
    await _cancel_reply(session)
    await _drain_queue(tts_queue)
    session.assistant_speaking = False
    session.turn_id += 1
    session.turn_changed.set()
    session.turn_changed = asyncio.Event()
    turn_id = session.turn_id
    session.turn_timings = {"turn_start": turn_started}
    # Drop route/STT bookkeeping for stale turns.
    session.turn_routes = {
        tid: entry for tid, entry in session.turn_routes.items() if tid == turn_id
    }
    session.turn_stt = {
        tid: entry for tid, entry in session.turn_stt.items() if tid == turn_id
    }
    session.turn_speech_s = {
        tid: val for tid, val in session.turn_speech_s.items() if tid == turn_id
    }

    repo = ConversationRepository(websocket.app.state.db.connection)
    if await repo.get_conversation(session.conversation_id) is None:
        await repo.create_conversation(session.conversation_id, voice_id=session.voice_id)

    session.last_language = language
    msg_id = f"msg-{uuid.uuid4().hex[:12]}"
    turn_attachments = list(attachments or [])
    await repo.add_message(
        message_id=msg_id,
        conversation_id=session.conversation_id,
        role="user",
        content=user_text,
        language=language,
        attachments=turn_attachments,
    )
    await repo.update_conversation(session.conversation_id, last_language=language)
    await websocket.send_json(
        {
            "type": "transcript",
            "turn_id": turn_id,
            "message_id": msg_id,
            "role": "user",
            "text": user_text,
            "language": language,
            "language_source": language_source,
            "attachments": turn_attachments,
        }
    )

    session.reply_task = asyncio.create_task(
        _run_assistant_turn(
            websocket,
            session,
            tts_queue,
            turn_id,
            language,
            language_source,
            stt_info or {},
            ephemeral_frames,
            ephemeral_frame_source,
            voice_mode=voice_mode,
        )
    )


async def _handle_interrupt(
    websocket: WebSocket,
    session: _RealtimeSession,
    tts_queue: asyncio.Queue[tuple[int, str | None]],
) -> None:
    prev_turn = session.turn_id
    await _cancel_stt(session)
    session.turn_id += 1
    session.turn_changed.set()
    session.turn_changed = asyncio.Event()
    session.assistant_speaking = False
    await _cancel_reply(session)
    await _drain_queue(tts_queue)
    await websocket.send_json({"type": "interrupted", "turn_id": prev_turn})
    await websocket.send_json({"type": "status", "state": "idle"})


def _remote_rescue_ready(websocket: WebSocket) -> bool:
    runtime = websocket.app.state.runtime_settings
    remote: RemoteSTTClient | None = getattr(websocket.app.state, "remote_stt_client", None)
    if remote is None or not runtime.stt_remote_rescue.enabled:
        return False
    cfg = runtime.remote_stt
    return bool(cfg.enabled and cfg.base_url.strip() and cfg.model.strip())


async def _transcribe_turn(
    websocket: WebSocket,
    session: _RealtimeSession,
    tts_queue: asyncio.Queue[tuple[int, str | None]],
    *,
    pcm16: bytes,
    turn_started: float,
) -> None:
    stt: STTService = websocket.app.state.stt
    runtime = websocket.app.state.runtime_settings
    remote: RemoteSTTClient | None = getattr(websocket.app.state, "remote_stt_client", None)
    directive = _effective_directive(websocket, session)
    explicit_language = directive if directive != "auto" else None
    rescue_enabled = _remote_rescue_ready(websocket)

    transcript: Transcript | None = None
    local_unavailable: STTUnavailableError | None = None
    stt_engine = "faster-whisper"
    rescue_used = False
    rescue_failed = False

    try:
        transcript = await stt.transcribe_pcm16(pcm16, language=explicit_language)
    except asyncio.CancelledError:
        raise
    except STTUnavailableError as exc:
        local_unavailable = exc
    except Exception as exc:  # defensive: STT implementations should raise STTUnavailableError
        logger.error("Unexpected local STT failure: %s", exc, exc_info=True)
        local_unavailable = STTUnavailableError(f"Local STT failed: {exc}")

    duration_s = 0.0
    if transcript is not None:
        duration_s = transcript.audio_seconds or round(len(pcm16) / 32000.0, 2)
    else:
        duration_s = round(len(pcm16) / 32000.0, 2)

    async def _try_remote() -> Transcript | None:
        assert remote is not None
        try:
            return await remote.transcribe_pcm16(pcm16, language=explicit_language)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Remote STT rescue failed: %s", exc)
            return None

    if local_unavailable is not None:
        if rescue_enabled:
            remote_result = await _try_remote()
            if remote_result is not None:
                transcript = remote_result
                stt_engine = "remote-openai-stt"
                rescue_used = True
            else:
                await _send_notice(
                    websocket,
                    code="STT_REMOTE_RESCUE_FAILED",
                    message="Remote STT rescue failed; local STT is unavailable.",
                )
                await _send_error(
                    websocket,
                    "STT_UNAVAILABLE",
                    str(local_unavailable),
                )
                await websocket.send_json({"type": "status", "state": "idle"})
                return
        else:
            await _send_error(
                websocket,
                "STT_UNAVAILABLE",
                str(local_unavailable),
            )
            await websocket.send_json({"type": "status", "state": "idle"})
            return
    elif transcript is not None:
        uncertain = transcript.is_empty or transcript.is_uncertain
        if (
            rescue_enabled
            and uncertain
            and duration_s >= runtime.stt_remote_rescue.min_audio_seconds
        ):
            remote_result = await _try_remote()
            if remote_result is not None:
                transcript = remote_result
                stt_engine = "remote-openai-stt"
                rescue_used = True
            else:
                rescue_failed = True
                await _send_notice(
                    websocket,
                    code="STT_REMOTE_RESCUE_FAILED",
                    message=(
                        "Remote STT rescue failed; keeping the local transcript "
                        "when available."
                    ),
                )

    if transcript is None or transcript.is_empty or (
        transcript.is_uncertain and not (rescue_failed and transcript.text.strip())
    ):
        await websocket.send_json({"type": "status", "state": "idle"})
        return

    language_resolution = resolve_language(
        directive=directive,
        stt_language=transcript.language,
        stt_probability=transcript.language_probability,
        typed=False,
        conversation_language=session.last_language,
    )
    await _start_turn(
        websocket,
        session,
        tts_queue,
        user_text=transcript.text,
        language=language_resolution.tag,
        language_source=language_resolution.source,
        turn_started=turn_started,
        stt_info={
            "stt_engine": stt_engine,
            "stt_remote_rescue": rescue_used,
            "stt_ms": round((time.monotonic() - turn_started) * 1000),
            "stt_audio_s": round(duration_s, 2),
        },
        voice_mode=True,
    )


def _start_stt_task(
    websocket: WebSocket,
    session: _RealtimeSession,
    tts_queue: asyncio.Queue[tuple[int, str | None]],
    *,
    pcm16: bytes,
    turn_started: float,
) -> None:
    async def runner() -> None:
        try:
            await _transcribe_turn(
                websocket,
                session,
                tts_queue,
                pcm16=pcm16,
                turn_started=turn_started,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - defensive task guard
            logger.error("STT task failed: %s", exc, exc_info=True)
            with contextlib.suppress(Exception):
                await _send_error(websocket, "STT_UNAVAILABLE", f"STT failed: {exc}")
                await websocket.send_json({"type": "status", "state": "idle"})
        finally:
            if session.stt_task is asyncio.current_task():
                session.stt_task = None

    session.stt_task = asyncio.create_task(runner())


async def _apply_set_config(
    websocket: WebSocket,
    session: _RealtimeSession,
    msg: dict[str, Any],
) -> dict[str, Any]:
    """Validate and apply ``set_config`` atomically; raises ValueError on bad input."""
    updates: dict[str, Any] = {}
    if msg.get("voice_id"):
        updates["voice_id"] = str(msg["voice_id"])
    if msg.get("rate") is not None:
        try:
            updates["rate"] = min(1.5, max(0.75, float(msg["rate"])))
        except (TypeError, ValueError) as exc:
            raise ValueError("rate must be a number") from exc
    if msg.get("web_search") is not None:
        updates["web_search"] = bool(msg["web_search"])
    if msg.get("speak") is not None:
        updates["speak"] = bool(msg["speak"])

    if "language_directive" in msg and msg.get("language_directive") is not None:
        normalized = normalize_language_directive(str(msg["language_directive"]))
        if normalized is None:
            raise LanguageTagError(
                "language_directive must be 'auto' or a valid BCP-47 tag"
            )
        updates["language_directive"] = normalized

    clear_llm = False
    if "llm_provider_id" in msg or "llm_model" in msg:
        raw_provider = msg.get("llm_provider_id")
        raw_model = msg.get("llm_model")
        provider_id = (
            str(raw_provider).strip() if raw_provider not in (None, "") else None
        )
        model_id = str(raw_model).strip() if raw_model not in (None, "") else None
        if (provider_id is None) != (model_id is None):
            raise ValueError(
                "llm_provider_id and llm_model must be provided together (or both null)"
            )
        if provider_id is not None and model_id is not None:
            registry = websocket.app.state.llm_registry
            provider = await registry.get_provider(provider_id)
            model = (
                await registry.get_model(provider_id, model_id)
                if provider is not None
                else None
            )
            if provider is None or not provider.enabled:
                raise ValueError(f"Provider '{provider_id}' is not available")
            if model is None or not model.enabled:
                raise ValueError(
                    f"Model '{model_id}' is not available for provider '{provider_id}'"
                )
            updates["llm_provider_id"] = provider_id
            updates["llm_model"] = model_id
        else:
            clear_llm = True
            updates["llm_provider_id"] = None
            updates["llm_model"] = None

    # Validation passed: apply to the session and persist conversation-level fields.
    for key in ("voice_id", "rate", "web_search", "speak"):
        if key in updates:
            setattr(session, key, updates[key])

    repo = ConversationRepository(websocket.app.state.db.connection)
    if await repo.get_conversation(session.conversation_id) is None:
        await repo.create_conversation(
            session.conversation_id,
            voice_id=session.voice_id,
            language_directive=(
                updates.get("language_directive") or session.language_directive
            ),
        )
    elif "voice_id" in updates:
        await repo.update_conversation(
            session.conversation_id, voice_id=session.voice_id
        )

    if "language_directive" in updates:
        session.language_directive = updates["language_directive"]
        await repo.update_conversation(
            session.conversation_id, language_directive=session.language_directive
        )
    if clear_llm:
        session.llm_provider_id = None
        session.llm_model = None
        await repo.update_conversation(session.conversation_id, clear_llm_selection=True)
    elif "llm_provider_id" in updates:
        session.llm_provider_id = updates["llm_provider_id"]
        session.llm_model = updates["llm_model"]
        await repo.update_conversation(
            session.conversation_id,
            llm_provider_id=session.llm_provider_id,
            llm_model=session.llm_model,
        )
        session.model_reset_notice_sent = False

    resolved_provider_id, resolved_model_id = await _resolve_model_state(websocket, session)
    return {
        "type": "config_updated",
        "voice_id": session.voice_id,
        "rate": session.rate,
        "web_search": session.web_search,
        "speak": session.speak,
        "language_directive": session.language_directive,
        "llm_provider_id": session.llm_provider_id,
        "llm_model": session.llm_model,
        "resolved_llm_provider_id": resolved_provider_id,
        "resolved_llm_model": resolved_model_id,
    }


async def _session_snapshot(websocket: WebSocket, session: _RealtimeSession) -> dict[str, Any]:
    resolved_provider_id, resolved_model_id = await _resolve_model_state(websocket, session)
    return {
        "type": "session_ready",
        "conversation_id": session.conversation_id,
        "voice_id": session.voice_id,
        "rate": session.rate,
        "web_search": session.web_search,
        "speak": session.speak,
        "language_directive": session.language_directive,
        "last_language": session.last_language,
        "llm_provider_id": session.llm_provider_id,
        "llm_model": session.llm_model,
        "resolved_llm_provider_id": resolved_provider_id,
        "resolved_llm_model": resolved_model_id,
    }


@router.websocket("/ws")
async def realtime_ws(websocket: WebSocket) -> None:
    settings = websocket.app.state.settings
    runtime = websocket.app.state.runtime_settings
    token = websocket.query_params.get("token") or extract_bearer_token(
        websocket.headers.get("authorization")
    )
    if not is_authorized_token(token, settings.access_token):
        await websocket.close(code=4401, reason="Unauthorized")
        return

    await websocket.accept()
    session = _RealtimeSession(
        conversation_id=f"conv-{uuid.uuid4().hex[:12]}",
        voice_id=runtime.default_voice_id,
    )
    vad = VoiceActivityDetector(
        threshold=settings.vad_threshold,
        barge_threshold=settings.vad_barge_threshold,
        silence_ms=settings.vad_silence_ms,
        silero_model_path=settings.data_dir / "models" / "silero_vad.onnx",
    )
    tts_queue: asyncio.Queue[tuple[int, str | None]] = asyncio.Queue()
    tts_task = asyncio.create_task(_tts_worker(websocket, tts_queue, session))

    try:
        while True:
            packet = await websocket.receive()
            if packet.get("type") == "websocket.disconnect":
                break

            raw_bytes = packet.get("bytes")
            if raw_bytes is not None:
                if len(raw_bytes) < 5 or raw_bytes[0] != CLIENT_AUDIO_FRAME:
                    continue
                pcm_payload = raw_bytes[5:]
                usable = len(pcm_payload) - (len(pcm_payload) % FRAME_BYTES)
                for offset in range(0, usable, FRAME_BYTES):
                    frame = pcm_payload[offset : offset + FRAME_BYTES]
                    for ev in vad.process_frame(
                        frame, assistant_speaking=session.assistant_speaking
                    ):
                        if ev.kind == "barge_in":
                            await _handle_interrupt(websocket, session, tts_queue)
                        elif ev.kind == "speech_start":
                            await _cancel_stt(session)
                            await websocket.send_json({"type": "status", "state": "listening"})
                        elif ev.kind == "speech_end":
                            turn_started = time.monotonic()
                            await _cancel_stt(session)
                            await websocket.send_json(
                                {"type": "status", "state": "transcribing"}
                            )
                            _start_stt_task(
                                websocket,
                                session,
                                tts_queue,
                                pcm16=ev.pcm16,
                                turn_started=turn_started,
                            )
                continue

            raw_text = packet.get("text")
            if raw_text is None:
                continue
            try:
                msg = json.loads(raw_text)
            except json.JSONDecodeError:
                await _send_error(websocket, "INVALID_JSON", "Invalid JSON message")
                continue

            msg_type = msg.get("type")
            if msg_type == "start_session":
                await _cancel_stt(session)
                prev_conv_id = session.conversation_id
                conv_id = str(msg.get("conversation_id") or "").strip()
                if conv_id:
                    session.conversation_id = conv_id
                cleared_live_frame = False
                if session.live_frame is not None and session.conversation_id != prev_conv_id:
                    session.live_frame = None
                    cleared_live_frame = True
                repo = ConversationRepository(websocket.app.state.db.connection)
                conv = await repo.get_conversation(session.conversation_id)
                requested_directive: str | None = None
                if msg.get("language_directive"):
                    requested_directive = normalize_language_directive(
                        str(msg["language_directive"])
                    )
                    if requested_directive is None:
                        await _send_error(
                            websocket,
                            "INVALID_LANGUAGE_TAG",
                            "language_directive must be 'auto' or a valid BCP-47 tag",
                        )
                        continue
                if conv is None:
                    conv = await repo.create_conversation(
                        session.conversation_id,
                        voice_id=session.voice_id,
                        language_directive=requested_directive or "auto",
                    )
                    if requested_directive:
                        session.language_directive = requested_directive
                else:
                    session.voice_id = str(conv.get("voice_id") or session.voice_id)
                    session.language_directive = str(
                        conv.get("language_directive") or "auto"
                    )
                    session.last_language = str(conv.get("last_language") or "")
                    session.llm_provider_id = (
                        str(conv["llm_provider_id"])
                        if conv.get("llm_provider_id")
                        else None
                    )
                    session.llm_model = (
                        str(conv["llm_model"]) if conv.get("llm_model") else None
                    )
                    session.model_reset_notice_sent = False
                    if requested_directive:
                        session.language_directive = requested_directive
                        await repo.update_conversation(
                            session.conversation_id,
                            language_directive=requested_directive,
                        )
                if cleared_live_frame:
                    await websocket.send_json({"type": "live_frame_cleared"})
                await websocket.send_json(await _session_snapshot(websocket, session))
                await _schedule_prewarm(websocket, session)
            elif msg_type == "set_config":
                had_live_frame = session.live_frame is not None
                try:
                    config_msg = await _apply_set_config(websocket, session, msg)
                except LanguageTagError as exc:
                    await _send_error(websocket, "INVALID_LANGUAGE_TAG", str(exc))
                    continue
                except ValueError as exc:
                    await _send_error(websocket, "INVALID_CONFIG", str(exc))
                    continue
                await websocket.send_json(config_msg)
                await _schedule_prewarm(websocket, session)
                if had_live_frame:
                    sel = await _resolve_active_model_selection(websocket, session)
                    if sel is None or sel.model.supports_vision is not True:
                        session.live_frame = None
                        await _send_notice(
                            websocket,
                            level="info",
                            code="SCREEN_SHARE_STOPPED",
                            message=(
                                "Live screen/camera sharing stopped because the selected model "
                                "does not have verified vision support."
                            ),
                        )
            elif msg_type == "set_live_frame":
                source = str(msg.get("source") or "screen").strip().lower()
                if source not in LIVE_FRAME_SOURCES:
                    await _send_error(
                        websocket,
                        "INVALID_ATTACHMENT",
                        "source must be 'screen' or 'camera'",
                    )
                    continue
                try:
                    frames = validate_attachments(
                        [
                            {
                                "media_type": msg.get("media_type"),
                                "data_base64": msg.get("data_base64"),
                            }
                        ]
                    )
                except AttachmentError as exc:
                    await _send_error(websocket, exc.code, exc.message)
                    continue
                sel = await _resolve_active_model_selection(websocket, session)
                if sel is None or sel.model.supports_vision is not True:
                    session.live_frame = None
                    model_label = sel.model.model_id if sel is not None else "current model"
                    await _send_error(
                        websocket,
                        "SCREEN_SHARE_UNSUPPORTED",
                        (
                            f"Live screen/camera sharing requires verified vision support. "
                            f"Probe '{model_label}' or enable Vision in Settings -> Models."
                        ),
                    )
                    continue
                session.live_frame = (source, frames[0], time.monotonic())
                await websocket.send_json(
                    {
                        "type": "live_frame_ack",
                        "source": source,
                        "size_bytes": frames[0]["size_bytes"],
                    }
                )
            elif msg_type == "clear_live_frame":
                session.live_frame = None
                await websocket.send_json({"type": "live_frame_cleared"})
            elif msg_type == "text_turn":
                text = str(msg.get("text") or "").strip()
                try:
                    attachments = validate_attachments(msg.get("attachments"))
                    ephemeral_frames, ephemeral_source = _validate_ephemeral_frames(
                        msg.get("ephemeral_frames")
                    )
                except AttachmentError as exc:
                    await _send_error(websocket, exc.code, exc.message)
                    continue
                if not text and not attachments and not ephemeral_frames:
                    continue
                if ephemeral_frames:
                    sel = await _resolve_active_model_selection(websocket, session)
                    if sel is None or sel.model.supports_vision is not True:
                        model_label = sel.model.model_id if sel is not None else "current model"
                        await _send_error(
                            websocket,
                            "SCREEN_SHARE_UNSUPPORTED",
                            (
                                f"Live screen/camera frames require verified vision support. "
                                f"Probe '{model_label}' or enable Vision in Settings -> Models."
                            ),
                        )
                        continue
                if attachments:
                    selection = await _resolve_active_model_selection(websocket, session)
                    if selection is not None and selection.model.supports_vision is False:
                        await _send_error(
                            websocket,
                            "MODEL_VISION_UNSUPPORTED",
                            (
                                f"Model '{selection.model.model_id}' does not support image "
                                "input. Select a vision-capable model or update its Vision "
                                "capability in Settings -> Models."
                            ),
                        )
                        continue
                requested_directive = None
                if "language_directive" in msg and msg.get("language_directive") is not None:
                    requested_directive = normalize_language_directive(
                        str(msg["language_directive"])
                    )
                    if requested_directive is None:
                        await _send_error(
                            websocket,
                            "INVALID_LANGUAGE_TAG",
                            "language_directive must be 'auto' or a valid BCP-47 tag",
                        )
                        continue
                await _cancel_stt(session)
                if msg.get("web_search") is not None:
                    session.web_search = bool(msg["web_search"])
                if msg.get("speak") is not None:
                    session.speak = bool(msg["speak"])
                if requested_directive is not None:
                    session.language_directive = requested_directive
                    repo = ConversationRepository(websocket.app.state.db.connection)
                    if await repo.get_conversation(session.conversation_id) is not None:
                        await repo.update_conversation(
                            session.conversation_id,
                            language_directive=requested_directive,
                        )
                language_resolution = resolve_language(
                    directive=_effective_directive(websocket, session),
                    text=text[:4000],
                    typed=True,
                    conversation_language=session.last_language,
                )
                await _start_turn(
                    websocket,
                    session,
                    tts_queue,
                    user_text=text[:4000],
                    language=language_resolution.tag,
                    language_source=language_resolution.source,
                    turn_started=time.monotonic(),
                    stt_info={"stt_engine": None, "stt_remote_rescue": False},
                    attachments=attachments,
                    ephemeral_frames=ephemeral_frames,
                    ephemeral_frame_source=ephemeral_source,
                )
            elif msg_type == "interrupt":
                await _handle_interrupt(websocket, session, tts_queue)
            elif msg_type == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        logger.debug("WebSocket client disconnected")
    finally:
        await _cancel_stt(session)
        if session.prewarm_task is not None and not session.prewarm_task.done():
            session.prewarm_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await session.prewarm_task
        tts_task.cancel()
        await _cancel_reply(session)
        with contextlib.suppress(asyncio.CancelledError):
            await tts_task
