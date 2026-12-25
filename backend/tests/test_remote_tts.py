from __future__ import annotations

import io
import json
import wave
from typing import Any

import httpx
import pytest

from app.db.repositories import VoiceProfileRecord
from app.services.runtime_settings import RemoteSTTConfig
from app.services.stt_remote import RemoteSTTClient, RemoteSTTError
from app.services.tts.base import TTSEngineError, TTSEngineUnavailableError
from app.services.tts.openai_compatible_tts import (
    OpenAICompatibleTTSEngine,
    select_remote_voice,
)


def _wav_bytes(sample_rate: int = 24000, samples: int = 240) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x01\x00" * samples)
    return buf.getvalue()


def test_select_remote_voice_exact_base_default() -> None:
    mapping = {"ml-IN": "ml-voice", "en": "en-voice", "default": "fallback-voice"}
    assert select_remote_voice(mapping, "ml-IN") == "ml-voice"
    assert select_remote_voice(mapping, "en-US") == "en-voice"
    assert select_remote_voice(mapping, "ar-SA") == "fallback-voice"
    assert select_remote_voice({}, "ml-IN") == "default"


@pytest.mark.asyncio
async def test_remote_tts_request_shape_and_decode() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://tts.example/v1/audio/speech"
        assert request.headers["authorization"] == "Bearer tts-key"
        body = json.loads(request.content.decode())
        seen.append(body)
        return httpx.Response(200, content=_wav_bytes())

    engine = OpenAICompatibleTTSEngine(
        base_url="https://tts.example/v1",
        model="tts-1",
        voice_map={"ml-IN": "ml-voice", "default": "def-voice"},
        api_key_getter=lambda: "tts-key",
        enabled=True,
        transport=httpx.MockTransport(handler),
    )
    assert engine.supports_cloning is False
    chunks = [
        chunk
        async for chunk in engine.synthesize_stream(
            "നമസ്കാരം",
            voice_id="remote:openai-compatible-tts",
            language="ml-IN",
            rate=1.1,
        )
    ]
    assert len(chunks) == 1
    assert chunks[0].sample_rate == 24000
    assert chunks[0].pcm16
    assert seen[0] == {
        "model": "tts-1",
        "input": "നമസ്കാരം",
        "voice": "ml-voice",
        "response_format": "wav",
        "speed": 1.1,
    }

    # Never accepts reference audio / clone profiles.
    profile = VoiceProfileRecord(
        id="clone",
        name="Clone",
        source="voxpersona",
        engine_id="indicf5",
        language="ml-IN",
        gender=None,
        description=None,
        reference_wav_path=None,
        reference_transcript=None,
        embedding=None,
        metadata={},
        created_at="2026-01-01T00:00:00Z",
    )
    with pytest.raises(TTSEngineError):
        async for _ in engine.synthesize_stream(
            "hi", voice_id="remote:openai-compatible-tts", profile=profile, language="ml-IN"
        ):
            pass


@pytest.mark.asyncio
async def test_remote_tts_disabled_and_http_error() -> None:
    disabled = OpenAICompatibleTTSEngine(enabled=False)
    assert disabled.is_available() is False
    with pytest.raises(TTSEngineUnavailableError):
        async for _ in disabled.synthesize_stream("hi", voice_id="remote:x"):
            pass

    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="overloaded")

    engine = OpenAICompatibleTTSEngine(
        base_url="https://tts.example",
        model="tts-1",
        enabled=True,
        transport=httpx.MockTransport(failing),
    )
    with pytest.raises(TTSEngineError) as exc:
        async for _ in engine.synthesize_stream("hi", voice_id="remote:x"):
            pass
    assert "503" in str(exc.value)


@pytest.mark.asyncio
async def test_remote_tts_reuses_and_closes_shared_http_client() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=_wav_bytes())

    engine = OpenAICompatibleTTSEngine(
        base_url="https://tts.example/v1",
        model="tts-1",
        voice_map={"default": "def-voice"},
        enabled=True,
        transport=httpx.MockTransport(handler),
    )
    for _ in range(2):
        chunks = [
            chunk
            async for chunk in engine.synthesize_stream("hi", voice_id="remote:x")
        ]
        assert chunks and chunks[0].pcm16
    shared = engine._client
    assert shared is not None and not shared.is_closed
    assert calls == 2
    await engine.aclose()
    assert shared.is_closed
    assert engine._client is None


@pytest.mark.asyncio
async def test_remote_stt_multipart_and_response() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert str(request.url) == "https://stt.example/v1/audio/transcriptions"
        assert request.headers["authorization"] == "Bearer stt-key"
        raw = request.content
        assert b'name="model"' in raw
        assert b"whisper-1" in raw
        assert b'name="language"' in raw
        assert b"ml" in raw
        assert b'name="file"' in raw
        return httpx.Response(200, json={"text": "നമസ്കാരം", "language": "ml-IN"})

    client = RemoteSTTClient(
        config_getter=lambda: RemoteSTTConfig(
            enabled=True, base_url="https://stt.example", model="whisper-1"
        ),
        api_key_getter=lambda: "stt-key",
        transport=httpx.MockTransport(handler),
    )
    transcript = await client.transcribe_pcm16(
        b"\x00\x00" * 16000, language="ml-IN"
    )
    assert transcript.text == "നമസ്കാരം"
    assert transcript.language == "ml-IN"
    assert transcript.language_probability == 1.0
    assert seen


@pytest.mark.asyncio
async def test_remote_stt_reuses_and_closes_shared_http_client() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"text": "hello"})

    client = RemoteSTTClient(
        config_getter=lambda: RemoteSTTConfig(
            enabled=True, base_url="https://stt.example", model="whisper-1"
        ),
        api_key_getter=lambda: "k",
        transport=httpx.MockTransport(handler),
    )
    first = await client.transcribe_pcm16(b"\x00\x00" * 1600)
    shared = client._client
    assert shared is not None
    second = await client.transcribe_pcm16(b"\x00\x00" * 1600)
    assert first.text == second.text == "hello"
    assert calls == 2
    assert client._client is shared
    assert not shared.is_closed
    await client.aclose()
    assert shared.is_closed
    assert client._client is None


@pytest.mark.asyncio
async def test_remote_stt_disabled_and_failure() -> None:
    disabled = RemoteSTTClient(
        config_getter=lambda: RemoteSTTConfig(enabled=False),
        api_key_getter=lambda: None,
    )
    with pytest.raises(RemoteSTTError):
        await disabled.transcribe_pcm16(b"\x00\x00" * 1600)

    def fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="err")

    client = RemoteSTTClient(
        config_getter=lambda: RemoteSTTConfig(
            enabled=True, base_url="https://stt.example/v1", model="whisper-1"
        ),
        api_key_getter=lambda: None,
        transport=httpx.MockTransport(fail),
    )
    with pytest.raises(RemoteSTTError):
        await client.transcribe_pcm16(b"\x00\x00" * 1600)
