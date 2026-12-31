from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import Settings
from app.db.database import Database
from app.routers import conversations, engines, providers, system, tts, voices, ws
from app.routers import settings as settings_router
from app.services.engine_installer import EngineInstaller
from app.services.hardware import probe_hardware
from app.services.llm_registry import LLMRegistry
from app.services.orchestrator import AgentOrchestrator
from app.services.runtime_settings import RuntimeSettings
from app.services.search import WebSearchService
from app.services.secrets import SecretVault, SecretVaultError
from app.services.stt import STTService
from app.services.stt_remote import RemoteSTTClient
from app.services.tts.router import build_default_tts_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    probe_gpu: bool = True,
) -> FastAPI:
    """Construct the VoxPilot FastAPI application."""
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        cfg.voices_dir.mkdir(parents=True, exist_ok=True)
        models_dir = cfg.data_dir / "models"
        models_dir.mkdir(parents=True, exist_ok=True)

        db = Database(cfg.db_path)
        await db.connect()
        hw = probe_hardware(probe_gpu=probe_gpu)
        stt_device = hw.stt_device if cfg.stt_device == "auto" else cfg.stt_device
        stt_model = hw.stt_model if cfg.stt_model == "auto" else cfg.stt_model

        runtime_settings = RuntimeSettings(db.connection, cfg)
        await runtime_settings.load()
        vault = SecretVault.from_data_dir(cfg.data_dir, cfg.secret_key, db.connection)
        try:
            app.state.remote_tts_api_key = await vault.get_secret("remote_tts")
        except SecretVaultError as exc:
            logger.error("Unable to read remote TTS key: %s", exc)
            app.state.remote_tts_api_key = None
        try:
            app.state.remote_stt_api_key = await vault.get_secret("remote_stt")
        except SecretVaultError as exc:
            logger.error("Unable to read remote STT key: %s", exc)
            app.state.remote_stt_api_key = None

        llm_registry = LLMRegistry(db.connection, vault, cfg)
        await llm_registry.seed_env_default()

        app.state.settings = cfg
        app.state.db = db
        app.state.hardware = hw
        app.state.runtime_settings = runtime_settings
        app.state.secrets = vault
        app.state.llm_registry = llm_registry
        app.state.stt = STTService(model_name=stt_model, device=stt_device)
        app.state.remote_stt_client = RemoteSTTClient(
            config_getter=lambda: app.state.runtime_settings.remote_stt,
            api_key_getter=lambda: getattr(app.state, "remote_stt_api_key", None),
        )
        app.state.tts_router = build_default_tts_router(
            hardware=hw,
            voices_dir=cfg.voices_dir,
            models_dir=models_dir,
            preferred_engine=runtime_settings.tts_preferred_engine,
            fallback_mode=runtime_settings.voice_fallback_mode,
            edge_tts_enabled=runtime_settings.edge_tts_enabled,
            remote_tts_enabled=runtime_settings.remote_tts_configured(),
            omnivoice_acknowledged=runtime_settings.is_restricted_acknowledged("omnivoice"),
            omnivoice_num_step=runtime_settings.omnivoice_num_step,
            remote_tts_base_url=runtime_settings.remote_tts.base_url,
            remote_tts_model=runtime_settings.remote_tts.model,
            remote_tts_voice_map=runtime_settings.remote_tts.voice_map,
            remote_tts_api_key_getter=lambda: getattr(app.state, "remote_tts_api_key", None),
        )
        app.state.installer = EngineInstaller(
            conn=db.connection,
            models_dir=models_dir,
            hardware=hw,
        )
        search_service = WebSearchService(
            searxng_url=cfg.searxng_url,
            brave_api_key=cfg.brave_search_api_key,
            tavily_api_key=cfg.tavily_api_key,
        )
        # Ensure the LLM settings API exposes the seeded env-default selection.
        default_llm = await llm_registry.get_default_selection()
        if default_llm.provider_id is None:
            first_model = None
            for prov in await llm_registry.list_providers():
                models = await llm_registry.list_model_records(prov.id)
                if models:
                    first_model = (prov.id, models[0].model_id)
                    break
            if first_model is not None:
                await llm_registry.set_default_selection(first_model[0], first_model[1])

        app.state.search = search_service
        app.state.orchestrator = AgentOrchestrator(settings=cfg, search_service=search_service)
        app.state.preview_cache = {}
        try:
            yield
        finally:
            await app.state.tts_router.aclose()
            closer = getattr(app.state.remote_stt_client, "aclose", None)
            if closer is not None:
                await closer()
            await llm_registry.aclose()
            await db.close()

    app = FastAPI(
        title="VoxPilot API",
        version="0.2.0",
        description=(
            "Experimental self-hosted voice companion backend "
            "(chat + delayed cloned-voice replies)"
        ),
        lifespan=lifespan,
    )

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def static_cache_headers(
        request: Request, call_next: object
    ) -> Response:
        response: Response = await call_next(request)  # type: ignore[operator]
        path = request.url.path
        if path.startswith("/assets/"):
            response.headers.setdefault(
                "Cache-Control", "public, max-age=31536000, immutable"
            )
        elif path in {"/", "/index.html", "/sw.js", "/registerSW.js", "/manifest.webmanifest"}:
            response.headers.setdefault("Cache-Control", "no-cache")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    app.include_router(system.router)
    app.include_router(settings_router.router)
    app.include_router(providers.router)
    app.include_router(engines.router)
    app.include_router(voices.router)
    app.include_router(tts.router)
    app.include_router(conversations.router)
    app.include_router(ws.router)

    # Serve built frontend PWA assets when present for single-process self-hosting.
    app_root = Path(__file__).resolve()
    dist_dir = next(
        (
            base / "frontend" / "dist"
            for base in (app_root.parents[1], app_root.parents[2])
            if (base / "frontend" / "dist" / "index.html").is_file()
        ),
        None,
    )
    if dist_dir is not None:
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith("api/") or full_path == "ws":
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist_dir / full_path).resolve()
            if full_path and dist_dir.resolve() in candidate.parents and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_app()
