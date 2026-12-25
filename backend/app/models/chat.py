from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class CitationOut(BaseModel):
    title: str
    url: str
    domain: str
    snippet: str = ""


class AttachmentOut(BaseModel):
    id: str
    media_type: str
    data_base64: str
    size_bytes: int = 0


class MessageOut(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    spoken_text: str = ""
    language: str = "en"
    llm_provider_id: str | None = None
    llm_model: str | None = None
    voice_route: dict[str, Any] = Field(default_factory=dict)
    attachments: list[AttachmentOut] = Field(default_factory=list)
    citations: list[CitationOut] = Field(default_factory=list)
    created_at: str


class ConversationSummaryOut(BaseModel):
    id: str
    title: str
    summary: str = ""
    voice_id: str
    llm_provider_id: str | None = None
    llm_model: str | None = None
    language_directive: str = "auto"
    last_language: str = ""
    system_prompt: str = ""
    created_at: str
    updated_at: str


class ConversationDetailOut(ConversationSummaryOut):
    messages: list[MessageOut] = Field(default_factory=list)


class CreateConversationIn(BaseModel):
    id: str | None = None
    title: str = Field(default="New conversation", min_length=1, max_length=120)
    voice_id: str = Field(default="kokoro-af_heart", max_length=80)
    system_prompt: str = Field(default="", max_length=4000)


class UpdateConversationIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    voice_id: str | None = Field(default=None, max_length=80)
    language_directive: str | None = None
    llm_provider_id: str | None = None
    llm_model: str | None = None
    system_prompt: str | None = Field(default=None, max_length=4000)
