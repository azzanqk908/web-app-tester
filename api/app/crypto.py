"""Symmetric encryption for sensitive fields at rest.

Key derived deterministically from SESSION_SECRET so the same key recovers
data after container restarts (which is the whole point — Fernet generated
fresh would invalidate every stored credential).
"""
from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet


def _derive_key() -> bytes:
    secret = os.environ.get("SESSION_SECRET")
    if not secret:
        raise RuntimeError("SESSION_SECRET must be set for credential encryption")
    # 32-byte SHA-256 of the secret, urlsafe base64-encoded for Fernet.
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


_fernet: Fernet | None = None


def _f() -> Fernet:
    global _fernet
    if _fernet is None:
        _fernet = Fernet(_derive_key())
    return _fernet


def encrypt(plain: str) -> str:
    return _f().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    return _f().decrypt(token.encode("ascii")).decode("utf-8")
