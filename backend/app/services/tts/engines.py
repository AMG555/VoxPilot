from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import logging
import re
import shutil
import tempfile
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import numpy as np

from app.db.repositories import VoiceProfileRecord
from app.services.engine_catalog import (
    QWEN_LANGUAGES,
    capabilities_for_spec,
    require_engine_spec,
    weight_path_candidates,
    weights_installed,
)
from app.services.language import (
    UND_LANGUAGE,
    base_language,
    normalize_language_tag,
)
from app.services.tts.audio_codec import float_to_pcm16
from app.services.tts.base import (
    AudioChunk,
    SpeakerCacheManager,
    TTSCapabilities,
    TTSEngine,
    TTSEngineError,
    TTSEngineUnavailableError,
)
from app.services.tts.omnivoice_fast import OmniFastCancelled, OmniFastDecoder
from app.services.tts.prompt_conditioning import (
    ReferenceSegment,
    select_reference_segment,
)

logger = logging.getLogger(__name__)


def _float_to_pcm16(samples: np.ndarray) -> bytes:
    return float_to_pcm16(samples)


def _caps(engine_id: str) -> TTSCapabilities:
    return capabilities_for_spec(require_engine_spec(engine_id))


def _has_module(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def _weight_file(models_dir: Path, engine_id: str, dest: str) -> Path:
    candidates = weight_path_candidates(models_dir, engine_id, dest)
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


def _weights_ready(engine_id: str, models_dir: Path) -> bool:
    spec = require_engine_spec(engine_id)
    return weights_installed(spec, models_dir)


def _extract_audio_array(value: Any) -> np.ndarray:
    if isinstance(value, (list, tuple)) and value:
        value = value[0]
    if isinstance(value, dict) and "tts_speech" in value:
        value = value["tts_speech"]
    if hasattr(value, "detach"):
        value = value.detach().cpu().numpy()
    arr = np.asarray(value, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return arr
    return np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)


def _level_clone_audio(
    arr: np.ndarray, *, target_rms: float = 0.09, peak_ceiling: float = 0.95
) -> np.ndarray:
    """Raise quiet local-clone output to playback loudness without clipping."""
    if arr.size == 0:
        return arr
    x = arr.astype(np.float32, copy=True)
    x -= float(np.mean(x, dtype=np.float64))
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))
    if rms > 1e-6:
        x *= target_rms / rms
    peak = float(np.max(np.abs(x)))
    if peak > peak_ceiling:
        x *= peak_ceiling / peak
    return x


class PocketTTSEngine(TTSEngine):
    """Kyutai PocketTTS (~100M) fast CPU-first cloning adapter."""

    engine_id = "pocket-tts"
    supports_cloning = True

    def __init__(self, cache: SpeakerCacheManager, models_dir: Path) -> None:
        self._cache = cache
        self._models_dir = models_dir
        self._model: Any = None
        self._voice_states: dict[str, Any] = {}
        self.capabilities = _caps("pocket-tts")

    def is_available(self) -> bool:
        return _has_module("pocket_tts") and _weights_ready("pocket-tts", self._models_dir)

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        from pocket_tts import TTSModel

        self._model = TTSModel.load_model()
        return self._model

    def _get_voice_state(self, model: Any, profile: VoiceProfileRecord) -> Any:
        if profile.id in self._voice_states:
            return self._voice_states[profile.id]
        if not profile.reference_wav_path or not Path(profile.reference_wav_path).is_file():
            raise TTSEngineUnavailableError(f"Missing reference WAV for profile '{profile.id}'")
        state = model.get_state_for_audio_prompt(profile.reference_wav_path)
        self._voice_states[profile.id] = state
        return state

    def _synth_sync(self, text: str, profile: VoiceProfileRecord | None) -> tuple[bytes, int]:
        if profile is None:
            raise TTSEngineUnavailableError("PocketTTS requires an imported .voxpersona profile")
        model = self._load()
        state = self._get_voice_state(model, profile)
        audio_tensor = model.generate_audio(state, text)
        arr = _extract_audio_array(audio_tensor)
        sr = int(getattr(model, "sample_rate", 24000))
        return _float_to_pcm16(arr), sr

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
            raise TTSEngineUnavailableError("pocket-tts package or cloning weights not installed")
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, profile)
        yield AudioChunk(pcm16=pcm16, sample_rate=sr)


_POCKET_LOCAL_PATH_KEYS = frozenset(
    {"weights_path", "weights_path_without_voice_cloning", "tokenizer_path"}
)
_POCKET_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?\u2026\u0964])\s+")
_POCKET_CLAUSE_SPLIT_RE = re.compile(r"(?<=[,;:\u060c\u061b\u0964])\s+")
_POCKET_STREAM_GAIN = 1.8
_POCKET_PEAK_CEILING = 0.95


def _resolve_pocket_config(
    config_path: Path, temp_dir: Path
) -> Path:
    """Copy a Pocket config to a temp file with every local path made absolute.

    Upstream resolves relative ``weights_path`` and ``tokenizer_path`` values
    against the process CWD. The backend never changes global CWD, so resolve
    them beside the downloaded config and refuse any remote reference (no
    automatic model downloads).
    """
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - optional runtime dependency
        raise TTSEngineUnavailableError(
            "pocket-tts requires PyYAML to load local model configs"
        ) from exc

    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise TTSEngineError(
            f"Could not read Pocket TTS config '{config_path}': {exc}"
        ) from exc
    if not isinstance(raw, dict):
        raise TTSEngineError(f"Pocket TTS config '{config_path}' is not a mapping")

    def _walk(node: dict[str, Any]) -> None:
        for key, value in list(node.items()):
            if isinstance(value, dict):
                _walk(value)
                continue
            if not isinstance(value, str) or key not in _POCKET_LOCAL_PATH_KEYS:
                continue
            cleaned = value.strip()
            if not cleaned:
                continue
            lowered = cleaned.lower()
            if lowered.startswith(("http://", "https://", "hf://")):
                raise TTSEngineError(
                    "Pocket TTS multilingual config references a remote file; "
                    "automatic weight downloads are disabled"
                )
            candidate = Path(cleaned)
            if not candidate.is_absolute():
                candidate = config_path.parent / candidate
            resolved = candidate.resolve()
            if not resolved.is_file():
                raise TTSEngineError(
                    f"Pocket TTS config references missing file '{cleaned}'"
                )
            node[key] = str(resolved)

    _walk(raw)
    temp_dir.mkdir(parents=True, exist_ok=True)
    resolved_config = temp_dir / "config.yaml"
    try:
        resolved_config.write_text(
            yaml.safe_dump(raw, sort_keys=False), encoding="utf-8"
        )
    except OSError as exc:
        raise TTSEngineError(
            f"Could not write resolved Pocket TTS config: {exc}"
        ) from exc
    return resolved_config


def _split_pocket_text_by_tokens(
    text: str,
    encode: Callable[[str], list[int]],
    *,
    max_tokens: int,
) -> list[str]:
    """Split text into chunks that stay under Pocket TTS's token ceiling.

    Upstream leaves an oversized sentence unsplit and warns that words may be
    skipped. Split at sentence and clause boundaries first, then words/chars as
    a last resort, and regroup pieces without exceeding ``max_tokens``.
    """
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    cleaned = " ".join(text.split())
    if not cleaned:
        raise TTSEngineError("Text prompt cannot be empty")

    def count(value: str) -> int:
        return len(encode(value))

    if count(cleaned) <= max_tokens:
        return [cleaned]

    def split_by_chars(value: str) -> list[str]:
        pieces: list[str] = []
        remaining = value
        while remaining:
            if count(remaining) <= max_tokens:
                pieces.append(remaining)
                break
            low, high = 1, len(remaining)
            best = 1
            while low <= high:
                mid = (low + high) // 2
                if count(remaining[:mid]) <= max_tokens:
                    best = mid
                    low = mid + 1
                else:
                    high = mid - 1
            piece = remaining[:best].strip()
            if piece:
                pieces.append(piece)
            remaining = remaining[best:].strip()
        return pieces

    def split_by_words(value: str) -> list[str]:
        words = value.split()
        if len(words) <= 1:
            return split_by_chars(value)
        pieces: list[str] = []
        current = ""
        for word in words:
            if count(word) > max_tokens:
                if current:
                    pieces.append(current)
                    current = ""
                pieces.extend(split_by_chars(word))
                continue
            candidate = f"{current} {word}".strip()
            if count(candidate) <= max_tokens:
                current = candidate
            else:
                if current:
                    pieces.append(current)
                current = word
        if current:
            pieces.append(current)
        return pieces

    units: list[str] = []
    for sentence in _POCKET_SENTENCE_SPLIT_RE.split(cleaned):
        sentence = sentence.strip()
        if not sentence:
            continue
        if count(sentence) <= max_tokens:
            units.append(sentence)
            continue
        for clause in _POCKET_CLAUSE_SPLIT_RE.split(sentence):
            clause = clause.strip()
            if not clause:
                continue
            if count(clause) <= max_tokens:
                units.append(clause)
            else:
                units.extend(split_by_words(clause))

    chunks: list[str] = []
    current = ""
    for unit in units:
        if not current:
            current = unit
        elif count(f"{current} {unit}") <= max_tokens:
            current = f"{current} {unit}"
        else:
            chunks.append(current)
            current = unit
    if current:
        chunks.append(current)
    return chunks


def _pocket_stream_pcm16(chunk: Any) -> bytes:
    """Convert a streaming Pocket tensor to PCM with a fixed, non-pumping gain."""
    arr = _extract_audio_array(chunk)
    if arr.size == 0:
        return b""
    peak = float(np.max(np.abs(arr)))
    gain = _POCKET_STREAM_GAIN
    if peak * gain > _POCKET_PEAK_CEILING and peak > 1e-9:
        gain = _POCKET_PEAK_CEILING / peak
    return _float_to_pcm16(arr * gain)


class PocketMultilingualEngine(TTSEngine):
    """Community Pocket TTS multilingual adapter (CPU, 7 languages, streaming)."""

    engine_id = "pocket-tts-multilingual"
    supports_cloning = True

    def __init__(
        self,
        cache: SpeakerCacheManager,
        models_dir: Path,
        *,
        max_chunk_tokens: int = 42,
    ) -> None:
        self._cache = cache
        self._models_dir = models_dir
        self._max_chunk_tokens = max_chunk_tokens
        self._model: Any = None
        self._voice_states: dict[str, Any] = {}
        self._load_lock = threading.Lock()
        self._inference_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._active_stops: set[threading.Event] = set()
        self._config_temp_dir: Path | None = None
        self.capabilities = _caps(self.engine_id)

    def is_available(self) -> bool:
        return _has_module("pocket_tts") and _weights_ready(
            self.engine_id, self._models_dir
        )

    def _config_path(self) -> Path:
        candidates = weight_path_candidates(
            self._models_dir, self.engine_id, "config.yaml"
        )
        for path in candidates:
            if path.is_file():
                return path
        return candidates[0]

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is not None:
                return self._model
            config_path = self._config_path()
            if not config_path.is_file():
                raise TTSEngineUnavailableError(
                    "pocket-tts-multilingual weights are not installed"
                )
            temp_dir = Path(tempfile.mkdtemp(prefix=f"voxpilot-{self.engine_id}-"))
            try:
                resolved_config = _resolve_pocket_config(config_path, temp_dir)
                from pocket_tts import TTSModel

                model = TTSModel.load_model(
                    config=str(resolved_config), quantize=False
                )
                # Force frame-by-frame Mimi decoding (80 ms chunks). Upstream
                # otherwise batches any queued latents into multi-second chunks
                # when its decoder thread starts late, which risks playback
                # underruns on the first turn after a cold model load.
                if hasattr(model, "max_decoder_frames_per_call"):
                    model.max_decoder_frames_per_call = 1
                sample_rate = int(getattr(model, "sample_rate", 0))
                if sample_rate <= 0:
                    raise TTSEngineError(
                        "Pocket TTS returned an invalid sample rate"
                    )
            except Exception as exc:
                shutil.rmtree(temp_dir, ignore_errors=True)
                if isinstance(exc, (TTSEngineError, TTSEngineUnavailableError)):
                    raise
                logger.error(
                    "Failed to load Pocket TTS multilingual model: %s",
                    exc,
                    exc_info=True,
                )
                raise TTSEngineError(
                    f"Failed to load Pocket TTS multilingual model: {exc}"
                ) from exc
            self._config_temp_dir = temp_dir
            self._model = model
            return model

    def _get_voice_state(self, model: Any, profile: VoiceProfileRecord) -> Any:
        with self._state_lock:
            cached = self._voice_states.get(profile.id)
        if cached is not None:
            return cached
        if not profile.reference_wav_path:
            raise TTSEngineUnavailableError(
                "Pocket TTS multilingual requires a .voxpersona reference WAV"
            )
        reference = Path(profile.reference_wav_path)
        if not reference.is_file():
            raise TTSEngineUnavailableError(
                f"Missing reference WAV for profile '{profile.id}'"
            )
        try:
            state = model.get_state_for_audio_prompt(str(reference), truncate=False)
        except Exception as exc:
            logger.error(
                "Pocket TTS voice conditioning failed for %s: %s", profile.id, exc
            )
            raise TTSEngineError(
                f"Pocket TTS could not encode reference voice: {exc}"
            ) from exc
        with self._state_lock:
            if len(self._voice_states) >= 8:
                self._voice_states.pop(next(iter(self._voice_states)))
            self._voice_states[profile.id] = state
        return state

    def _prewarm_sync(self, profile: VoiceProfileRecord | None) -> None:
        if not self.is_available():
            return
        model = self._load()
        if profile is not None and profile.reference_wav_path:
            self._get_voice_state(model, profile)

    async def prewarm(self, profile: VoiceProfileRecord | None = None) -> None:
        await asyncio.to_thread(self._prewarm_sync, profile)

    @staticmethod
    def _token_encoder(model: Any) -> Callable[[str], list[int]]:
        tokenizer = getattr(
            getattr(getattr(model, "flow_lm", None), "conditioner", None),
            "tokenizer",
            None,
        )
        encode = getattr(tokenizer, "encode", None)
        if not callable(encode):
            raise TTSEngineError("Pocket TTS tokenizer is unavailable")

        def _encode(value: str) -> list[int]:
            return list(encode(value))

        return _encode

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
                "pocket-tts-multilingual package or weights not installed"
            )
        if profile is None:
            raise TTSEngineUnavailableError(
                "Pocket TTS multilingual requires an imported .voxpersona profile"
            )
        if not text.strip():
            raise TTSEngineError("Text prompt cannot be empty")

        stop = threading.Event()
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        def emit(item: tuple[str, Any]) -> None:
            with contextlib.suppress(RuntimeError):
                # Event loop already closed during shutdown.
                loop.call_soon_threadsafe(queue.put_nowait, item)

        def worker() -> None:
            try:
                with self._inference_lock:
                    if stop.is_set():
                        return
                    model = self._load()
                    if stop.is_set():
                        return
                    state = self._get_voice_state(model, profile)
                    if stop.is_set():
                        return
                    encode = self._token_encoder(model)
                    segments = _split_pocket_text_by_tokens(
                        text, encode, max_tokens=self._max_chunk_tokens
                    )
                    sample_rate = int(getattr(model, "sample_rate", 24000)) or 24000
                    for segment in segments:
                        if stop.is_set():
                            break
                        stream = model.generate_audio_stream(
                            state, segment, stop=stop
                        )
                        try:
                            for audio in stream:
                                if stop.is_set():
                                    break
                                pcm16 = _pocket_stream_pcm16(audio)
                                if pcm16:
                                    emit(
                                        (
                                            "chunk",
                                            AudioChunk(
                                                pcm16=pcm16, sample_rate=sample_rate
                                            ),
                                        )
                                    )
                        finally:
                            close = getattr(stream, "close", None)
                            if callable(close):
                                close()
            except Exception as exc:
                if isinstance(exc, (TTSEngineError, TTSEngineUnavailableError)):
                    error: Exception = exc
                else:
                    logger.error(
                        "Pocket TTS multilingual synthesis failed: %s",
                        exc,
                        exc_info=True,
                    )
                    error = TTSEngineError(
                        f"Pocket TTS multilingual synthesis failed: {exc}"
                    )
                emit(("error", error))
            finally:
                emit(("done", None))

        with self._state_lock:
            self._active_stops.add(stop)
        thread = threading.Thread(
            target=worker, name=f"{self.engine_id}-synth", daemon=True
        )
        thread.start()
        try:
            while True:
                kind, payload = await queue.get()
                if kind == "chunk":
                    yield payload
                elif kind == "error":
                    if isinstance(payload, Exception):
                        raise payload
                    raise TTSEngineError(str(payload))
                else:
                    break
        finally:
            stop.set()
            with self._state_lock:
                self._active_stops.discard(stop)

    async def aclose(self) -> None:
        with self._state_lock:
            stops = list(self._active_stops)
        for stop in stops:
            stop.set()
        self._voice_states.clear()
        self._model = None
        temp_dir = self._config_temp_dir
        self._config_temp_dir = None
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)


class ChatterboxNanoEngine(TTSEngine):
    """Chatterbox-Nano (110M, MIT) English-only CPU cloning adapter."""

    engine_id = "chatterbox-nano"
    supports_cloning = True

    def __init__(self, device: str, cache: SpeakerCacheManager, models_dir: Path) -> None:
        self._device = device
        self._cache = cache
        self._models_dir = models_dir
        self._model: Any = None
        self._prepared_profiles: set[str] = set()
        self.capabilities = _caps("chatterbox-nano")

    def is_available(self) -> bool:
        return _has_module("chatterbox") and _weights_ready("chatterbox-nano", self._models_dir)

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        from chatterbox.tts import ChatterboxTTS

        self._model = ChatterboxTTS.from_pretrained(device=self._device)
        return self._model

    def _synth_sync(self, text: str, profile: VoiceProfileRecord | None) -> tuple[bytes, int]:
        if profile is None or not profile.reference_wav_path:
            raise TTSEngineUnavailableError("Chatterbox-Nano requires a .voxpersona reference WAV")
        model = self._load()
        if profile.id not in self._prepared_profiles and hasattr(model, "prepare_conditionals"):
            model.prepare_conditionals(profile.reference_wav_path)
            self._prepared_profiles.add(profile.id)
        wav = model.generate(text, audio_prompt_path=profile.reference_wav_path)
        arr = _extract_audio_array(wav)
        sr = int(getattr(model, "sr", 24000))
        return _float_to_pcm16(arr), sr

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
            raise TTSEngineUnavailableError("chatterbox-nano package or weights not installed")
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, profile)
        yield AudioChunk(pcm16=pcm16, sample_rate=sr)


class ChatterboxTurboEngine(TTSEngine):
    """Chatterbox-Turbo (350M) low-latency GPU cloning adapter."""

    engine_id = "chatterbox-turbo"
    supports_cloning = True

    def __init__(self, device: str, cache: SpeakerCacheManager, models_dir: Path) -> None:
        self._device = device
        self._cache = cache
        self._models_dir = models_dir
        self._model: Any = None
        self._prepared_profiles: set[str] = set()
        self.capabilities = _caps("chatterbox-turbo")

    def is_available(self) -> bool:
        return _has_module("chatterbox") and _weights_ready("chatterbox-turbo", self._models_dir)

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        from chatterbox.tts_turbo import ChatterboxTurboTTS

        self._model = ChatterboxTurboTTS.from_pretrained(device=self._device)
        return self._model

    def _synth_sync(self, text: str, profile: VoiceProfileRecord | None) -> tuple[bytes, int]:
        if profile is None or not profile.reference_wav_path:
            raise TTSEngineUnavailableError("Chatterbox-Turbo requires a .voxpersona reference WAV")
        model = self._load()
        if profile.id not in self._prepared_profiles and hasattr(model, "prepare_conditionals"):
            model.prepare_conditionals(profile.reference_wav_path)
            self._prepared_profiles.add(profile.id)
        wav = model.generate(text, audio_prompt_path=profile.reference_wav_path)
        arr = _extract_audio_array(wav)
        sr = int(getattr(model, "sr", 24000))
        return _float_to_pcm16(arr), sr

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
            raise TTSEngineUnavailableError("chatterbox-turbo package or weights not installed")
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, profile)
        yield AudioChunk(pcm16=pcm16, sample_rate=sr)


class ChatterboxMultilingualEngine(TTSEngine):
    """Chatterbox Multilingual (500M, MIT) 23-language cloning adapter."""

    engine_id = "chatterbox-multilingual"
    supports_cloning = True

    def __init__(self, device: str, cache: SpeakerCacheManager, models_dir: Path) -> None:
        self._device = device
        self._cache = cache
        self._models_dir = models_dir
        self._model: Any = None
        self._prepared_profiles: set[str] = set()
        self.capabilities = _caps("chatterbox-multilingual")

    def is_available(self) -> bool:
        return _has_module("chatterbox") and _weights_ready(
            "chatterbox-multilingual", self._models_dir
        )

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS

        self._model = ChatterboxMultilingualTTS.from_pretrained(device=self._device)
        return self._model

    def _synth_sync(
        self,
        text: str,
        profile: VoiceProfileRecord | None,
        language: str | None,
        rate: float = 1.0,
    ) -> tuple[bytes, int]:
        if profile is None or not profile.reference_wav_path:
            raise TTSEngineUnavailableError(
                "Chatterbox Multilingual requires a .voxpersona reference WAV"
            )
        model = self._load()
        lang = base_language(language or profile.language)
        if profile.id not in self._prepared_profiles and hasattr(model, "prepare_conditionals"):
            with contextlib.suppress(TypeError):
                model.prepare_conditionals(
                    profile.reference_wav_path, exaggeration=0.5
                )
            self._prepared_profiles.add(profile.id)
        wav = model.generate(
            text,
            language_id=lang,
            audio_prompt_path=profile.reference_wav_path,
        )
        arr = _extract_audio_array(wav)
        sr = int(getattr(model, "sr", 24000))
        return _float_to_pcm16(arr), sr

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
                "chatterbox-multilingual package or weights not installed"
            )
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, profile, language, rate)
        yield AudioChunk(pcm16=pcm16, sample_rate=sr)


class Qwen3TTSEngine(TTSEngine):
    """Qwen3-TTS zero-shot cloning for its 10 declared languages only."""

    engine_id = "qwen3-tts"
    supports_cloning = True

    def __init__(
        self,
        device: str,
        cache: SpeakerCacheManager,
        models_dir: Path,
        variant: str = "0.6B",
    ) -> None:
        self._device = device
        self._cache = cache
        self._models_dir = models_dir
        self._variant = variant
        self._model: Any = None
        self._prompt_cache: dict[str, Any] = {}
        self.capabilities = _caps("qwen3-tts")

    def is_available(self) -> bool:
        return _has_module("qwen_tts") and _weights_ready("qwen3-tts", self._models_dir)

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        from qwen_tts import Qwen3TTSModel

        repo = (
            "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
            if self._variant.startswith("1.7")
            else "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
        )
        model_dir = self._models_dir / "qwen3-tts"
        source = str(model_dir) if (model_dir / "model.safetensors").is_file() else repo
        self._model = Qwen3TTSModel.from_pretrained(source, device_map=self._device)
        return self._model

    def _synth_sync(
        self,
        text: str,
        profile: VoiceProfileRecord | None,
        language: str | None,
        rate: float = 1.0,
    ) -> tuple[bytes, int]:
        if language:
            lang = base_language(language)
            if lang != "und" and lang not in QWEN_LANGUAGES:
                raise TTSEngineError(
                    f"Qwen3-TTS does not support language '{language}' "
                    f"(supported: {', '.join(QWEN_LANGUAGES)})"
                )
        if profile is None or not profile.reference_wav_path:
            raise TTSEngineUnavailableError("Qwen3-TTS requires a .voxpersona reference WAV")
        model = self._load()
        if profile.id not in self._prompt_cache and hasattr(model, "create_voice_clone_prompt"):
            self._prompt_cache[profile.id] = model.create_voice_clone_prompt(
                ref_audio=profile.reference_wav_path,
                ref_text=profile.reference_transcript or "",
            )
        prompt = self._prompt_cache.get(profile.id)
        if prompt is not None:
            wavs, sr = model.generate_voice_clone(text=text, voice_clone_prompt=prompt)
        else:
            wavs, sr = model.generate_voice_clone(
                text=text,
                ref_audio=profile.reference_wav_path,
                ref_text=profile.reference_transcript or "",
            )
        return _float_to_pcm16(_extract_audio_array(wavs)), int(sr)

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
            raise TTSEngineUnavailableError("qwen-tts package or weights not installed")
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, profile, language, rate)
        yield AudioChunk(pcm16=pcm16, sample_rate=sr)


class IndicF5Engine(TTSEngine):
    """IndicF5 (351M) gated MIT zero-shot cloning for 11 Indic languages."""

    engine_id = "indicf5"
    supports_cloning = True

    def __init__(self, device: str, cache: SpeakerCacheManager, models_dir: Path) -> None:
        self._device = device
        self._cache = cache
        self._models_dir = models_dir
        self._model: Any = None
        self.capabilities = _caps("indicf5")

    def is_available(self) -> bool:
        return _has_module("transformers") and _weights_ready("indicf5", self._models_dir)

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        from transformers import AutoModel

        model_dir = self._models_dir / "indicf5"
        if (model_dir / "model.safetensors").is_file():
            source = str(model_dir)
        else:
            source = "ai4bharat/IndicF5"
        model = AutoModel.from_pretrained(source, trust_remote_code=True)
        if hasattr(model, "eval"):
            model.eval()
        if self._device == "cuda":
            try:
                model = model.to("cuda")
            except Exception as exc:
                logger.warning("IndicF5 CUDA placement failed (%s); using CPU", exc)
        self._model = model
        return model

    def _synth_sync(self, text: str, profile: VoiceProfileRecord | None) -> tuple[bytes, int]:
        if profile is None or not profile.reference_wav_path:
            raise TTSEngineUnavailableError("IndicF5 requires a .voxpersona reference WAV")
        model = self._load()
        kwargs: dict[str, Any] = {"ref_audio_path": profile.reference_wav_path}
        if profile.reference_transcript:
            kwargs["ref_text"] = profile.reference_transcript
        torch_mod = __import__("sys").modules.get("torch")
        ctx = torch_mod.inference_mode() if torch_mod is not None else contextlib.nullcontext()
        with ctx:
            output = model(text, **kwargs)
        arr = _extract_audio_array(output)
        sr = int(getattr(model, "sampling_rate", 24000))
        return _float_to_pcm16(arr), sr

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
            raise TTSEngineUnavailableError("IndicF5 requires transformers and gated weights")
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, profile)
        yield AudioChunk(pcm16=pcm16, sample_rate=sr)


class OmniVoiceEngine(TTSEngine):
    """OmniVoice 600+ language cloning adapter (restricted CC-BY-NC weights)."""

    engine_id = "omnivoice"
    supports_cloning = True
    _FP32_MIN_VRAM_MIB = 3800
    _FP32_MARGIN = 1.05
    _LANGUAGE_ALIASES = {
        "ar": "arb",  # Standard Arabic; OmniVoice lists Arabic variants separately.
        "ne": "npi",  # Nepali
        "tl": "fil",  # Filipino/Tagalog
        "jw": "jv",  # Javanese
    }
    # Region/dialect tags with a more specific OmniVoice language ID. The generic
    # ar-SA/zh-CN defaults still use arb/zh; only explicit regional tags or yue
    # switch dialect.
    _LANGUAGE_DIALECTS = {
        "ar-eg": "arz",
        "ar-ae": "afb",
        "ar-qa": "afb",
        "ar-kw": "afb",
        "ar-bh": "afb",
        "ar-om": "acx",
        "ar-jo": "apc",
        "ar-lb": "apc",
        "ar-sy": "apc",
        "ar-ps": "apc",
        "ar-ma": "ary",
        "ar-eh": "ary",
        "ar-dz": "arq",
        "ar-tn": "aeb",
        "ar-ly": "ayl",
        "ar-sd": "apd",
        "ar-iq": "acm",
        "zh-hk": "yue",
        "yue-hk": "yue",
    }
    # OmniVoice's instruct accents are validated for English speech only. en-US
    # is also the generic tag for base-English STT, so it is deliberately absent:
    # forcing an American accent would override a cloned speaker's natural accent.
    # Explicit regional tags can steer the accent without changing speaker identity.
    _ENGLISH_ACCENT_INSTRUCT = {
        "en-in": "indian accent",
        "en-gb": "british accent",
        "en-au": "australian accent",
        "en-ca": "canadian accent",
    }
    # Snapshot of OmniVoice's LANG_IDS so resolution also works when the
    # optional package is not importable (for example in CI or UI-only installs).
    _FALLBACK_LANGUAGE_IDS = frozenset(
        {
        "aae", "aal", "aao", "ab", "abb", "abn", "abr", "abs", "abv", "acm",
        "acw", "acx", "adf", "adx", "ady", "aeb", "aec", "af", "afb", "afo",
        "ahl", "ahs", "ajg", "aju", "ala", "aln", "alo", "am", "amu", "an",
        "anc", "ank", "anp", "anw", "aom", "apc", "apd", "arb", "arq", "ars",
        "ary", "arz", "as", "ast", "avl", "awo", "ayl", "ayp", "az", "ba",
        "bag", "bas", "bax", "bba", "bbj", "bbl", "bbu", "bce", "bci", "bcs",
        "bcy", "bda", "bde", "bdm", "be", "beb", "bew", "bfd", "bft", "bg",
        "bgp", "bhb", "bhh", "bho", "bhp", "bhr", "bjj", "bjk", "bjn", "bjt",
        "bkh", "bkm", "bky", "bmm", "bmq", "bn", "bnm", "bnn", "bns", "bo",
        "bou", "bqg", "br", "bra", "brh", "bri", "brx", "bs", "bsh", "bsj",
        "bsk", "btm", "btv", "bug", "bum", "buo", "bux", "bwr", "bxf", "byc",
        "bys", "byv", "byx", "bzc", "bzw", "ca", "ccg", "ceb", "cen", "cfa",
        "cgg", "chq", "cjk", "ckb", "ckl", "ckr", "cky", "cnh", "cpy", "cs",
        "cte", "ctl", "cut", "cux", "cv", "cy", "da", "dag", "dar", "dav",
        "dbd", "dcc", "de", "deg", "dgh", "dgo", "dje", "dmk", "dml", "dru",
        "dty", "dua", "dv", "dyu", "dzg", "ebr", "ebu", "ego", "eiv", "eko",
        "ekr", "el", "elm", "en", "eo", "es", "esu", "et", "eto", "ets",
        "etu", "eu", "ewo", "ext", "eyo", "fa", "fan", "fat", "ff", "ffm",
        "fi", "fia", "fil", "fip", "fkk", "fmp", "fr", "fub", "fuc", "fue",
        "fuf", "fuh", "fui", "fuq", "fuv", "fy", "ga", "gbm", "gbr", "gby",
        "gcc", "gdf", "gej", "ges", "ggg", "gid", "gig", "giz", "gjk", "gju",
        "gl", "glw", "gn", "gol", "gom", "gsl", "gu", "gui", "gur", "guz",
        "gv", "gwc", "gwe", "gwt", "gya", "gyz", "ha", "hah", "hao", "haw",
        "haz", "hbb", "he", "hem", "hi", "hia", "hkk", "hla", "hno", "hoj",
        "hr", "hsb", "ht", "hu", "hue", "hul", "hux", "hwo", "hy", "hz",
        "ia", "ibb", "id", "ida", "idu", "ig", "ijc", "ijn", "ik", "ikw",
        "is", "ish", "iso", "it", "its", "itw", "itz", "ja", "jal", "jax",
        "jgo", "jmx", "jns", "jqr", "juk", "juo", "jv", "ka", "kab", "kai",
        "kaj", "kam", "kbd", "kbl", "kbt", "kcq", "kdh", "kea", "keu", "kfe",
        "kfk", "kfp", "khg", "khw", "kj", "kjc", "kjk", "kk", "kln", "kls",
        "km", "kmr", "kmy", "kn", "kna", "knn", "ko", "kol", "koo", "kpo",
        "kqo", "ks", "ksd", "ksf", "kto", "kuh", "kvx", "kw", "kwm", "kxp",
        "ky", "kyx", "lag", "lb", "lcm", "ldb", "lg", "lij", "lir", "lkb",
        "lla", "ln", "lnu", "lo", "loa", "lrk", "lss", "lt", "ltg", "lto",
        "lua", "luo", "lus", "lv", "lwg", "mab", "maf", "mai", "mau", "max",
        "mbo", "mcf", "mcn", "mcx", "mdd", "mde", "mdf", "mek", "mer", "meu",
        "mfm", "mfn", "mfo", "mfv", "mgg", "mgi", "mhk", "mhr", "mi", "mig",
        "miu", "mk", "mkf", "mki", "ml", "mlq", "mn", "mne", "mni", "mqy",
        "mr", "mrj", "mrr", "mrt", "ms", "mse", "msh", "msw", "mt", "mtr",
        "mtu", "mtx", "mua", "mug", "mui", "mve", "mvy", "mxs", "mxu", "mxy",
        "my", "myv", "mzl", "nal", "nan", "nap", "nb", "nbh", "ncf", "nco",
        "ncx", "ndi", "ng", "ngi", "nhg", "nhi", "nhn", "nhq", "nja", "nl",
        "nla", "nlv", "nmg", "nmz", "nn", "nnh", "no", "noe", "npi", "nso",
        "ny", "nyu", "oc", "odk", "odu", "ogo", "om", "orc", "oru", "ory",
        "os", "pa", "pbs", "pbt", "pbu", "pcm", "pex", "phl", "phr", "pip",
        "piy", "pko", "pl", "plk", "plt", "pmq", "pms", "pmy", "pnb", "poc",
        "poe", "pow", "prq", "ps", "pst", "pt", "pua", "pwn", "qug", "qum",
        "qup", "qur", "qus", "quv", "qux", "quy", "qva", "qvi", "qvj", "qvl",
        "qwa", "qws", "qxa", "qxp", "qxt", "qxu", "qxw", "rag", "rm", "ro",
        "rob", "rof", "roo", "rth", "ru", "rup", "rw", "sa", "sah", "sat",
        "sau", "say", "sbn", "sc", "scl", "scn", "sd", "sei", "shu", "si",
        "sip", "siw", "sjr", "sk", "skg", "skr", "sl", "sn", "snc", "snk",
        "so", "sol", "sps", "sq", "sr", "src", "sro", "ssi", "ste", "sua",
        "sv", "sva", "sw", "szy", "ta", "tan", "tar", "tay", "tbf", "tcf",
        "tcy", "tdn", "tdx", "te", "tg", "tgc", "th", "the", "thq", "thr",
        "thv", "ti", "tig", "tio", "tk", "tkg", "tkt", "tli", "tlp", "tn",
        "tok", "tpl", "tpz", "tqp", "tr", "trp", "trq", "trv", "trw", "tt",
        "ttj", "ttr", "ttu", "tui", "tul", "tuq", "tuv", "tuy", "tvo", "tvu",
        "tw", "twu", "txs", "txy", "udl", "ug", "uk", "uki", "umb", "ur",
        "ush", "uz", "uzn", "vai", "var", "ver", "vi", "vmc", "vmj", "vmm",
        "vmp", "vmz", "vot", "vro", "wbl", "wci", "weo", "wes", "wja", "wji",
        "wo", "wof", "xh", "xhe", "xka", "xmf", "xmv", "xmw", "xpe", "xti",
        "xtu", "yaq", "yav", "yay", "ydd", "ydg", "yer", "yes", "yi", "yo",
        "yue", "zga", "zgh", "zh", "zoc", "zoh", "zor", "zpv", "zpy", "ztg",
        "ztn", "ztp", "zts", "ztu", "zu", "zza",
        }
    )
    def __init__(
        self,
        device: str,
        cache: SpeakerCacheManager,
        models_dir: Path,
        *,
        restricted_acknowledged: bool = False,
        num_step_override: int = 0,
    ) -> None:
        self._device = device
        self._cache = cache
        self._models_dir = models_dir
        self._restricted_acknowledged = restricted_acknowledged
        self._num_step_override = self._sanitize_num_step_override(num_step_override)
        self._model: Any = None
        self._load_lock = threading.Lock()
        self._prompt_lock = threading.Lock()
        # CUDA model state and graph capture are single-owner. The asyncio router
        # lock releases when a superseded turn's task is cancelled, but that
        # cancelled ``asyncio.to_thread`` worker keeps running until it observes
        # the cancellation event; this thread lock keeps actual GPU work serial.
        self._synth_lock = threading.Lock()
        self._prompt_cache: dict[str, Any] = {}
        self._fast_decoder: OmniFastDecoder | None = None
        self.capabilities = _caps("omnivoice")

    def is_available(self) -> bool:
        return (
            self._restricted_acknowledged
            and _has_module("omnivoice")
            and _weights_ready("omnivoice", self._models_dir)
        )

    def set_restricted_acknowledged(self, value: bool) -> None:
        self._restricted_acknowledged = bool(value)

    @staticmethod
    def _sanitize_num_step_override(value: Any) -> int:
        if isinstance(value, (bool, float)):
            return 0
        try:
            steps = int(value)
        except (TypeError, ValueError):
            return 0
        if steps == 0 or 4 <= steps <= 64:
            return steps
        return 0

    def set_num_step_override(self, value: int) -> None:
        """Override bundle num_step for faster/lower-quality synthesis (0 = bundle)."""
        self._num_step_override = self._sanitize_num_step_override(value)

    def _resolve_num_step(self, profile: VoiceProfileRecord) -> int:
        if self._num_step_override:
            return self._num_step_override
        raw = (profile.metadata or {}).get("num_step", 16)
        try:
            return max(4, min(64, int(raw)))
        except (TypeError, ValueError):
            return 16

    @staticmethod
    def _probe_matmul_rate(torch_mod: Any, dtype: Any) -> float | None:
        try:
            import time

            size = 2048
            a = torch_mod.randn((size, size), device="cuda", dtype=dtype)
            b = torch_mod.randn((size, size), device="cuda", dtype=dtype)
            for _ in range(2):
                a @ b
            torch_mod.cuda.synchronize()
            start = time.perf_counter()
            for _ in range(4):
                a @ b
            torch_mod.cuda.synchronize()
            elapsed = time.perf_counter() - start
            return 4.0 / elapsed if elapsed > 0 else None
        except Exception:
            return None

    @classmethod
    def _pick_cuda_dtype(cls, torch_mod: Any) -> Any:
        """Pick the fastest CUDA matmul dtype for OmniVoice (600M params).

        GTX 16xx has no tensor cores: bf16/fp16 are emulated and fp32 wins by
        ~10% end-to-end, costing ~2.4 GiB for weights instead of ~1.2 GiB.
        Keep fp32 only when there is enough VRAM, and require a clear margin
        over the best half-precision dtype so 8+ GiB tensor-core cards stay on
        bf16.
        """
        major = 0
        vram_mib = 0
        try:
            major, _ = torch_mod.cuda.get_device_capability(0)
            vram_mib = int(
                torch_mod.cuda.get_device_properties(0).total_memory // (1024 * 1024)
            )
        except Exception:
            pass
        bf16_ok = False
        try:
            probe = getattr(torch_mod.cuda, "is_bf16_supported", None)
            if callable(probe):
                bf16_ok = bool(probe())
            elif major >= 8:
                bf16_ok = True
        except Exception:
            bf16_ok = major >= 8

        fp16_rate = cls._probe_matmul_rate(torch_mod, torch_mod.float16)
        bf16_rate = (
            cls._probe_matmul_rate(torch_mod, torch_mod.bfloat16) if bf16_ok else None
        )
        fp32_rate = (
            cls._probe_matmul_rate(torch_mod, torch_mod.float32)
            if vram_mib >= cls._FP32_MIN_VRAM_MIB
            else None
        )
        best_half = bf16_rate if bf16_rate is not None else fp16_rate
        if fp32_rate is not None and (
            best_half is None or fp32_rate >= best_half * cls._FP32_MARGIN
        ):
            return torch_mod.float32
        if bf16_rate is not None and (fp16_rate is None or bf16_rate >= fp16_rate * 0.9):
            return torch_mod.bfloat16
        if fp16_rate is not None:
            return torch_mod.float16
        return torch_mod.bfloat16 if major >= 8 else torch_mod.float16

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is not None:
                return self._model
            return self._load_unlocked()

    def _load_unlocked(self) -> Any:
        import torch
        from omnivoice import OmniVoice

        model_dir = self._models_dir / "omnivoice"
        source = (
            str(model_dir)
            if (model_dir / "model.safetensors").is_file()
            else "k2-fsa/OmniVoice"
        )
        dtype: Any = None
        vram_mib = 0
        if self._device == "cuda" and torch.cuda.is_available():
            vram_mib = int(torch.cuda.get_device_properties(0).total_memory // (1024 * 1024))
            dtype = self._pick_cuda_dtype(torch)
            logger.info(
                "Loading OmniVoice on CUDA (%d MiB VRAM, dtype=%s)",
                vram_mib,
                dtype,
            )
        attempts: list[dict[str, Any]] = [
            {
                "device_map": self._device,
                "load_asr": False,
                "low_cpu_mem_usage": True,
                **({"dtype": dtype} if dtype is not None else {}),
            }
        ]
        offload_dir = model_dir / ".offload"
        if self._device == "cuda":
            offload_dir.mkdir(parents=True, exist_ok=True)
            gpu_budget = max(1400, int((vram_mib or 4096) * 0.72))
            attempts.append(
                {
                    "device_map": "auto",
                    "max_memory": {0: f"{gpu_budget}MiB", "cpu": "6144MiB"},
                    "offload_folder": str(offload_dir),
                    "load_asr": False,
                    "low_cpu_mem_usage": True,
                    **({"dtype": dtype} if dtype is not None else {}),
                }
            )
        elif self._device == "cpu":
            offload_dir.mkdir(parents=True, exist_ok=True)
            attempts.append(
                {
                    "device_map": "auto",
                    "max_memory": {"cpu": "2400MiB"},
                    "offload_folder": str(offload_dir),
                    "load_asr": False,
                    "low_cpu_mem_usage": True,
                }
            )

        last_exc: Exception | None = None
        model: Any = None
        for kwargs in attempts:
            try:
                model = OmniVoice.from_pretrained(source, **kwargs)
                break
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "OmniVoice load attempt failed (device_map=%s, dtype=%s): %s",
                    kwargs.get("device_map"),
                    kwargs.get("dtype"),
                    exc,
                )
                if "No module named" in str(exc):
                    raise
                if torch.cuda.is_available():
                    try:
                        torch.cuda.empty_cache()
                    except Exception as cache_exc:
                        logger.debug("CUDA cache cleanup failed: %s", cache_exc)
        if model is None:
            raise TTSEngineUnavailableError(
                f"Failed to load OmniVoice model: {last_exc}"
            ) from last_exc
        if self._device == "cuda" and vram_mib and vram_mib < 6144:
            tokenizer = getattr(model, "audio_tokenizer", None)
            if tokenizer is not None and hasattr(tokenizer, "to"):
                try:
                    tokenizer.to("cpu")
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                    logger.info(
                        "Offloaded OmniVoice audio tokenizer to CPU on %d MiB VRAM GPU",
                        vram_mib,
                    )
                except Exception as exc:
                    logger.warning("Could not offload OmniVoice audio tokenizer to CPU: %s", exc)
        self._model = model
        self._fast_decoder = OmniFastDecoder(model, self._device)
        return model

    @staticmethod
    def _resolve_language(language: str) -> str | None:
        normalized = normalize_language_tag(language)
        if normalized == UND_LANGUAGE:
            return None
        lowered = normalized.lower()
        dialect = OmniVoiceEngine._LANGUAGE_DIALECTS.get(lowered)
        base = base_language(normalized)
        try:
            from omnivoice.utils.lang_map import LANG_IDS

            known: set[str] | frozenset[str] = LANG_IDS
        except Exception as exc:
            # Keep language resolution deterministic without the optional
            # omnivoice package (lazy engine extras / CI).
            logger.debug("OmniVoice language map unavailable, using bundled fallback: %s", exc)
            known = OmniVoiceEngine._FALLBACK_LANGUAGE_IDS
        if dialect is not None and dialect in known:
            return dialect
        if base in known:
            return base
        if normalized in known:
            return normalized
        # Whisper/STT sometimes returns ISO 639 macrolanguage codes that
        # OmniVoice omits in favour of a more specific language ID.
        alias = OmniVoiceEngine._LANGUAGE_ALIASES.get(base)
        if alias is not None and alias in known:
            return alias
        return None

    @staticmethod
    def _resolve_instruct(language: str) -> str | None:
        normalized = normalize_language_tag(language)
        if normalized == UND_LANGUAGE:
            return None
        return OmniVoiceEngine._ENGLISH_ACCENT_INSTRUCT.get(normalized.lower())

    def _conditioning_inputs(
        self, profile: VoiceProfileRecord
    ) -> tuple[Any, str, ReferenceSegment | None]:
        transcript = profile.reference_transcript or ""
        path = profile.reference_wav_path
        if not path:
            return path, transcript, None
        try:
            segment = select_reference_segment(path, transcript)
        except Exception as exc:
            logger.warning(
                "OmniVoice reference slicing failed for %s; using full reference: %s",
                profile.id,
                exc,
            )
            return path, transcript, None
        if segment is None:
            return path, transcript, None
        logger.info(
            "OmniVoice conditioning slice %.2fs (reference %.2fs, %.2f-%.2fs, %d chars)",
            segment.duration_s,
            segment.source_duration_s,
            segment.start_s,
            segment.end_s,
            len(segment.transcript),
        )
        return (segment.waveform, segment.sample_rate), segment.transcript, segment

    def _get_prompt(self, model: Any, profile: VoiceProfileRecord) -> Any:
        transcript = profile.reference_transcript or ""
        key = f"{profile.id}:{profile.reference_wav_path}:{transcript}"
        with self._prompt_lock:
            cached = self._prompt_cache.get(key)
        if cached is not None:
            return cached
        with self._prompt_lock:
            cached = self._prompt_cache.get(key)
            if cached is not None:
                return cached
            creator = getattr(model, "create_voice_clone_prompt", None)
            if creator is None:
                return None
            ref_audio, ref_text, _segment = self._conditioning_inputs(profile)
            prompt = creator(
                ref_audio=ref_audio,
                ref_text=ref_text,
                preprocess_prompt=True,
            )
            if len(self._prompt_cache) >= 8:
                self._prompt_cache.pop(next(iter(self._prompt_cache)))
            self._prompt_cache[key] = prompt
            return prompt

    def _prewarm_sync(self, profile: VoiceProfileRecord | None) -> None:
        if not self.is_available():
            return
        with self._synth_lock:
            model = self._load()
            if profile is not None and profile.reference_wav_path:
                self._get_prompt(model, profile)

    async def prewarm(self, profile: VoiceProfileRecord | None = None) -> None:
        """Load weights and encode the clone prompt before the first live turn."""
        await asyncio.to_thread(self._prewarm_sync, profile)

    def _synth_sync(
        self,
        text: str,
        profile: VoiceProfileRecord | None,
        language: str | None,
        rate: float = 1.0,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bytes, int] | None:
        if not self._restricted_acknowledged:
            raise TTSEngineUnavailableError(
                "OmniVoice weights are CC-BY-NC restricted; explicit acknowledgment is required"
            )
        if profile is None or not profile.reference_wav_path:
            raise TTSEngineUnavailableError("OmniVoice requires a .voxpersona reference WAV")
        cancel = cancel_event.is_set if cancel_event is not None else None
        with self._synth_lock:
            if cancel is not None and cancel():
                return None
            model = self._load()
            raw_language = language or profile.language
            lang: str | None = self._resolve_language(raw_language)
            instruct = self._resolve_instruct(raw_language)
            logger.debug(
                "OmniVoice synthesis tag=%s omni_language=%s instruct=%s chars=%d",
                raw_language,
                lang,
                instruct,
                len(text),
            )
            prompt = self._get_prompt(model, profile)
            num_step = self._resolve_num_step(profile)
            speed = max(0.5, min(2.0, float(rate)))
            kwargs: dict[str, Any] = {
                "text": text,
                "language": lang,
                "num_step": num_step,
                "speed": speed,
            }
            if instruct is not None:
                kwargs["instruct"] = instruct
            if prompt is not None:
                kwargs["voice_clone_prompt"] = prompt
            else:
                ref_audio, ref_text, _segment = self._conditioning_inputs(profile)
                kwargs["ref_audio"] = ref_audio
                kwargs["ref_text"] = ref_text
            torch_mod = __import__("sys").modules.get("torch")
            ctx = (
                torch_mod.inference_mode()
                if torch_mod is not None
                else contextlib.nullcontext()
            )
            arr = np.zeros(0, dtype=np.float32)
            with ctx:
                for seed in (0, 1, 42):
                    if cancel is not None and cancel():
                        return None
                    if torch_mod is not None:
                        torch_mod.manual_seed(seed)
                        if torch_mod.cuda.is_available():
                            torch_mod.cuda.manual_seed_all(seed)
                    result: Any = None
                    if self._fast_decoder is not None:
                        try:
                            result = self._fast_decoder.generate(
                                text=text,
                                language=lang,
                                voice_clone_prompt=prompt,
                                ref_audio=kwargs.get("ref_audio"),
                                ref_text=kwargs.get("ref_text"),
                                num_step=num_step,
                                speed=speed,
                                instruct=instruct,
                                cancel=cancel,
                            )
                        except OmniFastCancelled:
                            return None
                        except Exception as exc:
                            logger.warning(
                                "OmniVoice fast decode failed; falling back to full generate: %s",
                                exc,
                            )
                            self._fast_decoder = None
                            result = None
                    if result is None:
                        if cancel is not None and cancel():
                            return None
                        result = model.generate(**kwargs)
                    if cancel is not None and cancel():
                        return None
                    arr = _extract_audio_array(result)
                    if arr.size > 0 and float(np.max(np.abs(arr))) > 1e-7:
                        break
            sr = int(getattr(model, "sampling_rate", 24000))
            return _float_to_pcm16(_level_clone_audio(arr)), sr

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
                "OmniVoice requires opt-in restricted-license acknowledgment, the package, "
                "and downloaded weights"
            )
        cancel_event = threading.Event()
        task = asyncio.ensure_future(
            asyncio.to_thread(
                self._synth_sync, text, profile, language, rate, cancel_event
            )
        )
        try:
            result = await task
        except asyncio.CancelledError:
            # A barge-in cancels the async step while the executor thread keeps
            # running; signal it to exit at the next denoising step.
            cancel_event.set()
            raise
        if result is None:
            return
        pcm16, sr = result
        yield AudioChunk(pcm16=pcm16, sample_rate=sr)


_KOKORO_LANG_MAP: dict[str, str] = {
    "en-us": "en-us",
    "en-gb": "en-gb",
    "es": "es",
    "es-es": "es",
    "fr": "fr-fr",
    "fr-fr": "fr-fr",
    "hi": "hi",
    "hi-in": "hi",
    "it": "it",
    "it-it": "it",
    "ja": "ja",
    "ja-jp": "ja",
    "pt": "pt-br",
    "pt-br": "pt-br",
    "zh": "zh",
    "zh-cn": "zh",
}


class KokoroEngine(TTSEngine):
    """Fast CPU/entry-GPU Kokoro-82M ONNX preset engine."""

    engine_id = "kokoro"
    supports_cloning = False

    def __init__(self, models_dir: Path) -> None:
        self._models_dir = models_dir
        self._kokoro: Any = None
        self.capabilities = _caps("kokoro")

    def _model_paths(self) -> tuple[Path, Path]:
        return (
            _weight_file(self._models_dir, "kokoro", "kokoro-v1.0.onnx"),
            _weight_file(self._models_dir, "kokoro", "voices-v1.0.bin"),
        )

    def is_available(self) -> bool:
        model_file, voices_file = self._model_paths()
        return (
            _has_module("kokoro_onnx")
            and model_file.is_file()
            and voices_file.is_file()
        )

    def _load(self) -> Any:
        if self._kokoro is not None:
            return self._kokoro
        from kokoro_onnx import Kokoro

        model_file, voices_file = self._model_paths()
        self._kokoro = Kokoro(str(model_file), str(voices_file))
        return self._kokoro

    def _synth_sync(
        self, text: str, voice_id: str, rate: float, language: str | None
    ) -> tuple[bytes, int]:
        kokoro = self._load()
        speaker = voice_id.removeprefix("kokoro-") or "af_heart"
        lang_raw = (language or "").lower()
        if not lang_raw:
            lang_raw = "en-gb" if voice_id.startswith("kokoro-b") else "en-us"
        kokoro_lang = _KOKORO_LANG_MAP.get(lang_raw)
        if kokoro_lang is None:
            kokoro_lang = _KOKORO_LANG_MAP.get(base_language(lang_raw), "en-us")
        samples, sr = kokoro.create(text, voice=speaker, speed=rate, lang=kokoro_lang)
        return _float_to_pcm16(np.asarray(samples, dtype=np.float32)), int(sr)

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
            raise TTSEngineUnavailableError("kokoro-onnx package or model weights not installed")
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, voice_id, rate, language)
        yield AudioChunk(pcm16=pcm16, sample_rate=sr)


_PIPER_VOICE_FILES: dict[str, str] = {
    "piper-en-lessac": "en_US-lessac-medium.onnx",
    "piper-ml-arjun": "ml_IN-arjun-medium.onnx",
}


class PiperEngine(TTSEngine):
    """Ultra-lightweight offline CPU Piper ONNX preset engine."""

    engine_id = "piper"
    supports_cloning = False

    def __init__(self, models_dir: Path) -> None:
        self._models_dir = models_dir
        self._voices: dict[str, Any] = {}
        self.capabilities = _caps("piper")

    def _onnx_path(self, voice_id: str = "", language: str | None = None) -> Path:
        filename = _PIPER_VOICE_FILES.get(voice_id)
        if filename is None:
            lang = base_language(language or "")
            if lang == "ml" or voice_id.startswith("piper-ml"):
                filename = "ml_IN-arjun-medium.onnx"
            else:
                filename = "en_US-lessac-medium.onnx"
        return _weight_file(self._models_dir, "piper", filename)

    def is_available(self) -> bool:
        if not _has_module("piper"):
            return False
        return any(
            _weight_file(self._models_dir, "piper", filename).is_file()
            for filename in ("en_US-lessac-medium.onnx", "ml_IN-arjun-medium.onnx")
        )

    def _synth_sync(
        self, text: str, voice_id: str, language: str | None
    ) -> tuple[bytes, int]:
        onnx_path = self._onnx_path(voice_id, language)
        if not onnx_path.is_file():
            raise TTSEngineUnavailableError(
                f"Piper voice weight '{onnx_path.name}' is not installed"
            )
        from piper.voice import PiperVoice

        voice = self._voices.get(str(onnx_path))
        if voice is None:
            voice = PiperVoice.load(str(onnx_path))
            self._voices[str(onnx_path)] = voice
        chunks = [chunk.audio_int16_bytes for chunk in voice.synthesize(text)]
        sr = int(getattr(voice.config, "sample_rate", 22050))
        return b"".join(chunks), sr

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
            raise TTSEngineUnavailableError("piper-tts package or ONNX weight not installed")
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, voice_id, language)
        yield AudioChunk(pcm16=pcm16, sample_rate=sr)
