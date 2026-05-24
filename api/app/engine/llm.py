"""LLM analysis via the Anthropic API. The user supplies their own API key
through the UI (forwarded as the `X-Anthropic-API-Key` header on submit and
stored encrypted on the job row for the worker to read).

Screenshots are sent inline as base64 image blocks. We use 1h prompt caching
on the system prompt + evidence so follow-up chat messages on the same job
pay only cache-read prices for the bulk of the input."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

from anthropic import Anthropic
from pypdf import PdfReader

from . import pricing

DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "claude-sonnet-4-6")

# Per-role screenshot budgets — Anthropic vision messages are heavier than
# Read tool calls, so we're a bit stingier than the CLI version.
SCREENSHOTS_ROLE_WITH_FINDINGS = 18
SCREENSHOTS_ROLE_CLEAN = 10

MAX_TEXT_CHARS_PER_PAGE = 8000
MAX_DOC_CHARS = 12000

MAX_TOKENS_OUT = 8000

# Cache the system prompt + evidence so follow-up chat hits cache pricing.
CACHE_CONTROL = {"type": "ephemeral", "ttl": "1h"}


SYSTEM_PROMPT_TEXT = """\
You are a senior product reviewer auditing a web application. You are given:
- The application URL
- A brief from the requester describing what the app does
- Optional per-test notes specifying what to focus on for this particular run
- Optional supporting documents (user guides, role specs) — when these exist, treat them as the *promise* the app makes about each role
- Per-role evidence: sidebar items, list of routes visited, status of each route (ok / blocked / empty / error), whether each route was in that role's sidebar (`in_sidebar=True/False` — a route that loads with `status=ok` but `in_sidebar=False` is *hidden-but-accessible*; flag these as access-control concerns when relevant), and screenshots (including scrolled views and post-click states for routes where we exercised View/Show/Details/Expand affordances)

Focus your analysis on:
1. What works well across the roles.
2. Permission / access-control issues — especially gaps between what a guide promises and what the role actually sees.
3. Data accuracy or UX issues visible in the screenshots.
4. What is missing (features a reviewer would expect; sector or compliance gaps if the brief implies a specific domain).
5. A prioritised P0/P1/P2 fix-list.

Be concrete. Quote specific numbers, route paths, role labels, button names. Do not invent — if you didn't see evidence, say so.

Your response must contain ONLY a JSON object matching this schema exactly:

{
  "executive_summary": "2-3 paragraphs of plain prose",
  "scoreboard": [
    {"item": "short title", "status": "PASS|PARTIAL|FAIL|NOT TESTED", "notes": "one sentence"}
  ],
  "good": ["bullet", "bullet"],
  "p0_findings": [
    {"title": "short", "detail": "what's wrong + where", "evidence": "specific quote/route/role", "fix": "concrete action"}
  ],
  "p1_findings": [...same shape as p0...],
  "p2_findings": [...same shape...],
  "missing": ["bullet describing gap"],
  "roadmap": [
    {"priority": "P0|P1|P2", "theme": "category", "items": ["concrete action", "concrete action"]}
  ],
  "closing": "one paragraph wrap-up"
}

No prose before or after the JSON. No markdown fences."""


def _read_pdf_text(path: Path, limit: int = MAX_DOC_CHARS) -> str:
    try:
        reader = PdfReader(str(path))
        out: list[str] = []
        for page in reader.pages:
            out.append(page.extract_text() or "")
            if sum(len(s) for s in out) > limit:
                break
        return "\n".join(out)[:limit]
    except Exception as e:
        return f"[could not read PDF: {e}]"


def _read_doc_text(path: Path, limit: int = MAX_DOC_CHARS) -> str:
    if path.suffix.lower() == ".pdf":
        return _read_pdf_text(path, limit)
    try:
        return path.read_text(errors="replace")[:limit]
    except Exception as e:
        return f"[could not read document: {e}]"


def _select_screenshots(role_dir: Path, role_result: dict) -> list[Path]:
    """Pick the most informative screenshots, with a budget that depends on
    whether the role has any findings worth examining. Prioritises hidden-
    but-accessible (ok+not-in-sidebar), then blocked/empty/error, then ok."""
    shots_dir = role_dir / "screenshots"
    routes = role_result.get("routes", []) or []
    has_findings = any(
        r.get("status") in ("blocked", "empty", "error")
        or (r.get("status") == "ok" and not r.get("in_sidebar"))
        for r in routes
    )
    budget = SCREENSHOTS_ROLE_WITH_FINDINGS if has_findings else SCREENSHOTS_ROLE_CLEAN

    selected: list[Path] = []
    landing = shots_dir / "00-after-login.png"
    if landing.exists():
        selected.append(landing)

    def _bucket(r: dict) -> str:
        st = r.get("status", "ok")
        if st == "ok" and not r.get("in_sidebar"):
            return "hidden"
        return st

    by_bucket: dict[str, list[Path]] = {
        "hidden": [], "blocked": [], "empty": [], "error": [], "ok": [],
    }
    for r in routes:
        cap = r.get("capture")
        if not cap:
            continue
        bucket = _bucket(r)
        for name in [cap, *r.get("extra_captures", [])]:
            p = shots_dir / f"{name}.png"
            if p.exists():
                by_bucket.setdefault(bucket, []).append(p)

    for bucket in ["hidden", "blocked", "empty", "error", "ok"]:
        for p in by_bucket.get(bucket, []):
            if len(selected) >= budget:
                break
            if p not in selected:
                selected.append(p)
        if len(selected) >= budget:
            break
    return selected


def _slug_for_dir(text: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "page"


def _strip_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```", 2)[1]
        if cleaned.startswith("json"):
            cleaned = cleaned[len("json"):]
        cleaned = cleaned.strip().rstrip("`").strip()
    return cleaned


def _b64_image(path: Path) -> dict:
    """Render a screenshot path as an Anthropic image content block."""
    data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": data},
    }


def build_evidence_blocks(
    target_url: str,
    brief: str,
    test_notes: str,
    doc_paths: list[Path],
    summary: dict,
    job_dir: Path,
) -> list[dict]:
    """Render the evidence bundle as a list of message content blocks
    (interleaved text + image blocks). Caller sets cache_control on the
    last block for prompt caching."""
    blocks: list[dict] = []
    text_parts: list[str] = [f"Target URL: {target_url}"]

    if brief:
        text_parts.append(f"\n## About this application\n{brief}")

    if doc_paths:
        text_parts.append(
            "\n## Supporting documents (treat as ground truth for what each role *should* be able to do):"
        )
        for dp in doc_paths:
            text_parts.append(f"\n=== {dp.name} ===\n{_read_doc_text(dp)}")

    if test_notes:
        text_parts.append(f"\n## What to focus on this run\n{test_notes}")

    text_parts.append("\n## This test run")
    text_parts.append(
        f"Roles captured: {', '.join(r.get('label', '?') for r in summary.get('roles', []))}"
    )
    text_parts.append(
        f"Routes discovered: {', '.join(summary.get('all_routes', [])) or '(none)'}"
    )

    blocks.append({"type": "text", "text": "\n".join(text_parts)})

    for idx, role in enumerate(summary.get("roles", [])):
        label = role.get("label", f"role-{idx}")
        role_dir = job_dir / f"role-{idx:02d}-{_slug_for_dir(label)}"

        role_text: list[str] = []
        role_text.append(f"\n### Role: {label} (username: {role.get('username')})")
        role_text.append(f"Post-login URL: {role.get('post_login_url')}")
        role_text.append(
            f"Sidebar items ({len(role.get('sidebar', []))}): "
            + ", ".join(s["text"].replace("\n", " ") for s in role.get("sidebar", [])[:30])
        )
        role_text.append("Route access results:")
        for r in role.get("routes", []):
            role_text.append(
                f"  - {r.get('route'):30s}  in_sidebar={r.get('in_sidebar')}  status={r.get('status')}"
            )

        if role.get("error"):
            role_text.append(f"[Role {label} error: {role['error']}]")
            blocks.append({"type": "text", "text": "\n".join(role_text)})
            continue

        blocks.append({"type": "text", "text": "\n".join(role_text)})

        shots = _select_screenshots(role_dir, role)
        for shot in shots:
            caption_parts = [f"\n[{label}] screenshot: {shot.name}"]
            txt_path = role_dir / "text" / (shot.stem + ".txt")
            if txt_path.exists():
                try:
                    extracted = txt_path.read_text()[:MAX_TEXT_CHARS_PER_PAGE]
                    caption_parts.append(f"extracted text:\n{extracted}")
                except Exception:
                    pass
            blocks.append({"type": "text", "text": "\n".join(caption_parts)})
            try:
                blocks.append(_b64_image(shot))
            except Exception as e:
                blocks.append({"type": "text", "text": f"[could not load {shot.name}: {e}]"})

    return blocks


def _usage_to_dict(usage) -> dict:
    if usage is None:
        return {}
    if hasattr(usage, "model_dump"):
        return usage.model_dump()
    if isinstance(usage, dict):
        return dict(usage)
    out = {}
    for k in (
        "input_tokens", "output_tokens",
        "cache_creation_input_tokens", "cache_read_input_tokens",
    ):
        if hasattr(usage, k):
            out[k] = getattr(usage, k)
    return out


def _flatten_usage(usage_dict: dict, model: str) -> dict:
    return {
        "input_tokens": usage_dict.get("input_tokens"),
        "output_tokens": usage_dict.get("output_tokens"),
        "cache_creation_input_tokens": usage_dict.get("cache_creation_input_tokens"),
        "cache_read_input_tokens": usage_dict.get("cache_read_input_tokens"),
        "total_cost_usd": pricing.compute_cost_usd(model, usage_dict),
    }


def call_messages(
    *,
    api_key: str,
    model: str,
    system_blocks: list[dict],
    user_blocks: list[dict],
    max_tokens: int = MAX_TOKENS_OUT,
) -> tuple[str, dict]:
    """One synchronous call to Anthropic Messages. Returns (text, flat_usage)."""
    client = Anthropic(api_key=api_key)
    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system_blocks,
        messages=[{"role": "user", "content": user_blocks}],
    )
    parts = []
    for block in resp.content:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    text = "".join(parts).strip()
    usage = _flatten_usage(_usage_to_dict(resp.usage), model)
    return text, usage


def analyse(
    target_url: str,
    brief: str,
    test_notes: str,
    doc_paths: list[Path],
    summary: dict,
    job_dir: Path,
    *,
    api_key: str,
    model: str | None = None,
) -> dict[str, Any]:
    model = model or DEFAULT_MODEL
    system_blocks = [
        {"type": "text", "text": SYSTEM_PROMPT_TEXT, "cache_control": CACHE_CONTROL},
    ]
    evidence_blocks = build_evidence_blocks(
        target_url, brief, test_notes, doc_paths, summary, job_dir,
    )
    if evidence_blocks:
        evidence_blocks[-1] = {**evidence_blocks[-1], "cache_control": CACHE_CONTROL}

    last_err: Exception | None = None
    for attempt in range(2):
        user_blocks = list(evidence_blocks)
        if attempt > 0:
            user_blocks = user_blocks + [{
                "type": "text",
                "text": (
                    "[Reminder: your previous response did not parse as JSON. "
                    "Your reply must contain ONLY the JSON object — no prose, "
                    "no markdown fences.]"
                ),
            }]
        text, usage = call_messages(
            api_key=api_key, model=model,
            system_blocks=system_blocks, user_blocks=user_blocks,
        )
        try:
            findings = json.loads(_strip_fences(text))
            findings["_usage"] = usage
            return findings
        except json.JSONDecodeError as e:
            last_err = e
            continue
    raise RuntimeError(
        f"Claude did not return valid JSON after retry: {last_err}"
    )
