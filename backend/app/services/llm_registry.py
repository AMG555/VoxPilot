from __future__ import annotations

import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from typing import Any

import aiosqlite
import httpx

from app.config import Settings
from app.db.repositories import utc_now_iso
from app.models.llm import ModelCreate, ModelOut, ProviderCreate, ProviderOut
from app.services.llm_adapters import LLMAdapter, build_adapter
from app.services.secrets import SecretVault

logger = logging.getLogger(__name__)


class ProviderError(RuntimeError):
    """Structured provider/model registry error."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(slots=True)
class ProviderRecord:
    id: str
    name: str
    kind: str
    base_url: str
    api_key_env: str | None
    enabled: bool
    supports_model_discovery: bool
    created_at: str
    updated_at: str


@dataclass(slots=True)
class ModelRecord:
    provider_id: str
    model_id: str
    display_name: str
    context_window: int | None
    supports_tools: bool | None
    supports_vision: bool | None
    supports_streaming: bool
    supports_stream_usage: bool
    input_cost_per_1m: float | None
    output_cost_per_1m: float | None
    source: str
    enabled: bool
    discovered_at: str | None


@dataclass(slots=True)
class ResolvedSelection:
    provider: ProviderRecord
    model: ModelRecord
    provider_id: str
    model_id: str
    source: str
    notice: str | None = None


def _bool_int(value: bool | None) -> int | None:
    return None if value is None else (1 if value else 0)


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:32] or f"provider-{uuid.uuid4().hex[:6]}"


class LLMRegistry:
    """SQLite-backed LLM provider/model registry and selection resolver."""

    def __init__(
        self,
        conn: aiosqlite.Connection,
        vault: SecretVault,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._conn = conn
        self._vault = vault
        self._settings = settings
        self.transport = transport
        self._shared_http: httpx.AsyncClient | None = None

    def _shared_client(self) -> httpx.AsyncClient | None:
        if self.transport is not None:
            return None
        if self._shared_http is None or self._shared_http.is_closed:
            self._shared_http = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0),
                limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
            )
        return self._shared_http

    async def aclose(self) -> None:
        if self._shared_http is not None and not self._shared_http.is_closed:
            await self._shared_http.aclose()
        self._shared_http = None

    # ---- row mapping ----

    @staticmethod
    def _provider_from_row(row: aiosqlite.Row) -> ProviderRecord:
        return ProviderRecord(
            id=str(row["id"]),
            name=str(row["name"]),
            kind=str(row["kind"]),
            base_url=str(row["base_url"]),
            api_key_env=str(row["api_key_env"]) if row["api_key_env"] else None,
            enabled=bool(row["enabled"]),
            supports_model_discovery=bool(row["supports_model_discovery"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _model_from_row(row: aiosqlite.Row) -> ModelRecord:
        supports_tools_raw = row["supports_tools"]
        return ModelRecord(
            provider_id=str(row["provider_id"]),
            model_id=str(row["model_id"]),
            display_name=str(row["display_name"]),
            context_window=(
                int(row["context_window"]) if row["context_window"] is not None else None
            ),
            supports_tools=(
                None if supports_tools_raw is None else bool(int(supports_tools_raw))
            ),
            supports_vision=(
                None
                if row["supports_vision"] is None
                else bool(int(row["supports_vision"]))
            ),
            supports_streaming=bool(row["supports_streaming"]),
            supports_stream_usage=bool(row["supports_stream_usage"]),
            input_cost_per_1m=(
                float(row["input_cost_per_1m"])
                if row["input_cost_per_1m"] is not None
                else None
            ),
            output_cost_per_1m=(
                float(row["output_cost_per_1m"])
                if row["output_cost_per_1m"] is not None
                else None
            ),
            source=str(row["source"]),
            enabled=bool(row["enabled"]),
            discovered_at=(
                str(row["discovered_at"]) if row["discovered_at"] is not None else None
            ),
        )

    # ---- secrets ----

    async def api_key_source(self, provider: ProviderRecord) -> str:
        stored = await self._vault.get_secret(f"llm_provider:{provider.id}")
        if stored:
            return "stored"
        if provider.api_key_env and os.environ.get(provider.api_key_env, "").strip():
            return "env"
        return "none"

    async def resolve_api_key(self, provider: ProviderRecord) -> str | None:
        stored = await self._vault.get_secret(f"llm_provider:{provider.id}")
        if stored:
            return stored
        if provider.api_key_env:
            env_value = os.environ.get(provider.api_key_env, "").strip()
            if env_value:
                return env_value
        return None

    async def provider_out(self, provider: ProviderRecord) -> ProviderOut:
        source = await self.api_key_source(provider)
        return ProviderOut(
            id=provider.id,
            name=provider.name,
            kind=provider.kind,  # type: ignore[arg-type]
            base_url=provider.base_url,
            api_key_source=source,  # type: ignore[arg-type]
            has_api_key=source != "none",
            enabled=provider.enabled,
            supports_model_discovery=provider.supports_model_discovery,
            created_at=provider.created_at,
            updated_at=provider.updated_at,
        )

    async def adapter_for(self, provider: ProviderRecord) -> LLMAdapter:
        key = await self.resolve_api_key(provider)
        return build_adapter(
            provider_id=provider.id,
            kind=provider.kind,
            base_url=provider.base_url,
            api_key=key,
            transport=self.transport,
            shared_client=self._shared_client(),
        )

    # ---- seeding ----

    async def seed_env_default(self) -> None:
        async with self._conn.execute("SELECT COUNT(*) AS c FROM llm_providers") as cursor:
            row = await cursor.fetchone()
        if row is not None and int(row["c"]) > 0:
            return
        now = utc_now_iso()
        provider_id = "env-default"
        kind = "anthropic" if self._settings.llm_provider == "anthropic" else "openai_compatible"
        base_url = self._settings.llm_base_url.strip().rstrip("/") or "http://localhost:11434/v1"
        await self._conn.execute(
            """
            INSERT INTO llm_providers (
                id, name, kind, base_url, api_key_env, enabled,
                supports_model_discovery, created_at, updated_at
            ) VALUES (?, ?, ?, ?, NULL, 1, 1, ?, ?)
            """,
            (provider_id, "Environment default", kind, base_url, now, now),
        )
        if self._settings.llm_api_key.strip():
            await self._vault.set_secret(
                f"llm_provider:{provider_id}", self._settings.llm_api_key.strip()
            )
        model_id = self._settings.llm_model.strip() or "default"
        await self._conn.execute(
            """
            INSERT INTO llm_models (
                provider_id, model_id, display_name, context_window, supports_tools,
                supports_streaming, supports_stream_usage, input_cost_per_1m,
                output_cost_per_1m, source, enabled, discovered_at
            ) VALUES (?, ?, ?, NULL, NULL, 1, 1, ?, ?, 'manual', 1, ?)
            """,
            (
                provider_id,
                model_id,
                model_id,
                float(self._settings.llm_input_cost_per_1m),
                float(self._settings.llm_output_cost_per_1m),
                now,
            ),
        )
        await self._set_setting("default_llm", {"provider_id": provider_id, "model_id": model_id})
        await self._conn.commit()
        logger.info("Seeded env-default LLM provider with model %s", model_id)

    # ---- app_settings helpers ----

    async def _get_setting(self, key: str) -> Any:
        async with self._conn.execute(
            "SELECT value_json FROM app_settings WHERE key = ?", (key,)
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        try:
            return json.loads(str(row[0]))
        except json.JSONDecodeError:
            return None

    async def _set_setting(self, key: str, value: Any) -> None:
        await self._conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            (key, json.dumps(value), utc_now_iso()),
        )

    # ---- provider CRUD ----

    async def list_providers(self) -> list[ProviderRecord]:
        async with self._conn.execute(
            "SELECT * FROM llm_providers ORDER BY created_at ASC"
        ) as cursor:
            rows = await cursor.fetchall()
        return [self._provider_from_row(row) for row in rows]

    async def get_provider(self, provider_id: str) -> ProviderRecord | None:
        async with self._conn.execute(
            "SELECT * FROM llm_providers WHERE id = ?", (provider_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return self._provider_from_row(row) if row is not None else None

    async def _unique_provider_id(self, name: str) -> str:
        base = _slugify(name)
        candidate = base
        suffix = 1
        while await self.get_provider(candidate) is not None:
            suffix += 1
            candidate = f"{base}-{suffix}"
        return candidate

    async def create_provider(self, payload: ProviderCreate) -> ProviderOut:
        provider_id = await self._unique_provider_id(payload.name)
        now = utc_now_iso()
        await self._conn.execute(
            """
            INSERT INTO llm_providers (
                id, name, kind, base_url, api_key_env, enabled,
                supports_model_discovery, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                provider_id,
                payload.name,
                payload.kind,
                payload.base_url,
                payload.api_key_env,
                1 if payload.supports_model_discovery else 0,
                now,
                now,
            ),
        )
        if payload.api_key:
            await self._vault.set_secret(f"llm_provider:{provider_id}", payload.api_key)
        await self._conn.commit()
        record = await self.get_provider(provider_id)
        assert record is not None
        return await self.provider_out(record)

    async def update_provider(
        self, provider_id: str, data: dict[str, Any]
    ) -> ProviderOut:
        existing = await self.get_provider(provider_id)
        if existing is None:
            raise ProviderError(404, "PROVIDER_NOT_FOUND", f"Provider '{provider_id}' not found")
        updates: list[str] = []
        params: list[Any] = []
        for field in ("name", "kind", "base_url", "api_key_env"):
            if field in data:
                updates.append(f"{field} = ?")
                params.append(data[field])
        if "enabled" in data and data["enabled"] is not None:
            updates.append("enabled = ?")
            params.append(1 if data["enabled"] else 0)
        if "supports_model_discovery" in data and data["supports_model_discovery"] is not None:
            updates.append("supports_model_discovery = ?")
            params.append(1 if data["supports_model_discovery"] else 0)
        if updates:
            updates.append("updated_at = ?")
            params.append(utc_now_iso())
            params.append(provider_id)
            await self._conn.execute(
                f"UPDATE llm_providers SET {', '.join(updates)} WHERE id = ?",
                tuple(params),
            )
        if "api_key" in data and data["api_key"] is not None:
            if data["api_key"] == "":
                await self._vault.delete_secret(f"llm_provider:{provider_id}")
            else:
                await self._vault.set_secret(f"llm_provider:{provider_id}", str(data["api_key"]))
        await self._conn.commit()
        record = await self.get_provider(provider_id)
        assert record is not None
        return await self.provider_out(record)

    async def delete_provider(self, provider_id: str) -> None:
        existing = await self.get_provider(provider_id)
        if existing is None:
            raise ProviderError(404, "PROVIDER_NOT_FOUND", f"Provider '{provider_id}' not found")
        default_llm = await self.get_default_selection()
        if default_llm.provider_id == provider_id:
            raise ProviderError(
                409,
                "PROVIDER_IN_USE",
                "Cannot delete the provider used by the global default model",
            )
        await self._conn.execute(
            "UPDATE conversations SET llm_provider_id = NULL, llm_model = NULL "
            "WHERE llm_provider_id = ?",
            (provider_id,),
        )
        await self._conn.execute("DELETE FROM llm_models WHERE provider_id = ?", (provider_id,))
        await self._conn.execute("DELETE FROM llm_providers WHERE id = ?", (provider_id,))
        await self._conn.commit()
        await self._vault.delete_secret(f"llm_provider:{provider_id}")

    async def test_provider(self, provider_id: str) -> dict[str, Any]:
        provider = await self.get_provider(provider_id)
        if provider is None:
            raise ProviderError(404, "PROVIDER_NOT_FOUND", f"Provider '{provider_id}' not found")
        adapter = await self.adapter_for(provider)
        return await adapter.test_connection()

    # ---- model CRUD ----

    async def list_model_records(self, provider_id: str) -> list[ModelRecord]:
        async with self._conn.execute(
            "SELECT * FROM llm_models WHERE provider_id = ? ORDER BY model_id ASC",
            (provider_id,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [self._model_from_row(row) for row in rows]

    async def get_model(self, provider_id: str, model_id: str) -> ModelRecord | None:
        async with self._conn.execute(
            "SELECT * FROM llm_models WHERE provider_id = ? AND model_id = ?",
            (provider_id, model_id),
        ) as cursor:
            row = await cursor.fetchone()
        return self._model_from_row(row) if row is not None else None

    async def list_models_out(self) -> list[ModelOut]:
        async with self._conn.execute(
            """
            SELECT m.*, p.name AS provider_name, p.enabled AS provider_enabled
            FROM llm_models m
            JOIN llm_providers p ON p.id = m.provider_id
            ORDER BY p.created_at ASC, m.model_id ASC
            """
        ) as cursor:
            rows = await cursor.fetchall()
        out: list[ModelOut] = []
        for row in rows:
            record = self._model_from_row(row)
            out.append(
                ModelOut(
                    provider_id=record.provider_id,
                    provider_name=str(row["provider_name"]),
                    model_id=record.model_id,
                    display_name=record.display_name,
                    context_window=record.context_window,
                    supports_tools=record.supports_tools,
                    supports_vision=record.supports_vision,
                    supports_streaming=record.supports_streaming,
                    supports_stream_usage=record.supports_stream_usage,
                    input_cost_per_1m=record.input_cost_per_1m,
                    output_cost_per_1m=record.output_cost_per_1m,
                    source=record.source,  # type: ignore[arg-type]
                    enabled=record.enabled,
                    available=bool(row["provider_enabled"]) and record.enabled,
                )
            )
        return out

    async def model_out(self, record: ModelRecord) -> ModelOut:
        provider = await self.get_provider(record.provider_id)
        return ModelOut(
            provider_id=record.provider_id,
            provider_name=provider.name if provider is not None else record.provider_id,
            model_id=record.model_id,
            display_name=record.display_name,
            context_window=record.context_window,
            supports_tools=record.supports_tools,
            supports_vision=record.supports_vision,
            supports_streaming=record.supports_streaming,
            supports_stream_usage=record.supports_stream_usage,
            input_cost_per_1m=record.input_cost_per_1m,
            output_cost_per_1m=record.output_cost_per_1m,
            source=record.source,  # type: ignore[arg-type]
            enabled=record.enabled,
            available=bool(provider and provider.enabled and record.enabled),
        )

    async def refresh_models(self, provider_id: str) -> list[ModelOut]:
        provider = await self.get_provider(provider_id)
        if provider is None:
            raise ProviderError(404, "PROVIDER_NOT_FOUND", f"Provider '{provider_id}' not found")
        adapter = await self.adapter_for(provider)
        try:
            discovered = await adapter.list_models()
        except Exception as exc:
            raise ProviderError(502, "PROVIDER_MODEL_DISCOVERY_FAILED", str(exc)) from exc
        now = utc_now_iso()
        existing = {m.model_id for m in await self.list_model_records(provider_id)}
        for model_id in discovered:
            if model_id in existing:
                await self._conn.execute(
                    "UPDATE llm_models SET discovered_at = ? "
                    "WHERE provider_id = ? AND model_id = ?",
                    (now, provider_id, model_id),
                )
            else:
                await self._conn.execute(
                    """
                    INSERT INTO llm_models (
                        provider_id, model_id, display_name, context_window, supports_tools,
                        supports_streaming, supports_stream_usage, input_cost_per_1m,
                        output_cost_per_1m, source, enabled, discovered_at
                    ) VALUES (?, ?, ?, NULL, NULL, 1, 1, NULL, NULL, 'discovered', 1, ?)
                    """,
                    (provider_id, model_id, model_id, now),
                )
        await self._conn.commit()
        records = await self.list_model_records(provider_id)
        return [await self.model_out(r) for r in records]

    async def add_manual_model(self, provider_id: str, payload: ModelCreate) -> ModelOut:
        provider = await self.get_provider(provider_id)
        if provider is None:
            raise ProviderError(404, "PROVIDER_NOT_FOUND", f"Provider '{provider_id}' not found")
        if await self.get_model(provider_id, payload.model_id) is not None:
            raise ProviderError(
                409,
                "MODEL_ALREADY_EXISTS",
                f"Model '{payload.model_id}' already exists for provider '{provider_id}'",
            )
        now = utc_now_iso()
        await self._conn.execute(
            """
            INSERT INTO llm_models (
                provider_id, model_id, display_name, context_window, supports_tools,
                supports_vision, supports_streaming, supports_stream_usage,
                input_cost_per_1m, output_cost_per_1m, source, enabled, discovered_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', 1, ?)
            """,
            (
                provider_id,
                payload.model_id,
                payload.display_name or payload.model_id,
                payload.context_window,
                _bool_int(payload.supports_tools),
                _bool_int(payload.supports_vision),
                1 if payload.supports_streaming else 0,
                1 if payload.supports_stream_usage else 0,
                payload.input_cost_per_1m,
                payload.output_cost_per_1m,
                now,
            ),
        )
        await self._conn.commit()
        record = await self.get_model(provider_id, payload.model_id)
        assert record is not None
        return await self.model_out(record)

    async def update_model(
        self, provider_id: str, model_id: str, data: dict[str, Any]
    ) -> ModelOut:
        existing = await self.get_model(provider_id, model_id)
        if existing is None:
            raise ProviderError(404, "MODEL_NOT_FOUND", f"Model '{model_id}' not found")
        updates: list[str] = []
        params: list[Any] = []
        for field in (
            "display_name",
            "context_window",
            "input_cost_per_1m",
            "output_cost_per_1m",
        ):
            if field in data:
                updates.append(f"{field} = ?")
                params.append(data[field])
        for field in (
            "supports_tools",
            "supports_streaming",
            "supports_stream_usage",
            "enabled",
        ):
            if field in data and data[field] is not None:
                updates.append(f"{field} = ?")
                params.append(1 if data[field] else 0)
        if "supports_vision" in data:
            if data["supports_vision"] is None:
                updates.append("supports_vision = NULL")
            else:
                updates.append("supports_vision = ?")
                params.append(1 if data["supports_vision"] else 0)
        if updates:
            params.extend([provider_id, model_id])
            await self._conn.execute(
                f"UPDATE llm_models SET {', '.join(updates)} "
                "WHERE provider_id = ? AND model_id = ?",
                tuple(params),
            )
            await self._conn.commit()
        record = await self.get_model(provider_id, model_id)
        assert record is not None
        return await self.model_out(record)

    async def set_model_fields(
        self, provider_id: str, model_id: str, **fields: Any
    ) -> None:
        allowed = {"supports_tools", "supports_stream_usage", "supports_vision"}
        updates: list[str] = []
        params: list[Any] = []
        for key, value in fields.items():
            if key in allowed:
                updates.append(f"{key} = ?")
                params.append(_bool_int(None if value is None else bool(value)))
        if not updates:
            return
        params.extend([provider_id, model_id])
        await self._conn.execute(
            f"UPDATE llm_models SET {', '.join(updates)} "
            "WHERE provider_id = ? AND model_id = ?",
            tuple(params),
        )
        await self._conn.commit()

    async def probe_model_vision(self, provider_id: str, model_id: str) -> dict[str, Any]:
        provider = await self.get_provider(provider_id)
        if provider is None:
            raise ProviderError(404, "PROVIDER_NOT_FOUND", f"Provider '{provider_id}' not found")
        model = await self.get_model(provider_id, model_id)
        if model is None:
            raise ProviderError(404, "MODEL_NOT_FOUND", f"Model '{model_id}' not found")
        adapter = await self.adapter_for(provider)
        result = await adapter.probe_vision(model_id)
        verdict = result.get("supports_vision")
        persisted = False
        if isinstance(verdict, bool):
            await self.set_model_fields(provider_id, model_id, supports_vision=verdict)
            persisted = True
        return {
            "ok": bool(result.get("ok")),
            "provider_id": provider_id,
            "model_id": model_id,
            "supports_vision": verdict if isinstance(verdict, bool) else model.supports_vision,
            "latency_ms": int(result.get("latency_ms") or 0),
            "response_preview": result.get("response_preview"),
            "error": result.get("error"),
            "persisted": persisted,
        }

    # ---- selection ----

    async def get_default_selection(self) -> Any:
        from app.models.llm import Selection

        raw = await self._get_setting("default_llm")
        if isinstance(raw, dict):
            return Selection(
                provider_id=str(raw["provider_id"]) if raw.get("provider_id") else None,
                model_id=str(raw["model_id"]) if raw.get("model_id") else None,
            )
        return Selection()

    async def set_default_selection(self, provider_id: str, model_id: str) -> None:
        provider = await self.get_provider(provider_id)
        if provider is None or not provider.enabled:
            raise ProviderError(
                422,
                "INVALID_MODEL_SELECTION",
                f"Provider '{provider_id}' is not available",
            )
        model = await self.get_model(provider_id, model_id)
        if model is None or not model.enabled:
            raise ProviderError(
                422,
                "INVALID_MODEL_SELECTION",
                f"Model '{model_id}' is not available for provider '{provider_id}'",
            )
        await self._set_setting(
            "default_llm", {"provider_id": provider_id, "model_id": model_id}
        )
        await self._conn.commit()

    async def _valid_selection(
        self, provider_id: str | None, model_id: str | None
    ) -> tuple[ProviderRecord, ModelRecord] | None:
        if not provider_id or not model_id:
            return None
        provider = await self.get_provider(provider_id)
        if provider is None or not provider.enabled:
            return None
        model = await self.get_model(provider_id, model_id)
        if model is None or not model.enabled:
            return None
        return provider, model

    async def resolve_selection(
        self,
        *,
        conversation_provider_id: str | None = None,
        conversation_model_id: str | None = None,
    ) -> ResolvedSelection:
        notice: str | None = None
        if conversation_provider_id or conversation_model_id:
            valid = await self._valid_selection(
                conversation_provider_id, conversation_model_id
            )
            if valid is not None:
                provider, model = valid
                return ResolvedSelection(
                    provider=provider,
                    model=model,
                    provider_id=provider.id,
                    model_id=model.model_id,
                    source="conversation",
                )
            notice = (
                "Conversation model override is no longer available; "
                "using the global default model instead."
            )

        default = await self.get_default_selection()
        valid = await self._valid_selection(default.provider_id, default.model_id)
        if valid is not None:
            provider, model = valid
            return ResolvedSelection(
                provider=provider,
                model=model,
                provider_id=provider.id,
                model_id=model.model_id,
                source="conversation" if False else ("default" if notice is None else "default"),
                notice=notice,
            )

        # Last resort: first enabled model of first enabled provider.
        for provider in await self.list_providers():
            if not provider.enabled:
                continue
            for model in await self.list_model_records(provider.id):
                if model.enabled:
                    return ResolvedSelection(
                        provider=provider,
                        model=model,
                        provider_id=provider.id,
                        model_id=model.model_id,
                        source="fallback",
                        notice=(
                            notice
                            or "Global default model is unavailable; using an available model."
                        ),
                    )
        raise ProviderError(
            409,
            "NO_LLM_MODEL_AVAILABLE",
            "No enabled LLM provider/model is configured",
        )
