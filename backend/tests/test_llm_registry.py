from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_provider_crud_models_and_default_selection(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        # Env seed creates env-default and default selection.
        models_resp = client.get("/api/models")
        assert models_resp.status_code == 200
        data = models_resp.json()
        assert data["default"]["provider_id"] == "env-default"
        assert data["default"]["model_id"] == "qwen3:8b"
        assert any(m["provider_id"] == "env-default" for m in data["models"])

        # Deleting the global-default provider is blocked.
        blocked = client.delete("/api/providers/env-default")
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "PROVIDER_IN_USE"

        created = client.post(
            "/api/providers",
            json={
                "name": "Mock Cloud",
                "kind": "openai_compatible",
                "base_url": "https://mock.example/v1",
                "api_key": "sk-secret",
            },
        )
        assert created.status_code == 201, created.text
        provider = created.json()
        provider_id = provider["id"]
        assert provider_id == "mock-cloud"
        assert provider["has_api_key"] is True
        assert provider["api_key_source"] == "stored"
        assert "sk-secret" not in created.text

        # Bad base URLs rejected.
        bad = client.post(
            "/api/providers",
            json={"name": "Bad", "base_url": "ftp://x.example/v1"},
        )
        assert bad.status_code == 422

        # Model discovery via mocked transport.
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/v1/models"
            assert request.headers["authorization"] == "Bearer sk-secret"
            return httpx.Response(
                200,
                json={"data": [{"id": "model-z"}, {"id": "model-a"}]},
            )

        app.state.llm_registry.transport = httpx.MockTransport(handler)
        refreshed = client.post(f"/api/providers/{provider_id}/models/refresh")
        assert refreshed.status_code == 200, refreshed.text
        discovered_ids = [m["model_id"] for m in refreshed.json()["models"]]
        assert discovered_ids == ["model-a", "model-z"]

        # Manual model with pricing and capability override.
        manual = client.post(
            f"/api/providers/{provider_id}/models",
            json={
                "model_id": "manual-model",
                "supports_tools": False,
                "input_cost_per_1m": 1.5,
                "output_cost_per_1m": 2.0,
            },
        )
        assert manual.status_code == 201, manual.text
        assert manual.json()["source"] == "manual"
        assert manual.json()["supports_tools"] is False

        patched_model = client.patch(
            f"/api/providers/{provider_id}/models/model-a",
            json={"supports_tools": False, "display_name": "Model A"},
        )
        assert patched_model.status_code == 200
        assert patched_model.json()["supports_tools"] is False
        assert patched_model.json()["display_name"] == "Model A"

        # Stored key never leaves API on update/list.
        updated = client.patch(
            f"/api/providers/{provider_id}",
            json={"name": "Mock Cloud Renamed", "api_key": ""},
        )
        assert updated.status_code == 200
        assert updated.json()["has_api_key"] is False
        assert "sk-secret" not in updated.text

        # Set global default, then invalid default rejected.
        put = client.put(
            "/api/settings/llm",
            json={"provider_id": provider_id, "model_id": "manual-model"},
        )
        assert put.status_code == 200
        assert put.json()["default"]["model_id"] == "manual-model"

        invalid_default = client.put(
            "/api/settings/llm",
            json={"provider_id": provider_id, "model_id": "missing"},
        )
        assert invalid_default.status_code == 422
        assert invalid_default.json()["detail"]["code"] == "INVALID_MODEL_SELECTION"

        # Conversation override persists and provider delete resets it.
        conv = client.post(
            "/api/conversations",
            json={"id": "conv-1", "title": "Chat", "voice_id": "kokoro-af_heart"},
        )
        assert conv.status_code == 201
        conv_sel = client.patch(
            "/api/conversations/conv-1",
            json={"llm_provider_id": provider_id, "llm_model": "manual-model"},
        )
        assert conv_sel.status_code == 200
        assert conv_sel.json()["llm_provider_id"] == provider_id
        assert conv_sel.json()["llm_model"] == "manual-model"

        # Invalid partial selection is rejected.
        bad_conv = client.patch(
            "/api/conversations/conv-1",
            json={"llm_provider_id": provider_id, "llm_model": None},
        )
        assert bad_conv.status_code == 422

        # Clear default so provider can be deleted, then conversation resets.
        client.put(
            "/api/settings/llm",
            json={"provider_id": "env-default", "model_id": "qwen3:8b"},
        )
        deleted = client.delete(f"/api/providers/{provider_id}")
        assert deleted.status_code == 204
        conv_after = client.get("/api/conversations/conv-1")
        assert conv_after.status_code == 200
        assert conv_after.json()["llm_provider_id"] is None
        assert conv_after.json()["llm_model"] is None

        # Provider no longer exists.
        missing = client.patch(f"/api/providers/{provider_id}", json={"name": "x"})
        assert missing.status_code == 404


def test_provider_test_connection_and_env_key_fallback(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("TEST_PROVIDER_KEY", "env-secret")
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        created = client.post(
            "/api/providers",
            json={
                "name": "Env Key",
                "base_url": "https://env.example/v1",
                "api_key_env": "TEST_PROVIDER_KEY",
            },
        )
        assert created.status_code == 201
        assert created.json()["api_key_source"] == "env"
        assert created.json()["has_api_key"] is True
        provider_id = created.json()["id"]

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["authorization"] == "Bearer env-secret"
            return httpx.Response(200, json={"data": [{"id": "m"}]})

        app.state.llm_registry.transport = httpx.MockTransport(handler)
        test_resp = client.post(f"/api/providers/{provider_id}/test")
        assert test_resp.status_code == 200
        assert test_resp.json()["ok"] is True
        assert test_resp.json()["model_count"] == 1

        # Discovery error maps to structured 502.
        def bad_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"error": "boom"})

        app.state.llm_registry.transport = httpx.MockTransport(bad_handler)
        failed = client.post(f"/api/providers/{provider_id}/models/refresh")
        assert failed.status_code == 502
        assert failed.json()["detail"]["code"] == "PROVIDER_MODEL_DISCOVERY_FAILED"

        # Invalid api_key_env is rejected at validation.
        bad_env = client.post(
            "/api/providers",
            json={
                "name": "Bad Env",
                "base_url": "https://env.example/v1",
                "api_key_env": "lowercase",
            },
        )
        assert bad_env.status_code == 422

        # Provider list never leaks environment secret values.
        listed = client.get("/api/providers")
        assert "env-secret" not in listed.text
        assert json.loads(listed.text)["providers"][0]["has_api_key"] is True


def test_registry_reuses_and_closes_shared_http_client(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app):
        registry = app.state.llm_registry
        first = registry._shared_client()
        assert first is not None
        assert not first.is_closed
        assert registry._shared_client() is first

        registry.transport = httpx.MockTransport(
            lambda request: httpx.Response(200, json={"data": []})
        )
        assert registry._shared_client() is None
        registry.transport = None
        assert registry._shared_client() is first
    assert first.is_closed
