"""Chat with a completed test job — ask follow-up questions against the
captured evidence + findings. Uses the Anthropic SDK directly. The API key
is taken from the `X-Anthropic-API-Key` header on each request (the operator
sets it once in the Settings page; the frontend forwards it on every call)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import db
from .api_key import get_api_key
from .engine import llm as engine_llm

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
RUNS_DIR = DATA_DIR / "runs"

DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "claude-sonnet-4-6")
MAX_HISTORY_MESSAGES = 40

router = APIRouter(prefix="/api/jobs", tags=["chat"])

SYSTEM_INSTRUCTIONS = """You are continuing a web-app audit you already wrote up. The user is reading your report and wants to dig deeper or ask follow-up questions.

The full evidence is in the user message: the per-role capture summary, the structured findings JSON you produced earlier, and the screenshots inlined as images. Use the screenshots and captured evidence to ground your replies.

Treat the evidence as ground truth — if the user asks something the evidence can't answer, say so plainly rather than guessing.

Be concrete. Quote specific role names, route paths, button labels, numbers. Keep replies tight — a focused paragraph or short bullets, not a re-issue of the whole report. Markdown is fine."""


class ChatMessage(BaseModel):
    id: int
    role: str
    content: str
    cost_usd: Optional[float] = None
    created_at: str


class ChatPostBody(BaseModel):
    message: str


def _check_job(conn, job_id: str):
    row = conn.execute(
        "SELECT id, status, title, model FROM jobs WHERE id = ?",
        (job_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="job not found")
    if row["status"] not in ("completed", "failed"):
        raise HTTPException(status_code=400, detail="chat is only available after the job finishes")
    return row


def _build_evidence_blocks(job_id: str) -> list[dict]:
    """Rebuild the same evidence bundle the analyse step saw, as a list of
    Anthropic content blocks (interleaved text + image)."""
    job_dir = RUNS_DIR / job_id
    summary_path = job_dir / "capture-summary.json"
    findings_path = job_dir / "findings.json"

    if not summary_path.exists():
        return [{"type": "text", "text": "(no capture data found for this job)"}]

    summary = json.loads(summary_path.read_text())
    findings = json.loads(findings_path.read_text()) if findings_path.exists() else None

    head_parts: list[str] = []
    head_parts.append(
        f"## Capture summary\n"
        f"Target: {summary.get('target_url')}\n"
        f"Roles: {', '.join(r.get('label','?') for r in summary.get('roles', []))}\n"
        f"Routes discovered: {', '.join(summary.get('all_routes', [])) or '(none)'}"
    )
    if findings:
        f = {k: v for k, v in findings.items() if not k.startswith("_")}
        head_parts.append(
            "## Findings (the structured report you previously produced):\n```json\n"
            + json.dumps(f, indent=2)[:50000] + "\n```"
        )

    blocks: list[dict] = [{"type": "text", "text": "\n".join(head_parts)}]

    for idx, role in enumerate(summary.get("roles", [])):
        label = role.get("label", f"role-{idx}")
        role_dir = job_dir / f"role-{idx:02d}-{engine_llm._slug_for_dir(label)}"
        role_text = [
            f"\n### Role: {label} (username: {role.get('username')})",
            f"Post-login URL: {role.get('post_login_url')}",
            f"Sidebar items ({len(role.get('sidebar', []))}): "
            + ", ".join(s.get("text", "").replace("\n", " ") for s in role.get("sidebar", [])[:30]),
            "Route access results:",
        ]
        for r in role.get("routes", []):
            role_text.append(
                f"  - {r.get('route'):30s}  in_sidebar={r.get('in_sidebar')}  status={r.get('status')}"
            )
        blocks.append({"type": "text", "text": "\n".join(role_text)})

        shots = engine_llm._select_screenshots(role_dir, role)
        for shot in shots:
            blocks.append({"type": "text", "text": f"[{label}] screenshot: {shot.name}"})
            try:
                blocks.append(engine_llm._b64_image(shot))
            except Exception as e:
                blocks.append({"type": "text", "text": f"[could not load {shot.name}: {e}]"})

    return blocks


def _format_history(history_rows: list) -> str:
    if not history_rows:
        return ""
    lines = ["\n## Prior conversation"]
    for r in history_rows:
        speaker = "User" if r["role"] == "user" else "You (assistant)"
        lines.append(f"\n**{speaker}:** {r['content']}")
    return "\n".join(lines)


@router.get("/{job_id}/chat", response_model=List[ChatMessage])
def list_messages(job_id: str):
    with db.connect() as conn:
        _check_job(conn, job_id)
        rows = conn.execute(
            "SELECT id, role, content, cost_usd, created_at FROM job_chat_messages "
            "WHERE job_id = ? ORDER BY id ASC",
            (job_id,),
        ).fetchall()
    return [ChatMessage(**dict(r)) for r in rows]


@router.post("/{job_id}/chat", response_model=ChatMessage)
def post_message(
    job_id: str,
    body: ChatPostBody,
    api_key: str = Depends(get_api_key),
):
    text = (body.message or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="empty message")
    if len(text) > 8000:
        raise HTTPException(status_code=400, detail="message too long")

    with db.connect() as conn:
        job_row = _check_job(conn, job_id)
        conn.execute(
            "INSERT INTO job_chat_messages (job_id, role, content) VALUES (?, 'user', ?)",
            (job_id, text),
        )
        history = conn.execute(
            "SELECT role, content FROM job_chat_messages WHERE job_id = ? ORDER BY id ASC",
            (job_id,),
        ).fetchall()

    model = job_row["model"] or DEFAULT_MODEL

    evidence_blocks = _build_evidence_blocks(job_id)
    if evidence_blocks:
        evidence_blocks[-1] = {**evidence_blocks[-1], "cache_control": engine_llm.CACHE_CONTROL}

    prior = list(history)[-MAX_HISTORY_MESSAGES:-1]  # exclude the just-inserted user message
    tail = _format_history(prior) + f"\n\n## New user message\n{text}\n\nReply to the new user message above. Output only your reply text (markdown allowed)."
    user_blocks = evidence_blocks + [{"type": "text", "text": tail}]

    system_blocks = [
        {"type": "text", "text": SYSTEM_INSTRUCTIONS, "cache_control": engine_llm.CACHE_CONTROL},
    ]

    try:
        reply_text, usage = engine_llm.call_messages(
            api_key=api_key, model=model,
            system_blocks=system_blocks, user_blocks=user_blocks,
            max_tokens=2000,
        )
    except Exception as e:
        # Roll back the user message we just inserted so the chat doesn't get
        # stuck with a dangling user turn the model never saw.
        with db.connect() as conn:
            conn.execute(
                "DELETE FROM job_chat_messages WHERE job_id = ? AND role = 'user' "
                "AND id = (SELECT MAX(id) FROM job_chat_messages WHERE job_id = ?)",
                (job_id, job_id),
            )
        raise HTTPException(status_code=502, detail=f"Anthropic API error: {e}")

    reply = (reply_text or "").strip() or "(no response)"
    cost = usage.get("total_cost_usd")

    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO job_chat_messages (job_id, role, content, cost_usd) "
            "VALUES (?, 'assistant', ?, ?)",
            (job_id, reply, cost),
        )
        new_id = cur.lastrowid
        if cost:
            conn.execute(
                "UPDATE jobs SET cost_usd = COALESCE(cost_usd, 0) + ? WHERE id = ?",
                (cost, job_id),
            )
        row = conn.execute(
            "SELECT id, role, content, cost_usd, created_at FROM job_chat_messages WHERE id = ?",
            (new_id,),
        ).fetchone()
    return ChatMessage(**dict(row))
