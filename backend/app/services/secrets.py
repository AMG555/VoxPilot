from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)


class SecretVaultError(RuntimeError):
    """Raised when the local secret vault cannot be initialized or decrypted."""


class SecretVault:
    """Fernet-encrypted secret storage backed by SQLite ``secrets`` table."""

    def __init__(self, conn: object, key: bytes) -> None:
        self._conn = conn
        self._fernet = Fernet(key)

    @classmethod
    def _load_or_create_key(cls, data_dir: Path, env_key: str) -> bytes:
        if env_key.strip():
            try:
                Fernet(env_key.strip().encode("ascii"))
            except Exception as exc:
                raise SecretVaultError(
                    "VOXPILOT_SECRET_KEY must be a URL-safe base64 32-byte Fernet key"
                ) from exc
            return env_key.strip().encode("ascii")

        key_path = data_dir / ".voxpilot.key"
        if key_path.is_file():
            raw = key_path.read_bytes().strip()
            try:
                Fernet(raw)
            except Exception as exc:
                raise SecretVaultError(f"Invalid key file at {key_path}") from exc
            return raw

        data_dir.mkdir(parents=True, exist_ok=True)
        key = Fernet.generate_key()
        try:
            fd = os.open(
                str(key_path),
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                stat.S_IRUSR | stat.S_IWUSR,
            )
            try:
                os.write(fd, key)
            finally:
                os.close(fd)
        except FileExistsError:
            raw = key_path.read_bytes().strip()
            Fernet(raw)
            return raw
        try:
            os.chmod(key_path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            logger.warning(
                "Could not enforce owner-only permissions on %s; protect this file manually",
                key_path,
            )
        return key

    @classmethod
    def from_data_dir(cls, data_dir: Path, env_key: str, conn: object) -> SecretVault:
        key = cls._load_or_create_key(data_dir, env_key)
        return cls(conn, key)

    async def set_secret(self, key: str, value: str) -> None:
        from app.db.repositories import utc_now_iso

        token = self._fernet.encrypt(value.encode("utf-8")).decode("ascii")
        conn = self._conn
        await conn.execute(  # type: ignore[attr-defined]
            """
            INSERT INTO secrets (key, ciphertext, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET ciphertext = excluded.ciphertext,
                updated_at = excluded.updated_at
            """,
            (key, token, utc_now_iso()),
        )
        await conn.commit()  # type: ignore[attr-defined]

    async def get_secret(self, key: str) -> str | None:
        conn = self._conn
        async with conn.execute(  # type: ignore[attr-defined]
            "SELECT ciphertext FROM secrets WHERE key = ?", (key,)
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        try:
            return self._fernet.decrypt(str(row[0]).encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise SecretVaultError(f"Stored secret '{key}' could not be decrypted") from exc

    async def delete_secret(self, key: str) -> None:
        conn = self._conn
        await conn.execute("DELETE FROM secrets WHERE key = ?", (key,))  # type: ignore[attr-defined]
        await conn.commit()  # type: ignore[attr-defined]
