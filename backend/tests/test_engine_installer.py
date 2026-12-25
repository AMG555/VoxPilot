from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.db.database import Database
from app.services import engine_installer as installer_mod
from app.services.engine_catalog import EngineSpec
from app.services.engine_installer import EngineInstaller, InstallerError
from app.services.hardware import classify_hardware


def _hw(tier_ram: int = 16384, vram: int = 0) -> Any:
    return classify_hardware(
        8,
        tier_ram,
        cuda_available=vram > 0,
        vram_mb=vram,
        simd={"avx2": True},
    )


async def _installer(
    tmp_path: Path, *, transport: httpx.AsyncBaseTransport | None = None
) -> tuple[Database, EngineInstaller]:
    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    models = tmp_path / "models"
    models.mkdir(parents=True, exist_ok=True)
    inst = EngineInstaller(
        conn=db.connection,
        models_dir=models,
        hardware=_hw(),
        transport=transport,
    )
    return db, inst


@pytest.mark.asyncio
async def test_installer_guards_and_job_lifecycle(tmp_path: Path) -> None:
    body = b"hello weights"
    digest = hashlib.sha256(body).hexdigest()
    custom = EngineSpec.model_validate(
        {
            "id": "demo-engine",
            "display_name": "Demo",
            "kind": "local",
            "supports_cloning": False,
            "cross_lingual": False,
            "supports_streaming": False,
            "requires_network": False,
            "languages": ["en-US"],
            "min_tier": "tier_1_minimal",
            "license": "MIT",
            "weights": [
                {
                    "id": "w1",
                    "url": "https://huggingface.co/demo/w1.bin",
                    "sha256": digest,
                    "size_mb": 0.0001,
                    "dest": "w1.bin",
                }
            ],
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    db, inst = await _installer(tmp_path, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(InstallerError) as missing:
            await inst.start_install("does-not-exist")
        assert missing.value.code == "ENGINE_NOT_FOUND"

        with pytest.raises(InstallerError) as restricted:
            await inst.start_install("omnivoice")
        assert restricted.value.code == "RESTRICTED_LICENSE_NOT_ACCEPTED"

        with pytest.raises(InstallerError) as manual:
            await inst.start_install("indicf5")
        assert manual.value.code == "ENGINE_MANUAL_INSTALL_REQUIRED"

        original = installer_mod.get_engine_spec

        def fake_spec(engine_id: str) -> Any:
            return custom if engine_id == "demo-engine" else original(engine_id)

        installer_mod.get_engine_spec = fake_spec  # type: ignore[assignment]
        try:
            job_id = await inst.start_install("demo-engine")
            job = await inst.get_job(job_id)
            assert job is not None
            for _ in range(100):
                job = await inst.get_job(job_id)
                if job is not None and job["status"] in {"ready", "failed", "cancelled"}:
                    break
                import asyncio

                await asyncio.sleep(0.02)
            assert job is not None
            assert job["status"] == "ready", job
            assert job["progress_pct"] == 100
            final = tmp_path / "models" / "demo-engine" / "w1.bin"
            assert final.read_bytes() == body

            # Already installed.
            with pytest.raises(InstallerError) as already:
                await inst.start_install("demo-engine")
            assert already.value.code == "ENGINE_ALREADY_INSTALLED"

            # Unknown job cancel.
            with pytest.raises(InstallerError) as job_missing:
                await inst.cancel_job("job-nope")
            assert job_missing.value.code == "ENGINE_JOB_NOT_FOUND"

            # Disk shortage check before download.
            final.unlink()
            monkeypatch_free = shutil.disk_usage
            shutil.disk_usage = lambda path: type("D", (), {"free": 1, "total": 1, "used": 0})()  # type: ignore[assignment]
            try:
                with pytest.raises(InstallerError) as disk:
                    await inst.start_install("demo-engine")
                assert disk.value.code == "DISK_SPACE_INSUFFICIENT"
            finally:
                shutil.disk_usage = monkeypatch_free  # type: ignore[assignment]
        finally:
            installer_mod.get_engine_spec = original
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_installer_checksum_mismatch_and_cancel_cleanup(tmp_path: Path) -> None:
    db, inst = await _installer(
        tmp_path,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b"other bytes")
        ),
    )
    try:
        original = installer_mod.get_engine_spec
        spec = EngineSpec.model_validate(
            {
                "id": "bad-checksum",
                "display_name": "Bad",
                "kind": "local",
                "supports_cloning": False,
                "cross_lingual": False,
                "supports_streaming": False,
                "requires_network": False,
                "languages": ["en-US"],
                "min_tier": "tier_1_minimal",
                "license": "MIT",
                "weights": [
                    {
                        "id": "w1",
                        "url": "https://huggingface.co/demo/w1.bin",
                        "sha256": "0" * 64,
                        "size_mb": 0.0001,
                        "dest": "w1.bin",
                    }
                ],
            }
        )
        def fake_bad(engine_id: str) -> Any:
            return spec if engine_id == "bad-checksum" else original(engine_id)

        installer_mod.get_engine_spec = fake_bad  # type: ignore[assignment]
        try:
            job_id = await inst.start_install("bad-checksum")
            import asyncio

            for _ in range(100):
                job = await inst.get_job(job_id)
                if job is not None and job["status"] in {"failed", "ready", "cancelled"}:
                    break
                await asyncio.sleep(0.02)
            assert job is not None
            assert job["status"] == "failed"
            assert job["error"] == "CHECKSUM_MISMATCH"
            tmp_dir = tmp_path / "models" / ".tmp" / job_id
            assert not tmp_dir.exists()
        finally:
            installer_mod.get_engine_spec = original
    finally:
        await db.close()

    # URL allowlist enforced by catalog schema.
    bad_url = {
        "id": "w1",
        "url": "http://huggingface.co/demo/w1.bin",
        "sha256": "0" * 64,
        "size_mb": 1,
        "dest": "w1.bin",
    }
    with pytest.raises(ValidationError):
        EngineSpec.model_validate(
            {
                "id": "bad-url",
                "display_name": "Bad",
                "kind": "local",
                "supports_cloning": False,
                "cross_lingual": False,
                "supports_streaming": False,
                "requires_network": False,
                "languages": ["en-US"],
                "license": "MIT",
                "weights": [bad_url],
            }
        )
