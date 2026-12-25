from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.db.database import Database


@pytest.mark.asyncio
async def test_v2_database_migrates_to_v3_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / "voxpilot.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
            voice_id TEXT NOT NULL DEFAULT 'kokoro-af_heart',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            llm_provider_id TEXT, llm_model TEXT,
            language_directive TEXT NOT NULL DEFAULT 'auto',
            last_language TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE messages (
            id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
            content TEXT NOT NULL, spoken_text TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT 'en', created_at TEXT NOT NULL,
            llm_provider_id TEXT, llm_model TEXT,
            voice_route_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE citations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, message_id TEXT NOT NULL,
            title TEXT NOT NULL, url TEXT NOT NULL, domain TEXT NOT NULL,
            snippet TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE voice_profiles (
            id TEXT PRIMARY KEY, name TEXT NOT NULL,
            source TEXT NOT NULL CHECK(source IN ('voxpersona', 'preset')),
            engine_id TEXT NOT NULL, language TEXT NOT NULL DEFAULT 'en-US',
            gender TEXT, description TEXT, reference_wav_path TEXT,
            reference_transcript TEXT, embedding_json TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
        );
        CREATE TABLE app_settings (
            key TEXT PRIMARY KEY, value_json TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE llm_providers (
            id TEXT PRIMARY KEY, name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('openai_compatible', 'anthropic')),
            base_url TEXT NOT NULL, api_key_env TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            supports_model_discovery INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE llm_models (
            provider_id TEXT NOT NULL, model_id TEXT NOT NULL,
            display_name TEXT NOT NULL, context_window INTEGER,
            supports_tools INTEGER,
            supports_streaming INTEGER NOT NULL DEFAULT 1,
            supports_stream_usage INTEGER NOT NULL DEFAULT 1,
            input_cost_per_1m REAL, output_cost_per_1m REAL,
            source TEXT NOT NULL CHECK(source IN ('discovered', 'manual')),
            enabled INTEGER NOT NULL DEFAULT 1, discovered_at TEXT,
            PRIMARY KEY(provider_id, model_id)
        );
        CREATE TABLE secrets (
            key TEXT PRIMARY KEY, ciphertext TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE engine_install_jobs (
            id TEXT PRIMARY KEY, engine_id TEXT NOT NULL, status TEXT NOT NULL,
            progress_pct INTEGER NOT NULL DEFAULT 0,
            bytes_downloaded INTEGER NOT NULL DEFAULT 0,
            bytes_total INTEGER NOT NULL DEFAULT 0,
            message TEXT NOT NULL DEFAULT '', error TEXT,
            started_at TEXT NOT NULL, finished_at TEXT
        );
        INSERT INTO conversations (id, title, created_at, updated_at)
            VALUES ('conv-old', 'Old', '2026-01-01', '2026-01-01');
        INSERT INTO messages (id, conversation_id, role, content, created_at)
            VALUES ('msg-old', 'conv-old', 'user', 'old message', '2026-01-01');
        INSERT INTO llm_providers (id, name, kind, base_url, created_at, updated_at)
            VALUES ('p', 'P', 'openai_compatible', 'http://x/v1', '2026-01-01', '2026-01-01');
        INSERT INTO llm_models (provider_id, model_id, display_name, source)
            VALUES ('p', 'old-model', 'Old Model', 'manual');
        PRAGMA user_version = 2;
        """
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    await db.connect()
    try:
        async with db.connection.execute("PRAGMA user_version;") as cursor:
            row = await cursor.fetchone()
        assert row is not None and int(row[0]) >= 3
        async with db.connection.execute("PRAGMA table_info(messages);") as cursor:
            msg_cols = {str(r[1]) for r in await cursor.fetchall()}
        assert "attachments_json" in msg_cols
        async with db.connection.execute("PRAGMA table_info(llm_models);") as cursor:
            model_cols = {str(r[1]) for r in await cursor.fetchall()}
        assert "supports_vision" in model_cols
        async with db.connection.execute(
            "SELECT content, attachments_json FROM messages WHERE id = 'msg-old'"
        ) as cursor:
            old = await cursor.fetchone()
        assert old is not None
        assert old["content"] == "old message"
        assert old["attachments_json"] == "[]"
        async with db.connection.execute(
            "SELECT model_id, supports_vision FROM llm_models WHERE model_id = 'old-model'"
        ) as cursor:
            old_model = await cursor.fetchone()
        assert old_model is not None
        assert old_model["supports_vision"] is None
    finally:
        await db.close()

    # Reconnect is idempotent.
    db2 = Database(db_path)
    await db2.connect()
    try:
        async with db2.connection.execute("PRAGMA user_version;") as cursor:
            row = await cursor.fetchone()
        assert row is not None and int(row[0]) >= 3
    finally:
        await db2.close()
