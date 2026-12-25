from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.db.database import Database
from app.db.repositories import ConversationRepository
from app.services.orchestrator import AgentOrchestrator
from app.services.search import SearchResult, WebSearchService


def _sse_bytes(events: list[dict[str, object]]) -> bytes:
    lines = [f"data: {json.dumps(ev)}\n\n" for ev in events]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


@pytest.mark.asyncio
async def test_orchestrator_runs_web_search_tool_and_persists_citations(tmp_path: Path) -> None:
    call_count = 0

    def llm_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        body = json.loads(request.content.decode("utf-8"))
        if call_count == 1:
            assert any(t["function"]["name"] == "web_search" for t in body["tools"])
            return httpx.Response(
                200,
                content=_sse_bytes(
                    [
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_1",
                                                "type": "function",
                                                "function": {
                                                    "name": "web_search",
                                                    "arguments": '{"query": "latest local tts"}',
                                                },
                                            }
                                        ]
                                    }
                                }
                            ]
                        }
                    ]
                ),
            )

        # Second pass after tool result.
        assert any(m.get("role") == "tool" for m in body["messages"])
        return httpx.Response(
            200,
            content=_sse_bytes(
                [
                    {"choices": [{"delta": {"content": "**Summary:** Latest local "}}]},
                    {
                        "choices": [
                            {"delta": {"content": "models run fast on CPU."}},
                        ],
                        "usage": {"prompt_tokens": 120, "completion_tokens": 25},
                    },
                ]
            ),
        )

    class _StubSearch(WebSearchService):
        async def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
            assert query == "latest local tts"
            return [
                SearchResult(
                    title="Fast Local Speech",
                    url="https://example.dev/speech",
                    domain="example.dev",
                    snippet="Models run in ~150 ms on CPU.",
                )
            ]

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation("conv-1")
        await repo.add_message(
            message_id="m-user-1",
            conversation_id="conv-1",
            role="user",
            content="What is new in local TTS?",
        )

        settings = Settings(
            data_dir=tmp_path,
            llm_provider="chat_completions",
            llm_base_url="https://llm.test/v1",
            llm_api_key="test-key",
            llm_model="test-model",
        )
        orchestrator = AgentOrchestrator(
            settings=settings,
            search_service=_StubSearch(),
            transport=httpx.MockTransport(llm_handler),
        )

        deltas: list[str] = []
        spoken: list[str] = []
        tools: list[dict[str, object]] = []

        result = await orchestrator.run_turn(
            repo=repo,
            conversation_id="conv-1",
            enable_web_search=True,
            on_delta=lambda d: deltas.append(d),
            on_spoken_chunk=lambda c: spoken.append(c),
            on_tool_event=lambda ev: tools.append(ev),
        )

        assert call_count == 2
        assert result.text == "**Summary:** Latest local models run fast on CPU."
        assert "**" not in "".join(spoken)
        assert len(result.citations) == 1
        assert result.citations[0].domain == "example.dev"
        assert any(t["status"] == "running" for t in tools)
        assert any(t["status"] == "done" for t in tools)
        assert result.usage["speech_cost_usd"] == 0.0

        saved = await repo.get_messages("conv-1")
        assert len(saved) == 2
        assert saved[1]["role"] == "assistant"
        assert len(saved[1]["citations"]) == 1
    finally:
        await db.close()
