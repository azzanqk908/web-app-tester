"""Optional shared-secret access control for the whole API surface.

The Anthropic API key header (`X-Anthropic-API-Key`) gates the LLM endpoints,
but it only proves the caller *has some* `sk-ant-…` string — it is not an
identity check, and several read endpoints (list/get jobs, events, stream,
PDF, screenshots) had no gate at all. That left every job, report and
screenshot readable by anyone who could reach the deployment.

This module adds one consistent gate applied to every route. Set
`ACCESS_TOKEN` to a long random string and the API requires it on every
request, supplied either as the `X-Access-Token` header (used by the SPA's
fetch calls) or an `access_token` query parameter (needed for direct browser
navigations — PDF download links and the screenshot/stream URLs — which
cannot carry custom headers).

If `ACCESS_TOKEN` is unset the gate is a no-op, preserving the documented
"put it behind your own proxy (Cloudflare Access / Tailscale / nginx)"
deployment model — but a warning is logged so the operator knows the API is
open.
"""
from __future__ import annotations

import logging
import os
import secrets
from typing import Optional

from fastapi import Header, HTTPException, Query

logger = logging.getLogger("uvicorn.error")

HEADER_NAME = "X-Access-Token"

_warned = False


def _configured_token() -> str:
    return (os.environ.get("ACCESS_TOKEN") or "").strip()


def require_access(
    x_access_token: Optional[str] = Header(default=None, alias=HEADER_NAME),
    access_token: Optional[str] = Query(default=None),
) -> None:
    """FastAPI dependency: enforce the shared access token when one is set."""
    expected = _configured_token()
    if not expected:
        global _warned
        if not _warned:
            logger.warning(
                "ACCESS_TOKEN is not set — the API is unauthenticated. Set it "
                "in .env to require a token, or keep the deployment behind your "
                "own access proxy."
            )
            _warned = True
        return

    supplied = (x_access_token or access_token or "").strip()
    if not supplied:
        raise HTTPException(
            status_code=401,
            detail="missing access token",
            headers={"WWW-Authenticate": HEADER_NAME},
        )
    if not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=403, detail="invalid access token")
