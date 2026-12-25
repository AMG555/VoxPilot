from __future__ import annotations

import base64
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import Database
from app.db.repositories import ConversationRepository
from app.main import create_app
from app.services.llm_adapters import LLMAdapter, LLMUpstreamError
from app.services.orchestrator import COMPACT_THRESHOLD, AgentOrchestrator, OrchestratorResult
from app.services.search import WebSearchService
from app.services.tts.base import AudioChunk, SpeakerCacheManager, TTSEngine
from app.services.tts.router import TTSEngineRouter

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
PNG_B64 = base64.b64encode(PNG_BYTES).decode("ascii")


def _sse_bytes(events: list[dict[str, object]]) -> bytes:
    lines = [f"data: {json.dumps(ev)}\n\n" for ev in events]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


async def _noop(_text: str) -> None:
    return None


class _StubTTSEngine(TTSEngine):
    engine_id = "kokoro"
    supports_cloning = False

    def is_available(self) -> bool:
        return True

    async def synthesize_stream(
        self,
        text: str,
        *,
        voice_id: str,
        profile=None,
        rate: float = 1.0,
        language: str | None = None,
    ):
        yield AudioChunk(pcm16=b"\x01\x00" * 480, sample_rate=24000)


class _StubOrchestrator:
    def __init__(self) -> None:
        self.last_kwargs: dict[str, Any] = {}
        self._turns = 0

    async def run_turn(
        self,
        *,
        repo: ConversationRepository,
        conversation_id: str,
        enable_web_search: bool,
        on_delta,
        on_spoken_chunk,
        on_tool_event,
        language: str = "en-US",
        **kwargs: Any,
    ) -> OrchestratorResult:
        self.last_kwargs = {
            "conversation_id": conversation_id,
            "enable_web_search": enable_web_search,
            "language": language,
            **kwargs,
        }
        await on_delta("Screen noted.")
        self._turns += 1
        saved = await repo.add_message(
            message_id=f"msg-s2-{self._turns}",
            conversation_id=conversation_id,
            role="assistant",
            content="Screen noted.",
            spoken_text="Screen noted.",
            language=language,
            citations=[],
        )
        return OrchestratorResult(
            message_id=saved["id"],
            text="Screen noted.",
            spoken_text="Screen noted.",
            citations=[],
            usage={
                "prompt_tokens": 12,
                "completion_tokens": 3,
                "speech_cost_usd": 0.0,
                "pricing_known": True,
                "search_ms": 0,
            },
            llm_provider_id="p-vis",
            llm_model="m-vis",
            language=language,
        )


def _collect_until_audio_complete(ws, max_messages: int = 30) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for _ in range(max_messages):
        msg = ws.receive()
        if "bytes" in msg and msg["bytes"] is not None:
            continue
        if "text" in msg and msg["text"] is not None:
            data = json.loads(msg["text"])
            events.append(data)
            if data.get("type") == "audio_complete":
                break
    return events


@pytest.mark.asyncio
async def test_anthropic_error_label_uses_kind_not_url_path() -> None:
    adapter = LLMAdapter(
        provider_id="anth",
        kind="anthropic",
        base_url="https://api.example.com",
        api_key="k",
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(500, text="boom")
        ),
    )
    with pytest.raises(LLMUpstreamError, match="^Anthropic HTTP 500"):
        await adapter.stream_chat(
            model_id="claude-mock",
            messages=[{"role": "user", "content": "hi"}],
            tools=None,
            on_text=_noop,
            tool_calls_out={},
            usage_out={},
            streaming=False,
        )


@pytest.mark.asyncio
async def test_probe_vision_outcomes() -> None:
    # 1. Success -> supports_vision=True
    ok_adapter = LLMAdapter(
        provider_id="p",
        kind="openai_compatible",
        base_url="http://mock.test/v1",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={"choices": [{"message": {"content": "Red"}}]},
            )
        ),
    )
    res_ok = await ok_adapter.probe_vision("vis-1")
    assert res_ok["ok"] is True
    assert res_ok["supports_vision"] is True
    assert res_ok["response_preview"] == "Red"

    # 2. 400 vision unsupported -> supports_vision=False
    no_vis_adapter = LLMAdapter(
        provider_id="p",
        kind="openai_compatible",
        base_url="http://mock.test/v1",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                400,
                json={"error": {"message": "This model does not support image input"}},
            )
        ),
    )
    res_no = await no_vis_adapter.probe_vision("txt-1")
    assert res_no["ok"] is False
    assert res_no["supports_vision"] is False

    # 3. 500 transient error -> supports_vision=None (indeterminate)
    err_adapter = LLMAdapter(
        provider_id="p",
        kind="openai_compatible",
        base_url="http://mock.test/v1",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(500, text="server error")
        ),
    )
    res_err = await err_adapter.probe_vision("err-1")
    assert res_err["ok"] is False
    assert res_err["supports_vision"] is None
    assert res_err["error"]


def test_probe_vision_endpoint_persists_capability(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        if body["model"] == "vis-yes":
            return httpx.Response(200, json={"choices": [{"message": {"content": "Red"}}]})
        if body["model"] == "vis-no":
            return httpx.Response(400, text="image_url is not supported for this model")
        return httpx.Response(503, text="upstream down")

    with TestClient(app) as client:
        app.state.llm_registry.transport = httpx.MockTransport(handler)
        prov = client.post(
            "/api/providers",
            json={"name": "Probe", "base_url": "http://mock.test/v1"},
        ).json()
        pid = prov["id"]
        for mid in ("vis-yes", "vis-no", "vis-err"):
            client.post(f"/api/providers/{pid}/models", json={"model_id": mid})

        r_yes = client.post(f"/api/providers/{pid}/models/vis-yes/probe-vision")
        assert r_yes.status_code == 200
        assert r_yes.json()["supports_vision"] is True
        assert r_yes.json()["persisted"] is True

        r_no = client.post(f"/api/providers/{pid}/models/vis-no/probe-vision")
        assert r_no.status_code == 200
        assert r_no.json()["supports_vision"] is False
        assert r_no.json()["persisted"] is True

        r_err = client.post(f"/api/providers/{pid}/models/vis-err/probe-vision")
        assert r_err.status_code == 200
        assert r_err.json()["ok"] is False
        assert r_err.json()["persisted"] is False
        assert r_err.json()["supports_vision"] is None

        models = {
            m["model_id"]: m for m in client.get("/api/models").json()["models"]
        }
        assert models["vis-yes"]["supports_vision"] is True
        assert models["vis-no"]["supports_vision"] is False
        assert models["vis-err"]["supports_vision"] is None

        r_404 = client.post(f"/api/providers/{pid}/models/missing/probe-vision")
        assert r_404.status_code == 404


@pytest.mark.asyncio
async def test_v3_database_migrates_to_v4_with_system_prompt(tmp_path: Path) -> None:
    db_path = tmp_path / "voxpilot.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
            voice_id TEXT NOT NULL DEFAULT 'kokoro-af_heart',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            llm_provider_id TEXT, llm_model TEXT,
            language_directive TEXT NOT NULL DEFAULT 'auto',
            last_language TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE messages (
            id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
            content TEXT NOT NULL, spoken_text TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT 'en', created_at TEXT NOT NULL,
            llm_provider_id TEXT, llm_model TEXT,
            voice_route_json TEXT NOT NULL DEFAULT '{}',
            attachments_json TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE llm_models (
            provider_id TEXT NOT NULL, model_id TEXT NOT NULL,
            display_name TEXT NOT NULL, context_window INTEGER,
            supports_tools INTEGER, supports_vision INTEGER,
            supports_streaming INTEGER NOT NULL DEFAULT 1,
            supports_stream_usage INTEGER NOT NULL DEFAULT 1,
            input_cost_per_1m REAL, output_cost_per_1m REAL,
            source TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, discovered_at TEXT,
            PRIMARY KEY(provider_id, model_id)
        );
        INSERT INTO conversations (id, title, created_at, updated_at)
            VALUES ('conv-v3', 'Legacy V3', '2026-01-01', '2026-01-01');
        PRAGMA user_version = 3;
        """
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    await db.connect()
    try:
        async with db.connection.execute("PRAGMA user_version;") as cur:
            row = await cur.fetchone()
        assert row is not None and int(row[0]) == 4
        repo = ConversationRepository(db.connection)
        conv = await repo.get_conversation("conv-v3")
        assert conv is not None
        assert conv["system_prompt"] == ""
        await repo.update_conversation("conv-v3", system_prompt="Be a concise tutor.")
        conv2 = await repo.get_conversation("conv-v3")
        assert conv2 is not None and conv2["system_prompt"] == "Be a concise tutor."
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_orchestrator_windows_old_images_injects_persona_and_ephemeral_frames(
    tmp_path: Path,
) -> None:
    captured: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        captured.append(json.loads(req.content.decode("utf-8")))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_bytes([{"choices": [{"delta": {"content": "Got it."}}]}]),
        )

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation(
            "conv-win", title="Chat", system_prompt="Answer like a pirate."
        )
        await repo.add_message(
            message_id="u1",
            conversation_id="conv-win",
            role="user",
            content="First shot",
            attachments=[
                {"id": "att-1", "media_type": "image/png", "data_base64": PNG_B64, "size_bytes": 32}
            ],
        )
        await repo.add_message(
            message_id="a1", conversation_id="conv-win", role="assistant", content="Saw first"
        )
        await repo.add_message(
            message_id="u2",
            conversation_id="conv-win",
            role="user",
            content="Second shot",
            attachments=[
                {"id": "att-2", "media_type": "image/png", "data_base64": PNG_B64, "size_bytes": 32}
            ],
        )
        await repo.add_message(
            message_id="a2", conversation_id="conv-win", role="assistant", content="Saw second"
        )
        await repo.add_message(
            message_id="u3", conversation_id="conv-win", role="user", content="Look at screen"
        )

        orch = AgentOrchestrator(
            settings=Settings(
                data_dir=tmp_path,
                llm_base_url="http://mock.test/v1",
                web_search_enabled=False,
            ),
            search_service=WebSearchService(),
            transport=httpx.MockTransport(handler),
        )
        await orch.run_turn(
            repo=repo,
            conversation_id="conv-win",
            enable_web_search=False,
            ephemeral_frames=[
                {"media_type": "image/png", "data_base64": PNG_B64, "source": "screen"}
            ],
        )
        msgs = captured[0]["messages"]
        assert "Answer like a pirate." in msgs[0]["content"]
        # Oldest image message (u1) omits base64 image data.
        assert isinstance(msgs[1]["content"], str)
        assert "omitted" in msgs[1]["content"].lower()
        # Most recent stored image message (u2) keeps image_url.
        assert isinstance(msgs[3]["content"], list)
        assert any(part.get("type") == "image_url" for part in msgs[3]["content"])
        # Latest user turn (u3) receives ephemeral screen frame.
        assert isinstance(msgs[5]["content"], list)
        assert any(part.get("type") == "image_url" for part in msgs[5]["content"])

        # Ephemeral frame was NEVER persisted in SQLite.
        stored = await repo.get_messages("conv-win")
        u3 = next(m for m in stored if m["id"] == "u3")
        assert u3["attachments"] == []
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_orchestrator_compacts_long_history_into_summary(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        calls.append(body)
        if not body.get("stream", True):
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "- User builds VoxPilot"}}]},
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_bytes([{"choices": [{"delta": {"content": "Reply ok."}}]}]),
        )

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        repo = ConversationRepository(db.connection)
        await repo.create_conversation("conv-compact", title="Long chat")
        for i in range(COMPACT_THRESHOLD):
            role = "user" if i % 2 == 0 else "assistant"
            await repo.add_message(
                message_id=f"m-{i}",
                conversation_id="conv-compact",
                role=role,
                content=f"Turn {i} about VoxPilot voice assistant",
            )
        orch = AgentOrchestrator(
            settings=Settings(
                data_dir=tmp_path,
                llm_base_url="http://mock.test/v1",
                web_search_enabled=False,
            ),
            search_service=WebSearchService(),
            transport=httpx.MockTransport(handler),
        )
        await orch.run_turn(
            repo=repo,
            conversation_id="conv-compact",
            enable_web_search=False,
        )
        conv = await repo.get_conversation("conv-compact")
        assert conv is not None
        assert "VoxPilot" in conv["summary"]
    finally:
        await db.close()


def test_ws_live_frame_strict_gating_and_auto_stop_on_model_switch(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, access_token="tok-s2")
    app = create_app(settings=settings, probe_gpu=False)
    stub = _StubOrchestrator()

    with TestClient(app) as client:
        app.state.orchestrator = stub
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": _StubTTSEngine()},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )
        headers = {"Authorization": "Bearer tok-s2"}
        prov = client.post(
            "/api/providers",
            headers=headers,
            json={"name": "P", "base_url": "http://mock.test/v1"},
        ).json()
        pid = prov["id"]
        client.post(
            f"/api/providers/{pid}/models",
            headers=headers,
            json={"model_id": "m-unknown", "supports_vision": None},
        )
        client.post(
            f"/api/providers/{pid}/models",
            headers=headers,
            json={"model_id": "m-novis", "supports_vision": False},
        )
        client.post(
            f"/api/providers/{pid}/models",
            headers=headers,
            json={"model_id": "m-vis", "supports_vision": True},
        )
        client.post(
            "/api/conversations",
            headers=headers,
            json={"id": "conv-screen", "title": "Screen", "voice_id": "kokoro-af_heart"},
        )

        with client.websocket_connect("/ws?token=tok-s2") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-screen"}))
            json.loads(ws.receive_text())

            # Select unknown vision model -> live screen share MUST be rejected.
            ws.send_text(
                json.dumps({"type": "set_config", "llm_provider_id": pid, "llm_model": "m-unknown"})
            )
            json.loads(ws.receive_text())
            ws.send_text(
                json.dumps(
                    {
                        "type": "set_live_frame",
                        "source": "screen",
                        "media_type": "image/png",
                        "data_base64": PNG_B64,
                    }
                )
            )
            err = json.loads(ws.receive_text())
            assert err["type"] == "error"
            assert err["code"] == "SCREEN_SHARE_UNSUPPORTED"

            # Select verified vision model -> live frame accepted & ephemeral.
            ws.send_text(
                json.dumps({"type": "set_config", "llm_provider_id": pid, "llm_model": "m-vis"})
            )
            json.loads(ws.receive_text())
            ws.send_text(
                json.dumps(
                    {
                        "type": "set_live_frame",
                        "source": "screen",
                        "media_type": "image/png",
                        "data_base64": PNG_B64,
                    }
                )
            )
            ack = json.loads(ws.receive_text())
            assert ack["type"] == "live_frame_ack"
            assert ack["source"] == "screen"

            # Turn with ephemeral frame passes it to orchestrator, not DB.
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "Explain this screen",
                        "web_search": False,
                        "speak": False,
                        "ephemeral_frames": [
                            {"source": "screen", "media_type": "image/png", "data_base64": PNG_B64}
                        ],
                    }
                )
            )
            events = _collect_until_audio_complete(ws)
            metrics = next(e for e in events if e.get("type") == "metrics")
            assert metrics["ephemeral_frame_source"] == "screen"
            assert len(stub.last_kwargs.get("ephemeral_frames", [])) == 1

            # Switching to non-vision model stops live frame and emits SCREEN_SHARE_STOPPED.
            ws.send_text(
                json.dumps({"type": "set_config", "llm_provider_id": pid, "llm_model": "m-novis"})
            )
            msgs = [json.loads(ws.receive_text()), json.loads(ws.receive_text())]
            assert any(m.get("code") == "SCREEN_SHARE_STOPPED" for m in msgs)

        detail = client.get("/api/conversations/conv-screen", headers=headers).json()
        user_msg = next(m for m in detail["messages"] if m["role"] == "user")
        assert user_msg["attachments"] == []


def test_conversation_export_md_and_json(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        client.post(
            "/api/conversations",
            json={
                "id": "conv-exp",
                "title": "Demo Chat",
                "voice_id": "kokoro-af_heart",
                "system_prompt": "Be brief.",
            },
        )
        # Seed message with attachment via repository.
        import asyncio

        async def seed() -> None:
            repo = ConversationRepository(app.state.db.connection)
            await repo.add_message(
                message_id="m1",
                conversation_id="conv-exp",
                role="user",
                content="Inspect this",
                attachments=[
                    {
                        "id": "att-x",
                        "media_type": "image/png",
                        "data_base64": PNG_B64,
                        "size_bytes": len(PNG_BYTES),
                    }
                ],
            )
            await repo.add_message(
                message_id="m2",
                conversation_id="conv-exp",
                role="assistant",
                content="Looks clean.",
            )

        asyncio.run(seed())

        md = client.get("/api/conversations/conv-exp/export?format=md")
        assert md.status_code == 200
        assert "attachment;" in md.headers["content-disposition"]
        assert "Demo Chat" in md.text
        assert "Inspect this" in md.text
        assert "Attached image: image/png" in md.text
        assert PNG_B64 not in md.text

        js = client.get("/api/conversations/conv-exp/export?format=json")
        assert js.status_code == 200
        payload = js.json()
        assert payload["conversation"]["system_prompt"] == "Be brief."
        assert PNG_B64 not in js.text

        bad = client.get("/api/conversations/conv-exp/export?format=xml")
        assert bad.status_code == 422

        missing = client.get("/api/conversations/nope/export?format=md")
        assert missing.status_code == 404
