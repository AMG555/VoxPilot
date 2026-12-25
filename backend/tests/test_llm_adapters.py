from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.services.llm_adapters import (
    LLMAdapter,
    LLMStreamOptionsUnsupportedError,
    LLMToolsUnsupportedError,
    LLMUpstreamError,
)


def _sse(events: list[dict[str, Any]]) -> bytes:
    parts = [f"data: {json.dumps(e)}\n\n".encode() for e in events]
    parts.append(b"data: [DONE]\n\n")
    return b"".join(parts)


@pytest.mark.asyncio
async def test_openai_streaming_sse_text_tools_usage() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "m-b"}, {"id": "m-a"}]})
        body = json.loads(request.content.decode())
        assert body["stream"] is True
        assert body["stream_options"] == {"include_usage": True}
        assert body["tools"]
        payload = _sse(
            [
                {"choices": [{"delta": {"content": "Hel"}}]},
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_1",
                                        "function": {"name": "calc", "arguments": '{"x":'},
                                    }
                                ]
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {"index": 0, "function": {"arguments": " 2}"}}
                                ]
                            }
                        }
                    ]
                },
                {"usage": {"prompt_tokens": 11, "completion_tokens": 5}},
            ]
        )
        return httpx.Response(200, content=payload, headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(handler)
    adapter = LLMAdapter(
        provider_id="p",
        kind="openai_compatible",
        base_url="http://mock.test/v1",
        api_key="k",
        transport=transport,
    )
    models = await adapter.list_models()
    assert models == ["m-a", "m-b"]

    text_parts: list[str] = []
    tool_calls: dict[int, dict[str, str]] = {}
    usage: dict[str, int] = {}
    await adapter.stream_chat(
        model_id="m-a",
        messages=[{"role": "user", "content": "hi"}],
        tools=[{"type": "function", "function": {"name": "calc"}}],
        on_text=lambda t: _append(text_parts, t),
        tool_calls_out=tool_calls,
        usage_out=usage,
    )
    assert text_parts == ["Hel"]
    assert tool_calls[0]["name"] == "calc"
    assert tool_calls[0]["arguments"] == '{"x": 2}'
    assert usage == {"prompt_tokens": 11, "completion_tokens": 5}
    assert seen[-1].headers["authorization"] == "Bearer k"


async def _append(items: list[str], value: str) -> None:
    items.append(value)


@pytest.mark.asyncio
async def test_openai_buffered_and_capability_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        if body.get("stream") is False:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": "Buffered reply",
                                "tool_calls": [
                                    {
                                        "id": "c1",
                                        "function": {"name": "search", "arguments": "{}"},
                                    }
                                ],
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                },
            )
        if "tools" in body:
            return httpx.Response(
                400, json={"error": "model does not support tools"}
            )
        return httpx.Response(400, json={"error": "unknown field stream_options"})

    adapter = LLMAdapter(
        provider_id="p",
        kind="openai_compatible",
        base_url="http://mock.test/v1",
        transport=httpx.MockTransport(handler),
    )
    text: list[str] = []
    tools: dict[int, dict[str, str]] = {}
    usage: dict[str, int] = {}
    await adapter.stream_chat(
        model_id="m",
        messages=[],
        tools=None,
        on_text=lambda t: _append(text, t),
        tool_calls_out=tools,
        usage_out=usage,
        streaming=False,
    )
    assert text == ["Buffered reply"]
    assert tools[0]["name"] == "search"
    assert usage["prompt_tokens"] == 3

    with pytest.raises(LLMToolsUnsupportedError):
        await adapter.stream_chat(
            model_id="m",
            messages=[],
            tools=[{"type": "function", "function": {"name": "x"}}],
            on_text=lambda t: _append(text, t),
            tool_calls_out={},
            usage_out={},
        )

    with pytest.raises(LLMStreamOptionsUnsupportedError):
        await adapter.stream_chat(
            model_id="m",
            messages=[],
            tools=None,
            on_text=lambda t: _append(text, t),
            tool_calls_out={},
            usage_out={},
        )

    class _AuthFail:
        def __call__(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": "bad key"})

    failing = LLMAdapter(
        provider_id="p",
        kind="openai_compatible",
        base_url="http://mock.test/v1",
        api_key="wrong",
        transport=httpx.MockTransport(_AuthFail()),
    )
    result = await failing.test_connection()
    assert result["ok"] is False
    assert "401" in str(result["error"])

    class _NetworkFail:
        def __call__(self, request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down", request=request)

    net = LLMAdapter(
        provider_id="p",
        kind="openai_compatible",
        base_url="http://mock.test/v1",
        transport=httpx.MockTransport(_NetworkFail()),
    )
    with pytest.raises(LLMUpstreamError):
        await net.list_models()


@pytest.mark.asyncio
async def test_anthropic_streaming_and_buffered() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/messages"
        assert request.headers["x-api-key"] == "ak"
        assert request.headers["anthropic-version"] == "2023-06-01"
        body = json.loads(request.content.decode())
        seen.append(body)
        if not body.get("stream"):
            return httpx.Response(
                200,
                json={
                    "content": [
                        {"type": "text", "text": "Buffered"},
                        {
                            "type": "tool_use",
                            "id": "tu1",
                            "name": "lookup",
                            "input": {"q": "x"},
                        },
                    ],
                    "usage": {"input_tokens": 7, "output_tokens": 4},
                },
            )
        events = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 9}}},
            {
                "type": "content_block_start",
                "index": 1,
                "content_block": {"type": "tool_use", "id": "t2", "name": "calc"},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "Hi "},
            },
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {"type": "input_json_delta", "partial_json": '{"a":1}'},
            },
            {"type": "message_delta", "usage": {"output_tokens": 6}},
        ]
        payload = b"".join(
            f"event: x\ndata: {json.dumps(e)}\n\n".encode() for e in events
        )
        return httpx.Response(200, content=payload)

    adapter = LLMAdapter(
        provider_id="p",
        kind="anthropic",
        base_url="http://mock.test",
        api_key="ak",
        transport=httpx.MockTransport(handler),
    )
    text: list[str] = []
    tools: dict[int, dict[str, str]] = {}
    usage: dict[str, int] = {}
    await adapter.stream_chat(
        model_id="mock-large",
        messages=[
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hello"},
            {"role": "tool", "tool_call_id": "t1", "content": "result"},
        ],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "calc",
                    "description": "d",
                    "parameters": {"type": "object"},
                },
            }
        ],
        on_text=lambda t: _append(text, t),
        tool_calls_out=tools,
        usage_out=usage,
    )
    assert text == ["Hi "]
    assert tools[1]["arguments"] == '{"a":1}'
    assert usage == {"prompt_tokens": 9, "completion_tokens": 6}
    assert seen[-1]["system"] == "sys"
    assert seen[-1]["tools"][0]["input_schema"] == {"type": "object"}

    text2: list[str] = []
    tools2: dict[int, dict[str, str]] = {}
    usage2: dict[str, int] = {}
    await adapter.stream_chat(
        model_id="mock-large",
        messages=[{"role": "user", "content": "hello"}],
        tools=[{"type": "function", "function": {"name": "lookup"}}],
        on_text=lambda t: _append(text2, t),
        tool_calls_out=tools2,
        usage_out=usage2,
        streaming=False,
    )
    assert text2 == ["Buffered"]
    assert json.loads(tools2[0]["arguments"]) == {"q": "x"}
    assert usage2 == {"prompt_tokens": 7, "completion_tokens": 4}

    # Cancellation event stops streaming loop.
    cancel = asyncio.Event()
    cancel.set()
    with pytest.raises(asyncio.CancelledError):
        await adapter.stream_chat(
            model_id="mock-large",
            messages=[{"role": "user", "content": "hello"}],
            tools=None,
            on_text=lambda t: _append(text2, t),
            tool_calls_out={},
            usage_out={},
            cancel_event=cancel,
        )


@pytest.mark.asyncio
async def test_adapter_uses_shared_client_without_closing_it() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"data": [{"id": "m1"}]})

    shared = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = LLMAdapter(
        provider_id="p",
        kind="openai_compatible",
        base_url="http://mock.test/v1",
        api_key="k",
        shared_client=shared,
    )
    assert await adapter.list_models() == ["m1"]
    assert await adapter.list_models() == ["m1"]
    assert len(calls) == 2
    assert not shared.is_closed
    await shared.aclose()
