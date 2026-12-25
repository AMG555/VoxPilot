from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable

import httpx

from app.db.repositories import VoiceProfileRecord
from app.services.engine_catalog import capabilities_for_spec, require_engine_spec
from app.services.language import base_language, normalize_language_tag
from app.services.tts.audio_codec import decode_audio_to_pcm16
from app.services.tts.base import (
    AudioChunk,
    TTSCapabilities,
    TTSEngine,
    TTSEngineError,
    TTSEngineUnavailableError,
)

logger = logging.getLogger(__name__)

MAX_REMOTE_TTS_BYTES = 20 * 1024 * 1024


def select_remote_voice(voice_map: dict[str, str], language: str | None) -> str:
    """Choose a configured remote voice by exact tag, base language, then default."""
    if language:
        normalized = normalize_language_tag(language)
        candidates = [normalized, normalized.lower(), base_language(normalized)]
        for key, value in voice_map.items():
            if key.strip().lower() in {c.lower() for c in candidates} and value.strip():
                return value.strip()
    default = str(voice_map.get("default") or "").strip()
    if default:
        return default
    for value in voice_map.values():
        if str(value).strip():
            return str(value).strip()
    return "default"


class OpenAICompatibleTTSEngine(TTSEngine):
    """Optional OpenAI-compatible /audio/speech remote preset adapter (never clones)."""

    engine_id = "openai-compatible-tts"
    supports_cloning = False

    def __init__(
        self,
        *,
        base_url: str = "",
        model: str = "",
        voice_map: dict[str, str] | None = None,
        api_key_getter: Callable[[], str | None] | None = None,
        timeout_s: float = 30.0,
        enabled: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url
        self.model = model
        self.voice_map = dict(voice_map or {})
        self._api_key_getter = api_key_getter
        self._timeout_s = timeout_s
        self._enabled = enabled
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self.capabilities: TTSCapabilities = capabilities_for_spec(
            require_engine_spec("openai-compatible-tts")
        )

    def configure(
        self,
        *,
        base_url: str,
        model: str,
        voice_map: dict[str, str],
        timeout_s: float = 30.0,
        enabled: bool = True,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.model = model.strip()
        self.voice_map = dict(voice_map)
        self._timeout_s = timeout_s
        self._enabled = enabled

    def _shared_client(self) -> httpx.AsyncClient:
        """Reuse one keep-alive HTTP client across streamed TTS chunks."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=self._transport,
                limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
            )
        return self._client

    async def aclose(self) -> None:
        client = self._client
        self._client = None
        if client is not None and not client.is_closed:
            try:
                await client.aclose()
            except Exception as exc:  # pragma: no cover - shutdown guard
                logger.warning("Remote TTS client close failed: %s", exc)

    def is_available(self) -> bool:
        return bool(self._enabled and self.base_url.strip() and self.model.strip())

    def _api_key(self) -> str | None:
        if self._api_key_getter is None:
            return None
        try:
            key = self._api_key_getter()
        except Exception as exc:
            logger.warning("Remote TTS key lookup failed: %s", exc)
            return None
        return key.strip() if key else None

    async def synthesize_stream(
        self,
        text: str,
        *,
        voice_id: str,
        profile: VoiceProfileRecord | None = None,
        rate: float = 1.0,
        language: str | None = None,
    ) -> AsyncIterator[AudioChunk]:
        if not self.is_available():
            raise TTSEngineUnavailableError(
                "Remote TTS endpoint is disabled or not configured (base_url/model missing)"
            )
        if profile is not None:
            raise TTSEngineError("Remote preset TTS cannot clone voices")
        url = f"{self.base_url.rstrip('/')}/audio/speech"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        key = self._api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        voice = select_remote_voice(self.voice_map, language)
        if voice == "default" and voice_id and not voice_id.startswith("edge:"):
            voice = voice_id
        payload = {
            "model": self.model,
            "input": text,
            "voice": voice,
            "response_format": "wav",
            "speed": max(0.5, min(2.0, rate)),
        }
        timeout = httpx.Timeout(self._timeout_s)
        try:
            resp = await self._shared_client().post(
                url, headers=headers, json=payload, timeout=timeout
            )
        except httpx.HTTPError as exc:
            raise TTSEngineError(f"Remote TTS network failure: {exc}") from exc
        if resp.status_code != 200:
            body = resp.text[:200]
            raise TTSEngineError(f"Remote TTS HTTP {resp.status_code}: {body}")
        if len(resp.content) > MAX_REMOTE_TTS_BYTES:
            raise TTSEngineError("Remote TTS response exceeds the 20 MB limit")
        pcm16 = await asyncio.to_thread(decode_audio_to_pcm16, resp.content)
        if not pcm16:
            raise TTSEngineError("Remote TTS returned empty audio")
        yield AudioChunk(pcm16=pcm16, sample_rate=24000)
