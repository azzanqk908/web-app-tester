"""Periodic retention sweep — deletes jobs + artefacts older than RETENTION_DAYS.

Scope, by deliberate design:

  * **Jobs** are ephemeral run artefacts (screenshots, captures, the per-job
    API key, the PDF). They are swept here after RETENTION_DAYS. The per-job
    API key is additionally wiped the moment a job finishes (see
    orchestrator.clear_job_api_key), so it never waits for this sweep.

  * **Applications** (saved targets + their role credentials and docs) are NOT
    auto-expired. They are reusable templates the operator created on purpose
    to re-run reviews; silently deleting them — and the stored passwords — would
    break the feature. The role passwords are encrypted at rest (scrypt-derived
    Fernet key, see crypto.py) and are removed only when the operator deletes
    the application (DELETE /api/applications/{id}, which also rmtrees its docs).
    If you want time-based expiry of saved credentials, add it explicitly here
    against the `applications` table — it is intentionally absent today.
"""
from __future__ import annotations

import asyncio
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import db

RETENTION_DAYS = int(os.environ.get("RETENTION_DAYS", "30"))
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
RUNS_DIR = DATA_DIR / "runs"
REPORTS_DIR = DATA_DIR / "reports"


def purge_old_jobs() -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()
    deleted = 0
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id FROM jobs WHERE datetime(created_at) < datetime(?)",
            (cutoff,),
        ).fetchall()
        for r in rows:
            job_id = r["id"]
            shutil.rmtree(RUNS_DIR / job_id, ignore_errors=True)
            for pdf in REPORTS_DIR.glob(f"{job_id}*.pdf"):
                pdf.unlink(missing_ok=True)
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            deleted += 1
    return deleted


async def retention_loop() -> None:
    while True:
        try:
            n = purge_old_jobs()
            if n:
                print(f"[cleanup] purged {n} expired jobs")
        except Exception as exc:
            print(f"[cleanup] error: {exc}")
        # Once per day is plenty.
        await asyncio.sleep(24 * 3600)
