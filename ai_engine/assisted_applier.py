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
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

import backend.app.database as _db_module
from ai_engine.pdf_generator import render_cv_pdf, render_intro_letter_pdf
from ai_engine.tailor_service import tailor_job_application
from backend.app.models import ApplicationRecord, JobPosting, ProfileDocument, UserProfile

# Optional override for isolated unit tests
BROWSER_PROFILE_DIR: Path | None = None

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


def get_browser_profile_dir(create: bool = False) -> Path:
    """Resolve persistent Chromium user_data_dir (DATA_DIR / 'browser_profile')."""
    if BROWSER_PROFILE_DIR is not None:
        target = Path(BROWSER_PROFILE_DIR)
    else:
        target = _get_data_dir(create=create) / "browser_profile"
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return target


async def _acquire_visible_persistent_page() -> Any:
    """Acquire a new visible tab inside the shared persistent browser context (headless=False)."""
    from playwright.async_api import async_playwright

    existing_ctx = _PERSISTENT_SESSION.get("context")
    if existing_ctx is not None:
        try:
            page = await existing_ctx.new_page()
            return page
        except Exception:
            # Context was closed externally by the user; reset cleanly and relaunch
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
    _ACTIVE_SESSIONS.append(
        {
            "playwright": pw,
            "browser": browser,
            "context": context,
            "page": page,
        }
    )
    return page


async def _reset_persistent_state_unlocked() -> None:
    ctx = _PERSISTENT_SESSION.get("context")
    browser = _PERSISTENT_SESSION.get("browser")
    pw = _PERSISTENT_SESSION.get("playwright")

    _PERSISTENT_SESSION["context"] = None
    _PERSISTENT_SESSION["browser"] = None
    _PERSISTENT_SESSION["playwright"] = None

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
    """Return current persistent browser profile & active portal session status."""
    profile_dir = get_browser_profile_dir(create=False)
    try:
        profile_initialized = profile_dir.exists() and any(profile_dir.iterdir())
    except Exception:
        profile_initialized = False

    ctx = _PERSISTENT_SESSION.get("context")
    active_urls: list[str] = []
    session_open = False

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

    return {
        "profile_dir": str(profile_dir),
        "profile_initialized": profile_initialized,
        "session_open": session_open,
        "active_urls": active_urls,
        "supported_portals": list(SUPPORTED_PORTALS),
    }


async def open_portal_login_session(
    url: str | None = None,
    portal_id: str | None = None,
) -> dict[str, Any]:
    """Open a portal login URL in the persistent visible browser so the user signs in once."""
    target_url = (url or "").strip()
    if not target_url and portal_id:
        pid = portal_id.strip().lower()
        matched = next((p for p in SUPPORTED_PORTALS if p["id"] == pid), None)
        if matched:
            target_url = matched["login_url"]

    if not target_url or not target_url.lower().startswith(("http://", "https://")):
        raise HTTPException(
            status_code=400,
            detail="Provide a valid 'portal_id' (linkedin, indeed, workday, greenhouse, lever, ashby) or an http(s) 'url'.",
        )

    async with _BROWSER_LOCK:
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

    # Passively inspect CAPTCHA / anti-bot widget selectors (read-only count check!)
    for sel in _VERIFICATION_SELECTORS:
        try:
            cnt = await page.locator(sel).count()
            if cnt > 0:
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
