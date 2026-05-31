"""Bounded handling of uploaded supporting documents.

Both the job-submit and application CRUD endpoints stream user files straight
to disk. Without limits a caller can exhaust the data volume (a single huge
file, or thousands of small ones). This module enforces three caps — max
number of docs, max per-file size, and max total bytes across the request —
and rejects oversized uploads with 413 instead of writing unbounded.

All three limits are configurable via env vars (see docker-compose.yml).
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List

from fastapi import HTTPException, UploadFile

MAX_DOCS = int(os.environ.get("MAX_UPLOAD_DOCS", "20"))
MAX_FILE_BYTES = int(os.environ.get("MAX_UPLOAD_FILE_MB", "25")) * 1024 * 1024
MAX_TOTAL_BYTES = int(os.environ.get("MAX_UPLOAD_TOTAL_MB", "100")) * 1024 * 1024

_CHUNK = 1 << 20  # 1 MiB


def safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)


def _non_empty(files: List[UploadFile]) -> List[UploadFile]:
    return [f for f in files if f and f.filename]


def check_count(files: List[UploadFile]) -> None:
    """Reject up front if too many documents were attached."""
    n = len(_non_empty(files))
    if n > MAX_DOCS:
        raise HTTPException(
            status_code=400,
            detail=f"too many documents: {n} (max {MAX_DOCS})",
        )


async def save_documents(files: List[UploadFile], dest_dir: Path) -> list[dict]:
    """Stream each uploaded file to `dest_dir`, enforcing per-file and total
    size caps. Returns [{"name", "path", "size"}]. Raises 413 on the first
    file that breaches a limit, removing its partial write so nothing
    half-streamed lingers on disk."""
    check_count(files)
    dest_dir.mkdir(parents=True, exist_ok=True)

    saved: list[dict] = []
    total = 0
    for f in _non_empty(files):
        out_path = dest_dir / safe_filename(f.filename)
        size = 0
        try:
            with out_path.open("wb") as fh:
                while chunk := await f.read(_CHUNK):
                    size += len(chunk)
                    total += len(chunk)
                    if size > MAX_FILE_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=(
                                f"{f.filename!r} exceeds the per-file limit "
                                f"({MAX_FILE_BYTES // (1024 * 1024)} MB)"
                            ),
                        )
                    if total > MAX_TOTAL_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=(
                                "uploaded documents exceed the total request "
                                f"limit ({MAX_TOTAL_BYTES // (1024 * 1024)} MB)"
                            ),
                        )
                    fh.write(chunk)
        except HTTPException:
            out_path.unlink(missing_ok=True)
            raise
        saved.append({"name": f.filename, "path": str(out_path), "size": size})
    return saved
