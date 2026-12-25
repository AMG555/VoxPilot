from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth import require_access_token
from app.models.llm import (
    DefaultSelectionIn,
    ModelCreate,
    ModelOut,
    ModelUpdate,
    ProviderCreate,
    ProviderOut,
    ProviderUpdate,
    Selection,
    VisionProbeResult,
)
from app.services.llm_registry import LLMRegistry, ProviderError

router = APIRouter(
    prefix="/api",
    tags=["providers"],
    dependencies=[Depends(require_access_token)],
)


def _registry(request: Request) -> LLMRegistry:
    return cast(LLMRegistry, request.app.state.llm_registry)


def _http_error(exc: ProviderError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
    )


@router.get("/providers")
async def list_providers(request: Request) -> dict[str, Any]:
    registry = _registry(request)
    providers = [
        await registry.provider_out(p) for p in await registry.list_providers()
    ]
    return {"providers": [p.model_dump() for p in providers]}


@router.post("/providers", response_model=ProviderOut, status_code=status.HTTP_201_CREATED)
async def create_provider(body: ProviderCreate, request: Request) -> ProviderOut:
    registry = _registry(request)
    try:
        return await registry.create_provider(body)
    except ProviderError as exc:
        raise _http_error(exc) from exc


@router.patch("/providers/{provider_id}", response_model=ProviderOut)
async def update_provider(
    provider_id: str, body: ProviderUpdate, request: Request
) -> ProviderOut:
    registry = _registry(request)
    data = body.model_dump(exclude_unset=True)
    try:
        return await registry.update_provider(provider_id, data)
    except ProviderError as exc:
        raise _http_error(exc) from exc


@router.delete("/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(provider_id: str, request: Request) -> None:
    registry = _registry(request)
    try:
        await registry.delete_provider(provider_id)
    except ProviderError as exc:
        raise _http_error(exc) from exc


@router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: str, request: Request) -> dict[str, Any]:
    registry = _registry(request)
    try:
        return await registry.test_provider(provider_id)
    except ProviderError as exc:
        raise _http_error(exc) from exc


@router.post("/providers/{provider_id}/models/refresh")
async def refresh_provider_models(provider_id: str, request: Request) -> dict[str, Any]:
    registry = _registry(request)
    try:
        models = await registry.refresh_models(provider_id)
    except ProviderError as exc:
        raise _http_error(exc) from exc
    return {"models": [m.model_dump() for m in models]}


@router.post(
    "/providers/{provider_id}/models",
    response_model=ModelOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_manual_model(
    provider_id: str, body: ModelCreate, request: Request
) -> ModelOut:
    registry = _registry(request)
    try:
        return await registry.add_manual_model(provider_id, body)
    except ProviderError as exc:
        raise _http_error(exc) from exc


@router.post(
    "/providers/{provider_id}/models/{model_id:path}/probe-vision",
    response_model=VisionProbeResult,
)
async def probe_model_vision(
    provider_id: str, model_id: str, request: Request
) -> dict[str, Any]:
    registry = _registry(request)
    try:
        return await registry.probe_model_vision(provider_id, model_id)
    except ProviderError as exc:
        raise _http_error(exc) from exc


@router.patch("/providers/{provider_id}/models/{model_id:path}", response_model=ModelOut)
async def update_model(
    provider_id: str, model_id: str, body: ModelUpdate, request: Request
) -> ModelOut:
    registry = _registry(request)
    data = body.model_dump(exclude_unset=True)
    try:
        return await registry.update_model(provider_id, model_id, data)
    except ProviderError as exc:
        raise _http_error(exc) from exc


@router.get("/models")
async def get_models(request: Request) -> dict[str, Any]:
    registry = _registry(request)
    default = await registry.get_default_selection()
    models = await registry.list_models_out()
    return {
        "default": default.model_dump(),
        "models": [m.model_dump() for m in models],
    }


@router.put("/settings/llm")
async def set_default_model(body: DefaultSelectionIn, request: Request) -> dict[str, Any]:
    registry = _registry(request)
    try:
        await registry.set_default_selection(body.provider_id, body.model_id)
    except ProviderError as exc:
        raise _http_error(exc) from exc
    selection = Selection(provider_id=body.provider_id, model_id=body.model_id)
    return {"default": selection.model_dump()}
