"""Applications: reusable test targets with stored credentials + supporting docs.

Create an Application once (URL, brief, role credentials, supporting docs) and
re-run reviews against it with one click. Each run snapshots the Application's
roles + docs into the resulting Job so history stays correct even if the
Application is later edited.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from . import crypto, db, netguard

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
APPS_DIR = DATA_DIR / "applications"
APPS_DIR.mkdir(parents=True, exist_ok=True)

router = APIRouter(prefix="/api/applications", tags=["applications"])

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(text: str, default: str = "app") -> str:
    s = _SLUG_RE.sub("-", text.lower()).strip("-")
    return s[:40] or default


def _new_app_id(name: str) -> str:
    return f"{_slugify(name)}-{secrets.token_hex(4)}"


def _safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- schemas ----------

class RoleIn(BaseModel):
    id: Optional[int] = None
    label: str
    username: str
    password: Optional[str] = None  # None = keep existing on update
    sort_order: int = 0


class RoleOut(BaseModel):
    id: int
    label: str
    username: str
    sort_order: int


class DocOut(BaseModel):
    id: int
    filename: str
    size_bytes: int
    uploaded_at: str


class ApplicationSummary(BaseModel):
    id: str
    name: str
    target_url: str
    brief: Optional[str]
    created_at: str
    updated_at: str
    role_count: int
    doc_count: int
    last_job: Optional[dict] = None


class ApplicationDetail(ApplicationSummary):
    roles: List[RoleOut]
    docs: List[DocOut]


# ---------- helpers ----------

def _row_to_summary(conn, row) -> ApplicationSummary:
    rc = conn.execute(
        "SELECT COUNT(*) AS c FROM application_roles WHERE application_id = ?",
        (row["id"],),
    ).fetchone()["c"]
    dc = conn.execute(
        "SELECT COUNT(*) AS c FROM application_docs WHERE application_id = ?",
        (row["id"],),
    ).fetchone()["c"]
    last = conn.execute(
        """
        SELECT id, status, created_at, finished_at, pdf_path
        FROM jobs WHERE application_id = ?
        ORDER BY created_at DESC LIMIT 1
        """,
        (row["id"],),
    ).fetchone()
    last_job = None
    if last:
        last_job = {
            "id": last["id"], "status": last["status"],
            "created_at": last["created_at"], "finished_at": last["finished_at"],
            "has_pdf": bool(last["pdf_path"]),
        }
    return ApplicationSummary(
        id=row["id"], name=row["name"], target_url=row["target_url"],
        brief=row["brief"], created_at=row["created_at"], updated_at=row["updated_at"],
        role_count=rc, doc_count=dc, last_job=last_job,
    )


def _load_detail(conn, app_id: str) -> ApplicationDetail:
    row = conn.execute(
        "SELECT * FROM applications WHERE id = ?", (app_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="application not found")
    role_rows = conn.execute(
        "SELECT id, label, username, sort_order FROM application_roles "
        "WHERE application_id = ? ORDER BY sort_order, id",
        (app_id,),
    ).fetchall()
    doc_rows = conn.execute(
        "SELECT id, filename, size_bytes, uploaded_at FROM application_docs "
        "WHERE application_id = ? ORDER BY uploaded_at",
        (app_id,),
    ).fetchall()
    summary = _row_to_summary(conn, row)
    return ApplicationDetail(
        **summary.model_dump(),
        roles=[RoleOut(**dict(r)) for r in role_rows],
        docs=[DocOut(**dict(d)) for d in doc_rows],
    )


def _require_app(conn, app_id: str) -> None:
    row = conn.execute(
        "SELECT id FROM applications WHERE id = ?", (app_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="application not found")


# ---------- CRUD ----------

@router.get("", response_model=List[ApplicationSummary])
def list_applications() -> list[ApplicationSummary]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM applications ORDER BY updated_at DESC",
        ).fetchall()
        return [_row_to_summary(conn, r) for r in rows]


@router.get("/{app_id}", response_model=ApplicationDetail)
def get_application(app_id: str) -> ApplicationDetail:
    with db.connect() as conn:
        _require_app(conn, app_id)
        return _load_detail(conn, app_id)


@router.post("", response_model=ApplicationDetail)
async def create_application(
    name: str = Form(...),
    target_url: str = Form(...),
    brief: str = Form(""),
    roles_json: str = Form(...),
    docs: List[UploadFile] = File(default=[]),
):
    if not target_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="target_url must start with http(s)://")
    try:
        netguard.assert_public_url(target_url)
    except netguard.BlockedTargetError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        raw_roles = json.loads(roles_json)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="roles_json must be valid JSON")
    if not isinstance(raw_roles, list) or not raw_roles:
        raise HTTPException(status_code=400, detail="at least one role required")
    if len(raw_roles) > 10:
        raise HTTPException(status_code=400, detail="max 10 roles")

    roles: list[RoleIn] = []
    for entry in raw_roles:
        try:
            roles.append(RoleIn(**entry))
        except Exception:
            raise HTTPException(status_code=400, detail=f"invalid role: {entry}")
        if not roles[-1].password:
            raise HTTPException(status_code=400, detail="every role needs a password on create")

    app_id = _new_app_id(name)
    app_dir = APPS_DIR / app_id
    docs_dir = app_dir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    saved_docs: list[tuple[str, str, int]] = []
    for f in docs:
        if not f.filename:
            continue
        stored = _safe_filename(f.filename)
        out_path = docs_dir / stored
        size = 0
        with out_path.open("wb") as fh:
            while chunk := await f.read(1 << 20):
                fh.write(chunk)
                size += len(chunk)
        saved_docs.append((f.filename, str(out_path), size))

    with db.connect() as conn:
        conn.execute(
            "INSERT INTO applications (id, name, target_url, brief) "
            "VALUES (?, ?, ?, ?)",
            (app_id, name.strip(), target_url.strip(), brief.strip() or None),
        )
        for idx, role in enumerate(roles):
            conn.execute(
                """
                INSERT INTO application_roles
                  (application_id, sort_order, label, username, password_enc)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    app_id, role.sort_order or idx,
                    role.label.strip(), role.username.strip(),
                    crypto.encrypt(role.password or ""),
                ),
            )
        for filename, stored_path, size in saved_docs:
            conn.execute(
                """
                INSERT INTO application_docs
                  (application_id, filename, stored_path, size_bytes)
                VALUES (?, ?, ?, ?)
                """,
                (app_id, filename, stored_path, size),
            )
        return _load_detail(conn, app_id)


@router.patch("/{app_id}", response_model=ApplicationDetail)
async def update_application(
    app_id: str,
    name: Optional[str] = Form(None),
    target_url: Optional[str] = Form(None),
    brief: Optional[str] = Form(None),
    roles_json: Optional[str] = Form(None),
    docs: List[UploadFile] = File(default=[]),
    delete_doc_ids: Optional[str] = Form(None),
):
    with db.connect() as conn:
        _require_app(conn, app_id)

        fields = {}
        if name is not None:
            fields["name"] = name.strip()
        if target_url is not None:
            if not target_url.startswith(("http://", "https://")):
                raise HTTPException(status_code=400, detail="target_url must start with http(s)://")
            try:
                netguard.assert_public_url(target_url)
            except netguard.BlockedTargetError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            fields["target_url"] = target_url.strip()
        if brief is not None:
            fields["brief"] = brief.strip() or None
        if fields:
            cols = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(
                f"UPDATE applications SET {cols}, updated_at = ? WHERE id = ?",
                (*fields.values(), _now_iso(), app_id),
            )

        if roles_json is not None:
            try:
                raw_roles = json.loads(roles_json)
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="roles_json invalid JSON")
            if not isinstance(raw_roles, list) or not raw_roles:
                raise HTTPException(status_code=400, detail="at least one role required")
            if len(raw_roles) > 10:
                raise HTTPException(status_code=400, detail="max 10 roles")

            existing = {r["id"]: dict(r) for r in conn.execute(
                "SELECT * FROM application_roles WHERE application_id = ?", (app_id,),
            ).fetchall()}
            seen_ids: set[int] = set()
            for idx, entry in enumerate(raw_roles):
                role = RoleIn(**entry)
                if role.id and role.id in existing:
                    seen_ids.add(role.id)
                    update_cols = {
                        "label": role.label.strip(),
                        "username": role.username.strip(),
                        "sort_order": role.sort_order or idx,
                    }
                    if role.password:
                        update_cols["password_enc"] = crypto.encrypt(role.password)
                    cols = ", ".join(f"{k} = ?" for k in update_cols)
                    conn.execute(
                        f"UPDATE application_roles SET {cols} WHERE id = ?",
                        (*update_cols.values(), role.id),
                    )
                else:
                    if not role.password:
                        raise HTTPException(status_code=400, detail="new role needs a password")
                    conn.execute(
                        """
                        INSERT INTO application_roles
                          (application_id, sort_order, label, username, password_enc)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            app_id, role.sort_order or idx,
                            role.label.strip(), role.username.strip(),
                            crypto.encrypt(role.password),
                        ),
                    )
            for old_id in existing:
                if old_id not in seen_ids:
                    conn.execute("DELETE FROM application_roles WHERE id = ?", (old_id,))

        if delete_doc_ids:
            try:
                ids = [int(x) for x in delete_doc_ids.split(",") if x.strip()]
            except ValueError:
                raise HTTPException(status_code=400, detail="delete_doc_ids must be comma-separated integers")
            for doc_id in ids:
                row = conn.execute(
                    "SELECT stored_path FROM application_docs WHERE id = ? AND application_id = ?",
                    (doc_id, app_id),
                ).fetchone()
                if row:
                    Path(row["stored_path"]).unlink(missing_ok=True)
                    conn.execute("DELETE FROM application_docs WHERE id = ?", (doc_id,))

        docs_dir = APPS_DIR / app_id / "docs"
        docs_dir.mkdir(parents=True, exist_ok=True)
        for f in docs:
            if not f.filename:
                continue
            stored = _safe_filename(f.filename)
            out_path = docs_dir / stored
            size = 0
            with out_path.open("wb") as fh:
                while chunk := await f.read(1 << 20):
                    fh.write(chunk)
                    size += len(chunk)
            conn.execute(
                "INSERT INTO application_docs (application_id, filename, stored_path, size_bytes) "
                "VALUES (?, ?, ?, ?)",
                (app_id, f.filename, str(out_path), size),
            )

        conn.execute("UPDATE applications SET updated_at = ? WHERE id = ?",
                     (_now_iso(), app_id))
        return _load_detail(conn, app_id)


@router.delete("/{app_id}")
def delete_application(app_id: str):
    with db.connect() as conn:
        _require_app(conn, app_id)
        conn.execute("DELETE FROM applications WHERE id = ?", (app_id,))
    shutil.rmtree(APPS_DIR / app_id, ignore_errors=True)
    return {"ok": True}


@router.get("/{app_id}/jobs")
def list_jobs_for_app(app_id: str):
    with db.connect() as conn:
        _require_app(conn, app_id)
        rows = conn.execute(
            """
            SELECT id, title, status, progress_pct, created_at, finished_at, error, pdf_path, cost_usd
            FROM jobs WHERE application_id = ?
            ORDER BY created_at DESC LIMIT 200
            """,
            (app_id,),
        ).fetchall()
    return [
        {
            "id": r["id"], "title": r["title"], "status": r["status"],
            "progress_pct": r["progress_pct"], "created_at": r["created_at"],
            "finished_at": r["finished_at"], "error": r["error"],
            "has_pdf": bool(r["pdf_path"]),
            "cost_usd": r["cost_usd"],
        }
        for r in rows
    ]


def snapshot_for_job(app_id: str) -> dict:
    """Pull the application's roles (with decrypted passwords) and docs into a
    dict suitable for embedding in a Job. Called from jobs.py at submit time."""
    with db.connect() as conn:
        app = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (app_id,),
        ).fetchone()
        if not app:
            raise HTTPException(status_code=404, detail="application not found")
        roles = conn.execute(
            "SELECT label, username, password_enc, sort_order FROM application_roles "
            "WHERE application_id = ? ORDER BY sort_order, id",
            (app_id,),
        ).fetchall()
        docs = conn.execute(
            "SELECT filename, stored_path FROM application_docs WHERE application_id = ?",
            (app_id,),
        ).fetchall()
    return {
        "name": app["name"],
        "target_url": app["target_url"],
        "brief": app["brief"] or "",
        "roles": [
            {
                "label": r["label"],
                "username": r["username"],
                "password": crypto.decrypt(r["password_enc"]),
            }
            for r in roles
        ],
        "docs": [{"name": d["filename"], "path": d["stored_path"]} for d in docs],
    }
