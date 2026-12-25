from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import Database
from app.main import create_app
from app.services.secrets import SecretVault, SecretVaultError


@pytest.mark.asyncio
async def test_vault_fernet_roundtrip_and_key_file(tmp_path: Path) -> None:
    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        vault = SecretVault.from_data_dir(tmp_path, "", db.connection)
        assert (tmp_path / ".voxpilot.key").is_file()
        await vault.set_secret("llm_provider:demo", "sk-secret-value")
        assert await vault.get_secret("llm_provider:demo") == "sk-secret-value"

        async with db.connection.execute(
            "SELECT ciphertext FROM secrets WHERE key = ?", ("llm_provider:demo",)
        ) as cursor:
            row = await cursor.fetchone()
        assert row is not None
        assert "sk-secret-value" not in str(row[0])

        await vault.delete_secret("llm_provider:demo")
        assert await vault.get_secret("llm_provider:demo") is None

        other = SecretVault.from_data_dir(tmp_path, "", db.connection)
        assert await other.get_secret("llm_provider:demo") is None
        await vault.set_secret("x", "y")
        other2 = SecretVault(db.connection, _other_key())
        with pytest.raises(SecretVaultError):
            await other2.get_secret("x")
    finally:
        await db.close()


def _other_key() -> bytes:
    from cryptography.fernet import Fernet

    return Fernet.generate_key()


@pytest.mark.asyncio
async def test_vault_rejects_bad_env_key(tmp_path: Path) -> None:
    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        with pytest.raises(SecretVaultError):
            SecretVault.from_data_dir(tmp_path, "not-a-valid-key", db.connection)
    finally:
        await db.close()


def test_provider_and_settings_redact_api_keys(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    headers = {"Authorization": ""}
    with TestClient(app) as client:
        resp = client.post(
            "/api/providers",
            headers=headers,
            json={
                "name": "Demo",
                "kind": "openai_compatible",
                "base_url": "https://api.example.test/v1",
                "api_key": "super-secret-key",
            },
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["has_api_key"] is True
        assert body["api_key_source"] == "stored"
        assert "super-secret-key" not in resp.text
        assert "api_key" not in body

        listed = client.get("/api/providers", headers=headers)
        assert listed.status_code == 200
        assert "super-secret-key" not in listed.text

        patched = client.patch(
            "/api/settings",
            headers=headers,
            json={"remote_stt": {"enabled": True, "api_key": "stt-secret-1"}},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["has_remote_stt_key"] is True
        assert "stt-secret-1" not in patched.text
        settings = client.get("/api/settings", headers=headers)
        assert "stt-secret-1" not in settings.text
        assert settings.json()["remote_stt"]["has_api_key"] is True
