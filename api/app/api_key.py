"""Per-request Anthropic API key. The frontend stores the key in
localStorage and sends it on every request as `X-Anthropic-API-Key`.
We never persist it server-side except encrypted on the job row that
needs it for background analysis (see jobs.py)."""
from __future__ import annotations

from typing import Optional

from fastapi import Header, HTTPException

HEADER_NAME = "X-Anthropic-API-Key"


def get_api_key(
    x_anthropic_api_key: Optional[str] = Header(default=None, alias=HEADER_NAME),
) -> str:
    key = (x_anthropic_api_key or "").strip()
    if not key:
        raise HTTPException(
            status_code=401,
            detail="missing Anthropic API key — set it in Settings",
        )
    if not key.startswith("sk-ant-"):
        raise HTTPException(
            status_code=400,
            detail="invalid Anthropic API key format (expected sk-ant-...)",
        )
    return key


def optional_api_key(
    x_anthropic_api_key: Optional[str] = Header(default=None, alias=HEADER_NAME),
) -> Optional[str]:
    """For endpoints that work with or without a key (e.g. listing jobs)."""
    key = (x_anthropic_api_key or "").strip()
    return key or None
