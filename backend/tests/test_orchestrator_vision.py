from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.db.database import Database
from app.db.repositories import ConversationRepository
from app.services.orchestrator import AgentOrchestrator
from app.services.search import WebSearchService

PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
PNG_BYTES = base64.b64decode(PNG_B64)


def _sse_bytes(events: list[dict[str, object]]) -> bytes:
    lines = [f"data: {json.dumps(ev)}\n\n" for ev in events]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


@pytest.mark.asyncio
async def test_orchestrator_sends_and_keeps_user_image_history(tmp_path: Path) -> None:
    captured: list[dict[str, object]] = []

    def llm_handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_bytes(
                [
                    {"choices": [{"delta": {"content": "I see one image."}}]},
                    {
                        "choices": [{"delta": {}}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 4},
                    },
                ]
            ),
        )

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation("conv-vision", title="New conversation")
        await repo.add_message(
            message_id="m-user-1",
            conversation_id="conv-vision",
            role="user",
            content="What is this?",
            attachments=[
                {
                    "id": "att-abc123def456",
                    "media_type": "image/png",
                    "data_base64": PNG_B64,
                    "size_bytes": len(PNG_BYTES),
                }
            ],
        )
        settings = Settings(
            data_dir=tmp_path,
            llm_provider="chat_completions",
            llm_base_url="https://llm.test/v1",
            llm_model="test-model",
            web_search_enabled=False,
        )
        orchestrator = AgentOrchestrator(
            settings=settings,
            search_service=WebSearchService(),
            transport=httpx.MockTransport(llm_handler),
        )
        result = await orchestrator.run_turn(
            repo=repo,
            conversation_id="conv-vision",
            enable_web_search=False,
        )
        assert result.text == "I see one image."
        first_user = captured[0]["messages"][1]  # type: ignore[index]
        assert first_user == {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is this?"},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{PNG_B64}"},
                },
            ],
        }

        # A later text-only turn still ships the earlier image with history.
        await repo.add_message(
            message_id="m-user-2",
            conversation_id="conv-vision",
            role="user",
            content="What color is it?",
        )
        await orchestrator.run_turn(
            repo=repo,
            conversation_id="conv-vision",
            enable_web_search=False,
        )
        second_messages = captured[-1]["messages"]
        assert isinstance(second_messages, list)
        assert isinstance(second_messages[1]["content"], list)
        assert second_messages[3] == {"role": "user", "content": "What color is it?"}

        saved = await repo.get_messages("conv-vision")
        assert len(saved[0]["attachments"]) == 1
        assert saved[0]["attachments"][0]["media_type"] == "image/png"
        assert saved[0]["attachments"][0]["id"] == "att-abc123def456"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_orchestrator_titles_image_only_first_turn(tmp_path: Path) -> None:
    def llm_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user = body["messages"][1]
        assert user["content"] == [
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{PNG_B64}"},
            }
        ]
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_bytes([{"choices": [{"delta": {"content": "Image noted."}}]}]),
        )

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation("conv-img-only", title="New conversation")
        await repo.add_message(
            message_id="m-user-img",
            conversation_id="conv-img-only",
            role="user",
            content="",
            attachments=[
                {
                    "id": "att-111111111111",
                    "media_type": "image/png",
                    "data_base64": PNG_B64,
                    "size_bytes": len(PNG_BYTES),
                }
            ],
        )
        settings = Settings(
            data_dir=tmp_path,
            llm_provider="chat_completions",
            llm_base_url="https://llm.test/v1",
            llm_model="test-model",
            web_search_enabled=False,
        )
        orchestrator = AgentOrchestrator(
            settings=settings,
            search_service=WebSearchService(),
            transport=httpx.MockTransport(llm_handler),
        )
        await orchestrator.run_turn(
            repo=repo,
            conversation_id="conv-img-only",
            enable_web_search=False,
        )
        conv = await repo.get_conversation("conv-img-only")
        assert conv is not None
        assert conv["title"] == "Image conversation"
    finally:
        await db.close()
