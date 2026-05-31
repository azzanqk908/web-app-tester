"""Path-traversal regression tests for the screenshot endpoint.

A crafted job_id or name must not be able to read files outside RUNS_DIR.
Run with: cd api && pytest
"""
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("SESSION_SECRET", "x" * 64)

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import jobs  # noqa: E402


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(jobs.router)
    return app


def test_secret_file_outside_runs_is_unreachable(tmp_path):
    # Plant a secret next to RUNS_DIR and a real screenshot inside it.
    runs = jobs.RUNS_DIR
    (runs.parent / "secret.txt").write_text("top-secret")
    shot_dir = runs / "job-1" / "screenshots"
    shot_dir.mkdir(parents=True, exist_ok=True)
    (shot_dir / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    client = TestClient(_client())

    # A legit screenshot is served.
    assert client.get("/api/jobs/job-1/screenshots/a.png").status_code == 200

    # `name` traversal is rejected (existing guard).
    assert client.get("/api/jobs/job-1/screenshots/..%2F..%2Fsecret.txt").status_code in (400, 404)

    # A crafted job_id segment ("..") must not let the resolved path escape
    # RUNS_DIR to reach ../secret.txt.
    r = client.get("/api/jobs/../screenshots/secret.txt")
    assert r.status_code in (400, 404)
    assert "top-secret" not in r.text


def test_resolve_containment_unit(tmp_path, monkeypatch):
    # Direct unit check on the handler's containment logic.
    monkeypatch.setattr(jobs, "RUNS_DIR", tmp_path)
    (tmp_path.parent / "evil.png").write_bytes(b"x")
    # job_id ".." escapes one level; name has no slash/.. so passes the first
    # guard but must be caught by the resolve()+is_relative_to() check.
    try:
        jobs.get_screenshot("..", "evil.png")
        raised = None
    except HTTPException as e:
        raised = e.status_code
    assert raised == 400
