"""Background worker that runs jobs through the orchestrator with a parallel limit."""
from __future__ import annotations

import asyncio
import os
import traceback
from datetime import datetime, timezone

from . import db

MAX_PARALLEL = int(os.environ.get("MAX_PARALLEL_JOBS", "3"))

_semaphore: asyncio.Semaphore | None = None
_loop: asyncio.AbstractEventLoop | None = None


def configure(loop: asyncio.AbstractEventLoop) -> None:
    global _semaphore, _loop
    _semaphore = asyncio.Semaphore(MAX_PARALLEL)
    _loop = loop


def schedule(job_id: str, *, skip_capture: bool = False) -> None:
    if not _loop or not _semaphore:
        raise RuntimeError("worker not configured")
    asyncio.run_coroutine_threadsafe(_run(job_id, skip_capture=skip_capture), _loop)


async def _run(job_id: str, *, skip_capture: bool = False) -> None:
    assert _semaphore is not None
    async with _semaphore:
        from .engine.orchestrator import run_pipeline
        now_iso = datetime.now(timezone.utc).isoformat()
        db.update_job(
            job_id, status="running", started_at=now_iso,
            progress_pct=65 if skip_capture else 1,
            error=None,  # clear any previous failure on retry
            finished_at=None,
        )
        db.insert_event(job_id, "job.started", {"retry": skip_capture})
        try:
            await run_pipeline(job_id, skip_capture=skip_capture)
            db.update_job(
                job_id, status="completed", progress_pct=100,
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            db.insert_event(job_id, "job.completed", {})
        except Exception as exc:
            tb = traceback.format_exc()
            print(f"[worker] job {job_id} failed: {exc}\n{tb}")
            db.update_job(
                job_id, status="failed", error=str(exc)[:500],
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            db.insert_event(job_id, "job.failed", {"error": str(exc)[:500]})


async def resume_unfinished_jobs() -> None:
    """On startup, mark any job that was 'running' (e.g. after a crash) as failed."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id FROM jobs WHERE status IN ('queued', 'running')"
        ).fetchall()
    for r in rows:
        db.update_job(
            r["id"], status="failed",
            error="server restarted before job finished",
            finished_at=datetime.now(timezone.utc).isoformat(),
        )
        db.insert_event(r["id"], "job.failed", {"error": "server restart"})
