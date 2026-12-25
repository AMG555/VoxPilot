from __future__ import annotations

import json
import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.auth import require_access_token
from app.db.repositories import ConversationRepository
from app.models.chat import (
    ConversationDetailOut,
    ConversationSummaryOut,
    CreateConversationIn,
    UpdateConversationIn,
)
from app.services.language import normalize_language_directive

router = APIRouter(
    prefix="/api/conversations",
    tags=["conversations"],
    dependencies=[Depends(require_access_token)],
)


@router.get("", response_model=list[ConversationSummaryOut])
async def list_conversations(request: Request) -> list[dict[str, Any]]:
    repo = ConversationRepository(request.app.state.db.connection)
    return await repo.list_conversations()


@router.post("", response_model=ConversationSummaryOut, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: CreateConversationIn,
    request: Request,
) -> dict[str, Any]:
    repo = ConversationRepository(request.app.state.db.connection)
    conv_id = body.id or f"conv-{uuid.uuid4().hex[:12]}"
    voice_id = body.voice_id or request.app.state.runtime_settings.default_voice_id
    return await repo.create_conversation(
        conversation_id=conv_id,
        title=body.title,
        voice_id=voice_id,
        system_prompt=body.system_prompt,
    )


@router.get("/{conversation_id}", response_model=ConversationDetailOut)
async def get_conversation(conversation_id: str, request: Request) -> dict[str, Any]:
    repo = ConversationRepository(request.app.state.db.connection)
    conv = await repo.get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Conversation not found"},
        )
    conv["messages"] = await repo.get_messages(conversation_id)
    return conv


@router.patch("/{conversation_id}", response_model=ConversationSummaryOut)
async def update_conversation(
    conversation_id: str,
    body: UpdateConversationIn,
    request: Request,
) -> dict[str, Any]:
    repo = ConversationRepository(request.app.state.db.connection)
    if await repo.get_conversation(conversation_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Conversation not found"},
        )
    directive: str | None = None
    if body.language_directive is not None:
        directive = normalize_language_directive(body.language_directive)
        if directive is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "INVALID_LANGUAGE_TAG",
                    "message": "language_directive must be 'auto' or a valid BCP-47 tag",
                },
            )

    selection_fields = body.model_fields_set & {"llm_provider_id", "llm_model"}
    clear_selection = False
    llm_provider_id: str | None = None
    llm_model: str | None = None
    if selection_fields:
        if selection_fields != {"llm_provider_id", "llm_model"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "INVALID_MODEL_SELECTION",
                    "message": "llm_provider_id and llm_model must be provided together",
                },
            )
        raw_provider = body.llm_provider_id
        raw_model = body.llm_model
        if raw_provider is None and raw_model is None:
            clear_selection = True
        elif not raw_provider or not raw_model:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "INVALID_MODEL_SELECTION",
                    "message": "llm_provider_id and llm_model must both be set or both null",
                },
            )
        else:
            registry = request.app.state.llm_registry
            provider = await registry.get_provider(raw_provider)
            model = (
                await registry.get_model(raw_provider, raw_model)
                if provider is not None
                else None
            )
            if provider is None or not provider.enabled:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={
                        "code": "INVALID_MODEL_SELECTION",
                        "message": f"Provider '{raw_provider}' is not available",
                    },
                )
            if model is None or not model.enabled:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={
                        "code": "INVALID_MODEL_SELECTION",
                        "message": (
                            f"Model '{raw_model}' is not available for provider "
                            f"'{raw_provider}'"
                        ),
                    },
                )
            llm_provider_id = raw_provider
            llm_model = raw_model

    await repo.update_conversation(
        conversation_id,
        title=body.title,
        voice_id=body.voice_id,
        language_directive=directive,
        llm_provider_id=llm_provider_id,
        llm_model=llm_model,
        clear_llm_selection=clear_selection,
        system_prompt=body.system_prompt,
    )
    updated = await repo.get_conversation(conversation_id)
    assert updated is not None
    return updated


@router.get("/{conversation_id}/export")
async def export_conversation(
    conversation_id: str,
    request: Request,
    export_format: str = Query("md", alias="format"),
    include_images: bool = Query(False),
) -> Response:
    fmt = export_format.strip().lower()
    if fmt not in {"md", "json"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_EXPORT_FORMAT",
                "message": "format must be 'md' or 'json'",
            },
        )
    repo = ConversationRepository(request.app.state.db.connection)
    conv = await repo.get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Conversation not found"},
        )
    messages = await repo.get_messages(conversation_id)
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", conversation_id).strip("-") or "chat"

    if fmt == "json":
        export_messages: list[dict[str, Any]] = []
        for msg in messages:
            entry = dict(msg)
            raw_atts = entry.get("attachments") or []
            if not include_images:
                entry["attachments"] = [
                    {
                        "id": a.get("id", ""),
                        "media_type": a.get("media_type", ""),
                        "size_bytes": a.get("size_bytes", 0),
                    }
                    for a in raw_atts
                    if isinstance(a, dict)
                ]
            export_messages.append(entry)
        payload = {"conversation": conv, "messages": export_messages}
        return Response(
            content=json.dumps(payload, indent=2, ensure_ascii=False),
            media_type="application/json; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="voxpilot-{safe_id}.json"'
            },
        )

    lines: list[str] = [f"# {conv.get('title') or 'VoxPilot conversation'}", ""]
    if conv.get("system_prompt"):
        lines.extend(["> Persona:", f"> {conv['system_prompt']}", ""])
    for msg in messages:
        role_label = "User" if msg.get("role") == "user" else "Assistant"
        lines.append(f"## {role_label}")
        for att in msg.get("attachments") or []:
            if isinstance(att, dict):
                lines.append(
                    f"[Attached image: {att.get('media_type', 'image')} "
                    f"({att.get('size_bytes', 0)} bytes)]"
                )
        content = str(msg.get("content") or "").strip()
        if content:
            lines.append(content)
        citations = msg.get("citations") or []
        if citations:
            lines.append("")
            lines.append("Sources:")
            for cit in citations:
                if isinstance(cit, dict):
                    lines.append(f"- [{cit.get('title') or cit.get('url')}]({cit.get('url')})")
        lines.append("")
    return Response(
        content="\n".join(lines).strip() + "\n",
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="voxpilot-{safe_id}.md"'
        },
    )


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: str, request: Request) -> None:
    repo = ConversationRepository(request.app.state.db.connection)
    if not await repo.delete_conversation(conversation_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Conversation not found"},
        )
