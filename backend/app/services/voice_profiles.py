from __future__ import annotations

import base64
import binascii
import io
import json
import re
import shutil
import string
import wave
from pathlib import Path

import numpy as np

from app.db.repositories import VoiceProfileRecord, VoiceRepository, utc_now_iso
from app.models.voice import VoiceProfileOut, VoxPersonaBundle
from app.services.engine_catalog import (
    clone_priority,
    compatible_preset_engine_ids,
)
from app.services.tts.edge_voices import build_edge_presets, is_edge_voice_id

MAX_REF_AUDIO_BYTES = 25 * 1024 * 1024
TARGET_SAMPLE_RATE = 24000
LEGACY_PCM_SAMPLE_RATE = 24000
MIN_LEGACY_PCM_BYTES = 4800  # 0.1 s of 24 kHz PCM16
_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_AUDIO_CONTAINER_PREFIXES = (
    b"RIFF",
    b"RIFX",
    b"RF64",
    b"fLaC",
    b"OggS",
    b"ID3",
    b"\xff\xfb",
    b"\xff\xf3",
    b"\xff\xf2",
    b"\xff\xfa",
)


class VoiceBundleError(ValueError):
    """Raised when an imported .voxpersona bundle is malformed or invalid."""


class PresetProtectedError(ValueError):
    """Raised when attempting to delete a built-in preset voice."""


def _preset(
    *,
    id: str,
    name: str,
    engine_id: str,
    language: str,
    gender: str | None,
    description: str,
) -> VoiceProfileOut:
    compatible = compatible_preset_engine_ids(language)
    if engine_id not in compatible:
        compatible.insert(0, engine_id)
    return VoiceProfileOut(
        id=id,
        name=name,
        source="preset",
        engine_id=engine_id,
        language=language,
        gender=gender,
        description=description,
        compatible_engines=compatible,
        ready=True,
        created_at="2026-01-01T00:00:00Z",
    )


BUILTIN_PRESETS: tuple[VoiceProfileOut, ...] = (
    _preset(
        id="kokoro-af_heart",
        name="Heart (Warm Female)",
        engine_id="kokoro",
        language="en-US",
        gender="female",
        description="Expressive natural preset voice running on CPU or entry GPU.",
    ),
    _preset(
        id="kokoro-af_bella",
        name="Bella (Clear Studio)",
        engine_id="kokoro",
        language="en-US",
        gender="female",
        description="Crisp conversational preset voice.",
    ),
    _preset(
        id="kokoro-am_adam",
        name="Adam (Calm Male)",
        engine_id="kokoro",
        language="en-US",
        gender="male",
        description="Balanced male preset voice.",
    ),
    _preset(
        id="kokoro-bf_emma",
        name="Emma (British Female)",
        engine_id="kokoro",
        language="en-GB",
        gender="female",
        description="British English preset voice.",
    ),
    _preset(
        id="piper-en-lessac",
        name="Lessac (Fast CPU)",
        engine_id="piper",
        language="en-US",
        gender="female",
        description="Ultra-fast offline CPU voice.",
    ),
    _preset(
        id="piper-ml-arjun",
        name="Arjun (Malayalam CPU)",
        engine_id="piper",
        language="ml-IN",
        gender="male",
        description="Local Malayalam CPU preset (ml_IN-arjun-medium). No cloning.",
    ),
    _preset(
        id="kokoro-hf_alpha",
        name="Swara (Hindi Female)",
        engine_id="kokoro",
        language="hi-IN",
        gender="female",
        description="Local Hindi preset voice on Kokoro.",
    ),
    _preset(
        id="kokoro-ef_dora",
        name="Dora (Spanish Female)",
        engine_id="kokoro",
        language="es-ES",
        gender="female",
        description="Local Spanish preset voice on Kokoro.",
    ),
    _preset(
        id="kokoro-ff_siwis",
        name="Siwis (French Female)",
        engine_id="kokoro",
        language="fr-FR",
        gender="female",
        description="Local French preset voice on Kokoro.",
    ),
    _preset(
        id="kokoro-if_sara",
        name="Sara (Italian Female)",
        engine_id="kokoro",
        language="it-IT",
        gender="female",
        description="Local Italian preset voice on Kokoro.",
    ),
    _preset(
        id="kokoro-jf_alpha",
        name="Alpha (Japanese Female)",
        engine_id="kokoro",
        language="ja-JP",
        gender="female",
        description="Local Japanese preset voice on Kokoro.",
    ),
    _preset(
        id="kokoro-pf_dora",
        name="Dora (Portuguese Female)",
        engine_id="kokoro",
        language="pt-BR",
        gender="female",
        description="Local Brazilian Portuguese preset voice on Kokoro.",
    ),
    _preset(
        id="kokoro-zf_xiaoxiao",
        name="Xiaoxiao (Chinese Female)",
        engine_id="kokoro",
        language="zh-CN",
        gender="female",
        description="Local Mandarin preset voice on Kokoro.",
    ),
)

BUILTIN_PRESET_IDS = frozenset(p.id for p in BUILTIN_PRESETS)


def find_preset(voice_id: str, *, edge_enabled: bool = False) -> VoiceProfileOut | None:
    for preset in BUILTIN_PRESETS:
        if preset.id == voice_id:
            return preset
    if edge_enabled and is_edge_voice_id(voice_id):
        for preset in build_edge_presets():
            if preset.id == voice_id:
                return preset
    return None


def sanitize_profile_id(raw_id: str | None, fallback_name: str) -> str:
    candidate = (raw_id or fallback_name).strip().lower()
    cleaned = _SAFE_ID_RE.sub("-", candidate).strip("-_")
    if not cleaned:
        raise VoiceBundleError("Profile ID or name must contain alphanumeric characters")
    if cleaned in BUILTIN_PRESET_IDS:
        raise VoiceBundleError(f"Profile ID '{cleaned}' collides with a built-in preset")
    return cleaned[:80]


def _strip_audio_prefix(raw: str) -> str:
    payload = raw.strip()
    if payload.startswith("data:") and "," in payload:
        payload = payload.split(",", 1)[1].strip()
    return payload


def _decode_hex_candidate(payload: str) -> bytes | None:
    if len(payload) < 2 or len(payload) % 2 != 0:
        return None
    if not all(ch in string.hexdigits for ch in payload):
        return None
    try:
        return bytes.fromhex(payload)
    except ValueError:
        return None


def _decode_base64_candidate(payload: str) -> bytes | None:
    compact = "".join(payload.split())
    if not compact or len(compact) % 4 == 1:
        return None
    padded = compact + "=" * (-len(compact) % 4)
    try:
        return base64.b64decode(padded, altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        return None


def _looks_like_audio_container(data: bytes) -> bool:
    if any(data.startswith(prefix) for prefix in _AUDIO_CONTAINER_PREFIXES):
        return True
    return len(data) >= 12 and data[4:8] == b"ftyp"


def _decode_audio_candidates(
    raw_payload: str, field_name: str = "reference_audio_base64"
) -> list[bytes]:
    """Decode base64, URL-safe base64, data-URI, or VoxForge legacy hex audio."""
    payload = _strip_audio_prefix(raw_payload)
    if not payload:
        raise VoiceBundleError(f"{field_name} is empty")
    if len(payload) > 2 * MAX_REF_AUDIO_BYTES + 4096:
        raise VoiceBundleError(f"{field_name} exceeds 25 MB limit")

    decoded: list[bytes] = []
    for candidate in (_decode_hex_candidate(payload), _decode_base64_candidate(payload)):
        if candidate is None or not candidate or candidate in decoded:
            continue
        if len(candidate) > MAX_REF_AUDIO_BYTES:
            raise VoiceBundleError(f"{field_name} exceeds 25 MB limit")
        decoded.append(candidate)

    if not decoded:
        raise VoiceBundleError(f"Invalid base64 or hex encoding in {field_name}")

    # Prefer payloads that already carry a known audio container magic; keep
    # remaining candidates as fallbacks (ambiguous hex/base64 strings).
    return sorted(decoded, key=lambda item: 0 if _looks_like_audio_container(item) else 1)


def decode_base64_audio(raw_b64: str) -> bytes:
    """Decode the primary audio candidate (base64/data-URI/legacy hex)."""
    return _decode_audio_candidates(raw_b64)[0]


def _pcm_to_mono_float(audio_bytes: bytes) -> tuple[np.ndarray, int]:
    """Decode WAV (or soundfile-supported container) into normalized float32 mono."""
    if audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                rate = wf.getframerate()
                frames = wf.readframes(wf.getnframes())
        except wave.Error as exc:
            raise VoiceBundleError(f"Invalid WAV stream: {exc}") from exc

        if sampwidth == 2:
            samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        elif sampwidth == 4:
            samples = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
        elif sampwidth == 1:
            samples = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        else:
            raise VoiceBundleError(f"Unsupported WAV sample width: {sampwidth * 8}-bit")

        if channels > 1:
            samples = samples.reshape(-1, channels).mean(axis=1)
        return samples, rate

    # Try optional soundfile for FLAC/OGG/MP3 containers if installed.
    try:
        import soundfile as sf

        data, rate = sf.read(io.BytesIO(audio_bytes), dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        return mono, int(rate)
    except ImportError as exc:
        raise VoiceBundleError(
            "Reference audio must be WAV PCM (install soundfile for FLAC/OGG decoding)"
        ) from exc
    except Exception as exc:
        raise VoiceBundleError(f"Unrecognized or corrupt audio payload: {exc}") from exc


def _wrap_legacy_pcm16_as_wav(raw_pcm: bytes) -> bytes:
    if len(raw_pcm) < MIN_LEGACY_PCM_BYTES or len(raw_pcm) % 2 != 0:
        raise VoiceBundleError("Legacy PCM16 audio payload is too short or not 16-bit aligned")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(LEGACY_PCM_SAMPLE_RATE)
        wf.writeframes(raw_pcm)
    return buf.getvalue()


def _normalize_audio_bytes_to_wav(raw_audio: bytes) -> bytes:
    """Trim silence, peak-normalize, resample to 24 kHz mono, and encode WAV bytes."""
    samples, src_rate = _pcm_to_mono_float(raw_audio)
    if samples.size == 0 or src_rate <= 0:
        raise VoiceBundleError("Reference audio contains no audio samples")

    # Trim leading/trailing near-silence while keeping non-empty guard.
    non_silent = np.where(np.abs(samples) > 0.004)[0]
    if non_silent.size > 0:
        pad = min(int(0.05 * src_rate), int(non_silent[0]))
        start = max(0, int(non_silent[0]) - pad)
        end = min(samples.size, int(non_silent[-1]) + int(0.08 * src_rate))
        samples = samples[start:end]

    if src_rate != TARGET_SAMPLE_RATE and samples.size > 1:
        new_len = max(1, int(round(samples.size * TARGET_SAMPLE_RATE / src_rate)))
        old_idx = np.linspace(0.0, 1.0, samples.size, dtype=np.float64)
        new_idx = np.linspace(0.0, 1.0, new_len, dtype=np.float64)
        samples = np.interp(new_idx, old_idx, samples).astype(np.float32)

    peak = float(np.max(np.abs(samples)))
    if peak > 1e-6:
        samples = (samples / peak) * 0.92

    pcm16 = np.clip(samples * 32767.0, -32768, 32767).astype(np.int16)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TARGET_SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _normalize_payload_to_wav(
    raw_payload: str, field_name: str = "reference_audio_base64"
) -> bytes:
    """Decode any supported audio encoding and return normalized 24 kHz mono WAV bytes."""
    candidates = _decode_audio_candidates(raw_payload, field_name)
    last_error: VoiceBundleError | None = None
    for candidate in candidates:
        try:
            return _normalize_audio_bytes_to_wav(candidate)
        except VoiceBundleError as exc:
            last_error = exc

    # VoxForge legacy profiles may store raw PCM16 hex without a RIFF header.
    hex_candidate = _decode_hex_candidate(_strip_audio_prefix(raw_payload))
    if (
        hex_candidate is not None
        and len(hex_candidate) >= MIN_LEGACY_PCM_BYTES
        and len(hex_candidate) % 2 == 0
    ):
        try:
            return _normalize_audio_bytes_to_wav(_wrap_legacy_pcm16_as_wav(hex_candidate))
        except VoiceBundleError as exc:
            last_error = exc

    detail = str(last_error) if last_error is not None else "unrecognized audio payload"
    raise VoiceBundleError(f"{field_name}: {detail}")


def _write_voice_wav(profile_id: str, wav_bytes: bytes, voices_dir: Path, filename: str) -> Path:
    if "/" in filename or "\\" in filename or filename in {"", ".", ".."}:
        raise VoiceBundleError("Invalid voice audio filename")
    root = voices_dir.resolve()
    target_dir = (root / profile_id).resolve()
    if root not in target_dir.parents:
        raise VoiceBundleError("Invalid voice storage path")
    target_dir.mkdir(parents=True, exist_ok=True)
    wav_path = target_dir / filename
    wav_path.write_bytes(wav_bytes)
    return wav_path


def normalize_reference_wav(
    profile_id: str, raw_audio: bytes, voices_dir: Path, *, filename: str = "ref.wav"
) -> Path:
    """Normalize already-decoded audio bytes and store safely under data/voices/<id>/."""
    wav_bytes = _normalize_audio_bytes_to_wav(raw_audio)
    return _write_voice_wav(profile_id, wav_bytes, voices_dir, filename)


def compatible_clone_engines(language: str) -> list[str]:
    return clone_priority(language)


def record_to_out(
    record: VoiceProfileRecord,
    *,
    available_engine_ids: set[str] | None = None,
) -> VoiceProfileOut:
    compatible = compatible_clone_engines(record.language)
    available = (
        [engine_id for engine_id in compatible if engine_id in available_engine_ids]
        if available_engine_ids is not None
        else []
    )
    return VoiceProfileOut(
        id=record.id,
        name=record.name,
        source="voxpersona",
        engine_id=record.engine_id,
        language=record.language,
        gender=record.gender,
        description=record.description,
        reference_transcript=record.reference_transcript,
        has_embedding=bool(record.embedding),
        compatible_engines=compatible,
        available_engines=available,
        fallback_only=not available,
        ready=bool(record.reference_wav_path and Path(record.reference_wav_path).is_file()),
        created_at=record.created_at,
    )


def _build_voice_metadata(bundle: VoxPersonaBundle, extra_wavs: list[str]) -> dict[str, str]:
    metadata = dict(bundle.metadata)
    metadata["voxpersona_format_version"] = str(bundle.format_version)
    metadata["voxpersona_prosody_defaults"] = bundle.prosody_defaults.model_dump_json()
    if bundle.avatar_base64:
        metadata["voxpersona_avatar_base64"] = bundle.avatar_base64.strip()
    if extra_wavs:
        metadata["voxpersona_additional_reference_wavs"] = json.dumps(extra_wavs)
    if bundle.clone_capabilities:
        metadata["voxpersona_clone_capabilities"] = json.dumps(bundle.clone_capabilities)
    if bundle.similarity_score is not None:
        metadata["voxpersona_similarity_score"] = str(bundle.similarity_score)
    metadata["voxpersona_sample_count"] = str(bundle.sample_count)
    metadata["voxpersona_version"] = str(bundle.version)
    if bundle.created_at:
        metadata["voxpersona_created_at"] = bundle.created_at
    if bundle.refined_at:
        metadata["voxpersona_refined_at"] = bundle.refined_at
    return metadata


async def import_voxpersona_bundle(
    bundle: VoxPersonaBundle,
    repo: VoiceRepository,
    voices_dir: Path,
    *,
    available_engine_ids: set[str] | None = None,
) -> VoiceProfileOut:
    """Validate, extract, normalize, and store an imported .voxpersona bundle."""
    profile_id = sanitize_profile_id(bundle.id, bundle.name)
    if bundle.reference_audio_base64 is None:
        raise VoiceBundleError("Bundle must inline reference audio as reference_audio_base64")

    # Validate and normalize every sample in memory before touching disk so a bad
    # secondary sample cannot leave a half-imported voice behind.
    primary_wav = _normalize_payload_to_wav(bundle.reference_audio_base64, "reference_audio_base64")
    extra_wav_payloads = [
        _normalize_payload_to_wav(payload, f"additional_reference_audio_base64[{index}]")
        for index, payload in enumerate(bundle.additional_reference_audio_base64)
    ]

    wav_path = _write_voice_wav(profile_id, primary_wav, voices_dir, "ref.wav")
    voice_dir = wav_path.parent
    for stale_extra in voice_dir.glob("ref_extra_*.wav"):
        stale_extra.unlink(missing_ok=True)
    extra_paths: list[str] = []
    for index, wav_bytes in enumerate(extra_wav_payloads, start=1):
        extra_path = _write_voice_wav(
            profile_id, wav_bytes, voices_dir, f"ref_extra_{index}.wav"
        )
        extra_paths.append(str(extra_path))

    record = VoiceProfileRecord(
        id=profile_id,
        name=bundle.name.strip(),
        source="voxpersona",
        engine_id=bundle.engine_id,
        language=bundle.language,
        gender=bundle.gender,
        description=bundle.description,
        reference_wav_path=str(wav_path),
        reference_transcript=bundle.reference_transcript,
        embedding=bundle.embedding,
        metadata=_build_voice_metadata(bundle, extra_paths),
        created_at=utc_now_iso(),
    )
    saved = await repo.upsert_profile(record)
    return record_to_out(saved, available_engine_ids=available_engine_ids)


async def list_all_voices(
    repo: VoiceRepository,
    *,
    available_engine_ids: set[str] | None = None,
    edge_enabled: bool = False,
) -> list[VoiceProfileOut]:
    available = available_engine_ids or set()
    imported = [
        record_to_out(rec, available_engine_ids=available)
        for rec in await repo.list_profiles()
    ]
    presets: list[VoiceProfileOut] = []
    for preset in BUILTIN_PRESETS:
        engine_ready = preset.engine_id in available
        presets.append(
            preset.model_copy(
                update={
                    "available_engines": [preset.engine_id] if engine_ready else [],
                    "fallback_only": False,
                }
            )
        )
    if edge_enabled:
        edge_ready = "edge-tts" in available
        presets.extend(
            preset.model_copy(
                update={"available_engines": ["edge-tts"] if edge_ready else []}
            )
            for preset in build_edge_presets()
        )
    return [*imported, *presets]


async def delete_imported_voice(
    profile_id: str,
    repo: VoiceRepository,
    voices_dir: Path,
) -> bool:
    if profile_id in BUILTIN_PRESET_IDS or is_edge_voice_id(profile_id):
        raise PresetProtectedError("Built-in preset voices cannot be deleted")
    deleted = await repo.delete_profile(profile_id)
    if not deleted:
        return False

    root = voices_dir.resolve()
    target_dir = (root / profile_id).resolve()
    if root in target_dir.parents and target_dir.exists():
        shutil.rmtree(target_dir)
    return True
