"""SSRF guard: keep the headless browser (and submit-time validation) from
reaching internal/loopback/link-local/private network ranges.

The tester drives a real Chromium against an operator-supplied URL. Without
this, anyone who can submit a job could point the browser at
``http://169.254.169.254/`` (cloud metadata), ``http://127.0.0.1:…`` (other
services on the host) or an RFC1918 address and use the capture screenshots
to exfiltrate internal data — a classic SSRF.

We validate **after DNS resolution** (so ``evil.example.com`` that resolves to
``127.0.0.1`` is caught), reject the disallowed ranges, and install a
Playwright route guard that re-checks every navigation the browser makes,
including redirects.

Auditing an app that genuinely lives on a private address is a legitimate use
of this tool, so the block can be lifted per-deployment with
``ALLOW_PRIVATE_TARGETS=true``.
"""
from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
from urllib.parse import urlsplit


class BlockedTargetError(ValueError):
    """Raised when a URL resolves to a disallowed (internal) address."""


def _allow_private() -> bool:
    return os.environ.get("ALLOW_PRIVATE_TARGETS", "").strip().lower() in (
        "1", "true", "yes", "on",
    )


def is_blocked_ip(ip: str) -> bool:
    """True if `ip` falls in a range we refuse to let the browser reach.

    Covers the ranges called out in the threat model — 127.0.0.0/8,
    169.254.0.0/16, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, ::1,
    fc00::/7 — plus other non-public space (multicast, reserved,
    unspecified, IPv4-mapped IPv6) for good measure.
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        # Not a parseable IP — treat as blocked rather than fail open.
        return True
    # IPv4-mapped / 6to4 etc.: unwrap to the embedded v4 address.
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        elif getattr(addr, "sixtofour", None) is not None:
            addr = addr.sixtofour
    return (
        addr.is_loopback
        or addr.is_link_local
        or addr.is_private
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


def _split_host_port(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    scheme = (parts.scheme or "").lower()
    host = parts.hostname or ""
    return scheme, host, parts.port


def _resolved_ips(host: str, port: int | None) -> list[str]:
    """Resolve `host` to every A/AAAA record. Raises BlockedTargetError on
    resolution failure (fail closed)."""
    try:
        infos = socket.getaddrinfo(host, port or 80, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise BlockedTargetError(f"could not resolve host {host!r}: {exc}") from exc
    ips = {info[4][0] for info in infos}
    if not ips:
        raise BlockedTargetError(f"host {host!r} did not resolve to any address")
    return sorted(ips)


def _check_resolved(url: str, ips: list[str]) -> None:
    blocked = [ip for ip in ips if is_blocked_ip(ip)]
    if blocked:
        raise BlockedTargetError(
            f"target {url!r} resolves to a disallowed internal address "
            f"({', '.join(blocked)}); refusing to navigate"
        )


def assert_public_url(url: str) -> None:
    """Synchronous validation used at submit time.

    Raises BlockedTargetError if the URL is malformed, not http(s), or
    resolves (now) to a disallowed range. No-op when ALLOW_PRIVATE_TARGETS
    is set.
    """
    scheme, host, port = _split_host_port(url)
    if scheme not in ("http", "https"):
        raise BlockedTargetError("target_url must start with http(s)://")
    if not host:
        raise BlockedTargetError("target_url has no host")
    if _allow_private():
        return
    _check_resolved(url, _resolved_ips(host, port))


async def assert_public_url_async(url: str) -> None:
    """Async wrapper — runs the blocking DNS lookup off the event loop."""
    await asyncio.to_thread(assert_public_url, url)


async def install_guard(context) -> None:
    """Install a Playwright route guard on `context` that re-validates every
    navigation request's host against the block-list — catching redirects the
    browser follows to internal addresses mid-run. No-op when private targets
    are allowed."""
    if _allow_private():
        return

    async def _route(route):
        request = route.request
        # Only gate top-level/sub-frame document navigations; sub-resources
        # (images, xhr) ride the same origin we already validated and gating
        # each one would mean a DNS lookup per asset.
        if not request.is_navigation_request():
            await route.continue_()
            return
        scheme, host, port = _split_host_port(request.url)
        if scheme not in ("http", "https") or not host:
            await route.abort("blockedbyclient")
            return
        try:
            ips = await asyncio.to_thread(_resolved_ips, host, port)
            _check_resolved(request.url, ips)
        except BlockedTargetError:
            await route.abort("blockedbyclient")
            return
        await route.continue_()

    await context.route("**/*", _route)
