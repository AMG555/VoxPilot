from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.services.llm_adapters import LLMAdapter, LLMUpstreamError

PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.mark.asyncio
async def test_openai_adapter_passes_multimodal_user_blocks() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "seen"}}], "usage": {}},
        )

    adapter = LLMAdapter(
        provider_id="p",
        kind="openai_compatible",
        base_url="http://mock.test/v1",
        transport=httpx.MockTransport(handler),
    )
    messages = [
        {"role": "system", "content": "sys"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "look"},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{PNG_B64}"},
                },
            ],
        },
    ]
    await adapter.stream_chat(
        model_id="vision-model",
        messages=messages,
        tools=None,
        on_text=lambda _t: _noop(),
        tool_calls_out={},
        usage_out={},
        streaming=False,
    )
    assert seen[0]["messages"] == messages


@pytest.mark.asyncio
async def test_anthropic_adapter_converts_image_blocks_and_keeps_text_plain() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={"content": [{"type": "text", "text": "ok"}], "usage": {}},
        )

    adapter = LLMAdapter(
        provider_id="p",
        kind="anthropic",
        base_url="http://mock.test",
        api_key="ak",
        transport=httpx.MockTransport(handler),
    )
    await adapter.stream_chat(
        model_id="claude-mock",
        messages=[
            {"role": "system", "content": "sys"},
            {"role": "assistant", "content": "prior"},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "look"},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{PNG_B64}"},
                    },
                ],
            },
        ],
        tools=None,
        on_text=lambda _t: _noop(),
        tool_calls_out={},
        usage_out={},
        streaming=False,
    )
    assert seen[0]["messages"] == [
        {"role": "assistant", "content": "prior"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "look"},
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": PNG_B64,
                    },
                },
            ],
        },
    ]

    await adapter.stream_chat(
        model_id="claude-mock",
        messages=[{"role": "user", "content": "plain text"}],
        tools=None,
        on_text=lambda _t: _noop(),
        tool_calls_out={},
        usage_out={},
        streaming=False,
    )
    assert seen[1]["messages"] == [{"role": "user", "content": "plain text"}]


@pytest.mark.asyncio
async def test_anthropic_adapter_rejects_non_data_image_urls() -> None:
    adapter = LLMAdapter(
        provider_id="p",
        kind="anthropic",
        base_url="http://mock.test",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"content": []})
        ),
    )
    with pytest.raises(LLMUpstreamError, match="base64 data-URL"):
        await adapter.stream_chat(
            model_id="claude-mock",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}}
                    ],
                }
            ],
            tools=None,
            on_text=lambda _t: _noop(),
            tool_calls_out={},
            usage_out={},
            streaming=False,
        )


async def _noop() -> None:
    return None
