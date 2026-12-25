from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable

import httpx

from app.services.language import UND_LANGUAGE, base_language, normalize_language_tag
from app.services.runtime_settings import RemoteSTTConfig
from app.services.stt import Transcript, pcm16_to_wav_bytes

logger = logging.getLogger(__name__)

MAX_REMOTE_AUDIO_BYTES = 25 * 1024 * 1024


class RemoteSTTError(RuntimeError):
    """Raised when the optional remote STT endpoint fails."""


class RemoteSTTClient:
    """Optional OpenAI-compatible ``/audio/transcriptions`` rescue client."""

    def __init__(
        self,
        *,
        config_getter: Callable[[], RemoteSTTConfig],
        api_key_getter: Callable[[], str | None],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config_getter = config_getter
        self._api_key_getter = api_key_getter
        self.transport = transport
        self._client: httpx.AsyncClient | None = None
        self._client_lock: asyncio.Lock | None = None

    def _shared_client(self) -> httpx.AsyncClient:
        """Lazily create one pooled HTTP client so repeat rescues reuse the connection."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=self.transport,
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
            )
        return self._client

    async def aclose(self) -> None:
        client = self._client
        self._client = None
        if client is not None and not client.is_closed:
            try:
                await client.aclose()
            except Exception as exc:  # pragma: no cover - shutdown guard
                logger.warning("Remote STT client close failed: %s", exc)

    def _endpoint(self, base_url: str) -> str:
        base = base_url.strip().rstrip("/")
        if not base:
            raise RemoteSTTError("Remote STT base_url is not configured")
        if not base.endswith("/v1"):
            base = f"{base}/v1"
        return f"{base}/audio/transcriptions"

    async def transcribe_pcm16(
        self, pcm16: bytes, *, language: str | None = None
    ) -> Transcript:
        cfg = self._config_getter()
        if not cfg.enabled or not cfg.base_url.strip() or not cfg.model.strip():
            raise RemoteSTTError("Remote STT is not configured")
        audio_seconds = round(len(pcm16) / 32000.0, 2)
        if len(pcm16) > MAX_REMOTE_AUDIO_BYTES:
            raise RemoteSTTError("Utterance exceeds the 25 MB remote STT limit")
        wav_bytes = pcm16_to_wav_bytes(pcm16, sample_rate=16000)
        data: dict[str, str] = {"model": cfg.model.strip()}
        if language:
            primary = base_language(language)
            if primary and primary != UND_LANGUAGE:
                data["language"] = primary
        headers: dict[str, str] = {}
        key = (self._api_key_getter() or "").strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        files = {"file": ("utterance.wav", wav_bytes, "audio/wav")}
        timeout = httpx.Timeout(
            connect=min(5.0, cfg.timeout_s), read=cfg.timeout_s, write=10.0, pool=5.0
        )
        # Serialize only the very first client creation; after that concurrent
        # rescues share the keep-alive pool safely.
        if self._client_lock is None:
            self._client_lock = asyncio.Lock()
        try:
            async with self._client_lock:
                client = self._shared_client()
            resp = await client.post(
                self._endpoint(cfg.base_url),
                headers=headers,
                data=data,
                files=files,
                timeout=timeout,
            )
        except RemoteSTTError:
            raise
        except httpx.HTTPError as exc:
            raise RemoteSTTError(f"Remote STT network failure: {exc}") from exc
        if resp.status_code != 200:
            logger.warning("Remote STT HTTP %s", resp.status_code)
            raise RemoteSTTError(f"Remote STT HTTP {resp.status_code}")
        content_type = resp.headers.get("content-type", "")
        text = ""
        detected_lang: str | None = None
        try:
            if "json" in content_type.lower():
                parsed = resp.json()
                if isinstance(parsed, dict):
                    text = str(parsed.get("text") or "")
                    raw_lang = parsed.get("language")
                    if raw_lang:
                        detected_lang = normalize_language_tag(str(raw_lang))
            else:
                text = resp.text
        except json.JSONDecodeError as exc:
            raise RemoteSTTError("Remote STT returned invalid JSON") from exc
        text = text.strip()[:8000]
        return Transcript(
            text=text,
            avg_logprob=0.0,
            no_speech_prob=0.0,
            audio_seconds=audio_seconds,
            language=detected_lang or normalize_language_tag(language),
            language_probability=1.0 if detected_lang or language else 0.0,
        )
