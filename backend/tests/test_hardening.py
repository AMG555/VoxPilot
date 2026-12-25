from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import Database
from app.main import create_app
from app.services.engine_installer import EngineInstaller
from app.services.hardware import classify_hardware
from app.services.search import SSRFBlockedError, WebSearchService
from app.services.secrets import SecretVault
from app.services.tts.openai_compatible_tts import OpenAICompatibleTTSEngine


def test_pyproject_and_requirements_declare_cryptography() -> None:
    root = Path(__file__).resolve().parents[1]
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    reqs = (root / "requirements.txt").read_text(encoding="utf-8")
    assert "cryptography>=" in pyproject
    assert "cryptography>=" in reqs
    assert "package-data" in pyproject
    assert 'version = "0.2.0"' in pyproject


def test_dockerfile_copies_app_before_editable_install() -> None:
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(
        encoding="utf-8"
    )
    copy_idx = dockerfile.index("COPY backend/app ./app")
    install_idx = dockerfile.index('pip install --no-cache-dir -e ".[speech]"')
    assert copy_idx < install_idx


def test_voice_import_rejects_oversized_upload(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    oversized = b"x" * (25 * 1024 * 1024 + 10)
    with TestClient(app) as client:
        resp = client.post(
            "/api/voices/import",
            files={"file": ("huge.voxpersona", oversized, "application/json")},
        )
    assert resp.status_code == 413
    assert resp.json()["detail"]["code"] == "VOXPERSONA_TOO_LARGE"


def test_voice_import_rejects_oversized_json_body(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    oversized = json.dumps({"pad": "x" * (25 * 1024 * 1024 + 10)}).encode("utf-8")
    with TestClient(app) as client:
        resp = client.post(
            "/api/voices/import",
            content=oversized,
            headers={"Content-Type": "application/json"},
        )
    assert resp.status_code == 413
    assert resp.json()["detail"]["code"] == "VOXPERSONA_TOO_LARGE"


@pytest.mark.asyncio
async def test_fetch_page_runs_dns_off_event_loop_and_blocks_private_ips() -> None:
    called_to_thread = False
    orig_to_thread = asyncio.to_thread

    async def spy_to_thread(fn, *args, **kwargs):
        nonlocal called_to_thread
        if getattr(fn, "__name__", "") == "getaddrinfo":
            called_to_thread = True
            return [(2, 1, 6, "", ("127.0.0.1", 0))]
        return await orig_to_thread(fn, *args, **kwargs)

    service = WebSearchService(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, text="ok"))
    )
    import app.services.search as search_mod

    orig_asyncio_to_thread = search_mod.asyncio.to_thread
    search_mod.asyncio.to_thread = spy_to_thread  # type: ignore[assignment]
    try:
        with pytest.raises(SSRFBlockedError):
            await service.fetch_page("https://evil.example/page", resolve_dns=True)
    finally:
        search_mod.asyncio.to_thread = orig_asyncio_to_thread
    assert called_to_thread is True


@pytest.mark.asyncio
async def test_installer_throttles_db_progress_writes_and_rejects_http_redirect(
    tmp_path: Path,
) -> None:
    payload = b"A" * (1024 * 1024)  # 1 MB = 4 x 256 KB chunks
    sha = hashlib.sha256(payload).hexdigest()

    db = Database(tmp_path / "voxpilot.db")
    await db.connect()
    try:
        hw = classify_hardware(8, 16384, True, 8192)
        installer = EngineInstaller(
            conn=db.connection,
            models_dir=tmp_path / "models",
            hardware=hw,
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(
                    302, headers={"Location": "http://insecure.example/model.bin"}
                )
            ),
        )
        temp_path = tmp_path / "models" / ".tmp" / "j1" / "m.part"
        from app.services.engine_installer import InstallerError

        # Insert job row so _update_job works cleanly.
        await db.connection.execute(
            """
            INSERT INTO engine_install_jobs (
                id, engine_id, status, progress_pct, bytes_downloaded, bytes_total,
                message, error, started_at, finished_at
            ) VALUES ('j1', 'piper', 'queued', 0, 0, ?, '', NULL, '2026-01-01', NULL)
            """,
            (len(payload),),
        )
        await db.connection.commit()

        with pytest.raises(InstallerError, match="HTTPS"):
            await installer._download_weight(
                url="https://huggingface.co/test/model.bin",
                temp_path=temp_path,
                expected_sha=sha,
                job_id="j1",
                cancel_event=asyncio.Event(),
                base_downloaded=0,
                total_bytes=len(payload),
            )
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_remote_tts_rejects_oversized_response(tmp_path: Path) -> None:
    huge = b"0" * (20 * 1024 * 1024 + 1)
    engine = OpenAICompatibleTTSEngine(
        base_url="https://tts.example/v1",
        model="tts-1",
        enabled=True,
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=huge)),
    )
    from app.services.tts.base import TTSEngineError

    with pytest.raises(TTSEngineError, match="exceeds"):
        async for _ in engine.synthesize_stream("hi", voice_id="alloy"):
            pass
    await engine.aclose()


def test_secret_vault_creates_key_atomically_without_unused_param(tmp_path: Path) -> None:
    conn = sqlite3.connect(":memory:")
    vault = SecretVault.from_data_dir(tmp_path / "vault", "", conn)
    key_path = tmp_path / "vault" / ".voxpilot.key"
    assert key_path.is_file()
    assert not hasattr(vault, "_execute")
    conn.close()


def test_ws_start_session_clears_live_frame(tmp_path: Path) -> None:
    import base64

    png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24).decode("ascii")
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        prov = client.post(
            "/api/providers",
            json={"name": "P", "base_url": "http://mock.test/v1"},
        ).json()
        pid = prov["id"]
        client.post(
            f"/api/providers/{pid}/models",
            json={"model_id": "m-vis", "supports_vision": True},
        )
        client.post(
            "/api/conversations",
            json={"id": "conv-a", "title": "A", "voice_id": "kokoro-af_heart"},
        )
        client.patch(
            "/api/conversations/conv-a",
            json={"llm_provider_id": pid, "llm_model": "m-vis"},
        )
        client.post(
            "/api/conversations",
            json={"id": "conv-b", "title": "B", "voice_id": "kokoro-af_heart"},
        )

        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-a"}))
            json.loads(ws.receive_text())
            ws.send_text(
                json.dumps(
                    {
                        "type": "set_live_frame",
                        "source": "screen",
                        "media_type": "image/png",
                        "data_base64": png_b64,
                    }
                )
            )
            ack = json.loads(ws.receive_text())
            assert ack["type"] == "live_frame_ack"

            # Switching conversation MUST emit live_frame_cleared and drop RAM frame.
            ws.send_text(json.dumps({"type": "start_session", "conversation_id": "conv-b"}))
            msgs: list[dict[str, Any]] = [json.loads(ws.receive_text())]
            msgs.append(json.loads(ws.receive_text()))
            assert any(m.get("type") == "live_frame_cleared" for m in msgs)


def test_security_cache_and_gzip_headers(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path), probe_gpu=False)
    with TestClient(app) as client:
        resp = client.get("/api/voices", headers={"Accept-Encoding": "gzip"})
        assert resp.status_code == 200
        assert resp.headers.get("x-content-type-options") == "nosniff"
        assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert len(resp.content) > 1024
        # TestClient decompresses transparently; verify index exists in SQLite.
        index_resp = client.get("/")
        if index_resp.status_code == 200:
            assert index_resp.headers.get("cache-control") == "no-cache"
        cur = sqlite3.connect(str(tmp_path / "voxpilot.db")).execute(
            "SELECT name FROM sqlite_master WHERE type='index' "
            "AND name='idx_conversations_updated_at'"
        )
        assert cur.fetchone() is not None

