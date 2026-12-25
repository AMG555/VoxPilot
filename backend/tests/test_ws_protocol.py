from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from app.services.orchestrator import Citation, OrchestratorResult
from app.services.tts.base import AudioChunk, SpeakerCacheManager, TTSEngine
from app.services.tts.router import TTSEngineRouter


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
        self.last_kwargs = {
            "language": language,
            "conversation_id": conversation_id,
            "enable_web_search": enable_web_search,
            **kwargs,
        }
        await on_delta("Hello ")
        await on_spoken_chunk("Hello there!")
        await on_delta("there!")
        self._turns += 1
        saved = await repo.add_message(
            message_id=f"msg-a-{self._turns}",
            conversation_id=conversation_id,
            role="assistant",
            content="Hello there!",
            spoken_text="Hello there!",
            language=language,
            citations=[],
        )
        return OrchestratorResult(
            message_id=saved["id"],
            text="Hello there!",
            spoken_text="Hello there!",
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
) -> tuple[list[str], list[bytes], list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    binary_frames: list[bytes] = []
    for _ in range(max_messages):
        msg = ws.receive()
        if "bytes" in msg and msg["bytes"] is not None:
            binary_frames.append(msg["bytes"])
            events.append({"type": "_binary"})
        elif "text" in msg and msg["text"] is not None:
            data = json.loads(msg["text"])
            events.append(data)
            if data["type"] == "audio_complete":
                break
    return [str(e.get("type")) for e in events], binary_frames, events


def test_ws_text_turn_streams_deltas_and_binary_pcm_audio(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, access_token="tok-42")
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        stub_orchestrator = _StubOrchestrator()
        app.state.orchestrator = stub_orchestrator
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": _StubTTSEngine()},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )

        # Missing token rejected during WS upgrade.
        with (
            pytest.raises(WebSocketDisconnect) as exc_info,
            client.websocket_connect("/ws") as ws_bad,
        ):
            ws_bad.receive_text()
        assert exc_info.value.code == 4401

        with client.websocket_connect("/ws?token=tok-42") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-ws"}))
            session_msg = json.loads(ws.receive_text())
            assert session_msg["type"] == "session_ready"
            assert session_msg["language_directive"] == "auto"
            assert "llm_provider_id" in session_msg
            assert "llm_model" in session_msg
            assert session_msg["resolved_llm_model"]

            ws.send_text(
                json.dumps(
                    {"type": "text_turn", "text": "Hi VoxPilot", "web_search": True, "speak": True}
                )
            )

            seen_types, binary_frames, events = _collect_turn(ws)

            assert "transcript" in seen_types
            assert "voice_route" in seen_types
            assert "assistant_delta" in seen_types
            assert "assistant_done" in seen_types
            assert "metrics" in seen_types
            assert len(binary_frames) >= 1
            # voice_route must arrive before the first binary audio frame.
            assert seen_types.index("voice_route") < seen_types.index("_binary")

            transcript = next(e for e in events if e.get("type") == "transcript")
            assert transcript["language"] == "en-US"
            assert transcript["language_source"] == "default"

            done = next(e for e in events if e.get("type") == "assistant_done")
            assert done["language"] == "en-US"

            route = next(e for e in events if e.get("type") == "voice_route")
            assert route["mode"] == "preset"
            assert route["engine_id"] == "kokoro"
            assert route["resolved_voice_id"] == "kokoro-af_heart"
            assert route["fallback_reason"] is None

            metrics = next(e for e in events if e.get("type") == "metrics")
            assert metrics["llm_provider_id"] == "test-provider"
            assert metrics["llm_model"] == "test-model"
            assert metrics["pricing_known"] is True
            assert metrics["tts_engine"] == "kokoro"
            assert metrics["voice_mode"] == "preset"
            assert metrics["tts_uses_network"] is False
            assert metrics["language"] == "en-US"
            assert metrics["language_source"] == "default"

            frame = binary_frames[0]
            frame_type, turn_id, sample_rate = struct.unpack("<BII", frame[:9])
            assert frame_type == 0x02
            assert turn_id >= 1
            assert sample_rate == 24000
            assert len(frame) > 9

            # Orchestrator receives resolved language + voice route.
            assert stub_orchestrator.last_kwargs["language"] == "en-US"
            assert stub_orchestrator.last_kwargs["voice_route"]["mode"] == "preset"

            # Verify interrupt returns explicit interrupted confirmation.
            ws.send_text(json.dumps({"type": "interrupt"}))
            int_msg = json.loads(ws.receive_text())
            assert int_msg["type"] == "interrupted"


def test_ws_set_config_validation_language_and_model_switching(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, access_token="tok-42")
    app = create_app(settings=settings, probe_gpu=False)
    headers = {"Authorization": "Bearer tok-42"}
    with TestClient(app) as client:
        provider = client.post(
            "/api/providers",
            headers=headers,
            json={"name": "Test Local", "kind": "openai_compatible", "base_url": "http://localhost:11434/v1"},
        )
        assert provider.status_code == 201, provider.text
        provider_id = provider.json()["id"]
        model = client.post(
            f"/api/providers/{provider_id}/models",
            headers=headers,
            json={"model_id": "model-a", "display_name": "Model A"},
        )
        assert model.status_code == 201, model.text

        app.state.orchestrator = _StubOrchestrator()
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": _StubTTSEngine()},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
        )

        with client.websocket_connect("/ws?token=tok-42") as ws:
            ws.send_text(
                json.dumps(
                    {
                        "type": "start_session",
                        "conversation_id": "conv-config",
                        "language_directive": "ml-IN",
                    }
                )
            )
            session_msg = json.loads(ws.receive_text())
            assert session_msg["language_directive"] == "ml-IN"

            # Invalid language tag rejected without mutating config.
            ws.send_text(json.dumps({"type": "set_config", "language_directive": "not a tag!"}))
            err = json.loads(ws.receive_text())
            assert err["type"] == "error"
            assert err["code"] == "INVALID_LANGUAGE_TAG"

            # Invalid model selection rejected atomically.
            ws.send_text(
                json.dumps(
                    {
                        "type": "set_config",
                        "language_directive": "hi-IN",
                        "llm_provider_id": provider_id,
                        "llm_model": "does-not-exist",
                    }
                )
            )
            err2 = json.loads(ws.receive_text())
            assert err2["type"] == "error"
            assert err2["code"] == "INVALID_CONFIG"

            # Previous language directive unchanged after rejected call.
            ws.send_text(
                json.dumps(
                    {
                        "type": "set_config",
                        "llm_provider_id": provider_id,
                        "llm_model": "model-a",
                    }
                )
            )
            updated = json.loads(ws.receive_text())
            assert updated["type"] == "config_updated"
            assert updated["language_directive"] == "ml-IN"
            assert updated["llm_provider_id"] == provider_id
            assert updated["llm_model"] == "model-a"
            assert updated["resolved_llm_provider_id"] == provider_id
            assert updated["resolved_llm_model"] == "model-a"

            # Typed Malayalam resolves language by script.
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "നമസ്കാരം",
                        "web_search": False,
                        "speak": False,
                    }
                )
            )
            seen_types, binary_frames, events = _collect_turn(ws)
            transcript = next(e for e in events if e.get("type") == "transcript")
            assert transcript["language"] == "ml-IN"
            # Directive overrides script detection when set.
            assert transcript["language_source"] == "directive"
            assert not binary_frames

            # Clear directive back to auto and verify script source.
            ws.send_text(json.dumps({"type": "set_config", "language_directive": "auto"}))
            cleared = json.loads(ws.receive_text())
            assert cleared.get("type") == "config_updated", cleared
            assert cleared["language_directive"] == "auto"

            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "നമസ്കാരം",
                        "web_search": False,
                        "speak": False,
                    }
                )
            )
            _, _, events2 = _collect_turn(ws)
            transcript2 = next(e for e in events2 if e.get("type") == "transcript")
            assert transcript2["language"] == "ml-IN"
            assert transcript2["language_source"] == "script"


def test_ws_strict_fallback_blocks_audio_with_error(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, access_token="tok-42")
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        app.state.orchestrator = _StubOrchestrator()
        app.state.runtime_settings.voice_fallback_mode = "strict"
        app.state.tts_router = TTSEngineRouter(
            hardware=app.state.hardware,
            engines={"kokoro": _StubTTSEngine()},
            speaker_cache=SpeakerCacheManager(settings.voices_dir),
            fallback_mode="strict",
        )

        with client.websocket_connect("/ws?token=tok-42") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-strict"}))
            json.loads(ws.receive_text())

            # English preset with Malayalam target => mismatch would fallback; strict blocks.
            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "നമസ്കാരം",
                        "web_search": False,
                        "speak": True,
                    }
                )
            )
            seen_types, binary_frames, events = _collect_turn(ws)
            assert not binary_frames
            errors = [e for e in events if e.get("type") == "error"]
            assert any(e["code"] == "VOICE_FALLBACK_BLOCKED" for e in errors)
            assert "voice_route" not in seen_types
            assert "assistant_done" in seen_types
            assert "metrics" in seen_types

            # Text still arrives even with TTS blocked.
            done = next(e for e in events if e.get("type") == "assistant_done")
            assert done["text"] == "Hello there!"
