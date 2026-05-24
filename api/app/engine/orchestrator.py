"""Tie the pipeline together: capture → LLM analyse → PDF render."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from .. import db
from ..jobs import clear_job_api_key, decrypted_roles, job_api_key
from . import llm, pdf, runner

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
RUNS_DIR = DATA_DIR / "runs"
REPORTS_DIR = DATA_DIR / "reports"


def _emit_factory(job_id: str):
    def emit(kind: str, payload: dict | None = None):
        db.insert_event(job_id, kind, payload or {})
    return emit


def _update_progress(job_id: str, pct: int) -> None:
    db.update_job(job_id, progress_pct=pct)


async def run_pipeline(job_id: str, *, skip_capture: bool = False) -> None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        raise RuntimeError(f"job {job_id} not found")
    title = row["title"]
    target_url = row["target_url"]
    brief = row["brief"] or ""
    test_notes = row["test_notes"] or ""
    model = row["model"] or llm.DEFAULT_MODEL
    docs_meta = json.loads(row["docs_json"])
    doc_paths = [Path(d["path"]) for d in docs_meta if Path(d["path"]).exists()]

    api_key = job_api_key(job_id)
    if not api_key:
        raise RuntimeError(
            "no Anthropic API key stored on this job — re-submit it from the UI"
        )

    emit = _emit_factory(job_id)
    job_dir = RUNS_DIR / job_id

    if skip_capture:
        summary_path = job_dir / "capture-summary.json"
        if not summary_path.exists():
            raise RuntimeError(f"cannot retry analysis: no capture-summary.json for {job_id}")
        capture_summary = json.loads(summary_path.read_text())
        emit("pipeline.start", {"stage": "analysis-only"})
        _update_progress(job_id, 65)
    else:
        roles = decrypted_roles(row["roles_json"])
        emit("pipeline.start", {"stage": "capture", "roles": [r["label"] for r in roles]})
        _update_progress(job_id, 5)

        capture_summary = await runner.run_all_roles(
            job_id, target_url, roles, emit,
            progress=lambda pct: _update_progress(job_id, pct),
        )
        _update_progress(job_id, 65)
        emit("pipeline.capture.done", {"roles": len(capture_summary["roles"]),
                                       "routes": len(capture_summary["all_routes"])})

    # LLM analysis is synchronous (Anthropic SDK blocks); run in a thread so
    # the FastAPI event loop stays responsive for /health, polling, etc.
    emit("pipeline.analysis.start", {"model": model})
    findings = await asyncio.to_thread(
        llm.analyse, target_url, brief, test_notes, doc_paths, capture_summary, job_dir,
        api_key=api_key, model=model,
    )
    _update_progress(job_id, 90)
    usage = findings.pop("_usage", None) if isinstance(findings, dict) else None
    (job_dir / "findings.json").write_text(json.dumps(findings, indent=2))
    analysis_payload = {
        "p0": len(findings.get("p0_findings", [])),
        "p1": len(findings.get("p1_findings", [])),
        "p2": len(findings.get("p2_findings", [])),
    }
    if usage:
        analysis_payload["usage"] = usage
        analysis_payload["cache_hit_tokens"] = usage.get("cache_read_input_tokens") or 0
        analysis_payload["cache_write_tokens"] = usage.get("cache_creation_input_tokens") or 0
        cost = usage.get("total_cost_usd")
        if cost is not None:
            analysis_payload["cost_usd"] = cost
            with db.connect() as conn:
                existing = conn.execute("SELECT cost_usd FROM jobs WHERE id = ?", (job_id,)).fetchone()
                prev = (existing["cost_usd"] if existing and existing["cost_usd"] else 0) or 0
                conn.execute("UPDATE jobs SET cost_usd = ? WHERE id = ?", (round(prev + cost, 4), job_id))
    emit("pipeline.analysis.done", analysis_payload)

    emit("pipeline.pdf.start", {})
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    pdf_path = REPORTS_DIR / f"{job_id}.pdf"
    await asyncio.to_thread(
        pdf.build_pdf,
        pdf_path,
        title=title,
        target_url=target_url,
        brief=brief,
        test_notes=test_notes,
        capture_summary=capture_summary,
        findings=findings,
        job_dir=job_dir,
    )
    db.update_job(job_id, pdf_path=str(pdf_path), progress_pct=99)
    emit("pipeline.pdf.done", {"size_kb": pdf_path.stat().st_size // 1024})

    # Wipe the API key now that the job is done. Chat uses the per-request
    # header (Settings) so we don't need it on disk after this point.
    clear_job_api_key(job_id)
