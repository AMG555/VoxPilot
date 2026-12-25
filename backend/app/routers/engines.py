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


@router.get("")
async def get_engines(request: Request) -> dict[str, Any]:
    installer: EngineInstaller = request.app.state.installer
    runtime = request.app.state.runtime_settings
    engines = installer.runtime_engine_payloads(
        edge_tts_enabled=runtime.edge_tts_enabled,
        remote_tts_enabled=runtime.remote_tts_configured(),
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


@router.post("/{engine_id}/install", status_code=status.HTTP_202_ACCEPTED)
async def install_engine(
    engine_id: str, request: Request, body: InstallRequest | None = None
) -> dict[str, Any]:
    installer: EngineInstaller = request.app.state.installer
    accept = body.accept_restricted_license if body is not None else False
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
