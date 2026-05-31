"""Symmetric encryption for sensitive fields at rest (role passwords + the
per-job Anthropic API key).

The key is derived deterministically from SESSION_SECRET so the same key
recovers data across container restarts (Fernet generated fresh would
invalidate every stored credential).

Key derivation uses **scrypt** (a memory-hard KDF) rather than a single SHA-256
round, so an attacker who exfiltrates the ciphertext can't cheaply brute-force
SESSION_SECRET. To avoid invalidating data written under the old single-round
SHA-256 scheme, we wrap both keys in a MultiFernet: new writes use the scrypt
key (primary), and old tokens still decrypt via the legacy key (secondary).
Any value re-encrypted later (e.g. a role password updated in the UI) is
transparently upgraded to the new scheme — no manual migration or password
re-entry required.

SESSION_SECRET is the key to everything stored here; keep it OFF the data
volume (set it via the environment / .env, never written into ./data).
"""
from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, MultiFernet
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

# Fixed application salt. Per-deployment uniqueness comes from SESSION_SECRET
# being unique; the salt only needs to be stable so derivation is reproducible
# across restarts. Bump the suffix if the scheme ever changes.
_SCRYPT_SALT = b"web-app-tester:scrypt:v1"
# Work factors: ~32 MiB, well within a container and a one-time cost at startup.
_SCRYPT_N = 2 ** 15
_SCRYPT_R = 8
_SCRYPT_P = 1


def _secret() -> bytes:
    secret = os.environ.get("SESSION_SECRET")
    if not secret:
        raise RuntimeError("SESSION_SECRET must be set for credential encryption")
    return secret.encode("utf-8")


def _scrypt_key() -> bytes:
    """Primary key — memory-hard scrypt derivation."""
    kdf = Scrypt(salt=_SCRYPT_SALT, length=32, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P)
    digest = kdf.derive(_secret())
    return base64.urlsafe_b64encode(digest)


def _legacy_key() -> bytes:
    """Old single-round SHA-256 key — kept only so pre-existing ciphertext
    still decrypts."""
    digest = hashlib.sha256(_secret()).digest()
    return base64.urlsafe_b64encode(digest)


_mf: MultiFernet | None = None


def _f() -> MultiFernet:
    global _mf
    if _mf is None:
        # First key encrypts; all keys are tried on decrypt.
        _mf = MultiFernet([Fernet(_scrypt_key()), Fernet(_legacy_key())])
    return _mf


def encrypt(plain: str) -> str:
    return _f().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    return _f().decrypt(token.encode("ascii")).decode("utf-8")
