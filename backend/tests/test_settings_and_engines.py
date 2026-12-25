from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_settings_validation_persistence_and_redaction(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        initial = client.get("/api/settings")
        assert initial.status_code == 200
        body = initial.json()
        assert body["language_directive"] == "auto"
        assert body["voice_fallback_mode"] == "language_fallback"
        assert body["edge_tts_enabled"] is False
        assert body["stt_remote_rescue"]["enabled"] is False
        assert "configured stt endpoint" in body["remote_stt_disclosure"].lower()

        bad_lang = client.patch("/api/settings", json={"language_directive": "not a tag!"})
        assert bad_lang.status_code == 422
        assert bad_lang.json()["detail"]["code"] == "INVALID_LANGUAGE_TAG"

        bad_engine = client.patch("/api/settings", json={"tts_preferred_engine": "nope"})
        assert bad_engine.status_code == 422
        assert bad_engine.json()["detail"]["code"] == "INVALID_ENGINE"

        bad_url = client.patch(
            "/api/settings",
            json={"remote_stt": {"enabled": True, "base_url": "ftp://bad.example"}},
        )
        assert bad_url.status_code == 422
        assert bad_url.json()["detail"]["code"] == "INVALID_BASE_URL"

        patched = client.patch(
            "/api/settings",
            json={
                "language_directive": "ml",
                "voice_fallback_mode": "strict",
                "tts_preferred_engine": "piper-tts",
                "edge_tts_enabled": True,
                "remote_stt": {
                    "enabled": True,
                    "base_url": "https://stt.example/v1/",
                    "model": "whisper-large",
                    "api_key": "stt-secret",
                },
                "stt_remote_rescue": {"enabled": True, "min_audio_seconds": 0.5},
                "remote_tts": {
                    "enabled": True,
                    "base_url": "https://tts.example/v1",
                    "model": "tts-1",
                    "voice_map": {" ml-IN ": " ml-voice ", "": "drop"},
                    "api_key": "tts-secret",
                },
            },
        )
        assert patched.status_code == 200, patched.text
        payload = patched.json()
        assert payload["language_directive"] == "ml-IN"
        assert payload["voice_fallback_mode"] == "strict"
        assert payload["tts_preferred_engine"] == "piper"
        assert payload["edge_tts_enabled"] is True
        assert payload["remote_stt"]["base_url"] == "https://stt.example/v1"
        assert payload["remote_stt"]["has_api_key"] is True
        assert payload["stt_remote_rescue"] == {"enabled": True, "min_audio_seconds": 0.5}
        assert payload["remote_tts"]["voice_map"] == {"ml-IN": "ml-voice"}
        assert payload["has_remote_stt_key"] is True
        assert payload["has_remote_tts_key"] is True
        assert "stt-secret" not in patched.text
        assert "tts-secret" not in patched.text

        # TTS router config follows runtime settings.
        assert app.state.tts_router._preferred_engine == "piper"
        assert app.state.tts_router._fallback_mode == "strict"
        assert app.state.tts_router._edge_tts_enabled is True

        info = client.get("/api/system/info")
        assert info.status_code == 200
        info_body = info.json()
        assert info_body["language_directive"] == "ml-IN"
        assert info_body["voice_fallback_mode"] == "strict"
        assert info_body["stt_remote_rescue_enabled"] is True
        assert info_body["edge_tts_enabled"] is True

        # Clearing the key via empty string removes it and reports has_api_key false.
        cleared = client.patch("/api/settings", json={"remote_stt": {"api_key": ""}})
        assert cleared.status_code == 200
        assert cleared.json()["has_remote_stt_key"] is False
        assert cleared.json()["remote_stt"]["has_api_key"] is False

        # Settings survive restart in the same data dir; key presence persists.
        client.patch("/api/settings", json={"remote_tts": {"api_key": ""}})
        assert client.patch(
            "/api/settings", json={"remote_stt": {"api_key": "keep-me"}}
        ).status_code == 200

    restarted = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(restarted) as client2:
        reloaded = client2.get("/api/settings").json()
        assert reloaded["language_directive"] == "ml-IN"
        assert reloaded["voice_fallback_mode"] == "strict"
        assert reloaded["tts_preferred_engine"] == "piper"
        assert reloaded["edge_tts_enabled"] is True
        assert reloaded["remote_stt"]["enabled"] is True
        assert reloaded["remote_stt"]["base_url"] == "https://stt.example/v1"
        assert reloaded["remote_stt"]["has_api_key"] is True
        assert reloaded["remote_tts"]["voice_map"] == {"ml-IN": "ml-voice"}
        assert "keep-me" not in client2.get("/api/settings").text


def test_engines_api_catalog_and_install_errors(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        resp = client.get("/api/engines")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["hardware_tier"].startswith("tier_")
        assert data["tier_label"].startswith("Tier ")
        engines = data["engines"]
        by_id = {e["id"]: e for e in engines}
        assert {"piper", "edge-tts", "omnivoice", "qwen3-tts"}.issubset(by_id)

        edge = by_id["edge-tts"]
        assert edge["supports_cloning"] is False
        assert edge["remote_disabled"] is True
        assert edge["status"] == "remote_disabled"
        omnivoice = by_id["omnivoice"]
        assert omnivoice["restricted"] is True
        assert omnivoice["requires_ack"] is True
        assert "CC-BY-NC" in omnivoice["license"] or "NC" in omnivoice["license"]
        qwen = by_id["qwen3-tts"]
        assert "ml-IN" not in qwen["languages"]

        # Edge becomes enabled after explicit toggle.
        client.patch("/api/settings", json={"edge_tts_enabled": True})
        engines2 = client.get("/api/engines").json()["engines"]
        edge2 = next(e for e in engines2 if e["id"] == "edge-tts")
        assert edge2["remote_disabled"] is False
        assert edge2["status"] == "ready"

        # Unknown engine 404.
        missing = client.post("/api/engines/not-an-engine/install", json={})
        assert missing.status_code == 404
        assert missing.json()["detail"]["code"] == "ENGINE_NOT_FOUND"

        # Restricted engine requires explicit acknowledgment.
        restricted = client.post("/api/engines/omnivoice/install", json={})
        assert restricted.status_code == 422
        assert restricted.json()["detail"]["code"] == "RESTRICTED_LICENSE_NOT_ACCEPTED"

        # Gated weights require manual install.
        manual = client.post("/api/engines/indicf5/install", json={})
        assert manual.status_code == 409
        assert manual.json()["detail"]["code"] == "ENGINE_MANUAL_INSTALL_REQUIRED"

        # Unknown job.
        job = client.get("/api/engines/jobs/job-nope")
        assert job.status_code == 404
        assert job.json()["detail"]["code"] == "ENGINE_JOB_NOT_FOUND"
        cancel = client.post("/api/engines/jobs/job-nope/cancel")
        assert cancel.status_code == 404
        assert cancel.json()["detail"]["code"] == "ENGINE_JOB_NOT_FOUND"
