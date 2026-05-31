"""Playwright orchestration: log in as each role, capture sidebar nav,
visit every discovered route, then probe direct-URL access to routes the
role's sidebar hides. Emits progress events to the SQLite event log so
the SSE stream can mirror them to the browser.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any, Optional

from playwright.async_api import Browser, Page, async_playwright

from .. import db, netguard

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
RUNS_DIR = DATA_DIR / "runs"

LOGIN_TIMEOUT_MS = 30_000
PAGE_TIMEOUT_MS = 20_000

# Heuristic selectors — most modern apps use these patterns.
EMAIL_SELECTORS = [
    'input[type="email"]',
    'input[name*="email" i]',
    'input[name*="user" i]',
    'input[autocomplete="username"]',
    'input[type="text"]',
]
PASSWORD_SELECTORS = [
    'input[type="password"]',
    'input[name*="password" i]',
    'input[autocomplete="current-password"]',
]
SUBMIT_SELECTORS = [
    'button[type="submit"]',
    'button:has-text("Sign in")',
    'button:has-text("Sign In")',
    'button:has-text("Log in")',
    'button:has-text("Login")',
    'input[type="submit"]',
]


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "page"


async def _try_fill(page: Page, selectors: list[str], value: str) -> bool:
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            if await loc.count() == 0:
                continue
            await loc.fill(value, timeout=3000)
            return True
        except Exception:
            continue
    return False


async def _try_click(page: Page, selectors: list[str]) -> bool:
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            if await loc.count() == 0:
                continue
            await loc.click(timeout=3000)
            return True
        except Exception:
            continue
    return False


async def _capture(page: Page, run_dir: Path, name: str) -> dict[str, Any]:
    shots = run_dir / "screenshots"
    texts = run_dir / "text"
    shots.mkdir(parents=True, exist_ok=True)
    texts.mkdir(parents=True, exist_ok=True)
    safe = _slug(name)
    png_path = shots / f"{safe}.png"
    txt_path = texts / f"{safe}.txt"
    try:
        await page.screenshot(path=str(png_path), full_page=True, timeout=15000)
    except Exception as e:
        return {"name": safe, "error": f"screenshot failed: {e}"}
    try:
        body_text = await page.evaluate("() => document.body.innerText")
    except Exception:
        body_text = ""
    txt_path.write_text(body_text[:20000])
    return {"name": safe, "png": str(png_path), "text_path": str(txt_path), "len": len(body_text)}


# Read-only verbs we're willing to click. Anything resembling a destructive,
# state-mutating, or navigational action (Delete/Save/Submit/Send/Create/Add/
# Update/Edit/Cancel/Approve/Reject/Pay/Logout/Sign out) is excluded — the
# tester must not take actions inside the app under audit.
SAFE_CLICK_PATTERNS = [
    "View details", "View", "Show details", "Show more", "Show",
    "Details", "Expand", "More", "Preview", "Open",
]
UNSAFE_TEXT_FRAGMENTS = [
    "delete", "remove", "save", "submit", "confirm", "send", "create",
    "add ", "update", "edit", "cancel", "approve", "reject", "pay",
    "sign out", "logout", "log out", "discard", "archive", "publish",
]
MAX_SAFE_CLICKS = 3


async def _explore_page(page: Page, run_dir: Path, base_slug: str) -> list[str]:
    """Capture more evidence than the initial top-of-page shot: scroll to
    bottom for tall pages, then click a few read-only CTAs (View/Show/Open/
    Details/Expand/More/Preview) to surface modal or drawer content. After
    each click, press Escape to dismiss; if the URL changes, go back. Never
    clicks anything matching `UNSAFE_TEXT_FRAGMENTS`."""
    extras: list[str] = []
    start_url = page.url

    # Scroll-to-bottom capture for tall pages.
    try:
        viewport_h = await page.evaluate("() => window.innerHeight")
        doc_h = await page.evaluate("() => document.documentElement.scrollHeight")
        if doc_h and viewport_h and doc_h > viewport_h * 1.4:
            await page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
            await asyncio.sleep(1.0)
            scrolled = await _capture(page, run_dir, f"{base_slug}-scrolled")
            if "error" not in scrolled:
                extras.append(scrolled["name"])
            await page.evaluate("() => window.scrollTo(0, 0)")
            await asyncio.sleep(0.3)
    except Exception:
        pass

    # Safe-verb click pass.
    try:
        candidates = await page.evaluate("""
            (patterns) => {
                const buttons = Array.from(document.querySelectorAll('button, [role=button], a[role=button]'));
                const out = [];
                for (const b of buttons) {
                    const t = (b.innerText || b.textContent || '').trim();
                    if (!t || t.length > 40) continue;
                    const tl = t.toLowerCase();
                    const matches = patterns.some(p => tl === p.toLowerCase() || tl.startsWith(p.toLowerCase() + ' '));
                    if (matches) out.push(t);
                    if (out.length >= 12) break;
                }
                return out;
            }
        """, SAFE_CLICK_PATTERNS)
    except Exception:
        candidates = []

    clicks_done = 0
    seen_texts: set[str] = set()
    for text in candidates:
        if clicks_done >= MAX_SAFE_CLICKS:
            break
        if text in seen_texts:
            continue
        seen_texts.add(text)
        tl = text.lower()
        if any(frag in tl for frag in UNSAFE_TEXT_FRAGMENTS):
            continue
        try:
            loc = page.get_by_role("button", name=text, exact=True).first
            if await loc.count() == 0:
                loc = page.get_by_text(text, exact=True).first
            if await loc.count() == 0:
                continue
            await loc.click(timeout=3000)
            await asyncio.sleep(1.2)
            # If the click navigated, snap and go back to keep the audit on-route.
            if page.url != start_url:
                cap = await _capture(page, run_dir, f"{base_slug}-click-{clicks_done:02d}-{_slug(text)}")
                if "error" not in cap:
                    extras.append(cap["name"])
                try:
                    await page.go_back(wait_until="networkidle", timeout=PAGE_TIMEOUT_MS)
                    await asyncio.sleep(0.8)
                except Exception:
                    break  # can't recover, stop interacting
            else:
                cap = await _capture(page, run_dir, f"{base_slug}-click-{clicks_done:02d}-{_slug(text)}")
                if "error" not in cap:
                    extras.append(cap["name"])
                # Dismiss any modal/drawer the click opened.
                try:
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.4)
                except Exception:
                    pass
            clicks_done += 1
        except Exception:
            continue

    return extras


async def _collect_sidebar(page: Page) -> list[dict[str, str]]:
    try:
        return await page.evaluate("""
            () => {
                const anchors = Array.from(document.querySelectorAll('aside a, nav a, [role=navigation] a'));
                const seen = new Set();
                const out = [];
                for (const a of anchors) {
                    const href = a.getAttribute('href');
                    const text = (a.innerText || '').trim().slice(0, 80);
                    if (!href || !text) continue;
                    if (!href.startsWith('/') || href.startsWith('//')) continue;
                    if (seen.has(href)) continue;
                    seen.add(href);
                    out.push({ text, href });
                }
                return out;
            }
        """)
    except Exception:
        return []


NEXT_SELECTORS = [
    'button:has-text("Next")',
    'button:has-text("Continue")',
    'button:has-text("Sign in with email")',
    'button[type="submit"]',
]


async def _wait_for_sidebar(page: Page, timeout_ms: int = 8000) -> bool:
    """Best-effort wait for the post-login app shell (sidebar/nav) to render."""
    selectors = "aside a, nav a, [role=navigation] a"
    try:
        await page.wait_for_selector(selectors, timeout=timeout_ms, state="visible")
        return True
    except Exception:
        return False


async def _login(page: Page, target_url: str, username: str, password: str) -> str:
    """Log in, handling both single-page (email+password+submit) and stepped
    (email → Next → password → Submit) flows."""
    await page.goto(target_url, wait_until="networkidle", timeout=LOGIN_TIMEOUT_MS)
    await asyncio.sleep(1.5)

    if not await _try_fill(page, EMAIL_SELECTORS, username):
        raise RuntimeError("could not find a username/email input on the login page")

    # Try the single-page form first
    if await _try_fill(page, PASSWORD_SELECTORS, password):
        if not await _try_click(page, SUBMIT_SELECTORS):
            await page.keyboard.press("Enter")
    else:
        # Stepped login: click Next/Continue and wait for the password field
        if not await _try_click(page, NEXT_SELECTORS):
            await page.keyboard.press("Enter")
        try:
            await page.wait_for_selector(
                ", ".join(PASSWORD_SELECTORS),
                state="visible", timeout=10000,
            )
        except Exception:
            raise RuntimeError("password field did not appear after first step")
        if not await _try_fill(page, PASSWORD_SELECTORS, password):
            raise RuntimeError("could not fill password after first step")
        if not await _try_click(page, SUBMIT_SELECTORS):
            await page.keyboard.press("Enter")

    try:
        await page.wait_for_url(lambda url: url != target_url, timeout=LOGIN_TIMEOUT_MS)
    except Exception:
        pass
    await _wait_for_sidebar(page, timeout_ms=10000)
    await asyncio.sleep(2)
    return page.url


def _detect_blocked(body: str) -> bool:
    snippet = (body or "")[:500].lower()
    markers = (
        "access restricted", "access denied", "forbidden", "403",
        "you do not have permission", "not authorized", "unauthorized",
        "404", "page not found", "not found",
    )
    return any(m in snippet for m in markers) and len(body) < 2500


def _is_zeroed(body: str) -> bool:
    """Heuristic: page rendered but data is suspiciously empty (all zeros)."""
    if not body:
        return False
    # Count standalone "0" / "OMR 0" / "$0" tokens
    zeros = len(re.findall(r"\b0\b", body[:3000]))
    nums = len(re.findall(r"\b\d{1,3}(?:[,\.]\d{3})+\b", body[:3000]))
    return zeros > 8 and nums < 2


async def run_role(
    browser: Browser,
    job_id: str,
    role_idx: int,
    role: dict,
    target_url: str,
    all_routes: set[str],
    emit,
) -> dict:
    """Log in as a single role and capture nav + every route in `all_routes`."""
    label = role["label"]
    run_dir = RUNS_DIR / job_id / f"role-{role_idx:02d}-{_slug(label)}"
    run_dir.mkdir(parents=True, exist_ok=True)

    context = await browser.new_context(viewport={"width": 1440, "height": 1100})
    await netguard.install_guard(context)
    page = await context.new_page()
    role_result: dict[str, Any] = {
        "label": label, "username": role["username"], "captures": [],
        "sidebar": [], "routes": [], "error": None,
    }
    try:
        emit("role.login.start", {"label": label})
        final_url = await _login(page, target_url, role["username"], role["password"])
        role_result["post_login_url"] = final_url
        dash_capture = await _capture(page, run_dir, "00-after-login")
        role_result["captures"].append(dash_capture)
        emit("role.login.success", {"label": label, "url": final_url})

        sidebar = await _collect_sidebar(page)
        role_result["sidebar"] = sidebar
        for s in sidebar:
            href = s["href"]
            # Only add app-relative routes (skip /login, anchors)
            if href.startswith("/") and href not in ("/", "/login", "/logout"):
                all_routes.add(href.split("?")[0])
        emit("role.sidebar.captured", {"label": label, "count": len(sidebar)})

        # Visit each route
        for route in sorted(all_routes):
            try:
                dest = _absolute(target_url, route)
                # Re-validate the resolved destination before navigating; a
                # sidebar href could point off-origin or at an internal host.
                await netguard.assert_public_url_async(dest)
                await page.goto(dest, wait_until="networkidle", timeout=PAGE_TIMEOUT_MS)
                await asyncio.sleep(1.5)
                final = page.url
                body = ""
                try:
                    body = await page.evaluate("() => document.body.innerText")
                except Exception:
                    pass
                cap = await _capture(page, run_dir, _slug(route))
                in_sidebar = any(s["href"].rstrip("/") == route.rstrip("/") for s in sidebar)
                status = "ok"
                if _detect_blocked(body):
                    status = "blocked"
                elif _is_zeroed(body):
                    status = "empty"
                # Interaction pass: scroll + safe-CTA clicks for richer evidence.
                # Only on pages that actually rendered something — no point
                # poking a blocked page.
                extra_captures: list[str] = []
                if status in ("ok", "empty"):
                    try:
                        extra_captures = await _explore_page(page, run_dir, _slug(route))
                    except Exception as ex:
                        emit("route.explore.error", {"label": label, "route": route, "error": str(ex)[:200]})
                role_result["routes"].append({
                    "route": route, "final_url": final, "status": status,
                    "in_sidebar": in_sidebar, "len_body": len(body),
                    "capture": cap["name"],
                    "extra_captures": extra_captures,
                })
                emit("route.captured", {"label": label, "route": route, "status": status,
                                        "extras": len(extra_captures)})
            except Exception as e:
                role_result["routes"].append({
                    "route": route, "error": str(e)[:300], "status": "error",
                    "in_sidebar": any(s["href"].rstrip("/") == route.rstrip("/") for s in sidebar),
                })
                emit("route.error", {"label": label, "route": route, "error": str(e)[:200]})
    except Exception as e:
        role_result["error"] = str(e)[:500]
        emit("role.error", {"label": label, "error": str(e)[:300]})
    finally:
        await context.close()

    (run_dir / "role-result.json").write_text(json.dumps(role_result, indent=2))
    return role_result


def _absolute(base: str, route: str) -> str:
    """Resolve a route against the target URL.

    Absolute-path routes (`/dashboard`) resolve against the **origin**
    (scheme://host), not the full target URL — otherwise
    `target_url=https://app.example.com/dashboard` + route `/adjustments`
    would produce `https://app.example.com/dashboard/adjustments` (404 on
    every route). Subpath-mounted apps still work because their sidebar
    hrefs include the subpath verbatim (`/app/adjustments`)."""
    if route.startswith(("http://", "https://")):
        return route
    from urllib.parse import urlsplit
    parts = urlsplit(base)
    if route.startswith("/"):
        return f"{parts.scheme}://{parts.netloc}{route}"
    base_path = parts.path.rstrip("/")
    return f"{parts.scheme}://{parts.netloc}{base_path}/{route}"


async def run_all_roles(job_id: str, target_url: str, roles: list[dict], emit,
                        progress=None) -> dict:
    """Two passes: first discover all sidebar routes across roles, then visit
    every route as every role. This catches hidden-but-accessible routes.

    `progress(pct)` is called as capture work advances so the UI bar moves
    instead of sitting at 5% until capture finishes."""
    job_dir = RUNS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    # Capture phase spans progress 5 → 65. Split: discovery=5→25, per-role=25→65.
    n_roles = max(len(roles), 1)
    def _progress(pct: int) -> None:
        if progress is not None:
            try:
                progress(pct)
            except Exception:
                pass

    discovered_routes: set[str] = set()
    async with async_playwright() as pw:
        # --no-sandbox: Chromium's setuid sandbox can't initialise as an
        # unprivileged container user; the container is the isolation boundary.
        # --disable-dev-shm-usage: avoid crashes from the small default /dev/shm.
        browser = await pw.chromium.launch(
            args=["--no-sandbox", "--disable-dev-shm-usage"]
        )
        try:
            # Pass 1: discover routes from each role's sidebar.
            for idx, role in enumerate(roles):
                ctx = await browser.new_context(viewport={"width": 1440, "height": 1100})
                await netguard.install_guard(ctx)
                page = await ctx.new_page()
                try:
                    emit("discovery.start", {"label": role["label"]})
                    await _login(page, target_url, role["username"], role["password"])
                    # Extra settle time for SPAs that hydrate after first paint.
                    await _wait_for_sidebar(page, timeout_ms=8000)
                    await asyncio.sleep(2)
                    sidebar = await _collect_sidebar(page)
                    for s in sidebar:
                        if s["href"].startswith("/") and s["href"] not in ("/", "/login", "/logout"):
                            discovered_routes.add(s["href"].split("?")[0])
                    emit("discovery.sidebar", {"label": role["label"], "count": len(sidebar)})
                except Exception as e:
                    emit("discovery.error", {"label": role["label"], "error": str(e)[:200]})
                finally:
                    await ctx.close()
                _progress(5 + int(20 * (idx + 1) / n_roles))

            emit("discovery.done", {"routes": sorted(discovered_routes), "count": len(discovered_routes)})
            _progress(25)

            # Pass 2: per-role capture of every discovered route.
            results = []
            for idx, role in enumerate(roles):
                res = await run_role(browser, job_id, idx, role, target_url,
                                     set(discovered_routes), emit)
                results.append(res)
                _progress(25 + int(40 * (idx + 1) / n_roles))
        finally:
            await browser.close()

    summary = {
        "target_url": target_url,
        "roles": results,
        "all_routes": sorted(discovered_routes),
    }
    (job_dir / "capture-summary.json").write_text(json.dumps(summary, indent=2))
    return summary
