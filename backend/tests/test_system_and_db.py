from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import Database
from app.main import create_app
from app.services.hardware import classify_hardware

_NO_SIMD = {"avx": False, "avx2": False, "avx512": False, "neon": False}


def test_hardware_tier_classification() -> None:
    minimal = classify_hardware(
        cpu_cores=4, ram_mb=4096, cuda_available=False, vram_mb=0, simd=_NO_SIMD
    )
    assert minimal.tier == "tier_1_minimal"
    assert minimal.tier_label == "Tier 1 Minimal"
    assert minimal.stt_device == "cpu"
    assert minimal.stt_model == "base"
    assert minimal.recommended_clone_tts is None
    assert minimal.recommended_preset_tts == "piper"
    assert "piper" in minimal.recommended_tts_engines

    standard = classify_hardware(
        cpu_cores=8,
        ram_mb=8192,
        cuda_available=False,
        vram_mb=0,
        simd={**_NO_SIMD, "avx2": True},
    )
    assert standard.tier == "tier_2_standard"
    assert standard.stt_device == "cpu"
    assert standard.stt_model == "small"
    assert standard.tts_device == "cpu"
    assert standard.recommended_clone_tts == "chatterbox-nano"
    assert standard.recommended_preset_tts == "kokoro"

    # 6 GB RAM without SIMD also crosses into Tier 2.
    ram_standard = classify_hardware(
        cpu_cores=4, ram_mb=6144, cuda_available=False, vram_mb=0, simd=_NO_SIMD
    )
    assert ram_standard.tier == "tier_2_standard"

    # 4 GB VRAM keeps STT on CPU int8 so cloned TTS has VRAM headroom.
    pro_gpu = classify_hardware(
        cpu_cores=8, ram_mb=16384, cuda_available=True, vram_mb=4096, gpu_name="GTX 1650"
    )
    assert pro_gpu.tier == "tier_3_pro"
    assert pro_gpu.stt_device == "cpu"
    assert pro_gpu.stt_model == "small"
    assert pro_gpu.tts_device == "cuda"
    assert pro_gpu.recommended_clone_tts == "qwen3-tts"

    # 12 GB RAM without a GPU also qualifies as Tier 3.
    ram_pro = classify_hardware(
        cpu_cores=8, ram_mb=12288, cuda_available=False, vram_mb=0, simd=_NO_SIMD
    )
    assert ram_pro.tier == "tier_3_pro"
    assert ram_pro.tts_device == "cpu"

    enterprise = classify_hardware(
        cpu_cores=16, ram_mb=16384, cuda_available=True, vram_mb=8192, gpu_name="RTX 4070"
    )
    assert enterprise.tier == "tier_4_enterprise"
    assert enterprise.tier_label == "Tier 4 Enterprise"
    assert enterprise.stt_device == "cuda"
    assert enterprise.stt_model == "large-v3-turbo"
    assert enterprise.tts_device == "cuda"
    assert enterprise.recommended_clone_tts == "qwen3-tts"

    # 8 GB VRAM with only 8 GB RAM is not Tier 4.
    not_enterprise = classify_hardware(
        cpu_cores=16, ram_mb=8192, cuda_available=True, vram_mb=8192
    )
    assert not_enterprise.tier == "tier_3_pro"

    mps_enterprise = classify_hardware(
        cpu_cores=10,
        ram_mb=16384,
        cuda_available=False,
        vram_mb=0,
        mps_available=True,
    )
    assert mps_enterprise.tier == "tier_4_enterprise"
    assert mps_enterprise.tts_device == "mps"


@pytest.mark.asyncio
async def test_database_initializes_wal_and_tables(tmp_path: Path) -> None:
    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        async with db.connection.execute("PRAGMA journal_mode;") as cursor:
            row = await cursor.fetchone()
        assert row is not None
        assert str(row[0]).lower() == "wal"

        async with db.connection.execute("PRAGMA user_version;") as cursor:
            version_row = await cursor.fetchone()
        assert version_row is not None
        assert int(version_row[0]) == 4

        async with db.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table';"
        ) as cursor:
            tables = {str(r[0]) for r in await cursor.fetchall()}

        assert {
            "conversations",
            "messages",
            "citations",
            "voice_profiles",
            "app_settings",
            "llm_providers",
            "llm_models",
            "secrets",
            "engine_install_jobs",
        }.issubset(tables)

        async with db.connection.execute("PRAGMA table_info(conversations);") as cursor:
            conv_cols = {str(r[1]) for r in await cursor.fetchall()}
        assert {
            "llm_provider_id",
            "llm_model",
            "language_directive",
            "last_language",
        }.issubset(conv_cols)

        async with db.connection.execute("PRAGMA table_info(messages);") as cursor:
            msg_cols = {str(r[1]) for r in await cursor.fetchall()}
        assert {"llm_provider_id", "llm_model", "voice_route_json"}.issubset(msg_cols)
    finally:
        await db.close()


def test_health_and_access_token_guard(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        access_token="secret-pin-123",
    )
    app = create_app(settings=settings, probe_gpu=False)
    with TestClient(app) as client:
        # Liveness stays open.
        health = client.get("/api/system/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # Protected endpoint blocks missing/bad token.
        denied = client.get("/api/system/hardware")
        assert denied.status_code == 401

        wrong = client.get("/api/system/hardware", headers={"Authorization": "Bearer wrong"})
        assert wrong.status_code == 401

        allowed = client.get(
            "/api/system/hardware",
            headers={"Authorization": "Bearer secret-pin-123"},
        )
        assert allowed.status_code == 200
        body = allowed.json()
        assert body["tier"] in {
            "tier_1_minimal",
            "tier_2_standard",
            "tier_3_pro",
            "tier_4_enterprise",
        }
        assert "tier_label" in body
        assert "simd" in body
        assert "recommended_tts_engines" in body
        assert "speech_cost_per_min_usd" in body
        assert body["speech_cost_per_min_usd"] == 0.0

        info = client.get(
            "/api/system/info",
            headers={"Authorization": "Bearer secret-pin-123"},
        )
        assert info.status_code == 200
        info_body = info.json()
        assert info_body["stt_remote_rescue_enabled"] is False
        assert info_body["edge_tts_enabled"] is False
        assert info_body["voice_fallback_mode"] == "language_fallback"
