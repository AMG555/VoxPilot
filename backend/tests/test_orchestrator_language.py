from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.db.database import Database
from app.db.repositories import ConversationRepository
from app.services.orchestrator import AgentOrchestrator
from app.services.search import WebSearchService


def _sse_bytes(content: str) -> bytes:
    events = [
        {"choices": [{"delta": {"content": content}}]},
        {
            "choices": [{"delta": {}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 3},
        },
    ]
    lines = [f"data: {json.dumps(ev)}\n\n" for ev in events]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


@pytest.mark.asyncio
async def test_orchestrator_reinforces_non_default_language_on_latest_user(
    tmp_path: Path,
) -> None:
    captured: list[dict[str, object]] = []

    def llm_handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_bytes("आपका नाम अर्जुन है।"),
        )

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation("conv-lang")
        await repo.add_message(
            message_id="u1",
            conversation_id="conv-lang",
            role="user",
            content="Hello, my name is Arjun.",
        )
        await repo.add_message(
            message_id="a1",
            conversation_id="conv-lang",
            role="assistant",
            content="Hi Arjun!",
        )
        await repo.add_message(
            message_id="u2",
            conversation_id="conv-lang",
            role="user",
            content="What is my name?",
        )
        orchestrator = AgentOrchestrator(
            settings=Settings(
                data_dir=tmp_path,
                llm_provider="chat_completions",
                llm_base_url="https://llm.test/v1",
                llm_api_key="test-key",
                llm_model="test-model",
                web_search_enabled=False,
            ),
            search_service=WebSearchService(),
            transport=httpx.MockTransport(llm_handler),
        )
        await orchestrator.run_turn(
            repo=repo,
            conversation_id="conv-lang",
            enable_web_search=False,
            language="hi-IN",
            language_source="conversation",
        )
        messages = captured[0]["messages"]
        assert isinstance(messages, list)
        latest_user = messages[-1]
        assert latest_user["role"] == "user"
        assert latest_user["content"].startswith("What is my name?")
        assert "Hindi (hi-IN)" in latest_user["content"]
        assert "reply only in" in latest_user["content"].lower()
        # Earlier messages are not rewritten.
        assert messages[1] == {"role": "user", "content": "Hello, my name is Arjun."}
        # Persisted history keeps the clean transcript.
        stored = await repo.get_messages("conv-lang")
        user_turns = [m for m in stored if m["role"] == "user"]
        assert [m["content"] for m in user_turns] == [
            "Hello, my name is Arjun.",
            "What is my name?",
        ]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_orchestrator_voice_mode_adds_concise_plain_text_directives(
    tmp_path: Path,
) -> None:
    captured: list[dict[str, object]] = []

    def llm_handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_bytes("Sure, I will keep it short."),
        )

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation("conv-voice")
        await repo.add_message(
            message_id="u1",
            conversation_id="conv-voice",
            role="user",
            content="Tell me about monsoon packing.",
        )
        orchestrator = AgentOrchestrator(
            settings=Settings(
                data_dir=tmp_path,
                llm_provider="chat_completions",
                llm_base_url="https://llm.test/v1",
                llm_api_key="test-key",
                llm_model="test-model",
                web_search_enabled=False,
            ),
            search_service=WebSearchService(),
            transport=httpx.MockTransport(llm_handler),
        )
        await orchestrator.run_turn(
            repo=repo,
            conversation_id="conv-voice",
            enable_web_search=False,
            language="en-US",
            language_source="default",
            voice_mode=True,
        )
        messages = captured[0]["messages"]
        assert isinstance(messages, list)
        system = messages[0]["content"]
        assert isinstance(system, str)
        assert "Live voice call" in system
        assert "no Markdown" in system
        latest_user = messages[-1]
        assert latest_user["role"] == "user"
        assert latest_user["content"].startswith("Tell me about monsoon packing.")
        assert "Live voice call" in latest_user["content"]
        assert "two short plain-text sentences" in latest_user["content"]
        stored = await repo.get_messages("conv-voice")
        assert [m["content"] for m in stored if m["role"] == "user"] == [
            "Tell me about monsoon packing."
        ]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_orchestrator_voice_mode_natural_spoken_style_applies_to_language(
    tmp_path: Path,
) -> None:
    captured: list[dict[str, object]] = []

    def llm_handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_bytes("ശരി, അങ്ങനെ ചെയ്യാം."),
        )

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation("conv-natural")
        await repo.add_message(
            message_id="u1",
            conversation_id="conv-natural",
            role="user",
            content="നമുക്ക് എങ്ങനെ പോകാം?",
        )
        orchestrator = AgentOrchestrator(
            settings=Settings(
                data_dir=tmp_path,
                llm_provider="chat_completions",
                llm_base_url="https://llm.test/v1",
                llm_api_key="test-key",
                llm_model="test-model",
                web_search_enabled=False,
            ),
            search_service=WebSearchService(),
            transport=httpx.MockTransport(llm_handler),
        )
        await orchestrator.run_turn(
            repo=repo,
            conversation_id="conv-natural",
            enable_web_search=False,
            language="ml-IN",
            language_source="stt",
            voice_mode=True,
        )
        messages = captured[0]["messages"]
        assert isinstance(messages, list)
        system = messages[0]["content"]
        assert isinstance(system, str)
        assert "Talk like a real, warm native speaker" in system
        assert "never like a textbook" in system
        assert "native script" in system
        assert "numbers, prices, dates, times, and units as words" in system
        assert "conversational Malayalam" in system
        latest_user = messages[-1]
        assert latest_user["role"] == "user"
        assert "real native speaker talking naturally" in latest_user["content"]
        assert "conversational Malayalam" in latest_user["content"]
        stored = await repo.get_messages("conv-natural")
        assert [m["content"] for m in stored if m["role"] == "user"] == [
            "നമുക്ക് എങ്ങനെ പോകാം?"
        ]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_orchestrator_skips_reminder_for_default_english(tmp_path: Path) -> None:
    captured: list[dict[str, object]] = []

    def llm_handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_bytes("Your name is Arjun."),
        )

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation("conv-default")
        await repo.add_message(
            message_id="u1",
            conversation_id="conv-default",
            role="user",
            content="What is my name?",
        )
        orchestrator = AgentOrchestrator(
            settings=Settings(
                data_dir=tmp_path,
                llm_provider="chat_completions",
                llm_base_url="https://llm.test/v1",
                llm_api_key="test-key",
                llm_model="test-model",
                web_search_enabled=False,
            ),
            search_service=WebSearchService(),
            transport=httpx.MockTransport(llm_handler),
        )
        await orchestrator.run_turn(
            repo=repo,
            conversation_id="conv-default",
            enable_web_search=False,
            language="en-US",
            language_source="default",
        )
        messages = captured[0]["messages"]
        assert isinstance(messages, list)
        assert messages[-1] == {"role": "user", "content": "What is my name?"}
        assert "English (en-US)" in messages[0]["content"]
    finally:
        await db.close()
