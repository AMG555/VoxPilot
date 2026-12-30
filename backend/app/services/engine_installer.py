from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import aiosqlite
import httpx

from app.db.repositories import utc_now_iso
from app.services.engine_catalog import (
    EngineSpec,
    get_engine_spec,
    tier_rank,
    weights_installed,
)
from app.services.hardware import HardwareProfile

logger = logging.getLogger(__name__)


class InstallerError(RuntimeError):
    """Structured engine install error with HTTP status and code."""

    def __init__(self, status_code: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra


class EngineInstaller:
    """On-demand engine weight installer (no pip, no shell, catalog URLs only)."""

    def __init__(
        self,
        *,
        conn: aiosqlite.Connection,
        models_dir: Path,
        hardware: HardwareProfile,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._conn = conn
        self._models_dir = models_dir
        self._hardware = hardware
        self._transport = transport
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}

    def _hardware_compatible(self, spec: EngineSpec) -> bool:
        if tier_rank(self._hardware.tier) < tier_rank(spec.min_tier):
            return False
        return not (
            spec.min_vram_mb > 0 and self._hardware.vram_mb < spec.min_vram_mb
        )

    async def _active_job(self, engine_id: str) -> dict[str, Any] | None:
        async with self._conn.execute(
            """
            SELECT * FROM engine_install_jobs
            WHERE engine_id = ? AND status IN ('queued', 'downloading', 'verifying', 'installing')
            ORDER BY started_at DESC LIMIT 1
            """,
            (engine_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row is not None else None

    async def get_job(self, job_id: str) -> dict[str, Any] | None:
        async with self._conn.execute(
            "SELECT * FROM engine_install_jobs WHERE id = ?", (job_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return self._serialize_job(dict(row)) if row is not None else None

    @staticmethod
    def _serialize_job(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "engine_id": row["engine_id"],
            "status": row["status"],
            "progress_pct": int(row["progress_pct"]),
            "bytes_downloaded": int(row["bytes_downloaded"]),
            "bytes_total": int(row["bytes_total"]),
            "message": row["message"],
            "error": row["error"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
        }

    async def start_install(
        self, engine_id: str, *, accept_restricted_license: bool = False
    ) -> str:
        spec = get_engine_spec(engine_id)
        if spec is None:
            raise InstallerError(404, "ENGINE_NOT_FOUND", f"Unknown engine '{engine_id}'")

        if weights_installed(spec, self._models_dir):
            raise InstallerError(
                409, "ENGINE_ALREADY_INSTALLED", f"Engine '{spec.id}' weights are already installed"
            )
        existing = await self._active_job(spec.id)
        if existing is not None:
            raise InstallerError(
                409,
                "ENGINE_JOB_ACTIVE",
                f"An install job is already active for '{spec.id}'",
                job_id=existing["id"],
            )
        if spec.restricted and not accept_restricted_license:
            raise InstallerError(
                422,
                "RESTRICTED_LICENSE_NOT_ACCEPTED",
                f"Engine '{spec.id}' uses restricted weights ({spec.license}); "
                "explicit acknowledgment is required.",
            )
        if not spec.install_supported:
            raise InstallerError(
                409,
                "ENGINE_MANUAL_INSTALL_REQUIRED",
                spec.manual_install_reason or "This engine requires manual installation",
            )
        if not self._hardware_compatible(spec):
            raise InstallerError(
                409,
                "HARDWARE_UNSUPPORTED",
                f"Engine '{spec.id}' requires {spec.min_tier} with {spec.min_vram_mb} MB VRAM",
            )

        total_bytes = int(sum(weight.size_mb for weight in spec.weights) * 1024 * 1024)
        required = int(total_bytes * 1.1)
        self._models_dir.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self._models_dir).free
        if free < required:
            raise InstallerError(
                409,
                "DISK_SPACE_INSUFFICIENT",
                f"Need {required // (1024 * 1024)} MB free disk space, found "
                f"{free // (1024 * 1024)} MB",
            )

        job_id = f"job-{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        await self._conn.execute(
            """
            INSERT INTO engine_install_jobs (
                id, engine_id, status, progress_pct, bytes_downloaded, bytes_total,
                message, error, started_at, finished_at
            ) VALUES (?, ?, 'queued', 0, 0, ?, ?, NULL, ?, NULL)
            """,
            (job_id, spec.id, total_bytes, "queued", now),
        )
        await self._conn.commit()

        cancel_event = asyncio.Event()
        self._cancel_events[job_id] = cancel_event
        task = asyncio.create_task(self._run_job(job_id, spec, cancel_event))
        self._tasks[job_id] = task
        return job_id

    async def cancel_job(self, job_id: str) -> dict[str, Any]:
        job = await self.get_job(job_id)
        if job is None:
            raise InstallerError(404, "ENGINE_JOB_NOT_FOUND", f"Unknown job '{job_id}'")
        if job["status"] in {"ready", "failed", "cancelled"}:
            return job
        event = self._cancel_events.get(job_id)
        if event is not None:
            event.set()
        task = self._tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()
        await self._update_job(job_id, status="cancelled", message="cancelled", finished=True)
        await self._cleanup_job_tmp(job_id)
        updated = await self.get_job(job_id)
        return updated or job

    async def _cleanup_job_tmp(self, job_id: str) -> None:
        tmp_dir = self._models_dir / ".tmp" / job_id
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)

    async def _update_job(self, job_id: str, **fields: Any) -> None:
        allowed = {
            "status",
            "progress_pct",
            "bytes_downloaded",
            "bytes_total",
            "message",
            "error",
        }
        updates: list[str] = []
        params: list[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            updates.append(f"{key} = ?")
            params.append(value)
        if fields.get("finished"):
            updates.append("finished_at = ?")
            params.append(utc_now_iso())
        if not updates:
            return
        params.append(job_id)
        await self._conn.execute(
            f"UPDATE engine_install_jobs SET {', '.join(updates)} WHERE id = ?",
            tuple(params),
        )
        await self._conn.commit()

    async def _download_weight(
        self,
        *,
        url: str,
        temp_path: Path,
        expected_sha: str,
        job_id: str,
        cancel_event: asyncio.Event,
        base_downloaded: int,
        total_bytes: int,
    ) -> int:
        temp_path.parent.mkdir(parents=True, exist_ok=True)
        hasher = hashlib.sha256()
        downloaded = 0
        last_pct = -1
        last_write = 0.0
        current_url = url
        timeout = httpx.Timeout(connect=20.0, read=120.0, write=30.0, pool=20.0)
        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                for _hop in range(6):
                    parsed = urlparse(current_url)
                    if parsed.scheme != "https" or parsed.username or parsed.password:
                        raise InstallerError(
                            400,
                            "INVALID_DOWNLOAD_URL",
                            "Weight downloads must use HTTPS without credentials",
                        )
                    async with client.stream("GET", current_url) as resp:
                        if resp.status_code in {301, 302, 303, 307, 308}:
                            location = resp.headers.get("location", "").strip()
                            if not location:
                                raise InstallerError(
                                    502,
                                    "DOWNLOAD_FAILED",
                                    f"Redirect missing Location header for {current_url}",
                                )
                            current_url = urljoin(current_url, location)
                            continue
                        if resp.status_code != 200:
                            raise InstallerError(
                                502,
                                "DOWNLOAD_FAILED",
                                f"Download HTTP {resp.status_code} for {current_url}",
                            )
                        with temp_path.open("wb") as fh:
                            async for chunk in resp.aiter_bytes(1024 * 256):
                                if cancel_event.is_set():
                                    raise asyncio.CancelledError
                                if not chunk:
                                    continue
                                fh.write(chunk)
                                hasher.update(chunk)
                                downloaded += len(chunk)
                                pct = min(
                                    99,
                                    int(
                                        (base_downloaded + downloaded)
                                        * 100
                                        / max(1, total_bytes)
                                    ),
                                )
                                now = time.monotonic()
                                if (pct != last_pct and now - last_write >= 0.5) or pct >= 99:
                                    last_pct = pct
                                    last_write = now
                                    await self._update_job(
                                        job_id,
                                        status="downloading",
                                        progress_pct=pct,
                                        bytes_downloaded=base_downloaded + downloaded,
                                        message=f"downloading {temp_path.name}",
                                    )
                        break
                else:
                    raise InstallerError(
                        502,
                        "DOWNLOAD_FAILED",
                        f"Too many redirects while downloading {url}",
                    )
        except InstallerError:
            raise
        except httpx.HTTPError as exc:
            raise InstallerError(502, "DOWNLOAD_FAILED", f"Download failed: {exc}") from exc
        digest = hasher.hexdigest()
        if digest != expected_sha.lower():
            temp_path.unlink(missing_ok=True)
            raise InstallerError(
                422,
                "CHECKSUM_MISMATCH",
                f"SHA-256 mismatch for {temp_path.name}",
            )
        return downloaded

    async def _run_job(
        self, job_id: str, spec: EngineSpec, cancel_event: asyncio.Event
    ) -> None:
        tmp_root = self._models_dir / ".tmp" / job_id
        try:
            total_bytes = int(sum(w.size_mb for w in spec.weights) * 1024 * 1024)
            downloaded_total = 0
            staged: list[tuple[Path, Path]] = []
            for weight in spec.weights:
                if cancel_event.is_set():
                    raise asyncio.CancelledError
                temp_path = tmp_root / f"{weight.id}.part"
                await self._download_weight(
                    url=weight.url,
                    temp_path=temp_path,
                    expected_sha=weight.sha256,
                    job_id=job_id,
                    cancel_event=cancel_event,
                    base_downloaded=downloaded_total,
                    total_bytes=total_bytes,
                )
                downloaded_total += int(weight.size_mb * 1024 * 1024)
                final_path = (self._models_dir / spec.id / weight.dest).resolve()
                models_root = self._models_dir.resolve()
                if models_root not in final_path.parents:
                    raise InstallerError(
                        400,
                        "INVALID_DESTINATION",
                        f"Refusing path outside models directory: {weight.dest}",
                    )
                staged.append((temp_path, final_path))

            await self._update_job(
                job_id,
                status="installing",
                progress_pct=99,
                message="installing weights",
            )
            for temp_path, final_path in staged:
                if cancel_event.is_set():
                    raise asyncio.CancelledError
                final_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(temp_path, final_path)
            await self._update_job(
                job_id,
                status="ready",
                progress_pct=100,
                bytes_downloaded=total_bytes,
                message="ready",
                finished=True,
            )
        except asyncio.CancelledError:
            await self._cleanup_job_tmp(job_id)
            await self._update_job(
                job_id, status="cancelled", message="cancelled", finished=True
            )
        except InstallerError as exc:
            await self._cleanup_job_tmp(job_id)
            logger.warning("Engine install failed for %s: %s", spec.id, exc.message)
            await self._update_job(
                job_id,
                status="failed",
                message=exc.message,
                error=exc.code,
                finished=True,
            )
        except Exception as exc:
            await self._cleanup_job_tmp(job_id)
            logger.error("Engine install crashed for %s: %s", spec.id, exc, exc_info=True)
            await self._update_job(
                job_id,
                status="failed",
                message="install failed",
                error=type(exc).__name__,
                finished=True,
            )
        finally:
            self._cancel_events.pop(job_id, None)
            self._tasks.pop(job_id, None)
            await self._cleanup_job_tmp(job_id)

    def runtime_engine_payloads(
        self,
        *,
        edge_tts_enabled: bool,
        remote_tts_enabled: bool,
        restricted_acknowledged: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        from app.services.engine_catalog import runtime_engine_payloads

        return runtime_engine_payloads(
            self._hardware,
            self._models_dir,
            edge_tts_enabled=edge_tts_enabled,
            remote_tts_enabled=remote_tts_enabled,
            restricted_acknowledged=restricted_acknowledged,
        )
