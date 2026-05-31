"""Job submission, listing, retrieval, SSE progress stream, PDF download.

Passwords inside `roles_json` are encrypted at rest (Fernet via SESSION_SECRET);
the runner decrypts just-in-time. The Anthropic API key for a job is captured
from the `X-Anthropic-API-Key` request header at submit time and stored
encrypted on the job row for the worker to use, then cleared on completion."""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from . import crypto, db, netguard, uploads
from .api_key import get_api_key
from .applications import snapshot_for_job

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
RUNS_DIR = DATA_DIR / "runs"
REPORTS_DIR = DATA_DIR / "reports"
RUNS_DIR.mkdir(parents=True, exist_ok=True)
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "claude-sonnet-4-6")

# Cap on jobs that are queued or running at once. Each running job drives a
# headless Chromium, so an unbounded backlog is a resource-exhaustion vector.
MAX_QUEUED_JOBS = int(os.environ.get("MAX_QUEUED_JOBS", "20"))

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(text: str, default: str = "review") -> str:
    s = _SLUG_RE.sub("-", text.lower()).strip("-")
    return s[:40] or default


def _new_job_id(title: str) -> str:
    return f"{_slugify(title)}-{secrets.token_hex(4)}"


# ---------- schemas ----------

class JobSummary(BaseModel):
    id: str
    title: str
    target_url: str
    application_id: Optional[str] = None
    status: str
    progress_pct: int
    created_at: str
    finished_at: Optional[str] = None
    error: Optional[str] = None
    has_pdf: bool
    cost_usd: Optional[float] = None
    model: Optional[str] = None


class RolePublic(BaseModel):
    label: str
    username: str


class JobDetail(JobSummary):
    brief: Optional[str] = None
    test_notes: Optional[str] = None
    roles: List[RolePublic]
    docs: List[str]


# ---------- internal helpers ----------

def _encrypt_roles(plain_roles: list[dict]) -> str:
    encrypted = [
        {
            "label": r["label"],
            "username": r["username"],
            "password_enc": crypto.encrypt(r["password"]),
        }
        for r in plain_roles
    ]
    return json.dumps(encrypted)


def decrypted_roles(roles_json: str) -> list[dict]:
    """Used by the runner to get plaintext credentials at run-time."""
    encrypted = json.loads(roles_json)
    return [
        {
            "label": r["label"],
            "username": r["username"],
            "password": crypto.decrypt(r["password_enc"]),
        }
        for r in encrypted
    ]


def job_api_key(job_id: str) -> Optional[str]:
    """Read + decrypt the API key stored on the job row. Returns None if not set
    (e.g. a job that finished and had its key cleared)."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT api_key_enc FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
    if not row or not row["api_key_enc"]:
        return None
    try:
        return crypto.decrypt(row["api_key_enc"])
    except Exception:
        return None


def _enforce_queue_cap() -> None:
    """Reject new work when too many jobs are already queued/running so a
    caller can't spawn unbounded browsers."""
    with db.connect() as conn:
        active = conn.execute(
            "SELECT COUNT(*) AS c FROM jobs WHERE status IN ('queued', 'running')"
        ).fetchone()["c"]
    if active >= MAX_QUEUED_JOBS:
        raise HTTPException(
            status_code=429,
            detail=(
                f"too many jobs in flight ({active}/{MAX_QUEUED_JOBS}); "
                "wait for some to finish before submitting more"
            ),
        )


def clear_job_api_key(job_id: str) -> None:
    """Wipe the encrypted key after a job finishes so it doesn't linger."""
    with db.connect() as conn:
        conn.execute("UPDATE jobs SET api_key_enc = NULL WHERE id = ?", (job_id,))


# ---------- routes ----------

@router.get("", response_model=List[JobSummary])
def list_jobs() -> list[JobSummary]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, title, target_url, application_id, status, progress_pct,
                   created_at, finished_at, error, pdf_path, cost_usd, model
            FROM jobs
            ORDER BY created_at DESC LIMIT 200
            """,
        ).fetchall()
    return [
        JobSummary(
            id=r["id"], title=r["title"], target_url=r["target_url"],
            application_id=r["application_id"], status=r["status"],
            progress_pct=r["progress_pct"], created_at=r["created_at"],
            finished_at=r["finished_at"], error=r["error"],
            has_pdf=bool(r["pdf_path"]),
            cost_usd=r["cost_usd"],
            model=r["model"],
        )
        for r in rows
    ]


@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: str) -> JobDetail:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM jobs WHERE id = ?", (job_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="job not found")
    raw_roles = json.loads(row["roles_json"])
    public_roles = [
        RolePublic(label=r["label"], username=r["username"]) for r in raw_roles
    ]
    docs = json.loads(row["docs_json"])
    return JobDetail(
        id=row["id"], title=row["title"], target_url=row["target_url"],
        application_id=row["application_id"], brief=row["brief"],
        test_notes=row["test_notes"],
        roles=public_roles, docs=[d["name"] for d in docs],
        status=row["status"], progress_pct=row["progress_pct"],
        created_at=row["created_at"], finished_at=row["finished_at"],
        error=row["error"], has_pdf=bool(row["pdf_path"]),
        cost_usd=row["cost_usd"],
        model=row["model"],
    )


@router.get("/{job_id}/events")
def list_events(job_id: str, after_id: int = 0):
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, ts, kind, payload FROM job_events
            WHERE job_id = ? AND id > ?
            ORDER BY id ASC LIMIT 1000
            """,
            (job_id, after_id),
        ).fetchall()
    return [
        {"id": r["id"], "ts": r["ts"], "kind": r["kind"], "payload": json.loads(r["payload"])}
        for r in rows
    ]


@router.get("/{job_id}/stream")
async def stream_events(job_id: str):
    async def gen():
        last_id = 0
        idle_ticks = 0
        while True:
            with db.connect() as conn:
                rows = conn.execute(
                    """
                    SELECT id, ts, kind, payload FROM job_events
                    WHERE job_id = ? AND id > ?
                    ORDER BY id ASC
                    """,
                    (job_id, last_id),
                ).fetchall()
                job_row = conn.execute(
                    "SELECT status FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
            for r in rows:
                last_id = r["id"]
                data = {"id": r["id"], "ts": r["ts"], "kind": r["kind"], "payload": json.loads(r["payload"])}
                yield f"data: {json.dumps(data)}\n\n"
            if not rows:
                idle_ticks += 1
                if idle_ticks % 15 == 0:
                    yield ": ping\n\n"
            else:
                idle_ticks = 0
            if job_row and job_row["status"] in ("completed", "failed", "cancelled"):
                yield f"event: done\ndata: {json.dumps({'status': job_row['status']})}\n\n"
                return
            await asyncio.sleep(1)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{job_id}/pdf")
def download_pdf(job_id: str):
    with db.connect() as conn:
        row = conn.execute(
            "SELECT pdf_path, title FROM jobs WHERE id = ?", (job_id,),
        ).fetchone()
    if not row or not row["pdf_path"]:
        raise HTTPException(status_code=404, detail="report not ready")
    path = Path(row["pdf_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="pdf missing on disk")
    filename = f"{_slugify(row['title'])}-{job_id}.pdf"
    return FileResponse(path, media_type="application/pdf", filename=filename)


@router.get("/{job_id}/screenshots/{name}")
def get_screenshot(job_id: str, name: str):
    if "/" in name or ".." in name:
        raise HTTPException(status_code=400, detail="invalid name")
    # Resolve the final path and confirm it stays inside RUNS_DIR — defends
    # against a crafted job_id (e.g. "..") escaping the screenshots tree, not
    # just the `name` component.
    runs_root = RUNS_DIR.resolve()
    path = (RUNS_DIR / job_id / "screenshots" / name).resolve()
    if not path.is_relative_to(runs_root):
        raise HTTPException(status_code=400, detail="invalid path")
    if not path.exists():
        raise HTTPException(status_code=404, detail="screenshot not found")
    return FileResponse(path, media_type="image/png")


def _spawn(
    *,
    title: str,
    target_url: str,
    brief: str,
    test_notes: str,
    roles: list[dict],
    docs_meta: list[dict],
    api_key: str,
    model: str,
    application_id: Optional[str] = None,
    job_id: Optional[str] = None,
) -> JobSummary:
    if not target_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="target_url must start with http(s)://")
    try:
        netguard.assert_public_url(target_url)
    except netguard.BlockedTargetError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not roles:
        raise HTTPException(status_code=400, detail="at least one role required")
    if len(roles) > 10:
        raise HTTPException(status_code=400, detail="max 10 roles")
    if not (brief.strip() or test_notes.strip()):
        raise HTTPException(
            status_code=400,
            detail="needs a brief on the application or test notes for this run — tell Claude what to look at",
        )
    _enforce_queue_cap()

    # Reuse the id the caller already minted (e.g. submit_job, which stored
    # uploaded docs under it) so the docs dir and the job row never diverge.
    job_id = job_id or _new_job_id(title)
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO jobs
              (id, application_id, title, target_url, brief, test_notes,
               roles_json, docs_json, status, api_key_enc, model)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)
            """,
            (
                job_id, application_id, title.strip(), target_url.strip(),
                brief.strip() or None,
                test_notes.strip() or None,
                _encrypt_roles(roles),
                json.dumps(docs_meta),
                crypto.encrypt(api_key),
                model,
            ),
        )
    db.insert_event(job_id, "job.queued", {"roles": [r["label"] for r in roles]})

    from . import worker
    worker.schedule(job_id)

    return JobSummary(
        id=job_id, title=title, target_url=target_url, application_id=application_id,
        status="queued", progress_pct=0, created_at="", finished_at=None,
        error=None, has_pdf=False, model=model,
    )


@router.post("", response_model=JobSummary)
async def submit_job(
    title: str = Form(...),
    target_url: str = Form(...),
    brief: str = Form(""),
    test_notes: str = Form(""),
    roles_json: str = Form(...),
    model: str = Form(DEFAULT_MODEL),
    docs: List[UploadFile] = File(default=[]),
    api_key: str = Depends(get_api_key),
):
    try:
        roles_raw = json.loads(roles_json)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="roles_json must be valid JSON")
    if not isinstance(roles_raw, list):
        raise HTTPException(status_code=400, detail="roles_json must be a list")

    roles: list[dict] = []
    for entry in roles_raw:
        label = (entry.get("label") or "").strip()
        username = (entry.get("username") or "").strip()
        password = entry.get("password") or ""
        if not (label and username and password):
            raise HTTPException(status_code=400, detail=f"role missing fields: {entry}")
        roles.append({"label": label, "username": username, "password": password})

    # Reject oversized / over-count uploads before streaming to disk.
    uploads.check_count(docs)

    # Mint the job id ONCE and reuse it for both the docs dir and the job row,
    # so uploaded docs live under the same id the retention sweep deletes.
    job_id = _new_job_id(title)
    docs_dir = RUNS_DIR / job_id / "docs"
    docs_meta = await uploads.save_documents(docs, docs_dir)

    return _spawn(
        title=title, target_url=target_url,
        brief=brief, test_notes=test_notes,
        roles=roles, docs_meta=docs_meta,
        api_key=api_key, model=model,
        job_id=job_id,
    )


class RunFromAppRequest(BaseModel):
    title: Optional[str] = None
    test_notes: Optional[str] = None
    model: Optional[str] = None


@router.post("/{job_id}/rebuild-pdf", response_model=JobSummary)
def rebuild_pdf(job_id: str) -> JobSummary:
    """Re-render the PDF from the saved findings.json — no LLM call, no cost."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM jobs WHERE id = ?", (job_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="job not found")

    job_dir = RUNS_DIR / job_id
    findings_path = job_dir / "findings.json"
    summary_path = job_dir / "capture-summary.json"
    if not findings_path.exists() or not summary_path.exists():
        raise HTTPException(
            status_code=400,
            detail="no findings or capture data on disk — this job didn't complete analysis",
        )
    try:
        findings = json.loads(findings_path.read_text())
        capture_summary = json.loads(summary_path.read_text())
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=500, detail=f"saved data is unreadable: {e}")

    from .engine import pdf as pdf_engine
    pdf_path = REPORTS_DIR / f"{job_id}.pdf"
    pdf_engine.build_pdf(
        pdf_path,
        title=row["title"], target_url=row["target_url"],
        brief=row["brief"] or "",
        test_notes=row["test_notes"] or "",
        capture_summary=capture_summary, findings=findings,
        job_dir=job_dir,
    )
    db.update_job(job_id, pdf_path=str(pdf_path))
    db.insert_event(job_id, "pdf.rebuilt", {"size_kb": pdf_path.stat().st_size // 1024})

    return JobSummary(
        id=row["id"], title=row["title"], target_url=row["target_url"],
        application_id=row["application_id"], status=row["status"],
        progress_pct=row["progress_pct"], created_at=row["created_at"],
        finished_at=row["finished_at"], error=row["error"], has_pdf=True,
        model=row["model"],
    )


@router.post("/{job_id}/retry-analysis", response_model=JobSummary)
def retry_analysis(
    job_id: str,
    api_key: str = Depends(get_api_key),
) -> JobSummary:
    """Re-run LLM analysis + PDF using the previously-captured screenshots.
    Caller must supply an API key (the original may have been wiped on
    completion)."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM jobs WHERE id = ?", (job_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="job not found")
    if row["status"] != "failed":
        raise HTTPException(status_code=400, detail="only failed jobs can be retried")
    _enforce_queue_cap()
    summary_path = RUNS_DIR / job_id / "capture-summary.json"
    if not summary_path.exists():
        raise HTTPException(status_code=400, detail="no capture data on disk — capture phase did not complete")

    with db.connect() as conn:
        conn.execute(
            "UPDATE jobs SET api_key_enc = ? WHERE id = ?",
            (crypto.encrypt(api_key), job_id),
        )

    from . import worker
    worker.schedule(job_id, skip_capture=True)

    return JobSummary(
        id=row["id"], title=row["title"], target_url=row["target_url"],
        application_id=row["application_id"], status="queued",
        progress_pct=65, created_at=row["created_at"],
        finished_at=None, error=None, has_pdf=False,
        model=row["model"],
    )


@router.post("/from-application/{application_id}", response_model=JobSummary)
def run_from_application(
    application_id: str,
    body: RunFromAppRequest,
    api_key: str = Depends(get_api_key),
):
    with db.connect() as conn:
        owner = conn.execute(
            "SELECT name FROM applications WHERE id = ?", (application_id,),
        ).fetchone()
    if not owner:
        raise HTTPException(status_code=404, detail="application not found")

    snap = snapshot_for_job(application_id)
    job_title = (body.title or f"{snap['name']} review").strip() or snap["name"]
    app_brief = snap["brief"].strip()
    test_notes = (body.test_notes or "").strip()

    if not app_brief and not test_notes:
        raise HTTPException(
            status_code=400,
            detail="this application has no saved brief — add test notes describing what to check this run",
        )

    return _spawn(
        title=job_title,
        target_url=snap["target_url"], brief=app_brief, test_notes=test_notes,
        roles=snap["roles"], docs_meta=snap["docs"],
        api_key=api_key, model=(body.model or DEFAULT_MODEL),
        application_id=application_id,
    )
