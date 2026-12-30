from __future__ import annotations

import asyncio
import inspect
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import Settings
from app.db.repositories import ConversationRepository
from app.services.language import DEFAULT_LANGUAGE, normalize_language_tag, prompt_directive
from app.services.llm_adapters import (
    LLMAdapter,
    LLMStreamOptionsUnsupportedError,
    LLMToolsUnsupportedError,
    LLMUpstreamError,
    build_adapter,
)
from app.services.llm_registry import LLMRegistry, ModelRecord, ProviderRecord
from app.services.search import SearchResult, SSRFBlockedError, WebSearchService
from app.services.text_normalizer import SpeechTextNormalizer, normalize_for_speech
from app.services.tts.base import FIRST_CHUNK_MIN_CHARS, split_speakable_chunks

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 4
COMPACT_THRESHOLD = 24
KEEP_RECENT_TURNS = 8

BASE_SYSTEM_PROMPT = (
    "You are VoxPilot, a helpful, concise, accurate AI voice and chat assistant. "
    "You can answer directly, use web_search when current or verifiable external facts help, "
    "inspect user-attached images when present, "
    "and format written answers cleanly with Markdown. When speaking aloud, keep phrasing natural "
    "and direct without reading raw URLs. Reply in the user's language."
)

VOICE_MODE_SYSTEM_DIRECTIVE = (
    "Live voice call: the user hears your reply spoken aloud. Talk like a real, warm native "
    "speaker chatting on a phone call, natural and human, never like a textbook, written essay, "
    "or literal translation. Use everyday spoken words, natural contractions where the language "
    "has them, and only light discourse particles or idioms where native speakers would use them; "
    "never overdo slang or caricature. Use terms and loanwords the way people in that language "
    "and region actually say them instead of translating English word-for-word, and mirror the "
    "caller's dialect and formality (for example tu/vous, du/Sie, tú/usted, casual or polite "
    "Japanese, आप/तुम) rather than switching register; default to friendly-polite forms unless "
    "the caller is casual. Write the whole reply in the language's native script when it has one, "
    "including common English loanwords written in that script, with no Latin letters unless the "
    "caller mixes Latin script. Write numbers, prices, dates, times, and units as words the way "
    "you would say them aloud (for example 'four thousand rupees', not '4000'). Keep replies "
    "conversational and short: at most two short sentences, plain text only, with no Markdown, "
    "bullet lists, numbered lists, or headings unless the user explicitly asks for a list or "
    "detailed explanation."
)

VOICE_MODE_USER_REMINDER = (
    "Live voice call: answer in at most two short plain-text sentences without Markdown or lists "
    "unless the user explicitly asks for more. Sound like a real native speaker talking naturally "
    "on a phone call, with everyday spoken wording, not formal/textbook or translated phrasing; "
    "keep the caller's dialect, register, and native script, and write numbers as words."
)

SUMMARY_SYSTEM_PROMPT = (
    "Update the compact user memory in <= 5 short bullet facts covering user goals, "
    "preferences, and key context from this conversation. Plain text under 80 words."
)

CHAT_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the live web for recent information, facts, docs, or news.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Focused web search query"},
                    "max_results": {"type": "integer", "default": 5},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_page",
            "description": "Read clean text content from a public HTTP(S) search result URL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Public HTTP or HTTPS URL"}
                },
                "required": ["url"],
            },
        },
    },
]

__all__ = [
    "AgentOrchestrator",
    "CHAT_TOOL_SCHEMAS",
    "Citation",
    "OrchestratorResult",
    "LLMUpstreamError",
]


def _history_message(
    item: dict[str, Any],
    *,
    include_stored_images: bool = True,
    ephemeral_frames: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build an LLM history message, windowing older images and adding ephemeral frames."""
    role = str(item["role"])
    content = str(item.get("content") or "")
    if role == "user":
        attachments = item.get("attachments") or []
        has_stored = isinstance(attachments, list) and bool(attachments)
        has_ephemeral = bool(ephemeral_frames)

        if has_stored and not include_stored_images and not has_ephemeral:
            placeholder = "[Earlier image omitted to save tokens]"
            merged = f"{content}\n{placeholder}".strip() if content else placeholder
            return {"role": role, "content": merged}

        if (has_stored and include_stored_images) or has_ephemeral:
            parts: list[dict[str, Any]] = []
            text_out = content
            if has_stored and not include_stored_images:
                placeholder = "[Earlier image omitted to save tokens]"
                text_out = f"{text_out}\n{placeholder}".strip() if text_out else placeholder
            if text_out:
                parts.append({"type": "text", "text": text_out})
            if has_stored and include_stored_images:
                for attachment in attachments:
                    if not isinstance(attachment, dict):
                        logger.warning("Skipping malformed stored attachment")
                        continue
                    media_type = str(attachment.get("media_type") or "")
                    data_base64 = str(attachment.get("data_base64") or "")
                    if not media_type or not data_base64:
                        logger.warning("Skipping stored attachment without media data")
                        continue
                    parts.append(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{media_type};base64,{data_base64}",
                            },
                        }
                    )
            if has_ephemeral and ephemeral_frames:
                for frame in ephemeral_frames:
                    media_type = str(frame.get("media_type") or "")
                    data_base64 = str(frame.get("data_base64") or "")
                    if not media_type or not data_base64:
                        continue
                    parts.append(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{media_type};base64,{data_base64}",
                            },
                        }
                    )
            if parts:
                return {"role": role, "content": parts}
    return {"role": role, "content": content}


def _build_history_messages(
    history: list[dict[str, Any]],
    *,
    ephemeral_frames: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    recent = [
        item for item in history[-COMPACT_THRESHOLD:] if item["role"] in {"user", "assistant"}
    ]
    last_stored_image_idx = -1
    last_user_idx = -1
    for idx, item in enumerate(recent):
        if item["role"] == "user":
            last_user_idx = idx
            atts = item.get("attachments") or []
            if isinstance(atts, list) and atts:
                last_stored_image_idx = idx
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(recent):
        out.append(
            _history_message(
                item,
                include_stored_images=(idx == last_stored_image_idx),
                ephemeral_frames=(
                    ephemeral_frames if (idx == last_user_idx and ephemeral_frames) else None
                ),
            )
        )
    return out


def _append_latest_user_note(messages: list[dict[str, Any]], note: str) -> None:
    """Append an in-flight instruction to the latest user message.

    Some OpenAI-compatible models follow the newest user message far more
    reliably than a system instruction, especially when earlier history is in
    another language or style. The stored conversation message stays untouched.
    """
    for index in range(len(messages) - 1, 0, -1):
        message = messages[index]
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, list):
            messages[index] = {
                **message,
                "content": [*content, {"type": "text", "text": note}],
            }
        elif isinstance(content, str):
            merged = f"{content}\n\n{note}" if content else note
            messages[index] = {**message, "content": merged}
        return


@dataclass(slots=True)
class Citation:
    title: str
    url: str
    domain: str
    snippet: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "title": self.title,
            "url": self.url,
            "domain": self.domain,
            "snippet": self.snippet,
        }


@dataclass(slots=True)
class OrchestratorResult:
    message_id: str
    text: str
    spoken_text: str
    citations: list[Citation] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    llm_provider_id: str | None = None
    llm_model: str | None = None
    language: str = "en-US"


Callback = Callable[[Any], Awaitable[None] | None]


async def _emit(cb: Callback | None, payload: Any) -> None:
    if cb is None:
        return
    res = cb(payload)
    if inspect.isawaitable(res):
        await res


class AgentOrchestrator:
    """Streaming LLM + tool-calling + dual markdown/speech pipeline."""

    def __init__(
        self,
        *,
        settings: Settings,
        search_service: WebSearchService,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._search = search_service
        self._transport = transport

    def _legacy_adapter(self) -> LLMAdapter:
        kind = "anthropic" if self._settings.llm_provider == "anthropic" else "openai_compatible"
        return build_adapter(
            provider_id="env-default",
            kind=kind,
            base_url=self._settings.llm_base_url,
            api_key=self._settings.llm_api_key,
            transport=self._transport,
        )

    async def run_turn(
        self,
        *,
        repo: ConversationRepository,
        conversation_id: str,
        enable_web_search: bool = True,
        on_delta: Callback | None = None,
        on_spoken_chunk: Callback | None = None,
        on_tool_event: Callback | None = None,
        on_notice: Callback | None = None,
        language: str = "en-US",
        language_source: str = "default",
        provider: ProviderRecord | None = None,
        model: ModelRecord | None = None,
        llm_registry: LLMRegistry | None = None,
        voice_route: dict[str, Any] | None = None,
        ephemeral_frames: list[dict[str, Any]] | None = None,
        cancel_event: asyncio.Event | None = None,
        eager_speech_chunks: bool = True,
        voice_mode: bool = False,
    ) -> OrchestratorResult:
        conv = await repo.get_conversation(conversation_id)
        if conv is None:
            conv = await repo.create_conversation(conversation_id)
        history = await repo.get_messages(conversation_id)

        adapter: LLMAdapter
        if provider is not None and model is not None and llm_registry is not None:
            adapter = await llm_registry.adapter_for(provider)
            provider_id: str | None = provider.id
            model_id = model.model_id
            supports_streaming = model.supports_streaming
            supports_stream_usage = model.supports_stream_usage
            supports_tools_known: bool | None = model.supports_tools
            if model.input_cost_per_1m is not None and model.output_cost_per_1m is not None:
                pricing_known = True
                input_cost = float(model.input_cost_per_1m)
                output_cost = float(model.output_cost_per_1m)
            else:
                pricing_known = False
                input_cost = 0.0
                output_cost = 0.0
        else:
            adapter = self._legacy_adapter()
            provider_id = None
            model_id = self._settings.llm_model
            supports_streaming = True
            supports_stream_usage = True
            supports_tools_known = None
            pricing_known = True
            input_cost = float(self._settings.llm_input_cost_per_1m)
            output_cost = float(self._settings.llm_output_cost_per_1m)

        system_content = BASE_SYSTEM_PROMPT
        custom_persona = str(conv.get("system_prompt") or "").strip()
        if custom_persona:
            system_content += f"\n\nPersona instructions:\n{custom_persona}"
        system_content += "\n\n" + prompt_directive(language, language_source)
        if voice_mode:
            system_content += "\n\n" + VOICE_MODE_SYSTEM_DIRECTIVE
        if conv.get("summary"):
            system_content += f"\n\nConversation memory:\n{conv['summary']}"

        messages: list[dict[str, Any]] = [{"role": "system", "content": system_content}]
        messages.extend(
            _build_history_messages(history, ephemeral_frames=ephemeral_frames)
        )
        reminders: list[str] = []
        if not (
            str(language_source) in {"default", "auto"}
            and normalize_language_tag(language) == DEFAULT_LANGUAGE
        ):
            reminders.append(f"Language requirement: {prompt_directive(language, language_source)}")
        if voice_mode:
            reminders.append(VOICE_MODE_USER_REMINDER)
        if reminders:
            _append_latest_user_note(messages, "[" + " ".join(reminders) + "]")

        citations_by_url: dict[str, Citation] = {}
        total_prompt_tokens = 0
        total_completion_tokens = 0
        search_ms = 0
        normalizer = SpeechTextNormalizer()
        speech_buffer = ""
        first_chunk_emitted = False
        final_text = ""

        tools_enabled = enable_web_search and self._settings.web_search_enabled
        if supports_tools_known is False:
            tools_enabled = False
        stream_usage = supports_stream_usage

        async def persist_capability(field_name: str, value: bool) -> None:
            nonlocal model
            if model is None or llm_registry is None:
                return
            try:
                await llm_registry.set_model_fields(
                    model.provider_id, model.model_id, **{field_name: value}
                )
            except Exception as exc:  # pragma: no cover - defensive persistence guard
                logger.warning(
                    "Failed to persist capability %s=%s for %s: %s",
                    field_name,
                    value,
                    model.model_id,
                    exc,
                )
            if field_name == "supports_tools":
                model.supports_tools = value
            elif field_name == "supports_stream_usage":
                model.supports_stream_usage = value

        for _round in range(MAX_TOOL_ROUNDS):
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError
            text_parts: list[str] = []
            tool_calls_acc: dict[int, dict[str, str]] = {}
            usage_round: dict[str, int] = {}
            tools_for_call: list[dict[str, Any]] | None = (
                CHAT_TOOL_SCHEMAS if tools_enabled else None
            )
            tools_retry_used = False
            stream_opts_retry_used = False

            while True:
                text_parts.clear()
                tool_calls_acc.clear()
                usage_round.clear()
                emitted_text = False

                async def handle_text_delta(
                    delta: str,
                    round_parts: list[str] = text_parts,
                ) -> None:
                    nonlocal speech_buffer, first_chunk_emitted, emitted_text
                    emitted_text = True
                    round_parts.append(delta)
                    await _emit(on_delta, delta)
                    spoken_delta = normalizer.feed(delta)
                    if spoken_delta:
                        speech_buffer += spoken_delta
                        while True:
                            if eager_speech_chunks:
                                chunk, speech_buffer = split_speakable_chunks(
                                    speech_buffer,
                                    earliest=not first_chunk_emitted,
                                )
                            else:
                                # Non-streaming engines pay a full synthesis pass per
                                # chunk; wait for a complete sentence instead of
                                # cutting an eager 4-36 char fragment.
                                chunk, speech_buffer = split_speakable_chunks(
                                    speech_buffer,
                                    earliest=False,
                                    min_chars=FIRST_CHUNK_MIN_CHARS,
                                )
                            if not chunk:
                                break
                            first_chunk_emitted = True
                            await _emit(on_spoken_chunk, chunk)

                try:
                    await adapter.stream_chat(
                        model_id=model_id,
                        messages=messages,
                        tools=tools_for_call,
                        on_text=handle_text_delta,
                        tool_calls_out=tool_calls_acc,
                        usage_out=usage_round,
                        stream_usage=stream_usage,
                        streaming=supports_streaming,
                        temperature=self._settings.llm_temperature,
                        max_tokens=self._settings.llm_max_tokens,
                        cancel_event=cancel_event,
                    )
                    break
                except LLMStreamOptionsUnsupportedError:
                    if stream_usage and not stream_opts_retry_used:
                        stream_opts_retry_used = True
                        stream_usage = False
                        await persist_capability("supports_stream_usage", False)
                        logger.info(
                            "Retrying model %s without stream_options after 400", model_id
                        )
                        continue
                    raise
                except LLMToolsUnsupportedError:
                    if tools_for_call and not tools_retry_used and not emitted_text:
                        tools_retry_used = True
                        tools_for_call = None
                        tools_enabled = False
                        await persist_capability("supports_tools", False)
                        await _emit(
                            on_notice,
                            {
                                "type": "notice",
                                "level": "warn",
                                "code": "MODEL_TOOLS_UNSUPPORTED",
                                "message": (
                                    "This model does not support tool calling; "
                                    "retrying the turn without web tools."
                                ),
                            },
                        )
                        logger.info(
                            "Retrying model %s without tools after unsupported error", model_id
                        )
                        continue
                    raise

            total_prompt_tokens += int(usage_round.get("prompt_tokens", 0))
            total_completion_tokens += int(usage_round.get("completion_tokens", 0))
            round_text = "".join(text_parts)

            if not tool_calls_acc:
                final_text = round_text
                break

            ordered_calls = [tool_calls_acc[idx] for idx in sorted(tool_calls_acc)]
            messages.append(
                {
                    "role": "assistant",
                    "content": round_text or None,
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {"name": tc["name"], "arguments": tc["arguments"]},
                        }
                        for tc in ordered_calls
                    ],
                }
            )

            for tc in ordered_calls:
                tool_started = time.monotonic()
                tool_output = await self._execute_tool(
                    name=tc["name"],
                    raw_args=tc["arguments"],
                    citations_by_url=citations_by_url,
                    on_tool_event=on_tool_event,
                )
                search_ms += round((time.monotonic() - tool_started) * 1000)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": tool_output,
                    }
                )

        # Flush remaining spoken text.
        speech_buffer += normalizer.flush()
        if speech_buffer.strip():
            await _emit(on_spoken_chunk, speech_buffer.strip())

        clean_final = final_text.strip()
        spoken_final = normalize_for_speech(clean_final)
        citations = list(citations_by_url.values())

        if pricing_known:
            llm_cost: float | None = round(
                (total_prompt_tokens / 1_000_000.0) * input_cost
                + (total_completion_tokens / 1_000_000.0) * output_cost,
                6,
            )
        else:
            llm_cost = None
        usage = {
            "prompt_tokens": total_prompt_tokens,
            "completion_tokens": total_completion_tokens,
            "llm_cost_usd": llm_cost,
            "speech_cost_usd": 0.0,
            "pricing_known": pricing_known,
            "search_ms": search_ms,
        }

        if (
            len(history) >= COMPACT_THRESHOLD
            and (not conv.get("summary") or len(history) % KEEP_RECENT_TURNS == 0)
            and not (cancel_event is not None and cancel_event.is_set())
        ):
            await self._maybe_compact_memory(
                adapter=adapter,
                model_id=model_id,
                repo=repo,
                conversation_id=conversation_id,
                history=history,
                existing_summary=str(conv.get("summary") or ""),
                cancel_event=cancel_event,
            )

        msg_id = f"msg-{uuid.uuid4().hex[:12]}"
        await repo.add_message(
            message_id=msg_id,
            conversation_id=conversation_id,
            role="assistant",
            content=clean_final,
            spoken_text=spoken_final,
            language=language,
            citations=[c.to_dict() for c in citations],
            llm_provider_id=provider_id,
            llm_model=model_id,
            voice_route=voice_route,
        )

        # Auto-title first exchange cleanly.
        if len(history) <= 1 and conv.get("title") == "New conversation" and history:
            first_user = str(history[0]["content"]).strip()
            if first_user:
                await repo.update_conversation(
                    conversation_id,
                    title=first_user[:52] + ("..." if len(first_user) > 52 else ""),
                )
            elif history[0].get("attachments"):
                await repo.update_conversation(conversation_id, title="Image conversation")

        return OrchestratorResult(
            message_id=msg_id,
            text=clean_final,
            spoken_text=spoken_final,
            citations=citations,
            usage=usage,
            llm_provider_id=provider_id,
            llm_model=model_id,
            language=language,
        )

    async def _maybe_compact_memory(
        self,
        *,
        adapter: LLMAdapter,
        model_id: str,
        repo: ConversationRepository,
        conversation_id: str,
        history: list[dict[str, Any]],
        existing_summary: str,
        cancel_event: asyncio.Event | None,
    ) -> None:
        older = history[:-KEEP_RECENT_TURNS]
        if not older:
            return
        lines: list[str] = []
        for item in older:
            if item.get("role") in {"user", "assistant"}:
                text = " ".join(str(item.get("content") or "").split())[:240]
                if text:
                    lines.append(f"{item['role']}: {text}")
        transcript = "\n".join(lines)[:6000]
        if not transcript:
            return
        user_body = (
            f"Existing memory:\n{existing_summary}\n\nTurns to fold in:\n{transcript}"
            if existing_summary
            else f"Turns to summarize:\n{transcript}"
        )
        parts: list[str] = []

        async def collect(delta: str) -> None:
            parts.append(delta)

        try:
            await adapter.stream_chat(
                model_id=model_id,
                messages=[
                    {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
                    {"role": "user", "content": user_body},
                ],
                tools=None,
                on_text=collect,
                tool_calls_out={},
                usage_out={},
                stream_usage=False,
                streaming=False,
                temperature=0.2,
                max_tokens=160,
                cancel_event=cancel_event,
            )
            summary = "".join(parts).strip()
            if summary:
                await repo.update_conversation(conversation_id, summary=summary)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Memory compaction skipped for %s: %s", conversation_id, exc)

    async def _execute_tool(
        self,
        *,
        name: str,
        raw_args: str,
        citations_by_url: dict[str, Citation],
        on_tool_event: Callback | None,
    ) -> str:
        try:
            args = json.loads(raw_args) if raw_args.strip() else {}
        except json.JSONDecodeError:
            args = {}

        if name == "web_search":
            query = str(args.get("query") or "").strip()
            max_results = int(args.get("max_results") or 5)
            await _emit(
                on_tool_event,
                {"type": "tool_event", "tool": "web_search", "query": query, "status": "running"},
            )
            try:
                results: list[SearchResult] = await self._search.search(query, max_results)
                for res in results:
                    citations_by_url[res.url] = Citation(
                        title=res.title, url=res.url, domain=res.domain, snippet=res.snippet
                    )
                await _emit(
                    on_tool_event,
                    {
                        "type": "tool_event",
                        "tool": "web_search",
                        "query": query,
                        "status": "done",
                        "results": [r.to_dict() for r in results],
                    },
                )
                return json.dumps([r.to_dict() for r in results])
            except Exception as exc:
                logger.warning("web_search failed (%s): %s", query, exc)
                await _emit(
                    on_tool_event,
                    {
                        "type": "tool_event",
                        "tool": "web_search",
                        "query": query,
                        "status": "error",
                        "error": str(exc),
                    },
                )
                return json.dumps({"error": str(exc)})

        if name == "fetch_page":
            target_url = str(args.get("url") or "").strip()
            await _emit(
                on_tool_event,
                {
                    "type": "tool_event",
                    "tool": "fetch_page",
                    "query": target_url,
                    "status": "running",
                },
            )
            try:
                content = await self._search.fetch_page(target_url)
                await _emit(
                    on_tool_event,
                    {
                        "type": "tool_event",
                        "tool": "fetch_page",
                        "query": target_url,
                        "status": "done",
                    },
                )
                return content
            except (SSRFBlockedError, Exception) as exc:
                await _emit(
                    on_tool_event,
                    {
                        "type": "tool_event",
                        "tool": "fetch_page",
                        "query": target_url,
                        "status": "error",
                        "error": str(exc),
                    },
                )
                return json.dumps({"error": str(exc)})

        return json.dumps({"error": f"Unknown tool: {name}"})
