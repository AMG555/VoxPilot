from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.orchestrator import OrchestratorResult
from app.services.runtime_settings import RemoteSTTConfig, STTRemoteRescueConfig
from app.services.stt import STTUnavailableError, Transcript
from app.services.stt_remote import RemoteSTTError
from app.services.vad import FRAME_BYTES

_LOUD_FRAME = struct.pack("<512h", *([4096] * 512))
_SILENT_FRAME = b"\x00" * FRAME_BYTES


class _StubSTT:
    def __init__(self) -> None:
        self.calls = 0
        self.mode = "confident"
        self.transcript = Transcript(
            text="Hello there", avg_logprob=-0.2, no_speech_prob=0.05, audio_seconds=1.0,
            language="en", language_probability=0.95,
        )
        self.last_language: str | None = None

    async def transcribe_pcm16(
        self, pcm16: bytes, *, language: str | None = None
    ) -> Transcript:
        self.calls += 1
        self.last_language = language
        if self.mode == "unavailable":
            raise STTUnavailableError("faster-whisper missing")
        if self.mode == "uncertain":
            return Transcript(
                text="um", avg_logprob=-2.0, no_speech_prob=0.8, audio_seconds=1.0,
                language="en", language_probability=0.4,
            )
        return self.transcript


class _StubRemoteSTT:
    def __init__(self) -> None:
        self.calls = 0
        self.fail = False
        self.languages: list[str | None] = []

    async def transcribe_pcm16(
        self, pcm16: bytes, *, language: str | None = None
    ) -> Transcript:
        self.calls += 1
        self.languages.append(language)
        if self.fail:
            raise RemoteSTTError("remote down")
        return Transcript(
            text="Remote rescued", avg_logprob=-0.1, no_speech_prob=0.0,
            audio_seconds=1.0, language="ml-IN", language_probability=0.97,
        )


class _StubOrchestrator:
    def __init__(self) -> None:
        self.last_language: str | None = None
        self.last_voice_mode: bool | None = None
        self._turns = 0

    async def run_turn(
        self, *, repo, conversation_id: str, on_delta, language: str = "en-US", **_: Any
    ) -> OrchestratorResult:
        self.last_language = language
        self.last_voice_mode = bool(_.get("voice_mode", False))
        await on_delta("Reply ")
        await on_delta("text")
        self._turns += 1
        saved = await repo.add_message(
            message_id=f"msg-rescue-{self._turns}",
            conversation_id=conversation_id,
            role="assistant",
            content="Reply text",
            spoken_text="Reply text",
            language=language,
            citations=[],
        )
        return OrchestratorResult(
            message_id=saved["id"],
            text="Reply text",
            spoken_text="Reply text",
            citations=[],
            usage={
                "prompt_tokens": 5,
                "completion_tokens": 2,
                "speech_cost_usd": 0.0,
                "pricing_known": True,
            },
            llm_provider_id="test-provider",
            llm_model="test-model",
            language=language,
        )


def _audio_turn(ws, *, loud_frames: int = 4) -> list[dict[str, Any]]:
    payload = _LOUD_FRAME * loud_frames + _SILENT_FRAME * 4
    ws.send_bytes(struct.pack("<BI", 0x01, 1) + payload)
    events: list[dict[str, Any]] = []
    for _ in range(60):
        msg = ws.receive()
        if msg.get("bytes") is not None:
            events.append({"type": "_binary"})
            continue
        text = msg.get("text")
        if text is None:
            continue
        data = json.loads(text)
        events.append(data)
        if data["type"] == "audio_complete":
            break
        if data["type"] == "error" and data.get("code") == "STT_UNAVAILABLE":
            # STT errors are followed by status idle and no audio_complete.
            idle = json.loads(ws.receive_text())
            events.append(idle)
            break
    return events


def _configure_rescue(app: Any, *, enabled: bool = True) -> None:
    runtime = app.state.runtime_settings
    runtime.remote_stt = RemoteSTTConfig(
        enabled=enabled, base_url="https://stt.example", model="whisper-1"
    )
    runtime.stt_remote_rescue = STTRemoteRescueConfig(enabled=enabled, min_audio_seconds=0.25)


def test_ws_explicit_language_directive_passed_to_stt(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, access_token="tok", vad_silence_ms=64)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        stt = _StubSTT()
        remote = _StubRemoteSTT()
        orchestrator = _StubOrchestrator()
        app.state.stt = stt
        app.state.remote_stt_client = remote
        app.state.orchestrator = orchestrator
        _configure_rescue(app)

        with client.websocket_connect("/ws?token=tok") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-rescue-5"}))
            assert json.loads(ws.receive_text())["type"] == "session_ready"
            ws.send_text(
                json.dumps({"type": "set_config", "speak": False, "language_directive": "ml-IN"})
            )
            assert json.loads(ws.receive_text())["type"] == "config_updated"

            events = _audio_turn(ws)
            transcript = next(e for e in events if e.get("type") == "transcript")
            assert transcript["language"] == "ml-IN"
            assert transcript["language_source"] == "directive"
            assert stt.last_language == "ml-IN"
            assert orchestrator.last_language == "ml-IN"
            assert remote.calls == 0

            # When local STT is unavailable, remote rescue receives the explicit tag too.
            stt.mode = "unavailable"
            events2 = _audio_turn(ws)
            transcript2 = next(e for e in events2 if e.get("type") == "transcript")
            assert transcript2["language"] == "ml-IN"
            assert transcript2["language_source"] == "directive"
            assert remote.languages == ["ml-IN"]


def test_ws_audio_turn_enables_voice_mode_and_text_turn_does_not(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, access_token="tok", vad_silence_ms=64)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        stt = _StubSTT()
        remote = _StubRemoteSTT()
        orchestrator = _StubOrchestrator()
        app.state.stt = stt
        app.state.remote_stt_client = remote
        app.state.orchestrator = orchestrator
        _configure_rescue(app)

        with client.websocket_connect("/ws?token=tok") as ws:
            ws.send_text(
                json.dumps({"type": "start_session", "conversation_id": "conv-voice-mode"})
            )
            assert json.loads(ws.receive_text())["type"] == "session_ready"
            ws.send_text(json.dumps({"type": "set_config", "speak": False}))
            assert json.loads(ws.receive_text())["type"] == "config_updated"

            _audio_turn(ws)
            assert orchestrator.last_voice_mode is True

            ws.send_text(
                json.dumps(
                    {
                        "type": "text_turn",
                        "text": "Typed hello",
                        "web_search": False,
                        "speak": False,
                    }
                )
            )
            for _ in range(60):
                msg = ws.receive()
                if msg.get("bytes") is not None:
                    continue
                text = msg.get("text")
                if text is None:
                    continue
                data = json.loads(text)
                if data["type"] == "audio_complete":
                    break
            assert orchestrator.last_voice_mode is False


def test_ws_remote_rescue_when_local_unavailable(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, access_token="tok", vad_silence_ms=64)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        stt = _StubSTT()
        stt.mode = "unavailable"
        remote = _StubRemoteSTT()
        orchestrator = _StubOrchestrator()
        app.state.stt = stt
        app.state.remote_stt_client = remote
        app.state.orchestrator = orchestrator
        _configure_rescue(app)

        with client.websocket_connect("/ws?token=tok") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-rescue-1"}))
            assert json.loads(ws.receive_text())["type"] == "session_ready"
            ws.send_text(json.dumps({"type": "set_config", "speak": False}))
            assert json.loads(ws.receive_text())["type"] == "config_updated"

            events = _audio_turn(ws)
            transcript = next(e for e in events if e.get("type") == "transcript")
            assert transcript["text"] == "Remote rescued"
            assert transcript["language"] == "ml-IN"
            metrics = next(e for e in events if e.get("type") == "metrics")
            assert metrics["stt_engine"] == "remote-openai-stt"
            assert metrics["stt_remote_rescue"] is True
            assert stt.calls == 1
            assert remote.calls == 1
            assert orchestrator.last_language == "ml-IN"


def test_ws_remote_rescue_only_on_uncertain_and_keeps_local_on_failure(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path, access_token="tok", vad_silence_ms=64)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        stt = _StubSTT()
        remote = _StubRemoteSTT()
        orchestrator = _StubOrchestrator()
        app.state.stt = stt
        app.state.remote_stt_client = remote
        app.state.orchestrator = orchestrator
        _configure_rescue(app)

        with client.websocket_connect("/ws?token=tok") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-rescue-2"}))
            assert json.loads(ws.receive_text())["type"] == "session_ready"
            ws.send_text(json.dumps({"type": "set_config", "speak": False}))
            assert json.loads(ws.receive_text())["type"] == "config_updated"

            # Confident local transcript never calls remote.
            events = _audio_turn(ws)
            metrics = next(e for e in events if e.get("type") == "metrics")
            assert metrics["stt_engine"] == "faster-whisper"
            assert metrics["stt_remote_rescue"] is False
            assert remote.calls == 0

            # Uncertain local transcript triggers remote rescue.
            stt.mode = "uncertain"
            events2 = _audio_turn(ws)
            transcript2 = next(e for e in events2 if e.get("type") == "transcript")
            assert transcript2["text"] == "Remote rescued"
            metrics2 = next(e for e in events2 if e.get("type") == "metrics")
            assert metrics2["stt_remote_rescue"] is True
            assert remote.calls == 1

            # Remote failure keeps the local uncertain transcript and emits notice.
            remote.fail = True
            events3 = _audio_turn(ws)
            notice = next(
                e for e in events3
                if e.get("type") == "notice" and e.get("code") == "STT_REMOTE_RESCUE_FAILED"
            )
            assert notice["level"] == "warn"
            transcript3 = next(e for e in events3 if e.get("type") == "transcript")
            assert transcript3["text"] == "um"
            metrics3 = next(e for e in events3 if e.get("type") == "metrics")
            assert metrics3["stt_engine"] == "faster-whisper"
            assert metrics3["stt_remote_rescue"] is False
            assert remote.calls == 2


def test_ws_remote_rescue_failure_with_local_unavailable_errors(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, access_token="tok", vad_silence_ms=64)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        stt = _StubSTT()
        stt.mode = "unavailable"
        remote = _StubRemoteSTT()
        remote.fail = True
        app.state.stt = stt
        app.state.remote_stt_client = remote
        app.state.orchestrator = _StubOrchestrator()
        _configure_rescue(app)

        with client.websocket_connect("/ws?token=tok") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-rescue-3"}))
            assert json.loads(ws.receive_text())["type"] == "session_ready"

            events = _audio_turn(ws)
            notice = next(
                e for e in events
                if e.get("type") == "notice" and e.get("code") == "STT_REMOTE_RESCUE_FAILED"
            )
            assert notice["level"] == "warn"
            error = next(e for e in events if e.get("type") == "error")
            assert error["code"] == "STT_UNAVAILABLE"
            assert "faster-whisper missing" in error["message"]
            assert events[-1] == {"type": "status", "state": "idle"}
            assert remote.calls == 1

        # Rescue disabled => no remote call, error surfaced directly.
        app.state.remote_stt_client = _StubRemoteSTT()
        _configure_rescue(app, enabled=False)
        with client.websocket_connect("/ws?token=tok") as ws2:
            ws2.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-rescue-4"}))
            assert json.loads(ws2.receive_text())["type"] == "session_ready"
            events2 = _audio_turn(ws2)
            error2 = next(e for e in events2 if e.get("type") == "error")
            assert error2["code"] == "STT_UNAVAILABLE"
            assert app.state.remote_stt_client.calls == 0
