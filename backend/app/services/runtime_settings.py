from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Literal

import aiosqlite

from app.config import Settings
from app.services.language import normalize_language_directive

logger = logging.getLogger(__name__)

FallbackMode = Literal["language_fallback", "strict"]


def normalize_omnivoice_num_step(value: Any) -> int | None:
    """Return 0 (bundle default) or a supported 4-64 denoising step count."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        steps = value
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped or not stripped.lstrip("+").isdigit():
            return None
        steps = int(stripped)
    else:
        return None
    if steps == 0 or 4 <= steps <= 64:
        return steps
    return None


@dataclass
class RemoteTTSConfig:
    enabled: bool = False
    base_url: str = ""
    model: str = ""
    voice_map: dict[str, str] = field(default_factory=dict)
    timeout_s: float = 30.0


@dataclass
class RemoteSTTConfig:
    enabled: bool = False
    base_url: str = ""
    model: str = "whisper-1"
    timeout_s: float = 15.0


@dataclass
class STTRemoteRescueConfig:
    enabled: bool = False
    min_audio_seconds: float = 0.25


class RuntimeSettings:
    """Runtime settings backed by SQLite app_settings, seeded from env Settings."""

    def __init__(self, conn: aiosqlite.Connection, settings: Settings) -> None:
        self._conn = conn
        self._settings = settings
        self.language_directive: str = normalize_language_directive(
            settings.language_directive
        ) or "auto"
        self.voice_fallback_mode: FallbackMode = (
            "strict" if settings.voice_fallback_mode == "strict" else "language_fallback"
        )
        self.tts_preferred_engine: str = settings.tts_engine or "auto"
        self.edge_tts_enabled: bool = bool(settings.edge_tts_enabled)
        normalized_steps = normalize_omnivoice_num_step(settings.omnivoice_num_step)
        if normalized_steps is None:
            logger.warning(
                "Ignoring invalid OMNIVOICE_NUM_STEP=%r; using each voice bundle's default",
                settings.omnivoice_num_step,
            )
            normalized_steps = 0
        self.omnivoice_num_step: int = normalized_steps
        self.default_voice_id: str = settings.default_voice_id
        self.remote_tts = RemoteTTSConfig()
        self.remote_stt = RemoteSTTConfig()
        self.stt_remote_rescue = STTRemoteRescueConfig()
        self.default_llm: dict[str, str] | None = None
        self.restricted_license_acks: set[str] = set()

    async def load(self) -> None:
        rows = await self._load_all()
        if "language_directive" in rows:
            value = rows["language_directive"]
            if isinstance(value, str):
                self.language_directive = normalize_language_directive(value) or "auto"
        if "voice_fallback_mode" in rows:
            mode = rows["voice_fallback_mode"]
            self.voice_fallback_mode = "strict" if mode == "strict" else "language_fallback"
        if "tts_preferred_engine" in rows:
            value = rows["tts_preferred_engine"]
            if isinstance(value, str) and value.strip():
                self.tts_preferred_engine = value.strip()
        if "edge_tts_enabled" in rows:
            self.edge_tts_enabled = bool(rows["edge_tts_enabled"])
        if "omnivoice_num_step" in rows:
            normalized_steps = normalize_omnivoice_num_step(rows["omnivoice_num_step"])
            if normalized_steps is None:
                logger.warning(
                    "Ignoring invalid stored omnivoice_num_step=%r; using each voice "
                    "bundle's default",
                    rows["omnivoice_num_step"],
                )
            else:
                self.omnivoice_num_step = normalized_steps
        if "default_voice_id" in rows and isinstance(rows["default_voice_id"], str):
            self.default_voice_id = rows["default_voice_id"]
        if "remote_tts" in rows and isinstance(rows["remote_tts"], dict):
            data = rows["remote_tts"]
            self.remote_tts = RemoteTTSConfig(
                enabled=bool(data.get("enabled", False)),
                base_url=str(data.get("base_url", "")),
                model=str(data.get("model", "")),
                voice_map={
                    str(k): str(v) for k, v in dict(data.get("voice_map") or {}).items()
                },
                timeout_s=float(data.get("timeout_s", 30.0)),
            )
        if "remote_stt" in rows and isinstance(rows["remote_stt"], dict):
            data = rows["remote_stt"]
            self.remote_stt = RemoteSTTConfig(
                enabled=bool(data.get("enabled", False)),
                base_url=str(data.get("base_url", "")),
                model=str(data.get("model", "whisper-1")),
                timeout_s=float(data.get("timeout_s", 15.0)),
            )
        if "stt_remote_rescue" in rows and isinstance(rows["stt_remote_rescue"], dict):
            data = rows["stt_remote_rescue"]
            self.stt_remote_rescue = STTRemoteRescueConfig(
                enabled=bool(data.get("enabled", False)),
                min_audio_seconds=float(data.get("min_audio_seconds", 0.25)),
            )
        if "default_llm" in rows and isinstance(rows["default_llm"], dict):
            self.default_llm = {
                str(k): str(v) for k, v in dict(rows["default_llm"]).items()
            }
        if "restricted_license_acks" in rows and isinstance(
            rows["restricted_license_acks"], list
        ):
            self.restricted_license_acks = {
                str(item).strip().lower()
                for item in rows["restricted_license_acks"]
                if str(item).strip()
            }

    def is_restricted_acknowledged(self, engine_id: str) -> bool:
        return engine_id.strip().lower() in self.restricted_license_acks

    async def acknowledge_restricted_license(self, engine_id: str) -> None:
        normalized = engine_id.strip().lower()
        if not normalized:
            return
        self.restricted_license_acks.add(normalized)
        await self.set(
            "restricted_license_acks", sorted(self.restricted_license_acks)
        )

    async def _load_all(self) -> dict[str, Any]:
        async with self._conn.execute("SELECT key, value_json FROM app_settings") as cursor:
            rows = await cursor.fetchall()
        result: dict[str, Any] = {}
        for key, raw in rows:
            try:
                result[str(key)] = json.loads(str(raw))
            except json.JSONDecodeError:
                logger.warning("Ignoring corrupt app_settings JSON for key %s", key)
        return result

    async def set(self, key: str, value: Any) -> None:
        from app.db.repositories import utc_now_iso

        await self._conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            (key, json.dumps(value), utc_now_iso()),
        )
        await self._conn.commit()

    async def seed_if_absent(self, key: str, value: Any) -> None:
        from app.db.repositories import utc_now_iso

        await self._conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO NOTHING
            """,
            (key, json.dumps(value), utc_now_iso()),
        )
        await self._conn.commit()

    def remote_tts_configured(self) -> bool:
        return bool(
            self.remote_tts.enabled
            and self.remote_tts.base_url.strip()
            and self.remote_tts.model.strip()
        )
