from __future__ import annotations

import asyncio
import base64
import json
import logging
import struct
import time
import zlib
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx

logger = logging.getLogger(__name__)

TextCallback = Callable[[str], Awaitable[None]]


class LLMUpstreamError(RuntimeError):
    """Sanitized upstream failure from a configured text LLM provider."""


class LLMToolsUnsupportedError(LLMUpstreamError):
    """Provider rejected tool/function calling for this model."""


class LLMStreamOptionsUnsupportedError(LLMUpstreamError):
    """Provider rejected ``stream_options`` for this model."""


def _snippet(resp: httpx.Response, limit: int = 300) -> str:
    try:
        body = resp.text
    except Exception:
        body = ""
    body = " ".join(body.split())
    return body[:limit]


def _looks_like_tools_unsupported(status_code: int, body: str) -> bool:
    if status_code != 400:
        return False
    lowered = body.lower()
    return any(
        token in lowered
        for token in (
            "does not support tools",
            "doesn't support tools",
            "tools are not supported",
            "tool calling is not supported",
            "function calling is not supported",
            "functions are not supported",
            "unsupported parameter: tools",
            "tools not supported",
        )
    )


def _looks_like_stream_options_unsupported(status_code: int, body: str) -> bool:
    return status_code == 400 and "stream_options" in body.lower()


def _looks_like_vision_unsupported(status_code: int, body: str) -> bool:
    if status_code not in (400, 422):
        return False
    lowered = body.lower()
    return any(
        token in lowered
        for token in (
            "image",
            "vision",
            "multimodal",
            "image_url",
            "does not support image",
            "not a vision model",
            "unsupported content type",
            "expected string",
        )
    )


def _probe_red_png_base64() -> str:
    """Return a valid 32x32 solid-red RGB PNG as base64 using stdlib only."""
    width = 32
    height = 32
    raw = b"".join(b"\x00" + (b"\xff\x00\x00" * width) for _ in range(height))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw, level=6))
        + _chunk(b"IEND", b"")
    )
    return base64.b64encode(png).decode("ascii")


def _anthropic_content_blocks(blocks: list[Any]) -> list[dict[str, Any]]:
    """Convert provider-neutral OpenAI-style content blocks to Anthropic blocks."""
    converted: list[dict[str, Any]] = []
    for block in blocks:
        if not isinstance(block, dict):
            raise LLMUpstreamError("Unsupported multimodal content block")
        block_type = block.get("type")
        if block_type == "text":
            text = str(block.get("text") or "")
            if text:
                converted.append({"type": "text", "text": text})
        elif block_type == "image_url":
            image = block.get("image_url")
            url = image.get("url") if isinstance(image, dict) else None
            if (
                not isinstance(url, str)
                or not url.startswith("data:")
                or ";base64," not in url
            ):
                raise LLMUpstreamError(
                    "Only base64 data-URL images are supported for Anthropic requests"
                )
            media_type, data = url[5:].split(";base64,", 1)
            if not media_type or not data:
                raise LLMUpstreamError("Malformed image data URL")
            converted.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": data,
                    },
                }
            )
        else:
            raise LLMUpstreamError(f"Unsupported multimodal block type: {block_type}")
    return converted


class LLMAdapter:
    """Base adapter for text LLM providers (OpenAI-compatible and Anthropic)."""

    def __init__(
        self,
        *,
        provider_id: str,
        kind: str,
        base_url: str,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        shared_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.provider_id = provider_id
        self.kind = kind
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key or ""
        self._transport = transport
        self._shared_client = shared_client

    @asynccontextmanager
    async def _http_client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._shared_client is not None:
            yield self._shared_client
            return
        async with httpx.AsyncClient(
            timeout=self._timeout(), transport=self._transport
        ) as client:
            yield client

    @property
    def has_api_key(self) -> bool:
        return bool(self._api_key.strip())

    def _versioned_base(self) -> str:
        if self.base_url.endswith("/v1"):
            return self.base_url
        return f"{self.base_url}/v1"

    def _chat_url(self) -> str:
        if self.kind == "anthropic":
            return f"{self._versioned_base()}/messages"
        return f"{self._versioned_base()}/chat/completions"

    def _models_url(self) -> str:
        return f"{self._versioned_base()}/models"

    def _headers(self, *, stream: bool = False) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if stream:
            headers["Accept"] = "text/event-stream"
        if self.kind == "anthropic":
            if self._api_key:
                headers["x-api-key"] = self._api_key
            headers["anthropic-version"] = "2023-06-01"
        elif self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _timeout(self) -> httpx.Timeout:
        return httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0)

    async def list_models(self) -> list[str]:
        try:
            async with self._http_client() as client:
                resp = await client.get(self._models_url(), headers=self._headers())
        except httpx.HTTPError as exc:
            raise LLMUpstreamError(f"Provider network failure: {exc}") from exc
        if resp.status_code != 200:
            raise LLMUpstreamError(f"Provider HTTP {resp.status_code}: {_snippet(resp)}")
        try:
            data = resp.json()
        except json.JSONDecodeError as exc:
            raise LLMUpstreamError("Provider returned invalid JSON for model list") from exc
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            items = data.get("models") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return []
        models: list[str] = []
        for item in items:
            if isinstance(item, dict):
                model_id = item.get("id") or item.get("name") or item.get("model")
                if model_id:
                    models.append(str(model_id))
            elif isinstance(item, str):
                models.append(item)
        return sorted(set(models))

    async def test_connection(self) -> dict[str, Any]:
        started = time.monotonic()
        try:
            models = await self.list_models()
            return {
                "ok": True,
                "latency_ms": round((time.monotonic() - started) * 1000),
                "model_count": len(models),
                "error": None,
            }
        except LLMUpstreamError as exc:
            return {
                "ok": False,
                "latency_ms": round((time.monotonic() - started) * 1000),
                "model_count": None,
                "error": str(exc),
            }

    async def stream_chat(
        self,
        *,
        model_id: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        on_text: TextCallback,
        tool_calls_out: dict[int, dict[str, str]],
        usage_out: dict[str, int],
        stream_usage: bool = True,
        streaming: bool = True,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        if self.kind == "anthropic":
            await self._stream_anthropic(
                model_id=model_id,
                messages=messages,
                tools=tools,
                on_text=on_text,
                tool_calls_out=tool_calls_out,
                usage_out=usage_out,
                streaming=streaming,
                temperature=temperature,
                max_tokens=max_tokens,
                cancel_event=cancel_event,
            )
            return
        await self._stream_openai(
            model_id=model_id,
            messages=messages,
            tools=tools,
            on_text=on_text,
            tool_calls_out=tool_calls_out,
            usage_out=usage_out,
            stream_usage=stream_usage,
            streaming=streaming,
            temperature=temperature,
            max_tokens=max_tokens,
            cancel_event=cancel_event,
        )

    async def probe_vision(self, model_id: str) -> dict[str, Any]:
        """Send a tiny 32x32 solid-red PNG to verify image input capability."""
        started = time.monotonic()
        data_url = f"data:image/png;base64,{_probe_red_png_base64()}"
        probe_messages: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Reply with one word: dominant color."},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ]
        parts: list[str] = []

        async def collect(delta: str) -> None:
            parts.append(delta)

        try:
            await self.stream_chat(
                model_id=model_id,
                messages=probe_messages,
                tools=None,
                on_text=collect,
                tool_calls_out={},
                usage_out={},
                stream_usage=False,
                streaming=False,
                temperature=0.0,
                max_tokens=16,
            )
            preview = " ".join("".join(parts).split())[:80]
            latency_ms = round((time.monotonic() - started) * 1000)
            if not preview:
                return {
                    "ok": False,
                    "supports_vision": None,
                    "latency_ms": latency_ms,
                    "response_preview": None,
                    "error": "Model returned an empty response to the image probe",
                }
            return {
                "ok": True,
                "supports_vision": True,
                "latency_ms": latency_ms,
                "response_preview": preview,
                "error": None,
            }
        except LLMUpstreamError as exc:
            latency_ms = round((time.monotonic() - started) * 1000)
            err_text = str(exc)
            status_code = 0
            if " HTTP " in err_text:
                with_code = err_text.split(" HTTP ", 1)[1].split(":", 1)[0].strip()
                if with_code.isdigit():
                    status_code = int(with_code)
            if _looks_like_vision_unsupported(status_code, err_text):
                return {
                    "ok": False,
                    "supports_vision": False,
                    "latency_ms": latency_ms,
                    "response_preview": None,
                    "error": err_text[:240],
                }
            return {
                "ok": False,
                "supports_vision": None,
                "latency_ms": latency_ms,
                "response_preview": None,
                "error": err_text[:240],
            }

    @staticmethod
    def _raise_for_response(
        resp: httpx.Response, *, tools_enabled: bool, kind: str = "openai_compatible"
    ) -> None:
        if resp.status_code < 400:
            return
        body = _snippet(resp)
        if tools_enabled and _looks_like_tools_unsupported(resp.status_code, body):
            raise LLMToolsUnsupportedError(
                f"Provider HTTP {resp.status_code}: model does not support tools"
            )
        if _looks_like_stream_options_unsupported(resp.status_code, body):
            raise LLMStreamOptionsUnsupportedError(
                f"Provider HTTP {resp.status_code}: stream_options unsupported"
            )
        label = "Anthropic" if kind == "anthropic" else "LLM"
        raise LLMUpstreamError(f"{label} HTTP {resp.status_code}: {body}")

    async def _stream_openai(
        self,
        *,
        model_id: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        on_text: TextCallback,
        tool_calls_out: dict[int, dict[str, str]],
        usage_out: dict[str, int],
        stream_usage: bool,
        streaming: bool,
        temperature: float,
        max_tokens: int,
        cancel_event: asyncio.Event | None,
    ) -> None:
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": streaming,
        }
        if streaming and stream_usage:
            payload["stream_options"] = {"include_usage": True}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        try:
            async with self._http_client() as client:
                if not streaming:
                    resp = await client.post(
                        self._chat_url(), headers=self._headers(), json=payload
                    )
                    self._raise_for_response(resp, tools_enabled=bool(tools), kind=self.kind)
                    data = resp.json()
                    choice = (data.get("choices") or [{}])[0]
                    message = choice.get("message") or {}
                    if message.get("content"):
                        await on_text(str(message["content"]))
                    for idx, tc in enumerate(message.get("tool_calls") or []):
                        fn = tc.get("function") or {}
                        tool_calls_out[idx] = {
                            "id": str(tc.get("id") or f"call_{idx}"),
                            "name": str(fn.get("name") or ""),
                            "arguments": str(fn.get("arguments") or ""),
                        }
                    usage = data.get("usage") or {}
                    if usage:
                        usage_out["prompt_tokens"] = int(usage.get("prompt_tokens") or 0)
                        usage_out["completion_tokens"] = int(
                            usage.get("completion_tokens") or 0
                        )
                    return

                async with client.stream(
                    "POST", self._chat_url(), headers=self._headers(stream=True), json=payload
                ) as resp:
                    if resp.status_code >= 400:
                        await resp.aread()
                        self._raise_for_response(resp, tools_enabled=bool(tools), kind=self.kind)
                    async for line in resp.aiter_lines():
                        if cancel_event is not None and cancel_event.is_set():
                            raise asyncio.CancelledError
                        if not line or not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw or raw == "[DONE]":
                            continue
                        try:
                            parsed = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(parsed.get("usage"), dict):
                            u = parsed["usage"]
                            usage_out["prompt_tokens"] = int(
                                u.get("prompt_tokens") or 0
                            )
                            usage_out["completion_tokens"] = int(
                                u.get("completion_tokens") or 0
                            )
                        for choice in parsed.get("choices") or []:
                            delta = choice.get("delta") or {}
                            if delta.get("content"):
                                await on_text(str(delta["content"]))
                            for tc in delta.get("tool_calls") or []:
                                idx = int(tc.get("index", 0))
                                entry = tool_calls_out.setdefault(
                                    idx,
                                    {
                                        "id": tc.get("id") or f"call_{idx}",
                                        "name": "",
                                        "arguments": "",
                                    },
                                )
                                if tc.get("id"):
                                    entry["id"] = str(tc["id"])
                                fn = tc.get("function") or {}
                                if fn.get("name"):
                                    entry["name"] += str(fn["name"])
                                if fn.get("arguments"):
                                    entry["arguments"] += str(fn["arguments"])
        except LLMUpstreamError:
            raise
        except httpx.HTTPError as exc:
            raise LLMUpstreamError(f"LLM network failure: {exc}") from exc

    async def _stream_anthropic(
        self,
        *,
        model_id: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        on_text: TextCallback,
        tool_calls_out: dict[int, dict[str, str]],
        usage_out: dict[str, int],
        streaming: bool,
        temperature: float,
        max_tokens: int,
        cancel_event: asyncio.Event | None,
    ) -> None:
        system_parts: list[str] = []
        chat_msgs: list[dict[str, Any]] = []
        for item in messages:
            role = item.get("role")
            if role == "system":
                content = str(item.get("content") or "")
                if content:
                    system_parts.append(content)
            elif role in {"user", "assistant"}:
                content_raw = item.get("content")
                if isinstance(content_raw, list):
                    converted = _anthropic_content_blocks(content_raw)
                    if converted:
                        chat_msgs.append({"role": role, "content": converted})
                elif content_raw:
                    chat_msgs.append({"role": role, "content": str(content_raw)})
            elif role == "tool":
                # Anthropic tool_result content block.
                chat_msgs.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": str(item.get("tool_call_id") or ""),
                                "content": str(item.get("content") or ""),
                            }
                        ],
                    }
                )

        payload: dict[str, Any] = {
            "model": model_id,
            "system": "\n\n".join(system_parts),
            "messages": chat_msgs,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": streaming,
        }
        if tools:
            payload["tools"] = [
                {
                    "name": t["function"]["name"],
                    "description": t["function"].get("description", ""),
                    "input_schema": t["function"].get(
                        "parameters", {"type": "object", "properties": {}}
                    ),
                }
                for t in tools
            ]

        try:
            async with self._http_client() as client:
                if not streaming:
                    resp = await client.post(
                        self._chat_url(), headers=self._headers(), json=payload
                    )
                    self._raise_for_response(resp, tools_enabled=bool(tools), kind=self.kind)
                    data = resp.json()
                    for block in data.get("content") or []:
                        if block.get("type") == "text" and block.get("text"):
                            await on_text(str(block["text"]))
                        elif block.get("type") == "tool_use":
                            idx = len(tool_calls_out)
                            tool_calls_out[idx] = {
                                "id": str(block.get("id") or f"call_{idx}"),
                                "name": str(block.get("name") or ""),
                                "arguments": json.dumps(block.get("input") or {}),
                            }
                    usage = data.get("usage") or {}
                    usage_out["prompt_tokens"] = int(usage.get("input_tokens") or 0)
                    usage_out["completion_tokens"] = int(usage.get("output_tokens") or 0)
                    return

                async with client.stream(
                    "POST", self._chat_url(), headers=self._headers(stream=True), json=payload
                ) as resp:
                    if resp.status_code >= 400:
                        await resp.aread()
                        self._raise_for_response(resp, tools_enabled=bool(tools), kind=self.kind)
                    async for line in resp.aiter_lines():
                        if cancel_event is not None and cancel_event.is_set():
                            raise asyncio.CancelledError
                        if not line or not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw or raw == "[DONE]":
                            continue
                        try:
                            parsed = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        ev_type = parsed.get("type")
                        if ev_type == "message_start":
                            usage = (parsed.get("message") or {}).get("usage") or {}
                            usage_out["prompt_tokens"] = int(
                                usage.get("input_tokens") or 0
                            )
                        elif ev_type == "content_block_start":
                            block = parsed.get("content_block") or {}
                            if block.get("type") == "tool_use":
                                idx = int(parsed.get("index", 0))
                                tool_calls_out[idx] = {
                                    "id": str(block.get("id") or f"call_{idx}"),
                                    "name": str(block.get("name") or ""),
                                    "arguments": "",
                                }
                        elif ev_type == "content_block_delta":
                            delta = parsed.get("delta") or {}
                            if delta.get("type") == "text_delta" and delta.get("text"):
                                await on_text(str(delta["text"]))
                            elif delta.get("type") == "input_json_delta":
                                idx = int(parsed.get("index", 0))
                                if idx in tool_calls_out:
                                    tool_calls_out[idx]["arguments"] += str(
                                        delta.get("partial_json") or ""
                                    )
                        elif ev_type == "message_delta":
                            usage = parsed.get("usage") or {}
                            usage_out["completion_tokens"] = int(
                                usage.get("output_tokens") or 0
                            )
        except LLMUpstreamError:
            raise
        except httpx.HTTPError as exc:
            raise LLMUpstreamError(f"Anthropic network failure: {exc}") from exc


def build_adapter(
    *,
    provider_id: str,
    kind: str,
    base_url: str,
    api_key: str | None,
    transport: httpx.AsyncBaseTransport | None = None,
    shared_client: httpx.AsyncClient | None = None,
) -> LLMAdapter:
    return LLMAdapter(
        provider_id=provider_id,
        kind=kind,
        base_url=base_url,
        api_key=api_key,
        transport=transport,
        shared_client=shared_client,
    )
