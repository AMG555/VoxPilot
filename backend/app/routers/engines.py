from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.auth import require_access_token
from app.services.engine_installer import EngineInstaller, InstallerError

router = APIRouter(
    prefix="/api/engines",
    tags=["engines"],
    dependencies=[Depends(require_access_token)],
)


class InstallRequest(BaseModel):
    accept_restricted_license: bool = False


class AcknowledgeRequest(BaseModel):
    accept_restricted_license: bool = False


@router.get("")
async def get_engines(request: Request) -> dict[str, Any]:
    installer: EngineInstaller = request.app.state.installer
    runtime = request.app.state.runtime_settings
    engines = installer.runtime_engine_payloads(
        edge_tts_enabled=runtime.edge_tts_enabled,
        remote_tts_enabled=runtime.remote_tts_configured(),
        restricted_acknowledged=runtime.restricted_license_acks,
    )
    return {
        "hardware_tier": request.app.state.hardware.tier,
        "tier_label": request.app.state.hardware.tier_label,
        "engines": engines,
    }


@router.get("/jobs/{job_id}")
async def get_engine_job(job_id: str, request: Request) -> dict[str, Any]:
    installer: EngineInstaller = request.app.state.installer
    job = await installer.get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ENGINE_JOB_NOT_FOUND", "message": f"Unknown job '{job_id}'"},
        )
    return job


@router.post("/jobs/{job_id}/cancel")
async def cancel_engine_job(job_id: str, request: Request) -> dict[str, Any]:
    installer: EngineInstaller = request.app.state.installer
    try:
        return await installer.cancel_job(job_id)
    except InstallerError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, **exc.extra},
        ) from exc


@router.post("/{engine_id}/acknowledge")
async def acknowledge_engine_license(
    engine_id: str,
    request: Request,
    body: AcknowledgeRequest | None = None,
) -> dict[str, Any]:
    installer: EngineInstaller = request.app.state.installer
    engines = installer.runtime_engine_payloads(
        edge_tts_enabled=request.app.state.runtime_settings.edge_tts_enabled,
        remote_tts_enabled=request.app.state.runtime_settings.remote_tts_configured(),
        restricted_acknowledged=request.app.state.runtime_settings.restricted_license_acks,
    )
    engine = next((item for item in engines if item["id"] == engine_id), None)
    if engine is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ENGINE_NOT_FOUND", "message": f"Unknown engine '{engine_id}'"},
        )
    if not (engine.get("restricted") or engine.get("requires_ack")):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "LICENSE_ACK_NOT_REQUIRED",
                "message": (
                    f"Engine '{engine_id}' does not require restricted-license "
                    "acknowledgment"
                ),
            },
        )
    if body is None or not body.accept_restricted_license:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "RESTRICTED_LICENSE_NOT_ACCEPTED",
                "message": (
                    f"Engine '{engine_id}' requires explicit acknowledgment of "
                    f"{engine['license']}"
                ),
            },
        )
    runtime = request.app.state.runtime_settings
    await runtime.acknowledge_restricted_license(engine_id)
    tts_router = getattr(request.app.state, "tts_router", None)
    if tts_router is not None:
        tts_router.configure(
            omnivoice_acknowledged=runtime.is_restricted_acknowledged("omnivoice"),
            edge_tts_enabled=runtime.edge_tts_enabled,
            remote_tts_enabled=runtime.remote_tts_configured(),
        )
    refreshed = installer.runtime_engine_payloads(
        edge_tts_enabled=runtime.edge_tts_enabled,
        remote_tts_enabled=runtime.remote_tts_configured(),
        restricted_acknowledged=runtime.restricted_license_acks,
    )
    return {"engine": next(item for item in refreshed if item["id"] == engine_id)}


@router.post("/{engine_id}/install", status_code=status.HTTP_202_ACCEPTED)
async def install_engine(
    engine_id: str, request: Request, body: InstallRequest | None = None
) -> dict[str, Any]:
    installer: EngineInstaller = request.app.state.installer
    runtime = request.app.state.runtime_settings
    accept = body.accept_restricted_license if body is not None else False
    if accept:
        engines = installer.runtime_engine_payloads(
            edge_tts_enabled=runtime.edge_tts_enabled,
            remote_tts_enabled=runtime.remote_tts_configured(),
            restricted_acknowledged=runtime.restricted_license_acks,
        )
        engine = next((item for item in engines if item["id"] == engine_id), None)
        if engine is not None and (engine.get("restricted") or engine.get("requires_ack")):
            await runtime.acknowledge_restricted_license(engine_id)
            tts_router = getattr(request.app.state, "tts_router", None)
            if tts_router is not None:
                tts_router.configure(
                    omnivoice_acknowledged=runtime.is_restricted_acknowledged("omnivoice"),
                    edge_tts_enabled=runtime.edge_tts_enabled,
                    remote_tts_enabled=runtime.remote_tts_configured(),
                )
    try:
        job_id = await installer.start_install(
            engine_id, accept_restricted_license=accept
        )
    except InstallerError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, **exc.extra},
        ) from exc
    return {"job_id": job_id}
