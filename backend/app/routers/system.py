from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.auth import require_access_token
from app.services.hardware import HardwareProfile

router = APIRouter(prefix="/api/system", tags=["system"])


class HealthOut(BaseModel):
    status: str
    service: str
    auth_required: bool


class RuntimeInfoOut(BaseModel):
    llm_provider: str
    llm_model: str
    web_search_enabled: bool
    search_backend: str
    default_voice_id: str
    speech_cost_per_min_usd: float = 0.0
    stt_remote_rescue_enabled: bool = False
    language_directive: str = "auto"
    voice_fallback_mode: str = "language_fallback"
    edge_tts_enabled: bool = False


@router.get("/health", response_model=HealthOut)
async def health(request: Request) -> HealthOut:
    """Unauthenticated liveness probe + access-gate hint."""
    return HealthOut(
        status="ok",
        service="voxpilot",
        auth_required=bool(request.app.state.settings.access_token),
    )


@router.get(
    "/hardware",
    dependencies=[Depends(require_access_token)],
    response_model=HardwareProfile,
)
async def get_hardware(request: Request) -> HardwareProfile:
    """Return probed compute tier, engine availability, and $0 speech cost status."""
    profile: HardwareProfile = request.app.state.hardware
    return profile


@router.get(
    "/info",
    dependencies=[Depends(require_access_token)],
    response_model=RuntimeInfoOut,
)
async def get_runtime_info(request: Request) -> RuntimeInfoOut:
    """Return non-secret LLM and search configuration for UI display."""
    cfg = request.app.state.settings
    if cfg.searxng_url:
        backend = "searxng"
    elif cfg.tavily_api_key:
        backend = "tavily"
    elif cfg.brave_search_api_key:
        backend = "brave"
    else:
        backend = "duckduckgo-html"
    runtime = request.app.state.runtime_settings
    return RuntimeInfoOut(
        llm_provider=cfg.llm_provider,
        llm_model=cfg.llm_model,
        web_search_enabled=cfg.web_search_enabled,
        search_backend=backend,
        default_voice_id=runtime.default_voice_id,
        stt_remote_rescue_enabled=runtime.stt_remote_rescue.enabled,
        language_directive=runtime.language_directive,
        voice_fallback_mode=runtime.voice_fallback_mode,
        edge_tts_enabled=runtime.edge_tts_enabled,
    )
