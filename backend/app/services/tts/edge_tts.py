from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from app.db.repositories import VoiceProfileRecord
from app.services.engine_catalog import capabilities_for_spec, require_engine_spec
from app.services.language import normalize_language_tag
from app.services.tts.audio_codec import decode_audio_to_pcm16, float_to_pcm16
from app.services.tts.base import (
    AudioChunk,
    TTSCapabilities,
    TTSEngine,
    TTSEngineError,
    TTSEngineUnavailableError,
)
from app.services.tts.edge_voices import (
    EdgeVoice,
    edge_voice_for_language,
    find_edge_voice,
    is_edge_voice_id,
    list_edge_voices,
    segment_mixed_script_text,
)

logger = logging.getLogger(__name__)

EDGE_TIMEOUT_SECONDS = 15.0
EDGE_IDLE_TTL_SECONDS = 45.0
EDGE_MAX_CONNECTION_AGE_SECONDS = 150.0
EDGE_MAX_IDLE_CONNECTIONS = 2
EdgeSynthesizer = Callable[[str, str, str], Awaitable[bytes]]


@dataclass(slots=True)
class _EdgeConnection:
    session: Any
    ws: Any
    created_at: float
    idle_since: float | None = None


class EdgeTTSEngine(TTSEngine):
    """Optional remote Edge neural preset adapter. Presets only; never clones."""

    engine_id = "edge-tts"
    supports_cloning = False

    def __init__(
        self,
        *,
        timeout_s: float = EDGE_TIMEOUT_SECONDS,
        synthesizer: EdgeSynthesizer | None = None,
    ) -> None:
        self._timeout_s = timeout_s
        self._synthesizer = synthesizer
        self._idle_connections: list[_EdgeConnection] = []
        self._open_lock = asyncio.Lock()
        self.capabilities: TTSCapabilities = capabilities_for_spec(require_engine_spec("edge-tts"))

    def is_available(self) -> bool:
        if self._synthesizer is not None:
            return True
        import importlib.util

        return (
            importlib.util.find_spec("edge_tts") is not None
            and importlib.util.find_spec("soundfile") is not None
        )

    @staticmethod
    def _rate_string(rate: float) -> str:
        pct = int(round((max(0.5, min(2.0, rate)) - 1.0) * 100))
        return f"{pct:+d}%"

    @staticmethod
    def _speech_config_message(ec: Any) -> str:
        return (
            f"X-Timestamp:{ec.date_to_string()}\r\n"
            "Content-Type:application/json; charset=utf-8\r\n"
            "Path:speech.config\r\n\r\n"
            '{"context":{"synthesis":{"audio":{"metadataoptions":{'
            '"sentenceBoundaryEnabled":"true","wordBoundaryEnabled":"false"},'
            '"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n'
        )

    async def _close_connection(self, conn: _EdgeConnection) -> None:
        with contextlib.suppress(Exception):
            await conn.ws.close()
        with contextlib.suppress(Exception):
            await conn.session.close()

    async def _open_connection(self) -> _EdgeConnection:
        import aiohttp
        import edge_tts.communicate as ec_module

        ec: Any = ec_module
        url = (
            f"{ec.WSS_URL}&ConnectionId={ec.connect_id()}"
            f"&Sec-MS-GEC={ec.DRM.generate_sec_ms_gec()}"
            f"&Sec-MS-GEC-Version={ec.SEC_MS_GEC_VERSION}"
        )
        last_exc: Exception | None = None
        for attempt in range(2):
            session = aiohttp.ClientSession(
                trust_env=True,
                timeout=aiohttp.ClientTimeout(
                    total=None, sock_connect=min(10.0, self._timeout_s), sock_read=30.0
                ),
            )
            try:
                ws = await session.ws_connect(
                    url,
                    compress=15,
                    headers=ec.DRM.headers_with_muid(ec.WSS_HEADERS),
                    ssl=ec.SSL_CTX,
                    **ec.ws_receive_timeout(30),
                )
                return _EdgeConnection(session=session, ws=ws, created_at=time.monotonic())
            except aiohttp.ClientResponseError as exc:
                await session.close()
                last_exc = exc
                if exc.status == 403 and attempt == 0:
                    handler = getattr(ec.DRM, "handle_client_response_error", None)
                    if handler is not None:
                        with contextlib.suppress(Exception):
                            handler(exc)
                        continue
                raise TTSEngineError(f"Edge TTS network failure: {exc}") from exc
            except Exception as exc:
                await session.close()
                last_exc = exc
                raise TTSEngineError(f"Edge TTS network failure: {exc}") from exc
        raise TTSEngineError(f"Edge TTS network failure: {last_exc}")

    async def _acquire_connection(self) -> _EdgeConnection:
        async with self._open_lock:
            now = time.monotonic()
            while self._idle_connections:
                conn = self._idle_connections.pop()
                idle_since = conn.idle_since if conn.idle_since is not None else now
                if (
                    not conn.ws.closed
                    and now - conn.created_at < EDGE_MAX_CONNECTION_AGE_SECONDS
                    and now - idle_since < EDGE_IDLE_TTL_SECONDS
                ):
                    conn.idle_since = None
                    return conn
                await self._close_connection(conn)
            return await self._open_connection()

    async def _release_connection(self, conn: _EdgeConnection) -> None:
        if (
            not conn.ws.closed
            and time.monotonic() - conn.created_at < EDGE_MAX_CONNECTION_AGE_SECONDS
            and len(self._idle_connections) < EDGE_MAX_IDLE_CONNECTIONS
        ):
            conn.idle_since = time.monotonic()
            self._idle_connections.append(conn)
            return
        await self._close_connection(conn)

    async def prewarm(self) -> None:
        """Open one pooled connection ahead of the first synthesis request."""
        if self._synthesizer is not None or not self.is_available():
            return
        async with self._open_lock:
            if self._idle_connections:
                return
            try:
                conn = await self._open_connection()
            except Exception as exc:
                logger.debug("Edge TTS prewarm skipped: %s", exc)
                return
        await self._release_connection(conn)

    async def aclose(self) -> None:
        while self._idle_connections:
            conn = self._idle_connections.pop()
            await self._close_connection(conn)

    async def _stream_default_pcm(
        self, text: str, short_name: str, rate: str
    ) -> AsyncIterator[bytes]:
        """Yield PCM16 deltas as Edge audio events arrive (low first-audio latency)."""
        try:
            import aiohttp
            import edge_tts.communicate as ec_module
            import soundfile as sf
        except ImportError as exc:
            raise TTSEngineUnavailableError(
                "edge-tts/soundfile not installed (pip install -e '.[edge]')"
            ) from exc

        ec: Any = ec_module
        config = ec.TTSConfig(short_name, rate, "+0%", "+0Hz", "SentenceBoundary")
        speech_config = self._speech_config_message(ec)
        last_exc: Exception | None = None

        for attempt in range(2):
            try:
                conn = await self._acquire_connection()
            except TTSEngineError:
                raise
            except Exception as exc:
                raise TTSEngineError(f"Edge TTS network failure: {exc}") from exc

            buffer = bytearray()
            decoded_samples = 0
            emitted = False
            pending_events = 0
            completed = False

            try:
                async with asyncio.timeout(self._timeout_s):
                    await conn.ws.send_str(speech_config)
                    await conn.ws.send_str(
                        ec.ssml_headers_plus_data(
                            ec.connect_id(),
                            ec.date_to_string(),
                            ec.mkssml(config, text),
                        )
                    )
                    async for message in conn.ws:
                        if message.type == aiohttp.WSMsgType.BINARY:
                            raw = message.data
                            if len(raw) < 2:
                                raise TTSEngineError("Malformed Edge TTS audio frame")
                            header_length = int.from_bytes(raw[:2], "big")
                            if header_length > len(raw):
                                raise TTSEngineError("Malformed Edge TTS audio header")
                            params, data = ec.get_headers_and_data(raw, header_length)
                            if params.get(b"Path") != b"audio" or not data:
                                continue
                        elif message.type == aiohttp.WSMsgType.TEXT:
                            encoded = str(message.data).encode("utf-8")
                            sep = encoded.find(b"\r\n\r\n")
                            if sep < 0:
                                continue
                            params, _ = ec.get_headers_and_data(encoded, sep)
                            path = params.get(b"Path")
                            if path == b"turn.end":
                                completed = True
                                break
                            continue
                        elif message.type in (
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.CLOSING,
                            aiohttp.WSMsgType.ERROR,
                        ):
                            raise RuntimeError("Edge TTS connection closed")
                        else:
                            continue

                        buffer.extend(data)
                        pending_events += 1
                        # Decode right away on the first event for lowest
                        # time-to-first-audio, then coalesce to limit CPU cost.
                        if not emitted or pending_events >= 4:
                            decoded, rate_hz = sf.read(
                                io.BytesIO(bytes(buffer)), dtype="float32", always_2d=True
                            )
                            if rate_hz != 24000:
                                raise TTSEngineError(
                                    f"Unexpected Edge TTS sample rate: {rate_hz} Hz"
                                )
                            mono = (
                                decoded.mean(axis=1)
                                if decoded.shape[1] > 1
                                else decoded[:, 0]
                            )
                            if len(mono) > decoded_samples:
                                delta = mono[decoded_samples:]
                                decoded_samples = len(mono)
                                pcm = float_to_pcm16(delta)
                                emitted = True
                                pending_events = 0
                                if pcm:
                                    yield pcm
                if not completed:
                    raise RuntimeError("Edge TTS connection closed before turn completed")
                if buffer:
                    try:
                        decoded, rate_hz = sf.read(
                            io.BytesIO(bytes(buffer)), dtype="float32", always_2d=True
                        )
                        if rate_hz != 24000:
                            raise TTSEngineError(
                                f"Unexpected Edge TTS sample rate: {rate_hz} Hz"
                            )
                        mono = (
                            decoded.mean(axis=1)
                            if decoded.shape[1] > 1
                            else decoded[:, 0]
                        )
                        if len(mono) > decoded_samples:
                            pcm = float_to_pcm16(mono[decoded_samples:])
                            if pcm:
                                yield pcm
                            emitted = True
                    except TTSEngineError:
                        raise
                    except Exception as exc:
                        raise TTSEngineError(
                            f"Unable to decode synthesized audio: {exc}"
                        ) from exc
                if not emitted:
                    raise TTSEngineError("Edge TTS returned no audio")
                await self._release_connection(conn)
                conn = None  # type: ignore[assignment]
                return
            except TimeoutError as exc:
                raise TTSEngineError(
                    f"Edge TTS request timed out after {self._timeout_s:.0f}s"
                ) from exc
            except asyncio.CancelledError:
                raise
            except TTSEngineError:
                raise
            except Exception as exc:
                last_exc = exc
                if attempt == 0 and not emitted:
                    continue
                raise TTSEngineError(f"Edge TTS network failure: {exc}") from exc
            finally:
                if conn is not None:
                    with contextlib.suppress(Exception):
                        await self._close_connection(conn)
        raise TTSEngineError(f"Edge TTS network failure: {last_exc}")

    def _resolve_primary_voice(self, voice_id: str, language: str | None) -> EdgeVoice:
        if is_edge_voice_id(voice_id) or find_edge_voice(voice_id) is not None:
            found = find_edge_voice(voice_id)
            if found is not None:
                return found
        if language:
            by_lang = edge_voice_for_language(language)
            if by_lang is not None:
                return by_lang
        voices = list_edge_voices()
        if not voices:
            raise TTSEngineUnavailableError("Edge TTS voice catalog is empty")
        return voices[0]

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
                "edge-tts/soundfile not installed (pip install -e '.[edge]')"
            )
        if profile is not None:
            raise TTSEngineError("Edge TTS cannot clone voices and never accepts reference audio")
        primary = self._resolve_primary_voice(voice_id, language)
        rate_label = self._rate_string(rate)
        segments = segment_mixed_script_text(text, primary) or [(text, primary.short_name)]
        for segment_text, short_name in segments:
            if not segment_text.strip():
                continue
            if self._synthesizer is not None:
                audio = await self._synthesizer(segment_text, short_name, rate_label)
                pcm16 = decode_audio_to_pcm16(audio)
                if pcm16:
                    yield AudioChunk(pcm16=pcm16, sample_rate=24000)
                continue
            async for pcm16 in self._stream_default_pcm(segment_text, short_name, rate_label):
                yield AudioChunk(pcm16=pcm16, sample_rate=24000)

    @staticmethod
    def locale_for_language(language: str | None) -> str:
        return normalize_language_tag(language)
