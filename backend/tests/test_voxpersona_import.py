from __future__ import annotations

import base64
import io
import json
import math
import sqlite3
import struct
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "voxforge_persona_bundle.voxpersona"


def _make_wav_bytes(duration_s: float = 0.5, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    n_samples = int(duration_s * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = int(12000 * math.sin(2 * math.pi * 220 * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _make_pcm16_bytes(duration_s: float = 0.25, sample_rate: int = 24000) -> bytes:
    frames = bytearray()
    for i in range(int(duration_s * sample_rate)):
        val = int(12000 * math.sin(2 * math.pi * 180 * i / sample_rate))
        frames.extend(struct.pack("<h", val))
    return bytes(frames)


def _load_canonical_bundle() -> dict[str, object]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _read_voice_metadata(db_path: Path, profile_id: str) -> dict[str, str]:
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT metadata_json FROM voice_profiles WHERE id = ?", (profile_id,)
        ).fetchone()
    assert row is not None
    raw: dict[str, object] = json.loads(row[0])
    return {str(k): str(v) for k, v in raw.items()}


def _make_voxpersona_payload(profile_id: str = "voice-alex") -> dict[str, object]:
    wav_bytes = _make_wav_bytes()
    return {
        "id": profile_id,
        "name": "Alex Studio",
        "engine_id": "qwen3-tts",
        "description": "Warm natural cloned voice",
        "language": "en-US",
        "gender": "male",
        "reference_audio_base64": base64.b64encode(wav_bytes).decode("ascii"),
        "reference_transcript": "Hello from my portable voice profile.",
        "embedding": [0.1, -0.2, 0.3],
        "metadata": {"origin": "voxforge"},
    }


def test_import_voxpersona_multipart_and_persists_across_restart(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    payload = _make_voxpersona_payload("voice-alex")
    # Include UTF-8 BOM to verify Windows/PowerShell-saved bundles parse cleanly.
    raw_json = b"\xef\xbb\xbf" + json.dumps(payload).encode("utf-8")

    app1 = create_app(settings=settings, probe_gpu=False)
    with TestClient(app1) as client:
        resp = client.post(
            "/api/voices/import",
            files={"file": ("alex.voxpersona", raw_json, "application/json")},
        )
        assert resp.status_code == 201, resp.text
        imported = resp.json()
        assert imported["id"] == "voice-alex"
        assert imported["name"] == "Alex Studio"
        assert imported["source"] == "voxpersona"
        assert imported["reference_transcript"] == "Hello from my portable voice profile."
        assert (tmp_path / "voices" / "voice-alex" / "ref.wav").is_file()

    # Fresh app instance pointing at same data_dir verifies SQLite durability without VoxForge.
    app2 = create_app(settings=settings, probe_gpu=False)
    with TestClient(app2) as client:
        listed = client.get("/api/voices")
        assert listed.status_code == 200
        voices = listed.json()["voices"]
        ids = {v["id"] for v in voices}
        assert "voice-alex" in ids
        # Built-in presets always available too.
        assert any(v["source"] == "preset" for v in voices)


def test_import_voxpersona_rejects_invalid_payloads(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        # Bad base64
        bad_b64 = client.post(
            "/api/voices/import",
            json={
                "name": "Broken",
                "reference_audio_base64": "!!!not-base64!!!",
            },
        )
        assert bad_b64.status_code == 422

        # Non-audio bytes
        not_audio = client.post(
            "/api/voices/import",
            json={
                "name": "TextAsAudio",
                "reference_audio_base64": base64.b64encode(b"plain text").decode("ascii"),
            },
        )
        assert not_audio.status_code == 422


def test_delete_imported_voice_and_protect_preset(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        resp = client.post("/api/voices/import", json=_make_voxpersona_payload("temp-voice"))
        assert resp.status_code == 201
        assert (tmp_path / "voices" / "temp-voice" / "ref.wav").is_file()

        deleted = client.delete("/api/voices/temp-voice")
        assert deleted.status_code == 204
        assert not (tmp_path / "voices" / "temp-voice").exists()

        # Built-in preset cannot be deleted.
        preset_del = client.delete("/api/voices/kokoro-af_heart")
        assert preset_del.status_code == 400


def test_import_voxforge_nested_persona_bundle_fixture(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    raw_json = FIXTURE_PATH.read_bytes()
    fixture = _load_canonical_bundle()

    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        resp = client.post(
            "/api/voices/import",
            files={"file": ("anjali.voxpersona", raw_json, "application/json")},
        )
        assert resp.status_code == 201, resp.text
        imported = resp.json()
        assert imported["id"] == "vp_voxforge_ml_01"
        assert imported["name"] == "Anjali Warm"
        assert imported["source"] == "voxpersona"
        assert imported["language"] == "ml-IN"
        assert imported["gender"] == "female"
        assert imported["has_embedding"] is True
        assert imported["ready"] is True
        assert "indicf5" in imported["compatible_engines"]
        assert "omnivoice" in imported["compatible_engines"]
        assert "qwen3-tts" not in imported["compatible_engines"]
        assert imported["fallback_only"] is True
        assert imported["reference_transcript"] == "നമസ്കാരം, ഞാൻ അഞ്ജലി."

        ref_wav = tmp_path / "voices" / "vp_voxforge_ml_01" / "ref.wav"
        assert ref_wav.is_file()
        with wave.open(str(ref_wav), "rb") as wf:
            assert wf.getframerate() == 24000
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getnframes() > 0

    metadata = _read_voice_metadata(settings.db_path, "vp_voxforge_ml_01")
    assert metadata["origin"] == "voxforge"
    assert metadata["voxpersona_format_version"] == "1"
    assert json.loads(metadata["voxpersona_prosody_defaults"]) == fixture["prosody_defaults"]
    assert metadata["voxpersona_avatar_base64"] == fixture["avatar_base64"]
    assert metadata["voxpersona_created_at"] == "2026-12-20T10:15:30Z"
    assert metadata["voxpersona_refined_at"] == "2026-12-21T08:00:00Z"
    assert metadata["voxpersona_sample_count"] == "3"
    assert metadata["voxpersona_version"] == "2"
    assert metadata["voxpersona_similarity_score"] == "0.94"
    assert json.loads(metadata["voxpersona_clone_capabilities"]) == [
        "cross-lingual",
        "emotion-transfer",
    ]

    # Fresh app instance reads the persisted canonical import without VoxForge.
    app2 = create_app(settings=settings, probe_gpu=False)
    with TestClient(app2) as client:
        listed = client.get("/api/voices")
        assert listed.status_code == 200
        ids = {v["id"] for v in listed.json()["voices"]}
        assert "vp_voxforge_ml_01" in ids


def test_import_canonical_bundle_with_additional_samples_and_hex_audio(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    bundle = _load_canonical_bundle()
    wav_bytes = _make_wav_bytes(0.3)
    bundle["additional_reference_audio_base64"] = [
        wav_bytes.hex(),  # VoxForge legacy hex encoding
        base64.b64encode(wav_bytes).decode("ascii"),
    ]
    # Canonical profile in the fixture already carries primary audio; also verify
    # envelope-level hex payload works on a fresh profile id.
    bundle["profile"]["id"] = "vp_voxforge_extra"  # type: ignore[index]
    bundle["profile"]["reference_audio_base64"] = wav_bytes.hex()  # type: ignore[index]

    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        resp = client.post("/api/voices/import", json=bundle)
        assert resp.status_code == 201, resp.text
        assert resp.json()["id"] == "vp_voxforge_extra"

    voice_dir = tmp_path / "voices" / "vp_voxforge_extra"
    assert (voice_dir / "ref.wav").is_file()
    assert (voice_dir / "ref_extra_1.wav").is_file()
    assert (voice_dir / "ref_extra_2.wav").is_file()

    metadata = _read_voice_metadata(settings.db_path, "vp_voxforge_extra")
    extra_wavs = json.loads(metadata["voxpersona_additional_reference_wavs"])
    assert len(extra_wavs) == 2
    assert all(Path(path).is_file() for path in extra_wavs)


def test_import_legacy_flat_hex_and_raw_pcm16_hex_audio(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    wav_hex = _make_wav_bytes(0.3).hex()
    pcm_hex = _make_pcm16_bytes(0.25).hex()

    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        wav_resp = client.post(
            "/api/voices/import",
            json={
                "id": "legacy-hex-wav",
                "name": "Legacy Hex WAV",
                "reference_audio_base64": wav_hex,
            },
        )
        assert wav_resp.status_code == 201, wav_resp.text

        pcm_resp = client.post(
            "/api/voices/import",
            json={
                "id": "legacy-hex-pcm",
                "name": "Legacy Hex PCM",
                "reference_audio_base64": pcm_hex,
            },
        )
        assert pcm_resp.status_code == 201, pcm_resp.text

    for voice_id in ("legacy-hex-wav", "legacy-hex-pcm"):
        ref_wav = tmp_path / "voices" / voice_id / "ref.wav"
        assert ref_wav.is_file()
        with wave.open(str(ref_wav), "rb") as wf:
            assert wf.getframerate() == 24000
            assert wf.getnchannels() == 1
            assert wf.getnframes() > 0


def test_import_rejects_future_version_path_only_and_excess_samples(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        future = _load_canonical_bundle()
        future["format_version"] = 2
        future_resp = client.post("/api/voices/import", json=future)
        assert future_resp.status_code == 422
        future_detail = future_resp.json()["detail"]
        assert future_detail["code"] == "VALIDATION_ERROR"
        assert any("format_version" in item["msg"] for item in future_detail["details"])

        # A bundle that carries only a filesystem path must never read local files.
        local_wav = tmp_path / "secret.wav"
        local_wav.write_bytes(_make_wav_bytes(0.2))
        path_only = _load_canonical_bundle()
        path_only["profile"]["id"] = "vp_path_only"  # type: ignore[index]
        path_only["profile"].pop("reference_audio_base64")  # type: ignore[union-attr]
        path_only["profile"]["reference_audio_path"] = str(local_wav)  # type: ignore[index]
        path_resp = client.post("/api/voices/import", json=path_only)
        assert path_resp.status_code == 422
        path_detail = path_resp.json()["detail"]
        assert path_detail["code"] == "VALIDATION_ERROR"
        assert any("path-only" in item["msg"] for item in path_detail["details"])
        assert not (tmp_path / "voices" / "vp_path_only").exists()

        too_many = _load_canonical_bundle()
        sample = base64.b64encode(_make_wav_bytes(0.2)).decode("ascii")
        too_many["profile"]["id"] = "vp_too_many"  # type: ignore[index]
        too_many["additional_reference_audio_base64"] = [sample] * 9
        too_many_resp = client.post("/api/voices/import", json=too_many)
        assert too_many_resp.status_code == 422
        assert not (tmp_path / "voices" / "vp_too_many").exists()

        listed = client.get("/api/voices").json()["voices"]
        assert all(v["id"] not in {"vp_path_only", "vp_too_many"} for v in listed)
