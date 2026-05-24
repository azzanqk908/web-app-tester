"""SQLite schema and connection helpers.

This is a single-tenant self-hosted tool — there is no user table. Anyone
who can reach the deployment can see all jobs + applications. If you want
auth, put the deployment behind your own (Cloudflare Access, Tailscale,
nginx basic auth, etc.)."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "db.sqlite"

_lock = threading.Lock()


SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    id           TEXT    PRIMARY KEY,
    name         TEXT    NOT NULL,
    target_url   TEXT    NOT NULL,
    brief        TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS application_roles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id  TEXT    NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    sort_order      INTEGER NOT NULL DEFAULT 0,
    label           TEXT    NOT NULL,
    username        TEXT    NOT NULL,
    password_enc    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS application_docs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id  TEXT    NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    filename        TEXT    NOT NULL,
    stored_path     TEXT    NOT NULL,
    size_bytes      INTEGER NOT NULL DEFAULT 0,
    uploaded_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS jobs (
    id              TEXT    PRIMARY KEY,
    application_id  TEXT    REFERENCES applications(id) ON DELETE SET NULL,
    title           TEXT    NOT NULL,
    target_url      TEXT    NOT NULL,
    brief           TEXT,
    test_notes      TEXT,
    roles_json      TEXT    NOT NULL,
    docs_json       TEXT    NOT NULL DEFAULT '[]',
    status          TEXT    NOT NULL DEFAULT 'queued',
    error           TEXT,
    progress_pct    INTEGER NOT NULL DEFAULT 0,
    pdf_path        TEXT,
    cost_usd        REAL,
    -- API key encrypted at rest with SESSION_SECRET; nulled out when
    -- the job finishes so it isn't lingering on disk forever.
    api_key_enc     TEXT,
    model           TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    started_at      TEXT,
    finished_at     TEXT
);

CREATE TABLE IF NOT EXISTS job_chat_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      TEXT    NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    role        TEXT    NOT NULL,
    content     TEXT    NOT NULL,
    cost_usd    REAL,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_chat_job ON job_chat_messages(job_id, id);

CREATE TABLE IF NOT EXISTS job_events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id    TEXT    NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    ts        TEXT    NOT NULL DEFAULT (datetime('now')),
    kind      TEXT    NOT NULL,
    payload   TEXT    NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_job_events_job ON job_events(job_id, id);
CREATE INDEX IF NOT EXISTS idx_jobs_created   ON jobs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_app       ON jobs(application_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_app_updated    ON applications(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_app_roles_app  ON application_roles(application_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_app_docs_app   ON application_docs(application_id);
"""


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
    finally:
        conn.close()


def insert_event(job_id: str, kind: str, payload: dict | None = None) -> int:
    with _lock, connect() as conn:
        cur = conn.execute(
            "INSERT INTO job_events (job_id, kind, payload) VALUES (?, ?, ?)",
            (job_id, kind, json.dumps(payload or {})),
        )
        return cur.lastrowid


def update_job(job_id: str, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _lock, connect() as conn:
        conn.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*fields.values(), job_id))
