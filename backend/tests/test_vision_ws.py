from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.orchestrator import Citation, OrchestratorResult
from app.services.tts.base import AudioChunk, SpeakerCacheManager, TTSEngine
from app.services.tts.router import TTSEngineRouter

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
PNG_B64 = base64.b64encode(PNG_BYTES).decode("ascii")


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
        repo,
        conversation_id: str,
        enable_web_search: bool,
        on_delta,
        on_spoken_chunk,
        on_tool_event,
        language: str = "en-US",
        **kwargs: Any,
    ) -> OrchestratorResult:
        self.last_kwargs = {"language": language, "conversation_id": conversation_id, **kwargs}
        await on_delta("Image noted.")
        self._turns += 1
        saved = await repo.add_message(
            message_id=f"msg-a-{self._turns}",
            conversation_id=conversation_id,
            role="assistant",
            content="Image noted.",
            spoken_text="Image noted.",
            language=language,
            citations=[],
        )
        return OrchestratorResult(
            message_id=saved["id"],
            text="Image noted.",
            spoken_text="Image noted.",
            citations=[
                Citation(
                    title="Example",
                    url="https://example.com",
                    domain="example.com",
                    snippet="Snippet",
                )
            ],
            usage={
                "prompt_tokens": 10,
                "completion_tokens": 4,
                "speech_cost_usd": 0.0,
                "pricing_known": True,
            },
            llm_provider_id="test-provider",
            llm_model="test-model",
            language=language,
        )


def _collect_turn(
    ws, max_messages: int = 30
) -> tuple[list[str], list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    for _ in range(max_messages):
        msg = ws.receive()
        if "bytes" in msg and msg["bytes"] is not None:
            continue
        if "text" in msg and msg["text"] is not None:
            data = json.loads(msg["text"])
            events.append(data)
            if data["type"] == "audio_complete":
                break
    return [str(e.get("type")) for e in events], events


def _wire_app(tmp_path: Path) -> tuple[Any, Settings, _StubOrchestrator]:
    settings = Settings(data_dir=tmp_path, access_token="tok-42")
    app = create_app(settings=settings, probe_gpu=False)
    stub = _StubOrchestrator()
    app.state.orchestrator = stub
    return app, settings, stub


def _attach_stubs(app: Any, settings: Settings, stub: _StubOrchestrator) -> None:
    app.state.orchestrator = stub
    app.state.tts_router = TTSEngineRouter(
        hardware=app.state.hardware,
        engines={"kokoro": _StubTTSEngine()},
        speaker_cache=SpeakerCacheManager(settings.voices_dir),
    )


def test_ws_text_turn_accepts_image_attachment_and_persists_it(tmp_path: Path) -> None:
    app, settings, stub = _wire_app(tmp_path)
    headers = {"Authorization": "Bearer tok-42"}
    with TestClient(app) as client:
        _attach_stubs(app, settings, stub)
        conv = client.post(
            "/api/conversations",
            headers=headers,
            json={"id": "conv-vision", "title": "Chat", "voice_id": "kokoro-af_heart"},
        )
        assert conv.status_code == 201, conv.text

        with client.websocket_connect("/ws?token=tok-42") as ws:
            ws.send_text(
                json.dumps({"type": "start_session", "conversation_id": "conv-vision"})
            )
            session_msg = json.loads(ws.receive_text())
            assert session_msg["type"] == "session_ready"

            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "What is in this photo?",
                        "web_search": False,
                        "speak": False,
                        "attachments": [
                            {"media_type": "image/png", "data_base64": PNG_B64}
                        ],
                    }
                )
            )
            seen_types, events = _collect_turn(ws)
            assert "transcript" in seen_types
            assert "assistant_done" in seen_types
            transcript = next(e for e in events if e.get("type") == "transcript")
            attachments = transcript["attachments"]
            assert len(attachments) == 1
            assert attachments[0]["media_type"] == "image/png"
            assert attachments[0]["data_base64"] == PNG_B64
            assert attachments[0]["size_bytes"] == len(PNG_BYTES)
            assert attachments[0]["id"].startswith("att-")

        detail = client.get("/api/conversations/conv-vision", headers=headers)
        assert detail.status_code == 200
        messages = detail.json()["messages"]
        assert len(messages) == 2
        assert messages[0]["role"] == "user"
        assert messages[0]["content"] == "What is in this photo?"
        assert messages[0]["attachments"][0]["data_base64"] == PNG_B64
        assert messages[0]["attachments"][0]["media_type"] == "image/png"


def test_ws_image_only_turn_is_accepted(tmp_path: Path) -> None:
    app, settings, stub = _wire_app(tmp_path)
    headers = {"Authorization": "Bearer tok-42"}
    with TestClient(app) as client:
        _attach_stubs(app, settings, stub)
        client.post(
            "/api/conversations",
            headers=headers,
            json={"id": "conv-img-only", "title": "Chat", "voice_id": "kokoro-af_heart"},
        )
        with client.websocket_connect("/ws?token=tok-42") as ws:
            ws.send_text(
                json.dumps({"type": "start_session", "conversation_id": "conv-img-only"})
            )
            json.loads(ws.receive_text())
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "",
                        "web_search": False,
                        "speak": False,
                        "attachments": [
                            {"media_type": "image/png", "data_base64": PNG_B64}
                        ],
                    }
                )
            )
            _, events = _collect_turn(ws)
            transcript = next(e for e in events if e.get("type") == "transcript")
            assert transcript["text"] == ""
            assert len(transcript["attachments"]) == 1


def test_ws_rejects_invalid_attachment_before_persisting(tmp_path: Path) -> None:
    app, settings, stub = _wire_app(tmp_path)
    headers = {"Authorization": "Bearer tok-42"}
    with TestClient(app) as client:
        _attach_stubs(app, settings, stub)
        client.post(
            "/api/conversations",
            headers=headers,
            json={"id": "conv-bad-att", "title": "Chat", "voice_id": "kokoro-af_heart"},
        )
        with client.websocket_connect("/ws?token=tok-42") as ws:
            ws.send_text(
                json.dumps({"type": "start_session", "conversation_id": "conv-bad-att"})
            )
            json.loads(ws.receive_text())
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "Broken image",
                        "web_search": False,
                        "speak": False,
                        "attachments": [
                            {"media_type": "image/png", "data_base64": "bm90LWEtcG5n"}
                        ],
                    }
                )
            )
            err = json.loads(ws.receive_text())
            assert err["type"] == "error"
            assert err["code"] == "INVALID_ATTACHMENT"
            assert "bm90LWEtcG5n" not in err["message"]

        detail = client.get("/api/conversations/conv-bad-att", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["messages"] == []


def test_ws_rejects_attachment_for_model_marked_no_vision(tmp_path: Path) -> None:
    app, settings, stub = _wire_app(tmp_path)
    headers = {"Authorization": "Bearer tok-42"}
    with TestClient(app) as client:
        _attach_stubs(app, settings, stub)
        provider = client.post(
            "/api/providers",
            headers=headers,
            json={
                "name": "Text Only",
                "kind": "openai_compatible",
                "base_url": "http://localhost:11434/v1",
            },
        )
        assert provider.status_code == 201, provider.text
        provider_id = provider.json()["id"]
        model = client.post(
            f"/api/providers/{provider_id}/models",
            headers=headers,
            json={
                "model_id": "text-only-model",
                "display_name": "Text Only Model",
                "supports_vision": False,
            },
        )
        assert model.status_code == 201, model.text
        assert model.json()["supports_vision"] is False

        conv = client.post(
            "/api/conversations",
            headers=headers,
            json={
                "id": "conv-no-vision",
                "title": "Chat",
                "voice_id": "kokoro-af_heart",
            },
        )
        assert conv.status_code == 201, conv.text
        selected = client.patch(
            "/api/conversations/conv-no-vision",
            headers=headers,
            json={"llm_provider_id": provider_id, "llm_model": "text-only-model"},
        )
        assert selected.status_code == 200, selected.text

        with client.websocket_connect("/ws?token=tok-42") as ws:
            ws.send_text(
                json.dumps({"type": "start_session", "conversation_id": "conv-no-vision"})
            )
            json.loads(ws.receive_text())
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "Look",
                        "web_search": False,
                        "speak": False,
                        "attachments": [
                            {"media_type": "image/png", "data_base64": PNG_B64}
                        ],
                    }
                )
            )
            err = json.loads(ws.receive_text())
            assert err["type"] == "error"
            assert err["code"] == "MODEL_VISION_UNSUPPORTED"
            assert PNG_B64 not in err["message"]

            # Plain text still works on the same model.
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "No image here",
                        "web_search": False,
                        "speak": False,
                    }
                )
            )
            _, events = _collect_turn(ws)
            transcript = next(e for e in events if e.get("type") == "transcript")
            assert transcript["text"] == "No image here"

        detail = client.get("/api/conversations/conv-no-vision", headers=headers)
        messages = detail.json()["messages"]
        assert len(messages) == 2
        assert messages[0]["content"] == "No image here"
        assert messages[0]["attachments"] == []


def test_model_supports_vision_crud(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        provider = client.post(
            "/api/providers",
            json={
                "name": "Vision Provider",
                "base_url": "https://vision.example/v1",
            },
        )
        assert provider.status_code == 201, provider.text
        provider_id = provider.json()["id"]
        manual = client.post(
            f"/api/providers/{provider_id}/models",
            json={
                "model_id": "vision-model",
                "supports_tools": True,
                "supports_vision": True,
            },
        )
        assert manual.status_code == 201, manual.text
        assert manual.json()["supports_vision"] is True

        patched_false = client.patch(
            f"/api/providers/{provider_id}/models/vision-model",
            json={"supports_vision": False},
        )
        assert patched_false.status_code == 200
        assert patched_false.json()["supports_vision"] is False

        patched_null = client.patch(
            f"/api/providers/{provider_id}/models/vision-model",
            json={"supports_vision": None},
        )
        assert patched_null.status_code == 200
        assert patched_null.json()["supports_vision"] is None

        listed = client.get("/api/models")
        assert listed.status_code == 200
        model = next(
            m
            for m in listed.json()["models"]
            if m["provider_id"] == provider_id and m["model_id"] == "vision-model"
        )
        assert model["supports_vision"] is None
