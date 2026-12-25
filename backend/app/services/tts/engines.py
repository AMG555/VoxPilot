from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import logging
from collections.abc import AsyncIterator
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
from app.services.language import base_language
from app.services.tts.audio_codec import float_to_pcm16
from app.services.tts.base import (
    AudioChunk,
    SpeakerCacheManager,
    TTSCapabilities,
    TTSEngine,
    TTSEngineError,
    TTSEngineUnavailableError,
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
    if isinstance(value, tuple) and value:
        value = value[0]
    if isinstance(value, list) and value:
        value = value[0]
    if hasattr(value, "detach"):
        value = value.detach().cpu().numpy()
    arr = np.asarray(value, dtype=np.float32)
    return arr.reshape(-1)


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
        self, text: str, profile: VoiceProfileRecord | None, language: str | None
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
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, profile, language)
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
        self, text: str, profile: VoiceProfileRecord | None, language: str | None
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
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, profile, language)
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

    def __init__(
        self,
        device: str,
        cache: SpeakerCacheManager,
        models_dir: Path,
        *,
        restricted_acknowledged: bool = False,
    ) -> None:
        self._device = device
        self._cache = cache
        self._models_dir = models_dir
        self._restricted_acknowledged = restricted_acknowledged
        self._model: Any = None
        self.capabilities = _caps("omnivoice")

    def is_available(self) -> bool:
        return (
            self._restricted_acknowledged
            and _has_module("omnivoice")
            and _weights_ready("omnivoice", self._models_dir)
        )

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        from omnivoice import OmniVoice

        model_dir = self._models_dir / "omnivoice"
        if (model_dir / "model.safetensors").is_file():
            source = str(model_dir)
        else:
            source = "k2-fsa/OmniVoice"
        self._model = OmniVoice.from_pretrained(
            source,
            device_map=self._device,
            load_asr=False,
            low_cpu_mem_usage=True,
        )
        return self._model

    def _synth_sync(
        self, text: str, profile: VoiceProfileRecord | None, language: str | None
    ) -> tuple[bytes, int]:
        if not self._restricted_acknowledged:
            raise TTSEngineUnavailableError(
                "OmniVoice weights are CC-BY-NC restricted; explicit acknowledgment is required"
            )
        if profile is None or not profile.reference_wav_path:
            raise TTSEngineUnavailableError("OmniVoice requires a .voxpersona reference WAV")
        model = self._load()
        lang = base_language(language or profile.language)
        kwargs: dict[str, Any] = {
            "text": text,
            "language": lang,
            "ref_audio": profile.reference_wav_path,
            "ref_text": profile.reference_transcript or "",
        }
        torch_mod = __import__("sys").modules.get("torch")
        ctx = torch_mod.inference_mode() if torch_mod is not None else contextlib.nullcontext()
        with ctx:
            result = model.generate(**kwargs)
        arr = _extract_audio_array(result)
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
            raise TTSEngineUnavailableError(
                "OmniVoice requires opt-in restricted-license acknowledgment, the package, "
                "and downloaded weights"
            )
        pcm16, sr = await asyncio.to_thread(self._synth_sync, text, profile, language)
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
