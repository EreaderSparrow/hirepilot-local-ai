"""Compliant Human-in-the-Loop & Persistent-Session Assisted Application Engine.

Strictly adheres to HirePilot Local AI compliance principles:
1. Visible browser execution ONLY (headless=False), using a persistent Chromium user profile
   at DATA_DIR / "browser_profile" guarded by an asyncio.Lock so user portal logins persist
   locally off-Git across runs without profile lock collisions.
2. Pre-fills standard candidate form fields, <select> dropdowns, screening radios, and
   <input type="file"> attachments.
3. Passively detects login walls, 2FA/OTP/email verification-code prompts, and CAPTCHA /
   anti-bot widgets (recaptcha, hcaptcha, cf-turnstile, captcha, "verify you are human")
   WITHOUT ever interacting with, solving, fetching OTPs for, or bypassing them.
4. In manual Assisted Apply (launch_assisted_session), ALWAYS pauses for human review
   (status="awaiting_human_verification") and never clicks final Submit automatically.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException
import httpx
from sqlalchemy.orm import Session

import backend.app.database as _db_module
from ai_engine.pdf_generator import render_cv_pdf, render_intro_letter_pdf
from ai_engine.tailor_service import tailor_job_application
from backend.app.models import ApplicationRecord, JobPosting, ProfileDocument, UserProfile

# Optional override for isolated unit tests
BROWSER_PROFILE_DIR: Path | None = None
NATIVE_CHROME_CDP_PORT: int = 9224
NATIVE_CHROME_CDP_URL: str = f"http://127.0.0.1:{NATIVE_CHROME_CDP_PORT}"

# Track portals for which the user initiated a sign-in flow in this session
_SIGNIN_INITIATED_PORTALS: set[str] = set()

# Guard persistent browser context creation/navigation across concurrent requests
_BROWSER_LOCK = asyncio.Lock()

# Shared persistent browser session state + legacy session list for backwards compatibility
_PERSISTENT_SESSION: dict[str, Any] = {
    "playwright": None,
    "browser": None,
    "context": None,
}
_ACTIVE_SESSIONS: list[dict[str, Any]] = []

SUPPORTED_PORTALS: list[dict[str, str]] = [
    {"id": "linkedin", "name": "LinkedIn", "login_url": "https://www.linkedin.com/login"},
    {"id": "indeed", "name": "Indeed", "login_url": "https://secure.indeed.com/auth"},
    {"id": "workday", "name": "Workday", "login_url": "https://www.myworkday.com"},
    {"id": "greenhouse", "name": "Greenhouse", "login_url": "https://my.greenhouse.io/users/sign_in"},
    {"id": "lever", "name": "Lever", "login_url": "https://hire.lever.co"},
    {"id": "ashby", "name": "Ashby", "login_url": "https://app.ashbyhq.com"},
]

_VERIFICATION_SELECTORS: tuple[str, ...] = (
    'iframe[src*="recaptcha" i]',
    'iframe[src*="hcaptcha" i]',
    'iframe[src*="turnstile" i]',
    'iframe[src*="challenges.cloudflare.com" i]',
    ".g-recaptcha",
    ".h-captcha",
    ".cf-turnstile",
    '[id*="captcha" i]',
    '[class*="captcha" i]',
)

_OTP_VERIFICATION_SELECTORS: tuple[str, ...] = (
    'input[autocomplete="one-time-code"]',
    'input[name*="otp" i]',
    'input[id*="otp" i]',
    'input[name*="verification" i]',
    'input[id*="verification_code" i]',
    'input[name*="security_code" i]',
    'input[id*="security_code" i]',
    'input[placeholder*="verification code" i]',
    'input[aria-label*="verification code" i]',
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _get_data_dir(create: bool = True) -> Path:
    path = Path(getattr(_db_module, "DATA_DIR"))
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def _get_generated_dir() -> Path:
    path = Path(getattr(_db_module, "GENERATED_DIR"))
    path.mkdir(parents=True, exist_ok=True)
    return path


_BROWSER_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "brave",
        "name": "Brave",
        "subtitle": "Your regular Brave profile (shields, clean job email & saved logins)",
        "kind": "external",
        "supports_autopilot_sync": False,
    },
    {
        "id": "firefox",
        "name": "Mozilla Firefox",
        "subtitle": "Your regular Firefox profile",
        "kind": "external",
        "supports_autopilot_sync": False,
    },
    {
        "id": "chrome",
        "name": "Google Chrome",
        "subtitle": "Your regular Chrome profile",
        "kind": "external",
        "supports_autopilot_sync": False,
    },
    {
        "id": "edge",
        "name": "Microsoft Edge",
        "subtitle": "Your regular Edge profile",
        "kind": "external",
        "supports_autopilot_sync": False,
    },
)


def _find_browser_executable(browser_id: str) -> str | None:
    """Detect the installed desktop executable path for a supported browser ID."""
    bid = (browser_id or "").strip().lower()
    if bid == "brave_isolated":
        bid = "brave"

    candidates: list[str] = []
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        win_map: dict[str, list[str]] = {
            "brave": [
                os.path.join(pf, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
                os.path.join(pf86, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
                os.path.join(local, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            ],
            "firefox": [
                os.path.join(pf, "Mozilla Firefox", "firefox.exe"),
                os.path.join(pf86, "Mozilla Firefox", "firefox.exe"),
                os.path.join(local, "Mozilla Firefox", "firefox.exe"),
            ],
            "chrome": [
                os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
            ],
            "edge": [
                os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
            ],
        }
        candidates.extend(win_map.get(bid, []))
        which_names = {"brave": ["brave"], "firefox": ["firefox"], "chrome": ["chrome"], "edge": ["msedge"]}
        for name in which_names.get(bid, []):
            found = shutil.which(name)
            if found:
                candidates.append(found)
    elif sys.platform == "darwin":
        mac_map: dict[str, list[str]] = {
            "brave": ["/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"],
            "firefox": ["/Applications/Firefox.app/Contents/MacOS/firefox"],
            "chrome": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
            "edge": ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"],
        }
        candidates.extend(mac_map.get(bid, []))
    else:
        linux_which: dict[str, list[str]] = {
            "brave": ["brave-browser", "brave"],
            "firefox": ["firefox"],
            "chrome": ["google-chrome", "chromium", "chromium-browser"],
            "edge": ["microsoft-edge", "microsoft-edge-stable"],
        }
        for name in linux_which.get(bid, []):
            found = shutil.which(name)
            if found:
                candidates.append(found)

    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate))
    return None


def detect_installed_browsers() -> list[dict[str, Any]]:
    """Return available browsers on this machine (regular profiles + isolated HirePilot options)."""
    browsers: list[dict[str, Any]] = []
    brave_exe: str | None = None

    for spec in _BROWSER_SPECS:
        exe = _find_browser_executable(spec["id"])
        if exe:
            if spec["id"] == "brave":
                brave_exe = exe
            browsers.append(
                {
                    "id": spec["id"],
                    "name": spec["name"],
                    "subtitle": spec["subtitle"],
                    "kind": spec["kind"],
                    "supports_autopilot_sync": spec["supports_autopilot_sync"],
                    "executable": exe,
                    "available": True,
                }
            )
            if spec["id"] == "brave":
                browsers.append(
                    {
                        "id": "brave_isolated",
                        "name": "Brave (HirePilot Isolated Profile)",
                        "subtitle": "Separate HirePilot Brave profile with local cookie auto-sync",
                        "kind": "cdp",
                        "supports_autopilot_sync": True,
                        "executable": brave_exe,
                        "available": True,
                    }
                )

    browsers.append(
        {
            "id": "playwright",
            "name": "HirePilot Built-In Chromium",
            "subtitle": "Isolated Playwright persistent profile (Autopilot & cookie sync)",
            "kind": "playwright",
            "supports_autopilot_sync": True,
            "executable": None,
            "available": True,
        }
    )
    return browsers


def _get_browser_config_path(create_dir: bool = True) -> Path:
    return _get_data_dir(create=create_dir) / "browser_config.json"


def load_browser_config() -> dict[str, Any]:
    """Load persisted browser picker preferences from DATA_DIR / 'browser_config.json'."""
    browsers = detect_installed_browsers()
    valid_ids = {b["id"] for b in browsers}
    fallback_default = "brave" if "brave" in valid_ids else (browsers[0]["id"] if browsers else "playwright")
    cfg: dict[str, Any] = {
        "ask_every_time": True,
        "default_browser": fallback_default,
    }
    path = _get_browser_config_path(create_dir=False)
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if "ask_every_time" in raw:
                    cfg["ask_every_time"] = bool(raw["ask_every_time"])
                if raw.get("default_browser") and str(raw["default_browser"]) in valid_ids:
                    cfg["default_browser"] = str(raw["default_browser"])
        except Exception:
            pass
    return cfg


def get_browsers_payload() -> dict[str, Any]:
    """Return detected browsers alongside persisted browser-picker settings."""
    browsers = detect_installed_browsers()
    cfg = load_browser_config()
    return {
        "browsers": browsers,
        "ask_every_time": cfg["ask_every_time"],
        "default_browser": cfg["default_browser"],
    }


def save_browser_config(updates: dict[str, Any]) -> dict[str, Any]:
    """Persist updated browser-picker preferences and return the full browsers payload."""
    browsers = detect_installed_browsers()
    valid_ids = {b["id"] for b in browsers}
    cfg = load_browser_config()
    if "ask_every_time" in updates and updates["ask_every_time"] is not None:
        cfg["ask_every_time"] = bool(updates["ask_every_time"])
    if "default_browser" in updates and updates["default_browser"]:
        candidate = str(updates["default_browser"]).strip().lower()
        if candidate not in valid_ids:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported or unavailable browser_id '{candidate}'. Available: {', '.join(sorted(valid_ids))}",
            )
        cfg["default_browser"] = candidate
    path = _get_browser_config_path(create_dir=True)
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return {
        "browsers": browsers,
        "ask_every_time": cfg["ask_every_time"],
        "default_browser": cfg["default_browser"],
    }


def _launch_external_browser_url(executable: str, target_url: str) -> None:
    """Open an http(s) URL directly in the user's installed desktop browser (regular profile)."""
    if not target_url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Only http(s) URLs can be opened.")
    subprocess.Popen(
        [executable, target_url],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


async def _open_url_in_isolated_chromium(
    executable: str,
    profile_subdir: str,
    target_url: str,
) -> None:
    """Launch or reuse an isolated Chromium/Brave instance with remote debugging enabled."""
    if _is_native_chrome_cdp_alive():
        httpx.put(
            f"{NATIVE_CHROME_CDP_URL}/json/new?{quote(target_url, safe=':/?&=%+-_.~')}",
            timeout=2.0,
        )
        return
    profile_dir = _get_data_dir(create=True) / profile_subdir
    profile_dir.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(
        [
            executable,
            f"--user-data-dir={profile_dir}",
            f"--remote-debugging-port={NATIVE_CHROME_CDP_PORT}",
            "--no-first-run",
            "--no-default-browser-check",
            target_url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(20):
        if _is_native_chrome_cdp_alive():
            break
        await asyncio.sleep(0.25)


async def open_external_url(
    url: str,
    browser_id: str | None = None,
    portal_id: str | None = None,
) -> dict[str, Any]:
    """Open any http(s) URL (job posting, sign-up, or portal) in the chosen local browser."""
    target_url = (url or "").strip()
    if not target_url or not target_url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Provide a valid http(s) 'url'.")

    browsers = detect_installed_browsers()
    by_id = {b["id"]: b for b in browsers}
    chosen_id = (browser_id or "").strip().lower() or load_browser_config()["default_browser"]
    if chosen_id not in by_id:
        raise HTTPException(
            status_code=400,
            detail=f"Browser '{chosen_id}' is not installed/available on this machine.",
        )

    chosen = by_id[chosen_id]
    if portal_id:
        _SIGNIN_INITIATED_PORTALS.add(portal_id.strip().lower())

    if chosen_id == "playwright":
        res = await open_portal_login_session(url=target_url, portal_id=portal_id, browser_id="playwright")
        return {
            **res,
            "browser_id": chosen["id"],
            "browser_name": chosen["name"],
        }

    if chosen_id == "brave_isolated":
        exe = str(chosen["executable"])
        await _open_url_in_isolated_chromium(exe, "brave_profile", target_url)
        return {
            "status": "opened",
            "opened": True,
            "browser_id": chosen["id"],
            "browser_name": chosen["name"],
            "url": target_url,
            "target_url": target_url,
            "message": f"Opened in {chosen['name']} (isolated HirePilot profile).",
        }

    exe = str(chosen["executable"])
    _launch_external_browser_url(exe, target_url)
    return {
        "status": "opened",
        "opened": True,
        "browser_id": chosen["id"],
        "browser_name": chosen["name"],
        "url": target_url,
        "target_url": target_url,
        "message": (
            f"Opened in {chosen['name']} (your regular profile — uses your existing logins, shields & extensions)."
        ),
    }


def _should_use_native_chrome() -> bool:
    """Use genuine installed macOS Google Chrome in live runs; keep Playwright mocks in unit tests."""
    if BROWSER_PROFILE_DIR is not None or "PYTEST_CURRENT_TEST" in os.environ:
        return False
    pw_mod = sys.modules.get("playwright.async_api")
    if pw_mod is not None and not hasattr(pw_mod, "__file__"):
        return False
    if sys.platform == "darwin" and Path("/Applications/Google Chrome.app").exists():
        return True
    return False


def get_browser_profile_dir(create: bool = False) -> Path:
    """Resolve persistent browser profile directory (chrome_profile for native Chrome, browser_profile for tests)."""
    if BROWSER_PROFILE_DIR is not None:
        target = Path(BROWSER_PROFILE_DIR)
    elif _should_use_native_chrome():
        target = _get_data_dir(create=create) / "chrome_profile"
    else:
        target = _get_data_dir(create=create) / "browser_profile"
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return target


def _get_verified_portals_path(create_dir: bool = False) -> Path:
    return get_browser_profile_dir(create=create_dir) / "portal_auth_verified.json"


def _load_verified_portals() -> dict[str, bool]:
    path = _get_verified_portals_path(create_dir=False)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): bool(v) for k, v in data.items()}
        except Exception:
            pass
    return {}


def _save_verified_portal(portal_id: str, is_authed: bool) -> None:
    try:
        current = _load_verified_portals()
        if is_authed:
            current[portal_id] = True
        else:
            current.pop(portal_id, None)
        path = _get_verified_portals_path(create_dir=True)
        path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    except Exception:
        pass


def _is_native_chrome_cdp_alive() -> bool:
    try:
        r = httpx.get(f"{NATIVE_CHROME_CDP_URL}/json/version", timeout=0.45)
        return r.status_code == 200
    except Exception:
        return False


def _list_native_chrome_tabs() -> list[dict[str, Any]]:
    try:
        r = httpx.get(f"{NATIVE_CHROME_CDP_URL}/json/list", timeout=0.5)
        if r.status_code == 200 and isinstance(r.json(), list):
            return [t for t in r.json() if isinstance(t, dict) and t.get("type") == "page"]
    except Exception:
        pass
    return []


async def _ensure_native_chrome_running(initial_url: str = "about:blank") -> bool:
    """Launch genuine macOS Google Chrome via LaunchServices (`open -na`) if not already open."""
    if _is_native_chrome_cdp_alive():
        return True

    profile_dir = get_browser_profile_dir(create=True)
    subprocess.run(
        [
            "open",
            "-na",
            "Google Chrome",
            "--args",
            f"--user-data-dir={profile_dir}",
            f"--remote-debugging-port={NATIVE_CHROME_CDP_PORT}",
            "--no-first-run",
            "--no-default-browser-check",
            initial_url,
        ],
        check=True,
    )
    for _ in range(30):
        if _is_native_chrome_cdp_alive():
            return True
        await asyncio.sleep(0.25)
    return _is_native_chrome_cdp_alive()


async def _read_live_cdp_cookie_pairs() -> set[tuple[str, str]]:
    """Read (domain, cookie_name) pairs in-memory via CDP Storage.getCookies without exposing values."""
    pairs: set[tuple[str, str]] = set()
    try:
        ver_resp = httpx.get(f"{NATIVE_CHROME_CDP_URL}/json/version", timeout=0.5)
        if ver_resp.status_code != 200:
            return pairs
        ws_url = str(ver_resp.json().get("webSocketDebuggerUrl") or "").strip()
        if not ws_url:
            return pairs
        import websockets

        async with websockets.connect(ws_url, open_timeout=1.0, close_timeout=0.5) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Storage.getCookies"}))
            raw_msg = await asyncio.wait_for(ws.recv(), timeout=1.2)
            payload = json.loads(raw_msg)
            cookies = (payload.get("result") or {}).get("cookies") or []
            for c in cookies:
                if isinstance(c, dict):
                    dom = str(c.get("domain") or "").lower()
                    name = str(c.get("name") or "")
                    if dom and name:
                        pairs.add((dom, name))
    except Exception:
        pass
    return pairs


def _read_sqlite_cookie_pairs(profile_dir: Path) -> set[tuple[str, str]]:
    """Read persisted (host_key, name) pairs from Default/Cookies SQLite (values never read)."""
    pairs: set[tuple[str, str]] = set()
    db_path = profile_dir / "Default" / "Cookies"
    if not db_path.exists():
        return pairs
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.5)
        try:
            rows = conn.execute("SELECT lower(host_key), name FROM cookies").fetchall()
            for host, name in rows:
                if host and name:
                    pairs.add((str(host), str(name)))
        finally:
            conn.close()
    except Exception:
        pass
    return pairs


def _evaluate_portal_auth_states(
    cookie_pairs: set[tuple[str, str]],
    active_urls: list[str],
) -> dict[str, dict[str, Any]]:
    """Determine live connected / signing_in / disconnected state for each supported portal."""
    persisted_verified = _load_verified_portals()

    def _has_cookie(domain_substr: str, names: set[str]) -> bool:
        return any(domain_substr in dom and name in names for dom, name in cookie_pairs)

    def _has_any_domain_cookie(domain_substr: str) -> bool:
        return any(domain_substr in dom for dom, _ in cookie_pairs)

    lower_urls = [u.lower() for u in active_urls]

    # 1. LinkedIn detection
    li_login_tab = any(
        "linkedin.com" in u and any(seg in u for seg in ("/login", "/uas/login", "/checkpoint", "/authwall"))
        for u in lower_urls
    )
    li_redirect_done = any("linkedin.com" in u and "from=hirepilot_auth" in u for u in lower_urls)
    li_feed_tab = any(
        "linkedin.com" in u
        and any(seg in u for seg in ("/feed", "/mynetwork", "/messaging", "/notifications"))
        and not any(seg in u for seg in ("/login", "/uas/login", "/checkpoint", "/authwall"))
        for u in lower_urls
    )
    li_cookie_ok = _has_cookie("linkedin.com", {"li_at", "li_rm"})
    li_connected = bool(li_cookie_ok or li_redirect_done or (li_feed_tab and "linkedin" in _SIGNIN_INITIATED_PORTALS))
    if li_connected:
        _save_verified_portal("linkedin", True)
    elif persisted_verified.get("linkedin") and _has_any_domain_cookie("linkedin.com") and not li_login_tab:
        li_connected = True

    # 2. Indeed / Indeed Canada detection
    ind_login_tab = any(
        ("secure.indeed.com" in u and "/auth" in u) or ("indeed.com" in u and "/account/login" in u)
        for u in lower_urls
    )
    ind_redirect_done = any(
        "indeed.com" in u
        and "from=hirepilot_auth" in u
        and "secure.indeed.com" not in u
        and "/account/login" not in u
        and "/auth" not in u
        for u in lower_urls
    )
    ind_cookie_ok = _has_cookie("indeed.com", {"SHOE", "SOCK", "PPID", "ENC_PPID", "MY_SESSION", "PASSPORT"})
    ind_connected = bool(ind_cookie_ok or ind_redirect_done)
    if ind_connected:
        _save_verified_portal("indeed", True)
    elif persisted_verified.get("indeed") and _has_any_domain_cookie("indeed.com") and not ind_login_tab:
        ind_connected = True

    # 3. Google-for-Jobs / Jobillico / RapidAPI JSearch ("jsearch") & Adzuna Canada ("adzuna")
    ext_keys: dict[str, str] = {}
    try:
        from backend.app.routers.locations import load_external_keys

        ext_keys = load_external_keys()
    except Exception:
        ext_keys = {}

    js_login_tab = any(
        "accounts.google.com" in u or ("rapidapi.com" in u and "/auth" in u)
        for u in lower_urls
    )
    js_redirect_done = any("google." in u and "from=hirepilot_auth" in u for u in lower_urls)
    js_cookie_ok = (
        bool(ext_keys.get("jsearch_api_key"))
        or _has_cookie("google.", {"SID", "HSID", "SSID", "__Secure-1PSID", "__Secure-3PSID"})
    )
    js_connected = bool(
        js_cookie_ok
        or js_redirect_done
        or (persisted_verified.get("jsearch") and not js_login_tab)
    )
    if js_cookie_ok or js_redirect_done:
        _save_verified_portal("jsearch", True)

    adz_login_tab = any(
        "developer.adzuna.com/login" in u or ("adzuna." in u and "from=hirepilot_login" in u)
        for u in lower_urls
    )
    adz_dev_authed_tab = any(
        "developer.adzuna.com/admin" in u and "/login" not in u
        for u in lower_urls
    )
    adz_cookie_ok = (
        bool(ext_keys.get("adzuna_app_id") and ext_keys.get("adzuna_app_key"))
        or _has_cookie("adzuna.", {"adz_u", "adzuna_user", "uid", "remember_me", "_adzuna_developer_session"})
    )
    adz_connected = bool(
        adz_cookie_ok
        or adz_dev_authed_tab
        or persisted_verified.get("adzuna")
    )
    if adz_cookie_ok or adz_dev_authed_tab:
        _save_verified_portal("adzuna", True)

    # 4. Other portals (Workday, Greenhouse, Lever, Ashby)
    other_defs = {
        "workday": ("myworkday", ("/login", "/signin")),
        "greenhouse": ("greenhouse.io", ("/users/sign_in", "/login")),
        "lever": ("lever.co", ("/signin", "/login")),
        "ashby": ("ashbyhq.com", ("/signin", "/login")),
    }

    result: dict[str, dict[str, Any]] = {
        "linkedin": {
            "authenticated": li_connected,
            "state": "connected" if li_connected else ("signing_in" if li_login_tab else "disconnected"),
        },
        "indeed": {
            "authenticated": ind_connected,
            "state": "connected" if ind_connected else ("signing_in" if ind_login_tab else "disconnected"),
        },
        "jsearch": {
            "authenticated": js_connected,
            "state": "connected" if js_connected else ("signing_in" if js_login_tab else "disconnected"),
        },
        "adzuna": {
            "authenticated": adz_connected,
            "state": "connected" if adz_connected else ("signing_in" if adz_login_tab else "disconnected"),
        },
    }

    for pid, (dom_key, login_segs) in other_defs.items():
        on_login = any(dom_key in u and any(s in u for s in login_segs) for u in lower_urls)
        past_login = any(dom_key in u and not any(s in u for s in login_segs) for u in lower_urls)
        connected = bool((past_login and pid in _SIGNIN_INITIATED_PORTALS) or persisted_verified.get(pid))
        if past_login and pid in _SIGNIN_INITIATED_PORTALS:
            _save_verified_portal(pid, True)
        result[pid] = {
            "authenticated": connected,
            "state": "connected" if connected else ("signing_in" if on_login else "disconnected"),
        }

    return result


async def _acquire_visible_persistent_page() -> Any:
    """Acquire a new visible tab inside the persistent browser context (headless=False)."""
    from playwright.async_api import async_playwright

    # Live macOS Native Google Chrome path via CDP (preserves Google Sign-In, Passkeys & native Keychain)
    if _should_use_native_chrome():
        existing_ctx = _PERSISTENT_SESSION.get("context")
        if existing_ctx is not None and _is_native_chrome_cdp_alive():
            try:
                return await existing_ctx.new_page()
            except Exception:
                await _reset_persistent_state_unlocked(close_native_chrome=False)

        await _ensure_native_chrome_running("about:blank")
        pw = await async_playwright().start()
        try:
            browser = await pw.chromium.connect_over_cdp(
                NATIVE_CHROME_CDP_URL,
                no_defaults=True,
            )
        except TypeError:
            browser = await pw.chromium.connect_over_cdp(NATIVE_CHROME_CDP_URL)
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await context.new_page()
        _PERSISTENT_SESSION["playwright"] = pw
        _PERSISTENT_SESSION["browser"] = browser
        _PERSISTENT_SESSION["context"] = context
        _PERSISTENT_SESSION["is_cdp"] = True
        return page

    existing_ctx = _PERSISTENT_SESSION.get("context")
    if existing_ctx is not None:
        try:
            page = await existing_ctx.new_page()
            return page
        except Exception:
            await _reset_persistent_state_unlocked()

    pw = await async_playwright().start()
    profile_dir = get_browser_profile_dir(create=True)

    # STRICT COMPLIANCE: Always visible browser (headless=False)
    if hasattr(pw.chromium, "launch_persistent_context"):
        context = await pw.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
        )
        browser = None
    else:
        browser = await pw.chromium.launch(headless=False)
        context = await browser.new_context()

    page = await context.new_page()
    _PERSISTENT_SESSION["playwright"] = pw
    _PERSISTENT_SESSION["browser"] = browser
    _PERSISTENT_SESSION["context"] = context
    _PERSISTENT_SESSION["is_cdp"] = False
    _ACTIVE_SESSIONS.append(
        {
            "playwright": pw,
            "browser": browser,
            "context": context,
            "page": page,
        }
    )
    return page


async def _reset_persistent_state_unlocked(close_native_chrome: bool = True) -> None:
    is_cdp = bool(_PERSISTENT_SESSION.get("is_cdp")) or (
        _should_use_native_chrome() and _is_native_chrome_cdp_alive()
    )
    ctx = _PERSISTENT_SESSION.get("context")
    browser = _PERSISTENT_SESSION.get("browser")
    pw = _PERSISTENT_SESSION.get("playwright")

    _PERSISTENT_SESSION["context"] = None
    _PERSISTENT_SESSION["browser"] = None
    _PERSISTENT_SESSION["playwright"] = None
    _PERSISTENT_SESSION["is_cdp"] = False

    if is_cdp:
        if browser is not None:
            try:
                await browser.close()
            except Exception:
                pass
        if pw is not None:
            try:
                await pw.stop()
            except Exception:
                pass
        if close_native_chrome and _is_native_chrome_cdp_alive():
            try:
                ver_resp = httpx.get(f"{NATIVE_CHROME_CDP_URL}/json/version", timeout=0.5)
                ws_url = str(ver_resp.json().get("webSocketDebuggerUrl") or "") if ver_resp.status_code == 200 else ""
                if ws_url:
                    import websockets

                    async with websockets.connect(ws_url, open_timeout=1.0, close_timeout=0.5) as ws:
                        await ws.send(json.dumps({"id": 99, "method": "Browser.close"}))
                        await asyncio.sleep(0.25)
            except Exception:
                profile_dir = get_browser_profile_dir(create=False)
                subprocess.run(["pkill", "-f", f"user-data-dir={profile_dir}"], check=False)
        return

    for obj in (ctx, browser):
        if obj is not None:
            try:
                await obj.close()
            except Exception:
                pass
    if pw is not None:
        try:
            await pw.stop()
        except Exception:
            pass

    while _ACTIVE_SESSIONS:
        sess = _ACTIVE_SESSIONS.pop()
        for key in ("context", "browser"):
            s_obj = sess.get(key)
            if s_obj is not None and s_obj not in (ctx, browser):
                try:
                    await s_obj.close()
                except Exception:
                    pass
        s_pw = sess.get("playwright")
        if s_pw is not None and s_pw is not pw:
            try:
                await s_pw.stop()
            except Exception:
                pass


def get_portal_session_status() -> dict[str, Any]:
    """Return current persistent browser profile, open tabs, and per-portal login status."""
    profile_dir = get_browser_profile_dir(create=False)
    try:
        profile_initialized = profile_dir.exists() and any(profile_dir.iterdir())
    except Exception:
        profile_initialized = False

    active_urls: list[str] = []
    session_open = False

    if _should_use_native_chrome() and _is_native_chrome_cdp_alive():
        tabs = _list_native_chrome_tabs()
        session_open = len(tabs) > 0
        for tab in tabs:
            u = str(tab.get("url") or "").strip()
            if u and u != "about:blank" and not u.startswith("chrome://"):
                active_urls.append(u)
    else:
        ctx = _PERSISTENT_SESSION.get("context")
        if ctx is not None:
            try:
                pages = getattr(ctx, "pages", None)
                if isinstance(pages, list):
                    for p in pages:
                        u = str(getattr(p, "url", "") or "").strip()
                        if u and u != "about:blank":
                            active_urls.append(u)
                session_open = True
            except Exception:
                session_open = False

    cookie_pairs = _read_sqlite_cookie_pairs(profile_dir) if profile_initialized else set()
    portal_auth = _evaluate_portal_auth_states(cookie_pairs, active_urls)
    authenticated_portals = [pid for pid, info in portal_auth.items() if info.get("authenticated")]

    return {
        "profile_dir": str(profile_dir),
        "profile_initialized": profile_initialized,
        "session_open": session_open,
        "active_urls": active_urls,
        "supported_portals": list(SUPPORTED_PORTALS),
        "portal_auth": portal_auth,
        "authenticated_portals": authenticated_portals,
    }


async def _inspect_open_tabs_for_auth_and_keys() -> None:
    """Passively check open RapidAPI / Adzuna tabs to auto-save API keys or detect modal sign-in."""
    if not (_should_use_native_chrome() and _is_native_chrome_cdp_alive()):
        return
    tabs = _list_native_chrome_tabs()
    if not tabs:
        return
    try:
        import websockets
        from backend.app.routers.locations import save_external_keys
    except Exception:
        return

    for tab in tabs:
        u = str(tab.get("url") or "").lower()
        ws_url = str(tab.get("webSocketDebuggerUrl") or "").strip()
        if not ws_url:
            continue

        # 1. Auto-capture RapidAPI JSearch x-rapidapi-key once user signs into RapidAPI
        if "rapidapi.com" in u and "/auth" not in u:
            try:
                async with websockets.connect(ws_url, open_timeout=0.6, close_timeout=0.4) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "id": 1,
                                "method": "Runtime.evaluate",
                                "params": {
                                    "expression": r"""(() => {
                                        const txt = document.documentElement?.innerHTML || '';
                                        const m = txt.match(/\b([0-9a-f]{20,}msh[0-9a-f]{10,}jsn[0-9a-f]{10,})\b/i);
                                        return m ? m[1] : '';
                                    })()""",
                                    "returnByValue": True,
                                },
                            }
                        )
                    )
                    resp = json.loads(await asyncio.wait_for(ws.recv(), timeout=0.8))
                    key_val = str(((resp.get("result") or {}).get("result") or {}).get("value") or "").strip()
                    if key_val:
                        save_external_keys({"jsearch_api_key": key_val})
                        _save_verified_portal("jsearch", True)
            except Exception:
                pass

        # 2. Auto-capture Adzuna Developer App ID & App Key if user signed into developer.adzuna.com
        elif "developer.adzuna.com/admin" in u and "/login" not in u:
            try:
                async with websockets.connect(ws_url, open_timeout=0.6, close_timeout=0.4) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "id": 1,
                                "method": "Runtime.evaluate",
                                "params": {
                                    "expression": r"""(() => {
                                        const body = document.body?.innerText || '';
                                        const idMatch = body.match(/\b([0-9a-f]{8})\b/i);
                                        const keyMatch = body.match(/\b([0-9a-f]{32})\b/i);
                                        return idMatch && keyMatch ? (idMatch[1] + ':' + keyMatch[1]) : '';
                                    })()""",
                                    "returnByValue": True,
                                },
                            }
                        )
                    )
                    resp = json.loads(await asyncio.wait_for(ws.recv(), timeout=0.8))
                    pair_val = str(((resp.get("result") or {}).get("result") or {}).get("value") or "").strip()
                    if ":" in pair_val:
                        aid, akey = pair_val.split(":", 1)
                        save_external_keys({"adzuna_app_id": aid, "adzuna_app_key": akey})
                        _save_verified_portal("adzuna", True)
            except Exception:
                pass

        # 3. Detect free job-seeker modal sign-in completion on www.adzuna.ca
        elif "adzuna.ca" in u and "adzuna" in _SIGNIN_INITIATED_PORTALS:
            try:
                async with websockets.connect(ws_url, open_timeout=0.6, close_timeout=0.4) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "id": 1,
                                "method": "Runtime.evaluate",
                                "params": {
                                    "expression": """(() => {
                                        if (document.readyState !== 'complete') return false;
                                        const loginLink = document.querySelector('a[data-ua-intention="login"]');
                                        const logoutOrMy = document.querySelector('a[data-ua-intention="logout"], a[href*="/my/"]');
                                        return Boolean(logoutOrMy) || (loginLink === null && Boolean(document.querySelector('header, nav')));
                                    })()""",
                                    "returnByValue": True,
                                },
                            }
                        )
                    )
                    resp = json.loads(await asyncio.wait_for(ws.recv(), timeout=0.8))
                    is_signed_in = bool(((resp.get("result") or {}).get("result") or {}).get("value"))
                    if is_signed_in:
                        _save_verified_portal("adzuna", True)
            except Exception:
                pass


async def get_portal_session_status_async() -> dict[str, Any]:
    """Async status check enriching persisted cookies with real-time in-memory CDP cookies."""
    if _should_use_native_chrome() and _is_native_chrome_cdp_alive():
        await _inspect_open_tabs_for_auth_and_keys()
    base = get_portal_session_status()
    if _should_use_native_chrome() and _is_native_chrome_cdp_alive():
        live_pairs = await _read_live_cdp_cookie_pairs()
        if live_pairs or base["active_urls"]:
            disk_pairs = _read_sqlite_cookie_pairs(Path(base["profile_dir"]))
            merged = disk_pairs | live_pairs
            portal_auth = _evaluate_portal_auth_states(merged, base["active_urls"])
            base["portal_auth"] = portal_auth
            base["authenticated_portals"] = [
                pid for pid, info in portal_auth.items() if info.get("authenticated")
            ]
    return base


async def open_portal_login_session(
    url: str | None = None,
    portal_id: str | None = None,
    browser_id: str | None = None,
) -> dict[str, Any]:
    """Open a portal login URL in the chosen browser (or persistent visible Playwright/Chrome)."""
    pid = (portal_id or "").strip().lower()
    target_url = (url or "").strip()
    extra_portal_urls = {
        "jsearch": "https://accounts.google.com/ServiceLogin?hl=en&continue=https%3A%2F%2Fwww.google.ca%2Fsearch%3Fq%3Djobs%2Bin%2BMontr%25C3%25A9al%252C%2BQC%26udm%3D8%26from%3Dhirepilot_auth",
        "adzuna": "https://www.adzuna.ca/search?w=Montr%C3%A9al&from=hirepilot_login",
    }
    if not target_url and pid:
        matched = next((p for p in SUPPORTED_PORTALS if p["id"] == pid), None)
        if matched:
            target_url = matched["login_url"]
        elif pid in extra_portal_urls:
            target_url = extra_portal_urls[pid]

    if not target_url or not target_url.lower().startswith(("http://", "https://")):
        raise HTTPException(
            status_code=400,
            detail="Provide a valid 'portal_id' (linkedin, indeed, jsearch, adzuna, workday, greenhouse, lever, ashby) or an http(s) 'url'.",
        )

    requested_browser = (browser_id or "").strip().lower()
    if requested_browser and requested_browser != "playwright":
        browsers = {b["id"]: b for b in detect_installed_browsers()}
        chosen = browsers.get(requested_browser)
        if not chosen:
            raise HTTPException(
                status_code=400,
                detail=f"Browser '{requested_browser}' is not installed/available on this machine.",
            )
        if pid:
            _SIGNIN_INITIATED_PORTALS.add(pid)
        if requested_browser == "brave_isolated":
            await _open_url_in_isolated_chromium(str(chosen["executable"]), "brave_profile", target_url)
            status = await get_portal_session_status_async()
            return {
                **status,
                "status": "opened",
                "opened": True,
                "browser_id": chosen["id"],
                "browser_name": chosen["name"],
                "url": target_url,
                "target_url": target_url,
                "message": (
                    f"Opened {target_url} in {chosen['name']}. Sign in once — cookies persist in HirePilot's isolated Brave profile."
                ),
            }
        _launch_external_browser_url(str(chosen["executable"]), target_url)
        status = get_portal_session_status()
        return {
            **status,
            "status": "opened",
            "opened": True,
            "browser_id": chosen["id"],
            "browser_name": chosen["name"],
            "url": target_url,
            "target_url": target_url,
            "message": (
                f"Opened in {chosen['name']} (your regular profile). "
                "Your regular browser shields & logins stay untouched; use the HirePilot browser extension there or pick an isolated profile for Autopilot cookie sync."
            ),
        }

    # Ensure post-login redirect lands cleanly on authenticated Jobs home so login completion unlocks immediately
    if _should_use_native_chrome():
        if pid == "indeed" or "indeed.com/account/login" in target_url.lower() or "secure.indeed.com/auth" in target_url.lower():
            pid = pid or "indeed"
            target_url = "https://ca.indeed.com/account/login?hl=en_CA&co=CA&continue=https%3A%2F%2Fca.indeed.com%2Fjobs%3Fl%3DMontr%25C3%25A9al%252C%2BQC%26from%3Dhirepilot_auth"
        elif pid == "linkedin" or "linkedin.com/login" in target_url.lower():
            pid = pid or "linkedin"
            target_url = "https://www.linkedin.com/login?session_redirect=https%3A%2F%2Fwww.linkedin.com%2Fjobs%2F%3Ffrom%3Dhirepilot_auth"
        elif pid == "jsearch" and "rapidapi.com" not in target_url.lower():
            target_url = extra_portal_urls["jsearch"]
        elif pid == "adzuna" and "developer.adzuna.com" not in target_url.lower():
            target_url = extra_portal_urls["adzuna"]

    if pid:
        _SIGNIN_INITIATED_PORTALS.add(pid)

    async with _BROWSER_LOCK:
        if _should_use_native_chrome():
            try:
                was_alive = _is_native_chrome_cdp_alive()
                if not was_alive:
                    await _ensure_native_chrome_running(target_url)
                else:
                    # Reuse existing portal tab if already open, else open one clean tab via CDP
                    domain_hint = {
                        "linkedin": "linkedin.com",
                        "indeed": "indeed.com",
                        "jsearch": "accounts.google.com" if "accounts.google.com" in target_url else "rapidapi.com",
                        "adzuna": "adzuna.",
                    }.get(pid, "")
                    tabs = _list_native_chrome_tabs()
                    existing_tab = next(
                        (t for t in tabs if domain_hint and domain_hint in str(t.get("url") or "").lower()),
                        None,
                    )
                    opened_tab: dict[str, Any] | None = None
                    if existing_tab and existing_tab.get("id"):
                        httpx.get(f"{NATIVE_CHROME_CDP_URL}/json/activate/{existing_tab['id']}", timeout=1.0)
                        opened_tab = existing_tab
                    else:
                        new_resp = httpx.put(
                            f"{NATIVE_CHROME_CDP_URL}/json/new?{quote(target_url, safe=':/?&=%+-_.~')}",
                            timeout=2.0,
                        )
                        if new_resp.status_code == 200:
                            opened_tab = new_resp.json()
                    subprocess.run(
                        ["osascript", "-e", 'tell application "Google Chrome" to activate'],
                        check=False,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )

                    # For Adzuna Canada, automatically pop open the navbar Login modal so the user can sign in right away
                    if pid == "adzuna" and "adzuna.ca" in target_url:
                        await asyncio.sleep(1.3)
                        adz_tabs = _list_native_chrome_tabs()
                        adz_tab = opened_tab or next((t for t in adz_tabs if "adzuna.ca" in str(t.get("url") or "")), None)
                        ws_url = str((adz_tab or {}).get("webSocketDebuggerUrl") or "")
                        if ws_url:
                            try:
                                import websockets

                                async with websockets.connect(ws_url, open_timeout=0.8, close_timeout=0.4) as ws:
                                    await ws.send(
                                        json.dumps(
                                            {
                                                "id": 1,
                                                "method": "Runtime.evaluate",
                                                "params": {
                                                    "expression": "document.querySelector('a[data-ua-intention=\"login\"]')?.click()",
                                                },
                                            }
                                        )
                                    )
                                    await asyncio.sleep(0.15)
                            except Exception:
                                pass

                status = await get_portal_session_status_async()
                if target_url not in status["active_urls"] and not status["active_urls"]:
                    status["active_urls"].append(target_url)
                return {
                    **status,
                    "status": "opened",
                    "opened": True,
                    "url": target_url,
                    "target_url": target_url,
                    "message": (
                        "Opened in a native Google Chrome window (supports Email, Google Sign-In, and Passkeys). "
                        "As soon as you finish signing in, HirePilot automatically detects your session and unlocks Job Discovery!"
                    ),
                }
            except Exception as exc:
                err_hint = str(exc).splitlines()[0][:180] if str(exc) else "Could not launch Google Chrome"
                status = get_portal_session_status()
                return {
                    **status,
                    "status": "fallback",
                    "opened": False,
                    "url": target_url,
                    "target_url": target_url,
                    "message": f"Could not launch native Google Chrome ({err_hint}).",
                }

        try:
            page = await _acquire_visible_persistent_page()
            await page.goto(target_url, wait_until="domcontentloaded", timeout=25000)
            status = get_portal_session_status()
            if target_url not in status["active_urls"]:
                status["active_urls"].append(target_url)
            return {
                **status,
                "status": "opened",
                "opened": True,
                "url": target_url,
                "target_url": target_url,
                "message": (
                    f"Opened {target_url} in your persistent visible HirePilot browser window. "
                    "Sign in normally once — your session cookies stay saved locally on disk for future runs."
                ),
            }
        except Exception as exc:
            status = get_portal_session_status()
            err_hint = str(exc).splitlines()[0][:180] if str(exc) else "Playwright Chromium binary unavailable"
            return {
                **status,
                "status": "fallback",
                "opened": False,
                "url": target_url,
                "target_url": target_url,
                "fallback_mode": "browser_extension",
                "message": (
                    f"Visible Playwright Chromium binary is not installed ({err_hint}). "
                    "Run `.venv/bin/playwright install chromium` to enable persistent desktop browser sessions, "
                    "or sign in directly in your regular Chrome browser with the HirePilot Browser Copilot extension."
                ),
            }


async def disconnect_portal_session(portal_id: str) -> dict[str, Any]:
    """Clear verified state & domain cookies for a specific portal so the user can switch accounts."""
    pid = (portal_id or "").strip().lower()
    _SIGNIN_INITIATED_PORTALS.discard(pid)
    _save_verified_portal(pid, False)

    domain_match = {
        "linkedin": "linkedin.com",
        "indeed": "indeed.com",
        "jsearch": "google.",
        "adzuna": "adzuna.",
        "workday": "myworkday",
        "greenhouse": "greenhouse.io",
        "lever": "lever.co",
        "ashby": "ashbyhq.com",
    }.get(pid, "")

    if domain_match and _should_use_native_chrome():
        if _is_native_chrome_cdp_alive():
            for tab in _list_native_chrome_tabs():
                tab_url = str(tab.get("url") or "").lower()
                tab_id = str(tab.get("id") or "")
                if tab_id and domain_match in tab_url:
                    try:
                        httpx.get(f"{NATIVE_CHROME_CDP_URL}/json/close/{tab_id}", timeout=0.5)
                    except Exception:
                        pass
            try:
                ver_resp = httpx.get(f"{NATIVE_CHROME_CDP_URL}/json/version", timeout=0.5)
                ws_url = str(ver_resp.json().get("webSocketDebuggerUrl") or "") if ver_resp.status_code == 200 else ""
                if ws_url:
                    import websockets

                    async with websockets.connect(ws_url, open_timeout=1.0, close_timeout=0.5) as ws:
                        await ws.send(json.dumps({"id": 1, "method": "Storage.getCookies"}))
                        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=1.2))
                        req_id = 2
                        for c in (msg.get("result") or {}).get("cookies") or []:
                            if domain_match in str(c.get("domain") or "").lower():
                                await ws.send(
                                    json.dumps(
                                        {
                                            "id": req_id,
                                            "method": "Network.deleteCookies",
                                            "params": {"name": c.get("name"), "domain": c.get("domain")},
                                        }
                                    )
                                )
                                req_id += 1
            except Exception:
                pass
        else:
            db_path = get_browser_profile_dir(create=False) / "Default" / "Cookies"
            if db_path.exists():
                try:
                    conn = sqlite3.connect(str(db_path), timeout=0.5)
                    try:
                        conn.execute("DELETE FROM cookies WHERE lower(host_key) LIKE ?", (f"%{domain_match}%",))
                        conn.commit()
                    finally:
                        conn.close()
                except Exception:
                    pass

    return await get_portal_session_status_async()


async def close_portal_login_session() -> dict[str, Any]:
    """Close any open persistent browser window while keeping browser_profile/ cookies saved on disk."""
    async with _BROWSER_LOCK:
        await _reset_persistent_state_unlocked()
        status = get_portal_session_status()
        return {
            **status,
            "closed": True,
            "message": "Closed persistent browser window. Saved login cookies in browser_profile remain preserved locally.",
        }


def _slug_filename_token(text: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (text or "").strip()).strip("_")
    return cleaned[:40] if cleaned else fallback


def _split_full_name(full_name: str) -> tuple[str, str]:
    cleaned = " ".join((full_name or "").strip().split())
    if not cleaned:
        return "", ""
    parts = cleaned.split(" ")
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def _extract_summary_from_markdown(cv_md: str, fallback_summary: str) -> str:
    if cv_md:
        m = re.search(
            r"##\s+Professional Summary\s*\n+(.+?)(?:\n##\s+|\Z)",
            cv_md,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if m:
            extracted = " ".join(
                ln.strip() for ln in m.group(1).strip().splitlines() if ln.strip()
            )
            if extracted:
                return extracted
    return (fallback_summary or "").strip()


def _flatten_screening_answers(
    profile_answers: Any,
    generated_answers: Any,
) -> dict[str, str]:
    """Merge profile screening Q&A bank and generated role answers into flat str->str map."""
    merged: dict[str, str] = {}

    if isinstance(profile_answers, dict):
        for k, v in profile_answers.items():
            if k == "custom_qa" and isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        q = str(item.get("question") or "").strip()
                        a = str(item.get("answer") or "").strip()
                        if q and a:
                            merged[q] = a
                continue
            if v is None or isinstance(v, (dict, list)):
                continue
            s_val = ("Yes" if v else "No") if isinstance(v, bool) else str(v).strip()
            if s_val:
                merged[str(k)] = s_val

    if isinstance(generated_answers, dict):
        for k, v in generated_answers.items():
            if v is None or isinstance(v, (dict, list)):
                continue
            s_val = ("Yes" if v else "No") if isinstance(v, bool) else str(v).strip()
            if s_val:
                merged[str(k)] = s_val
    elif isinstance(generated_answers, list):
        for item in generated_answers:
            if isinstance(item, dict):
                q = str(item.get("question") or "").strip()
                a = str(item.get("answer") or "").strip()
                if q and a:
                    merged[q] = a

    return merged


async def _ensure_tailored_assets(
    db: Session,
    app_record: ApplicationRecord,
    job: JobPosting,
    profile: UserProfile | None,
) -> tuple[Path, Path]:
    """Ensure tailored CV PDF and Letter of Introduction PDF exist on disk and match current record."""
    if not (app_record.tailored_cv_markdown or "").strip():
        await tailor_job_application(db, job.id)
        db.refresh(app_record)

    gen_dir = _get_generated_dir()
    cv_path = (
        Path(app_record.tailored_cv_pdf_path)
        if app_record.tailored_cv_pdf_path
        else (gen_dir / f"tailored_cv_job_{job.id}.pdf")
    )
    intro_path = (
        Path(app_record.tailored_intro_letter_pdf_path)
        if app_record.tailored_intro_letter_pdf_path
        else (gen_dir / f"intro_letter_job_{job.id}.pdf")
    )

    candidate_name = (profile.full_name if profile and profile.full_name else "Candidate").strip()
    contact_line = ""
    if profile:
        contact_line = " | ".join(
            b for b in [profile.email, profile.phone, profile.location, profile.linkedin_url] if b
        )

    if (app_record.tailored_cv_markdown or "").strip() or not cv_path.exists():
        render_cv_pdf(
            cv_markdown=app_record.tailored_cv_markdown or f"# {candidate_name}",
            output_path=cv_path,
            candidate_name=candidate_name,
        )
        app_record.tailored_cv_pdf_path = str(cv_path)

    if (app_record.tailored_intro_letter_text or "").strip() or not intro_path.exists():
        render_intro_letter_pdf(
            letter_text=app_record.tailored_intro_letter_text
            or f"Dear Hiring Team at {job.company},\n\nPlease find my application for {job.title}.\n\nSincerely,\n{candidate_name}",
            output_path=intro_path,
            candidate_name=candidate_name,
            contact_line=contact_line,
            company=job.company or "",
            job_title=job.title or "",
        )
        app_record.tailored_intro_letter_pdf_path = str(intro_path)

    db.commit()
    return cv_path, intro_path


async def prepare_autofill_package(db: Session, app_id: int) -> dict[str, Any]:
    """Build complete autofill & base64 attachment bundle for Browser Extension Copilot."""
    app_record = db.query(ApplicationRecord).filter(ApplicationRecord.id == app_id).first()
    if app_record is None:
        raise HTTPException(status_code=404, detail=f"ApplicationRecord {app_id} not found")

    job = db.query(JobPosting).filter(JobPosting.id == app_record.job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail=f"JobPosting {app_record.job_id} not found")

    profile = db.query(UserProfile).order_by(UserProfile.id.asc()).first()
    cv_path, intro_path = await _ensure_tailored_assets(db, app_record, job, profile)

    full_name = (profile.full_name if profile and profile.full_name else "").strip()
    first_name, last_name = _split_full_name(full_name)
    tailored_summary = _extract_summary_from_markdown(
        app_record.tailored_cv_markdown or "",
        profile.summary if profile else "",
    )

    fields: dict[str, str] = {
        "first_name": first_name,
        "last_name": last_name,
        "full_name": full_name,
        "email": (profile.email if profile and profile.email else "").strip(),
        "phone": (profile.phone if profile and profile.phone else "").strip(),
        "location": (profile.location if profile and profile.location else "").strip(),
        "headline": (profile.headline if profile and profile.headline else "").strip(),
        "linkedin_url": (profile.linkedin_url if profile and profile.linkedin_url else "").strip(),
        "github_url": (profile.github_url if profile and profile.github_url else "").strip(),
        "portfolio_url": (profile.portfolio_url if profile and profile.portfolio_url else "").strip(),
        "website_url": (
            (profile.website_url or profile.portfolio_url) if profile else ""
        ).strip(),
        "summary": tailored_summary,
        "cover_letter": (app_record.tailored_intro_letter_text or "").strip(),
    }

    screening_answers = _flatten_screening_answers(
        profile.screening_answers_json if profile else {},
        app_record.screening_answers_generated_json,
    )

    name_slug = _slug_filename_token(full_name, "Candidate")
    company_slug = _slug_filename_token(job.company or "", "Company")

    files_payload: list[dict[str, Any]] = []

    if cv_path.exists():
        cv_bytes = cv_path.read_bytes()
        cv_b64 = base64.b64encode(cv_bytes).decode("ascii")
        files_payload.append(
            {
                "role": "cv",
                "filename": f"{name_slug}_Tailored_CV_{company_slug}.pdf",
                "mime_type": "application/pdf",
                "base64": cv_b64,
                "content_base64": cv_b64,
                "data_base64": cv_b64,
                "size_bytes": len(cv_bytes),
            }
        )

    if intro_path.exists():
        intro_bytes = intro_path.read_bytes()
        intro_b64 = base64.b64encode(intro_bytes).decode("ascii")
        files_payload.append(
            {
                "role": "intro_letter",
                "filename": f"{name_slug}_Letter_of_Introduction_{company_slug}.pdf",
                "mime_type": "application/pdf",
                "base64": intro_b64,
                "content_base64": intro_b64,
                "data_base64": intro_b64,
                "size_bytes": len(intro_bytes),
            }
        )

    # Bundle all linked ProfileDocument attachments from user's vault
    attached_ids = (
        app_record.attached_document_ids_json
        if isinstance(app_record.attached_document_ids_json, list)
        else []
    )
    if attached_ids:
        clean_ids: list[int] = []
        for raw_id in attached_ids:
            try:
                clean_ids.append(int(raw_id))
            except (TypeError, ValueError):
                continue
        if clean_ids:
            vault_docs = (
                db.query(ProfileDocument).filter(ProfileDocument.id.in_(clean_ids)).all()
            )
            docs_by_id = {d.id: d for d in vault_docs}
            for did in clean_ids:
                doc = docs_by_id.get(did)
                if doc is None:
                    continue
                doc_bytes: bytes | None = None
                if doc.stored_path and Path(doc.stored_path).exists():
                    doc_bytes = Path(doc.stored_path).read_bytes()
                elif (doc.extracted_text or "").strip():
                    doc_bytes = (doc.extracted_text or "").encode("utf-8")

                if not doc_bytes:
                    continue

                raw_cat = (doc.category or "supporting_document").strip().lower()
                # Preserve tailored CV & Intro Letter as primary resume/cover_letter slots
                if raw_cat in {"cv", "resume", "intro_letter", "cover_letter"}:
                    eff_role = "supporting_document"
                else:
                    eff_role = raw_cat

                # Ensure filename doesn't accidentally collide with resume/cover_letter heuristics when supporting
                safe_fname = (doc.filename or f"vault_document_{doc.id}.pdf").strip()
                if eff_role == "supporting_document":
                    safe_fname = re.sub(
                        r"(?i)(letter_of_introduction|letter[-_\s]+of[-_\s]+introduction|curriculum_vitae|curriculum[-_\s]+vitae|intro_letter|intro[-_\s]+letter|cover_letter|cover[-_\s]+letter|tailored_cv|resume|_cv)",
                        "supporting_attachment",
                        safe_fname,
                    )

                doc_b64 = base64.b64encode(doc_bytes).decode("ascii")
                files_payload.append(
                    {
                        "role": eff_role,
                        "vault_category": raw_cat,
                        "document_id": doc.id,
                        "label": doc.label or doc.filename,
                        "filename": safe_fname,
                        "mime_type": doc.mime_type or "application/octet-stream",
                        "base64": doc_b64,
                        "content_base64": doc_b64,
                        "data_base64": doc_b64,
                        "size_bytes": len(doc_bytes),
                    }
                )

    return {
        "application_id": app_record.id,
        "job_id": job.id,
        "job_title": job.title,
        "company": job.company,
        "apply_url": job.apply_url or job.url or "",
        "ats_type": job.ats_type or "generic",
        "quality_score": app_record.quality_score,
        "quality_passed": bool(app_record.quality_passed),
        "fields": fields,
        "screening_answers": screening_answers,
        "files": files_payload,
        "compliance_rules": {
            "human_review_required": True,
            "never_bypass_captcha_or_gates": True,
            "auto_submit_disabled": True,
            "visible_browser_only": True,
        },
    }


async def _detect_page_gates_readonly(
    page: Any,
    check_empty_required: bool = False,
) -> dict[str, Any]:
    """Passively inspect DOM for login gates, 2FA/OTP inputs, CAPTCHAs, or empty required inputs."""
    login_wall = False
    captcha_detected = False
    otp_detected = False
    captcha_widgets: list[str] = []
    empty_required_fields: list[str] = []

    try:
        current_url = str(getattr(page, "url", "") or "").lower()
        if any(seg in current_url for seg in ("/login", "/signin", "/sign-in", "/auth/", "checkpoint")):
            login_wall = True
    except Exception:
        pass

    # Check visible password field presence
    try:
        pw_count = await page.locator('input[type="password"]:visible').count()
        file_count = await page.locator('input[type="file"]').count()
        if pw_count > 0 and file_count == 0:
            login_wall = True
        elif pw_count > 0:
            # Password input present even with form inputs indicates unauthenticated account creation/login gate
            login_wall = True
    except Exception:
        pass

    # Passively inspect CAPTCHA / anti-bot widget selectors (only count visible widgets, never hidden containers!)
    for sel in _VERIFICATION_SELECTORS:
        try:
            loc = page.locator(sel)
            cnt = await loc.count()
            if cnt > 0:
                first_loc = loc.first
                visible = True
                if hasattr(first_loc, "is_visible"):
                    try:
                        visible = await first_loc.is_visible()
                    except Exception:
                        visible = True
                if not visible:
                    continue
                captcha_detected = True
                low_s = sel.lower()
                if "recaptcha" in low_s:
                    captcha_widgets.append("recaptcha")
                elif "hcaptcha" in low_s:
                    captcha_widgets.append("hcaptcha")
                elif "turnstile" in low_s or "cloudflare" in low_s:
                    captcha_widgets.append("cf-turnstile")
                else:
                    captcha_widgets.append("captcha")
        except Exception:
            continue

    # Passively inspect 2FA / OTP / email verification-code inputs (read-only count check!)
    for sel in _OTP_VERIFICATION_SELECTORS:
        try:
            loc = page.locator(sel)
            cnt = await loc.count()
            if cnt > 0:
                first_loc = loc.first
                visible = True
                if hasattr(first_loc, "is_visible"):
                    try:
                        visible = await first_loc.is_visible()
                    except Exception:
                        visible = True
                if visible:
                    otp_detected = True
                    break
        except Exception:
            continue

    # Check visible body text for human-verification or OTP prompts
    interstitial_challenge = False
    try:
        body_text = (await page.locator("body").inner_text(timeout=1500)).lower()
        if any(
            phrase in body_text
            for phrase in (
                "verify you are human",
                "checking your browser",
                "complete the security check",
                "confirm you are human",
            )
        ):
            captcha_detected = True
            interstitial_challenge = True
            if "human_verification_prompt" not in captcha_widgets:
                captcha_widgets.append("human_verification_prompt")

        if any(
            phrase in body_text
            for phrase in (
                "enter the verification code",
                "enter verification code",
                "enter the security code",
                "security code sent to",
                "two-factor authentication",
                "2-step verification",
                "one-time passcode",
            )
        ):
            otp_detected = True
    except Exception:
        pass

    # Optional check for still-empty required inputs before any autonomous submission
    if check_empty_required:
        try:
            req_loc = page.locator(
                'input[required], textarea[required], select[required], [aria-required="true"]'
            )
            req_cnt = await req_loc.count()
            for idx in range(min(req_cnt, 35)):
                item = req_loc.nth(idx)
                try:
                    if hasattr(item, "is_visible") and not await item.is_visible():
                        continue
                    val = ""
                    if hasattr(item, "input_value"):
                        val = str(await item.input_value() or "").strip()
                    elif hasattr(item, "get_attribute"):
                        val = str(await item.get_attribute("value") or "").strip()
                    if not val:
                        name_hint = ""
                        if hasattr(item, "get_attribute"):
                            name_hint = str(
                                await item.get_attribute("name")
                                or await item.get_attribute("id")
                                or await item.get_attribute("aria-label")
                                or f"required_field_{idx + 1}"
                            )
                        empty_required_fields.append(name_hint or f"required_field_{idx + 1}")
                except Exception:
                    continue
        except Exception:
            pass

    return {
        "login_wall": login_wall,
        "captcha_detected": captcha_detected,
        "otp_detected": otp_detected,
        "interstitial_challenge": interstitial_challenge,
        "widgets": sorted(set(captcha_widgets)),
        "empty_required_fields": empty_required_fields,
    }


async def _fill_standard_ats_fields(
    page: Any,
    fields: dict[str, str],
    cv_path: Path,
    intro_path: Path,
    vault_file_paths: list[Path],
    screening_answers: dict[str, str] | None = None,
) -> tuple[list[str], list[str]]:
    """Fill standard candidate inputs, dropdowns, and file inputs across Greenhouse, Lever, Ashby & generic forms."""
    filled_fields: list[str] = []
    attached_files: list[str] = []

    selector_plan: list[tuple[str, str, tuple[str, ...]]] = [
        (
            "first_name",
            fields.get("first_name", ""),
            (
                "#first_name",
                'input[name="first_name"]',
                'input[name*="first_name" i]',
                'input[autocomplete="given-name"]',
                'input[placeholder*="First name" i]',
                'input[aria-label*="First name" i]',
            ),
        ),
        (
            "last_name",
            fields.get("last_name", ""),
            (
                "#last_name",
                'input[name="last_name"]',
                'input[name*="last_name" i]',
                'input[autocomplete="family-name"]',
                'input[placeholder*="Last name" i]',
                'input[aria-label*="Last name" i]',
            ),
        ),
        (
            "full_name",
            fields.get("full_name", ""),
            (
                'input[name="name"]',
                "#name",
                'input[name="full_name"]',
                'input[autocomplete="name"]',
                'input[placeholder*="Full name" i]',
                'input[aria-label*="Full name" i]',
            ),
        ),
        (
            "email",
            fields.get("email", ""),
            (
                "#email",
                'input[name="email"]',
                'input[type="email"]',
                'input[autocomplete="email"]',
                'input[placeholder*="Email" i]',
            ),
        ),
        (
            "phone",
            fields.get("phone", ""),
            (
                "#phone",
                'input[name="phone"]',
                'input[type="tel"]',
                'input[autocomplete="tel"]',
                'input[placeholder*="Phone" i]',
            ),
        ),
        (
            "location",
            fields.get("location", ""),
            (
                "#job_application_location",
                'input[name="location"]',
                'input[name*="location" i]',
                'input[placeholder*="Location" i]',
                'input[aria-label*="Location" i]',
            ),
        ),
        (
            "linkedin_url",
            fields.get("linkedin_url", ""),
            (
                'input[name*="linkedin" i]',
                'input[id*="linkedin" i]',
                'input[placeholder*="linkedin" i]',
                'input[aria-label*="LinkedIn" i]',
            ),
        ),
        (
            "github_url",
            fields.get("github_url", ""),
            (
                'input[name*="github" i]',
                'input[id*="github" i]',
                'input[placeholder*="github" i]',
                'input[aria-label*="GitHub" i]',
            ),
        ),
        (
            "portfolio_url",
            fields.get("portfolio_url", "") or fields.get("website_url", ""),
            (
                'input[name*="portfolio" i]',
                'input[name*="website" i]',
                'input[id*="portfolio" i]',
                'input[placeholder*="portfolio" i]',
                'input[aria-label*="Portfolio" i]',
            ),
        ),
        (
            "cover_letter",
            fields.get("cover_letter", ""),
            (
                "#cover_letter_text",
                'textarea[name="comments"]',
                'textarea[name*="cover_letter" i]',
                'textarea[id*="cover_letter" i]',
                'textarea[placeholder*="cover letter" i]',
                'textarea[aria-label*="Cover Letter" i]',
            ),
        ),
    ]

    for field_key, val, selectors in selector_plan:
        if not val:
            continue
        if field_key == "full_name" and "first_name" in filled_fields and "last_name" in filled_fields:
            continue

        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    await loc.fill(val, timeout=2000)
                    filled_fields.append(field_key)
                    break
            except Exception:
                continue

    # Screening <select> dropdowns (work authorization, sponsorship, relocation)
    if screening_answers:
        select_rules: list[tuple[str, str, tuple[str, ...]]] = [
            (
                "work_authorization",
                screening_answers.get("work_authorization", ""),
                ('select[name*="authorized" i]', 'select[id*="authorized" i]', 'select[aria-label*="authorized" i]'),
            ),
            (
                "requires_sponsorship",
                screening_answers.get("requires_sponsorship", ""),
                ('select[name*="sponsorship" i]', 'select[id*="sponsorship" i]', 'select[aria-label*="sponsorship" i]'),
            ),
            (
                "open_to_relocation",
                screening_answers.get("open_to_relocation", ""),
                ('select[name*="relocat" i]', 'select[id*="relocat" i]', 'select[aria-label*="relocat" i]'),
            ),
        ]
        for s_key, s_val, s_selectors in select_rules:
            if not s_val:
                continue
            for sel in s_selectors:
                try:
                    loc = page.locator(sel).first
                    if await loc.count() > 0 and await loc.is_visible():
                        if hasattr(loc, "select_option"):
                            label_guess = "Yes" if s_val.lower().startswith(("yes", "authorized")) else (
                                "No" if s_val.lower().startswith("no") else s_val
                            )
                            await loc.select_option(label=label_guess, timeout=1500)
                            filled_fields.append(s_key)
                            break
                except Exception:
                    continue

    # Attach Tailored CV PDF & Letter of Introduction PDF via <input type="file">
    resume_file_selectors = (
        'input[type="file"][name="resume"]',
        'input[type="file"]#resume',
        'input[type="file"][id*="resume" i]',
        'input[type="file"][name*="resume" i]',
        'input[type="file"][name*="cv" i]',
        'input[type="file"][aria-label*="Resume" i]',
    )
    cover_file_selectors = (
        'input[type="file"]#cover_letter',
        'input[type="file"][id*="cover" i]',
        'input[type="file"][name*="cover" i]',
        'input[type="file"][name*="intro" i]',
        'input[type="file"][aria-label*="Cover" i]',
    )

    cv_attached = False
    if cv_path.exists():
        for sel in resume_file_selectors:
            try:
                loc = page.locator(sel).first
                if await loc.count() > 0:
                    await loc.set_input_files(str(cv_path), timeout=3000)
                    attached_files.append(cv_path.name)
                    cv_attached = True
                    break
            except Exception:
                continue

        if not cv_attached:
            try:
                all_files = page.locator('input[type="file"]')
                if await all_files.count() >= 1:
                    await all_files.nth(0).set_input_files(str(cv_path), timeout=3000)
                    attached_files.append(cv_path.name)
                    cv_attached = True
            except Exception:
                pass

    intro_attached = False
    if intro_path.exists():
        for sel in cover_file_selectors:
            try:
                loc = page.locator(sel).first
                if await loc.count() > 0:
                    await loc.set_input_files(str(intro_path), timeout=3000)
                    attached_files.append(intro_path.name)
                    intro_attached = True
                    break
            except Exception:
                continue

        if not intro_attached:
            try:
                all_files = page.locator('input[type="file"]')
                if await all_files.count() >= 2:
                    await all_files.nth(1).set_input_files(str(intro_path), timeout=3000)
                    attached_files.append(intro_path.name)
                    intro_attached = True
            except Exception:
                pass

    # Attach extra vault documents if additional <input type="file"> slots exist
    if vault_file_paths:
        try:
            all_files = page.locator('input[type="file"]')
            total_slots = await all_files.count()
            start_slot = 2 if (cv_attached and intro_attached) else (1 if cv_attached else 0)
            for idx, v_path in enumerate(vault_file_paths):
                slot_idx = start_slot + idx
                if slot_idx >= total_slots:
                    break
                if v_path.exists():
                    await all_files.nth(slot_idx).set_input_files(str(v_path), timeout=3000)
                    attached_files.append(v_path.name)
        except Exception:
            pass

    return filled_fields, attached_files


async def launch_assisted_session(db: Session, app_id: int) -> dict[str, Any]:
    """Open visible persistent Playwright browser, fill candidate fields, and pause for human review."""
    app_record = db.query(ApplicationRecord).filter(ApplicationRecord.id == app_id).first()
    if app_record is None:
        raise HTTPException(status_code=404, detail=f"ApplicationRecord {app_id} not found")

    job = db.query(JobPosting).filter(JobPosting.id == app_record.job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail=f"JobPosting {app_record.job_id} not found")

    autofill_pkg = await prepare_autofill_package(db, app_id)
    apply_url = (job.apply_url or job.url or "").strip()

    gen_dir = _get_generated_dir()
    cv_path = (
        Path(app_record.tailored_cv_pdf_path)
        if app_record.tailored_cv_pdf_path
        else (gen_dir / f"tailored_cv_job_{job.id}.pdf")
    )
    intro_path = (
        Path(app_record.tailored_intro_letter_pdf_path)
        if app_record.tailored_intro_letter_pdf_path
        else (gen_dir / f"intro_letter_job_{job.id}.pdf")
    )

    vault_paths: list[Path] = []
    if isinstance(app_record.attached_document_ids_json, list) and app_record.attached_document_ids_json:
        clean_ids = [int(i) for i in app_record.attached_document_ids_json if str(i).isdigit()]
        if clean_ids:
            docs = db.query(ProfileDocument).filter(ProfileDocument.id.in_(clean_ids)).all()
            for doc in docs:
                if (doc.category or "").lower() not in {"cv", "resume", "intro_letter", "cover_letter"}:
                    if doc.stored_path and Path(doc.stored_path).exists():
                        vault_paths.append(Path(doc.stored_path))

    if not apply_url:
        app_record.status = "awaiting_human_verification"
        app_record.submission_mode = "assisted_manual"
        app_record.compliance_note = (
            "No direct apply_url on job record. Use HirePilot Chrome Extension Copilot on the open job tab."
        )
        app_record.updated_at = _utcnow()
        db.commit()
        return {
            "application_id": app_record.id,
            "status": "awaiting_human_verification",
            "filled_fields": [],
            "attached_files": [],
            "paused_for_human": True,
            "pause_reason": "missing_apply_url",
            "fallback_mode": "browser_extension",
            "message": (
                "No external apply URL was stored for this job. Open the job application page in Chrome "
                "and click 'Autofill Current Application Page' in the HirePilot Browser Copilot extension."
            ),
        }

    async with _BROWSER_LOCK:
        try:
            page = await _acquire_visible_persistent_page()
            await page.goto(apply_url, wait_until="domcontentloaded", timeout=20000)

            gate_state = await _detect_page_gates_readonly(page)
            filled_fields: list[str] = []
            attached_files: list[str] = []

            if gate_state["login_wall"]:
                pause_reason = "login_wall_detected"
                human_msg = (
                    "Paused immediately at sign-in wall in visible browser. Please sign in to your candidate "
                    "account once (cookies are saved in your persistent browser profile) and review before submitting."
                )
            elif gate_state["otp_detected"]:
                pause_reason = "otp_or_2fa_verification_detected"
                human_msg = (
                    "Paused immediately: 2FA / verification code prompt detected. HirePilot never accesses "
                    "or enters OTP codes. Please complete verification manually in the visible browser."
                )
            elif gate_state["interstitial_challenge"]:
                pause_reason = "verification_challenge_detected"
                human_msg = (
                    "Paused immediately: verification check detected on page. HirePilot never interacts with "
                    "verification challenges. Please complete the check manually in the open browser window."
                )
            else:
                filled_fields, attached_files = await _fill_standard_ats_fields(
                    page=page,
                    fields=autofill_pkg["fields"],
                    cv_path=cv_path,
                    intro_path=intro_path,
                    vault_file_paths=vault_paths,
                    screening_answers=autofill_pkg["screening_answers"],
                )
                post_gate = await _detect_page_gates_readonly(page)
                has_captcha = gate_state["captcha_detected"] or post_gate["captcha_detected"]
                has_otp = gate_state["otp_detected"] or post_gate["otp_detected"]
                widgets = sorted(set(gate_state["widgets"] + post_gate["widgets"]))

                if has_otp:
                    pause_reason = "otp_or_2fa_verification_required"
                    human_msg = (
                        f"Pre-filled {len(filled_fields)} field(s) and attached {len(attached_files)} tailored file(s). "
                        "2FA / verification code input detected — paused immediately for human completion."
                    )
                elif has_captcha:
                    pause_reason = f"captcha_verification_required ({', '.join(widgets) or 'captcha'})"
                    human_msg = (
                        f"Pre-filled {len(filled_fields)} field(s) and attached {len(attached_files)} tailored file(s) "
                        "in the visible browser. Verification widget detected — paused immediately without touching "
                        "the widget or Submit button. Please complete verification and click Submit manually."
                    )
                else:
                    pause_reason = "final_human_review_and_submit"
                    human_msg = (
                        f"Pre-filled {len(filled_fields)} field(s) and attached {len(attached_files)} tailored file(s) "
                        "in the visible browser. Paused before final Submit for mandatory human review."
                    )

            app_record.status = "awaiting_human_verification"
            app_record.submission_mode = (
                "paused_gate"
                if ("captcha" in pause_reason or "login_wall" in pause_reason or "otp" in pause_reason)
                else "assisted_manual"
            )
            app_record.compliance_note = (
                f"Assisted session paused for user ({pause_reason}). Filled: {filled_fields}; "
                f"Attached: {attached_files}. Final submission left strictly to human user."
            )
            app_record.updated_at = _utcnow()
            db.commit()

            return {
                "application_id": app_record.id,
                "status": "awaiting_human_verification",
                "filled_fields": filled_fields,
                "attached_files": attached_files,
                "paused_for_human": True,
                "pause_reason": pause_reason,
                "message": human_msg,
            }

        except Exception as exc:
            await _reset_persistent_state_unlocked()
            app_record.status = "awaiting_human_verification"
            app_record.submission_mode = "assisted_manual"
            app_record.compliance_note = (
                "Desktop Playwright headed browser unavailable; prepared package ready for HirePilot "
                "Chrome Extension Copilot human-in-the-loop autofill."
            )
            app_record.updated_at = _utcnow()
            db.commit()

            err_hint = str(exc).splitlines()[0][:180] if str(exc) else "Playwright browser binary not installed"
            return {
                "application_id": app_record.id,
                "status": "awaiting_human_verification",
                "filled_fields": [],
                "attached_files": [],
                "paused_for_human": True,
                "pause_reason": "playwright_browser_unavailable_use_extension_copilot",
                "fallback_mode": "browser_extension",
                "message": (
                    f"Visible Playwright Chromium binary is not installed ({err_hint}). "
                    "Your tailored CV & Letter of Introduction PDFs are ready! Open the job URL in Chrome "
                    "and click 'Autofill Current Application Page' in the HirePilot Browser Copilot extension "
                    "(or install Playwright's headed browser via `.venv/bin/playwright install chromium`)."
                ),
            }


async def close_all_assisted_sessions() -> int:
    """Close any open visible Playwright sessions cleanly (used on shutdown or test cleanup)."""
    async with _BROWSER_LOCK:
        was_open = 1 if (_PERSISTENT_SESSION.get("context") is not None or _ACTIVE_SESSIONS) else 0
        await _reset_persistent_state_unlocked()
        return was_open
