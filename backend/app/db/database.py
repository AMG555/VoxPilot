from __future__ import annotations

from pathlib import Path

import aiosqlite

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    voice_id TEXT NOT NULL DEFAULT 'kokoro-af_heart',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    spoken_text TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'en',
    created_at TEXT NOT NULL,
    FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS citations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    domain TEXT NOT NULL,
    snippet TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS voice_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('voxpersona', 'preset')),
    engine_id TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en-US',
    gender TEXT,
    description TEXT,
    reference_wav_path TEXT,
    reference_transcript TEXT,
    embedding_json TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conv_created
    ON messages(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_citations_msg
    ON citations(message_id);
CREATE INDEX IF NOT EXISTS idx_conversations_updated_at
    ON conversations(updated_at DESC);
"""

V2_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS llm_providers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('openai_compatible', 'anthropic')),
    base_url TEXT NOT NULL,
    api_key_env TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    supports_model_discovery INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_models (
    provider_id TEXT NOT NULL REFERENCES llm_providers(id) ON DELETE CASCADE,
    model_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    context_window INTEGER,
    supports_tools INTEGER,
    supports_streaming INTEGER NOT NULL DEFAULT 1,
    supports_stream_usage INTEGER NOT NULL DEFAULT 1,
    input_cost_per_1m REAL,
    output_cost_per_1m REAL,
    source TEXT NOT NULL CHECK(source IN ('discovered', 'manual')),
    enabled INTEGER NOT NULL DEFAULT 1,
    discovered_at TEXT,
    PRIMARY KEY(provider_id, model_id)
);

CREATE TABLE IF NOT EXISTS secrets (
    key TEXT PRIMARY KEY,
    ciphertext TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS engine_install_jobs (
    id TEXT PRIMARY KEY,
    engine_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN
        ('queued', 'downloading', 'verifying', 'installing', 'ready', 'failed', 'cancelled')),
    progress_pct INTEGER NOT NULL DEFAULT 0,
    bytes_downloaded INTEGER NOT NULL DEFAULT 0,
    bytes_total INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    error TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
"""

V2_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("conversations", "llm_provider_id", "TEXT"),
    ("conversations", "llm_model", "TEXT"),
    ("conversations", "language_directive", "TEXT NOT NULL DEFAULT 'auto'"),
    ("conversations", "last_language", "TEXT NOT NULL DEFAULT ''"),
    ("messages", "llm_provider_id", "TEXT"),
    ("messages", "llm_model", "TEXT"),
    ("messages", "voice_route_json", "TEXT NOT NULL DEFAULT '{}'"),
)

V3_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("messages", "attachments_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("llm_models", "supports_vision", "INTEGER"),
)

V4_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("conversations", "system_prompt", "TEXT NOT NULL DEFAULT ''"),
)


async def _column_names(conn: aiosqlite.Connection, table: str) -> set[str]:
    async with conn.execute(f"PRAGMA table_info({table});") as cursor:
        rows = await cursor.fetchall()
    return {str(row[1]) for row in rows}


class Database:
    """Async SQLite wrapper configured in WAL mode with user_version migrations."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    @property
    def connection(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database connection is not initialized")
        return self._conn

    async def connect(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(str(self._db_path))
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA foreign_keys=ON;")
        await conn.execute("PRAGMA busy_timeout=5000;")
        await conn.executescript(SCHEMA_SQL)
        await self._migrate(conn)
        await conn.commit()
        self._conn = conn

    @staticmethod
    async def _migrate(conn: aiosqlite.Connection) -> None:
        async with conn.execute("PRAGMA user_version;") as cursor:
            row = await cursor.fetchone()
        version = int(row[0]) if row is not None else 0
        if version < 2:
            await conn.executescript(V2_SCHEMA_SQL)
            for table, column, ddl in V2_COLUMNS:
                existing = await _column_names(conn, table)
                if column not in existing:
                    await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            await conn.execute("PRAGMA user_version = 2;")
        if version < 3:
            for table, column, ddl in V3_COLUMNS:
                existing = await _column_names(conn, table)
                if column not in existing:
                    await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            await conn.execute("PRAGMA user_version = 3;")
        if version < 4:
            for table, column, ddl in V4_COLUMNS:
                existing = await _column_names(conn, table)
                if column not in existing:
                    await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            await conn.execute("PRAGMA user_version = 4;")
        async with conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='engine_install_jobs'"
        ) as cursor:
            if await cursor.fetchone() is not None:
                await conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_engine_jobs_engine_status "
                    "ON engine_install_jobs(engine_id, status, started_at DESC);"
                )

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
