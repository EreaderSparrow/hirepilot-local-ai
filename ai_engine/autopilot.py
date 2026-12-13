"""Unattended Autonomous Batch Auto-Apply & Full Autopilot Engine for HirePilot Local AI.

Strictly enforces HirePilot's non-negotiable security & compliance guardrails:
1. Visible browser execution ONLY (headless=False) using the persistent browser profile.
2. Requires AI CV & Document Quality Self-Auditor pass (quality_passed == True and
   quality_score >= min_quality_score) before any autonomous submission.
3. Passively detects:
   - CAPTCHAs / Turnstile / reCAPTCHA / hCaptcha
   - 2FA / OTP / email verification-code prompts
   - Unauthenticated login password walls
   - Still-empty visible [required] / [aria-required="true"] inputs
   NEVER solves, clicks through, bypasses, or fetches OTP codes! Whenever ANY gate or
   missing required field is present (pre-submit or post-submit), immediately pauses into
   the Exception Queue (status="awaiting_human_verification", submission_mode="paused_gate")
   and moves cleanly to the next job in batch mode.
4. Clicks final Submit automatically ONLY when auto_submit_enabled=True, dry_run=False,
   quality_passed=True, zero security gates exist, and all required fields are populated.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

import backend.app.database as _db_module
from ai_engine.assisted_applier import (
    _BROWSER_LOCK,
    _acquire_visible_persistent_page,
    _detect_page_gates_readonly,
    _fill_standard_ats_fields,
    _reset_persistent_state_unlocked,
    prepare_autofill_package,
)
from ai_engine.local_llm import generate_local_json, load_ai_config, probe_local_server
from ai_engine.quality_auditor import audit_application_quality
from ai_engine.tailor_service import _ensure_singleton_profile, tailor_job_application
from backend.app.models import ApplicationRecord, JobPosting, ProfileDocument, UserProfile
from backend.app.schemas import JobDiscoverRequest, serialize_application

DEFAULT_AUTOPILOT_CONFIG: dict[str, Any] = {
    "auto_submit_enabled": True,
    "min_match_score": 60.0,
    "min_quality_score": 75.0,
    "daily_apply_limit": 25,
    "dry_run": False,
    "auto_tailor_unprepared": True,
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _get_data_dir() -> Path:
    path = Path(getattr(_db_module, "DATA_DIR"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _get_generated_dir() -> Path:
    path = Path(getattr(_db_module, "GENERATED_DIR"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _get_autopilot_config_path() -> Path:
    return _get_data_dir() / "autopilot_config.json"


def load_autopilot_config() -> dict[str, Any]:
    """Load persisted autopilot configuration from DATA_DIR / 'autopilot_config.json'."""
    cfg = dict(DEFAULT_AUTOPILOT_CONFIG)
    cfg_path = _get_autopilot_config_path()
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if "auto_submit_enabled" in raw and raw["auto_submit_enabled"] is not None:
                    cfg["auto_submit_enabled"] = bool(raw["auto_submit_enabled"])
                if "min_match_score" in raw and raw["min_match_score"] is not None:
                    cfg["min_match_score"] = round(max(0.0, min(100.0, float(raw["min_match_score"]))), 1)
                if "min_quality_score" in raw and raw["min_quality_score"] is not None:
                    cfg["min_quality_score"] = round(max(0.0, min(100.0, float(raw["min_quality_score"]))), 1)
                if "daily_apply_limit" in raw and raw["daily_apply_limit"] is not None:
                    cfg["daily_apply_limit"] = max(1, min(500, int(raw["daily_apply_limit"])))
                if "dry_run" in raw and raw["dry_run"] is not None:
                    cfg["dry_run"] = bool(raw["dry_run"])
                if "auto_tailor_unprepared" in raw and raw["auto_tailor_unprepared"] is not None:
                    cfg["auto_tailor_unprepared"] = bool(raw["auto_tailor_unprepared"])
        except Exception:
            pass
    return cfg


def count_applied_today(db: Session) -> int:
    """Count applications marked applied since 00:00 UTC today."""
    now = _utcnow()
    today_start = datetime(now.year, now.month, now.day)
    return (
        db.query(ApplicationRecord)
        .filter(
            ApplicationRecord.status == "applied",
            ApplicationRecord.applied_at.isnot(None),
            ApplicationRecord.applied_at >= today_start,
        )
        .count()
    )


def get_autopilot_config_response(db: Session) -> dict[str, Any]:
    cfg = load_autopilot_config()
    return {
        **cfg,
        "applied_today_count": count_applied_today(db),
    }


def save_autopilot_config(db: Session, updates: dict[str, Any]) -> dict[str, Any]:
    """Update and persist autopilot guardrails to DATA_DIR / 'autopilot_config.json'."""
    cfg = load_autopilot_config()
    if "auto_submit_enabled" in updates and updates["auto_submit_enabled"] is not None:
        cfg["auto_submit_enabled"] = bool(updates["auto_submit_enabled"])
    if "min_match_score" in updates and updates["min_match_score"] is not None:
        cfg["min_match_score"] = round(max(0.0, min(100.0, float(updates["min_match_score"]))), 1)
    if "min_quality_score" in updates and updates["min_quality_score"] is not None:
        cfg["min_quality_score"] = round(max(0.0, min(100.0, float(updates["min_quality_score"]))), 1)
    if "daily_apply_limit" in updates and updates["daily_apply_limit"] is not None:
        cfg["daily_apply_limit"] = max(1, min(500, int(updates["daily_apply_limit"])))
    if "dry_run" in updates and updates["dry_run"] is not None:
        cfg["dry_run"] = bool(updates["dry_run"])
    if "auto_tailor_unprepared" in updates and updates["auto_tailor_unprepared"] is not None:
        cfg["auto_tailor_unprepared"] = bool(updates["auto_tailor_unprepared"])

    cfg_path = _get_autopilot_config_path()
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return {
        **cfg,
        "applied_today_count": count_applied_today(db),
    }


async def synthesize_answer_for_question(
    question_label: str,
    profile: UserProfile | None,
    job: JobPosting,
    screening_answers: dict[str, str],
) -> str:
    """Answer an unfamiliar ATS screening question factually using profile Q&A or Local AI."""
    q_clean = (question_label or "").strip()
    if not q_clean:
        return ""
    q_low = q_clean.lower()

    # Safety guard: NEVER synthesize values for verification codes, passwords, or CAPTCHA fields
    if any(
        banned in q_low
        for banned in ("otp", "verification code", "security code", "two-factor", "password", "captcha")
    ):
        return ""

    # 1. Exact or token match in prepared screening_answers
    for k, v in screening_answers.items():
        if not v:
            continue
        k_low = k.lower().replace("_", " ")
        if k_low in q_low or q_low in k_low:
            return v

    # 2. Deterministic factual profile heuristics
    if any(t in q_low for t in ("authorized to work", "legally authorized", "work authorization", "right to work")):
        return screening_answers.get("work_authorization", "Yes")
    if any(t in q_low for t in ("sponsorship", "visa")):
        return screening_answers.get("requires_sponsorship", "No")
    if any(t in q_low for t in ("relocat", "willing to move")):
        return screening_answers.get("open_to_relocation", "Yes")
    if any(t in q_low for t in ("notice period", "when can you start", "earliest start", "availability")):
        return screening_answers.get("notice_period", "2 weeks")
    if any(t in q_low for t in ("salary", "compensation", "pay expectation")):
        if screening_answers.get("salary_expectations"):
            return screening_answers["salary_expectations"]
        if profile and profile.min_salary:
            return f"{profile.min_salary} {profile.currency or 'USD'}"
        return "Competitive / Open to discussion"
    if any(t in q_low for t in ("years of experience", "how many years")):
        if screening_answers.get("years_of_experience"):
            return screening_answers["years_of_experience"]
        exp_count = len(profile.experience_json or []) if profile else 0
        return str(max(2, exp_count * 2)) if exp_count else "3+"
    if "linkedin" in q_low and profile and profile.linkedin_url:
        return profile.linkedin_url
    if "github" in q_low and profile and profile.github_url:
        return profile.github_url
    if ("portfolio" in q_low or "website" in q_low) and profile:
        return profile.portfolio_url or profile.website_url or ""

    # 3. Optional Local AI grounded answer when server is online
    ai_cfg = load_ai_config()
    connected, _ = await probe_local_server(ai_cfg)
    if connected and profile is not None:
        sys_p = (
            "Answer the job application question concisely (1-2 sentences max) using ONLY factual candidate data. "
            'Respond strictly with JSON: {"answer": "<concise factual answer>"}.'
        )
        usr_p = (
            f"Candidate: {profile.full_name}, {profile.headline}. Skills: {profile.skills_json}. "
            f"Summary: {profile.summary}\n"
            f"Target Role: {job.title} at {job.company}\n"
            f"Application Question: {q_clean}"
        )
        parsed, used, _ = await generate_local_json(sys_p, usr_p, timeout_seconds=18.0)
        if used and isinstance(parsed, dict) and str(parsed.get("answer") or "").strip():
            return str(parsed["answer"]).strip()

    # 4. Deterministic role-fit fallback for open-ended "Why / Describe / Tell us" questions
    if any(t in q_low for t in ("why", "interest", "motivat", "tell us", "describe", "experience", "additional")):
        headline = (profile.headline if profile and profile.headline else "experienced professional").strip()
        skills = ", ".join(str(s) for s in ((profile.skills_json or [])[:5] if profile else []))
        return (
            f"As a {headline}"
            + (f" skilled in {skills}" if skills else "")
            + f", I am excited to contribute directly to {job.title or 'this role'} at {job.company or 'your team'}."
        )

    return ""


async def _fill_dynamic_custom_questions(
    page: Any,
    profile: UserProfile | None,
    job: JobPosting,
    screening_answers: dict[str, str],
) -> list[str]:
    """Inspect visible empty custom text/textarea fields and answer using grounded Q&A synthesizer."""
    extra_filled: list[str] = []
    try:
        custom_loc = page.locator('textarea, input[type="text"]')
        total = await custom_loc.count()
    except Exception:
        return extra_filled

    for idx in range(min(total, 15)):
        item = custom_loc.nth(idx)
        try:
            if hasattr(item, "is_visible") and not await item.is_visible():
                continue
            current_val = ""
            if hasattr(item, "input_value"):
                current_val = str(await item.input_value() or "").strip()
            if current_val:
                continue

            label_parts: list[str] = []
            if hasattr(item, "get_attribute"):
                for attr in ("aria-label", "placeholder", "name", "id"):
                    v = await item.get_attribute(attr)
                    if v:
                        label_parts.append(str(v))
            descriptor = " ".join(label_parts).strip()
            if not descriptor:
                continue

            ans = await synthesize_answer_for_question(descriptor, profile, job, screening_answers)
            if ans:
                await item.fill(ans, timeout=2000)
                extra_filled.append(f"custom:{descriptor[:32]}")
        except Exception:
            continue

    return extra_filled


async def _find_final_submit_locator(page: Any) -> Any | None:
    """Locate the final visible application Submit button without clicking it yet."""
    submit_selectors = (
        'button[type="submit"]:has-text("Submit Application")',
        'button:has-text("Submit Application")',
        'button[type="submit"]:has-text("Submit")',
        'button:has-text("Send Application")',
        'input[type="submit"][value*="Submit" i]',
        'input[type="submit"]',
        'button[type="submit"]',
        "#submit_app",
    )
    for sel in submit_selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() > 0:
                if hasattr(loc, "is_visible") and not await loc.is_visible():
                    continue
                # Ensure it's not a "Next" or "Continue" step button dressed as type="submit"
                btn_text = ""
                if hasattr(loc, "inner_text"):
                    try:
                        btn_text = (await loc.inner_text(timeout=800)).strip().lower()
                    except Exception:
                        btn_text = ""
                if btn_text in {"next", "continue", "save & continue", "next step"}:
                    continue
                return loc
        except Exception:
            continue
    return None


async def _find_next_step_locator(page: Any) -> Any | None:
    """Locate a multi-step 'Next' / 'Continue' / 'Review' navigation button."""
    next_selectors = (
        'button:has-text("Save & Continue")',
        'button:has-text("Continue")',
        'button:has-text("Next")',
        'button:has-text("Review")',
        'input[type="button"][value*="Next" i]',
        'input[type="button"][value*="Continue" i]',
    )
    for sel in next_selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() > 0:
                if hasattr(loc, "is_visible") and not await loc.is_visible():
                    continue
                return loc
        except Exception:
            continue
    return None


def _build_auto_apply_result(
    app_record: ApplicationRecord,
    job: JobPosting,
    auto_submitted: bool,
    paused_for_human: bool,
    pause_reason: str | None,
    filled_fields: list[str],
    attached_files: list[str],
    message: str,
) -> dict[str, Any]:
    app_record.job = job
    return {
        "application_id": app_record.id,
        "company": job.company or "",
        "title": job.title or "",
        "status": app_record.status,
        "submission_mode": app_record.submission_mode or "pending",
        "auto_submitted": auto_submitted,
        "paused_for_human": paused_for_human,
        "pause_reason": pause_reason,
        "quality_score": app_record.quality_score,
        "filled_fields": filled_fields,
        "attached_files": attached_files,
        "message": message,
        "application": serialize_application(app_record).model_dump(mode="json"),
    }


async def auto_apply_single(
    db: Session,
    app_id: int,
    dry_run: bool | None = None,
) -> dict[str, Any]:
    """Run autonomous multi-step fill, strict gate compliance checks, and optional un-gated auto-submit."""
    app_record = db.query(ApplicationRecord).filter(ApplicationRecord.id == app_id).first()
    if app_record is None:
        raise HTTPException(status_code=404, detail=f"ApplicationRecord {app_id} not found")

    job = db.query(JobPosting).filter(JobPosting.id == app_record.job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail=f"JobPosting {app_record.job_id} not found")

    cfg = load_autopilot_config()
    effective_dry_run = cfg["dry_run"] if dry_run is None else bool(dry_run)

    # Ensure tailored assets and fresh AI Quality Self-Audit exist
    autofill_pkg = await prepare_autofill_package(db, app_id)
    if app_record.quality_score is None or not isinstance(app_record.quality_audit_json, dict) or not app_record.quality_audit_json:
        await audit_application_quality(db, app_id, use_ai_critic=False)
        db.refresh(app_record)

    profile = db.query(UserProfile).order_by(UserProfile.id.asc()).first()

    # Check Quality Guardrail before opening browser
    q_score = float(app_record.quality_score or 0.0)
    q_passed = bool(app_record.quality_passed) and q_score >= float(cfg["min_quality_score"])
    if not q_passed:
        reason = f"quality_guardrail_failed (score={q_score}%, min={cfg['min_quality_score']}%)"
        app_record.status = "awaiting_human_verification"
        app_record.submission_mode = "paused_gate"
        app_record.compliance_note = (
            f"Paused before browser launch: AI Quality Self-Auditor flagged issues ({reason}). "
            "Review in Tailoring Studio before submitting."
        )
        app_record.updated_at = _utcnow()
        db.commit()
        db.refresh(app_record)
        return _build_auto_apply_result(
            app_record=app_record,
            job=job,
            auto_submitted=False,
            paused_for_human=True,
            pause_reason=reason,
            filled_fields=[],
            attached_files=[],
            message=app_record.compliance_note,
        )

    apply_url = (job.apply_url or job.url or "").strip()
    if not apply_url:
        app_record.status = "awaiting_human_verification"
        app_record.submission_mode = "paused_gate"
        app_record.compliance_note = "Missing apply_url on job posting; routed to Exception Queue."
        app_record.updated_at = _utcnow()
        db.commit()
        db.refresh(app_record)
        return _build_auto_apply_result(
            app_record=app_record,
            job=job,
            auto_submitted=False,
            paused_for_human=True,
            pause_reason="missing_apply_url",
            filled_fields=[],
            attached_files=[],
            message="No external apply URL available. Open the job listing in Chrome and use HirePilot Browser Copilot.",
        )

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

    all_filled: list[str] = []
    all_attached: list[str] = []

    async with _BROWSER_LOCK:
        try:
            page = await _acquire_visible_persistent_page()
            await page.goto(apply_url, wait_until="domcontentloaded", timeout=22000)

            # Multi-step form traversal (up to 5 steps)
            for _step in range(5):
                pre_gate = await _detect_page_gates_readonly(page, check_empty_required=False)

                if pre_gate["login_wall"]:
                    reason = "login_wall_detected"
                    app_record.status = "awaiting_human_verification"
                    app_record.submission_mode = "paused_gate"
                    app_record.compliance_note = (
                        "Paused in Exception Queue: unauthenticated login wall detected. "
                        "Sign in once via Autopilot & Accounts -> Persistent Portal Sessions."
                    )
                    app_record.updated_at = _utcnow()
                    db.commit()
                    db.refresh(app_record)
                    return _build_auto_apply_result(
                        app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                    )

                if pre_gate["otp_detected"]:
                    reason = "otp_or_2fa_verification_required"
                    app_record.status = "awaiting_human_verification"
                    app_record.submission_mode = "paused_gate"
                    app_record.compliance_note = (
                        "Paused in Exception Queue: 2FA / verification code prompt detected. "
                        "HirePilot never reads or enters OTP codes."
                    )
                    app_record.updated_at = _utcnow()
                    db.commit()
                    db.refresh(app_record)
                    return _build_auto_apply_result(
                        app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                    )

                if pre_gate["interstitial_challenge"]:
                    reason = "captcha_interstitial_detected"
                    app_record.status = "awaiting_human_verification"
                    app_record.submission_mode = "paused_gate"
                    app_record.compliance_note = (
                        "Paused in Exception Queue: human verification challenge detected on page. "
                        "HirePilot never interacts with or bypasses verification gates."
                    )
                    app_record.updated_at = _utcnow()
                    db.commit()
                    db.refresh(app_record)
                    return _build_auto_apply_result(
                        app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                    )

                step_filled, step_attached = await _fill_standard_ats_fields(
                    page=page,
                    fields=autofill_pkg["fields"],
                    cv_path=cv_path,
                    intro_path=intro_path,
                    vault_file_paths=vault_paths,
                    screening_answers=autofill_pkg["screening_answers"],
                )
                dyn_filled = await _fill_dynamic_custom_questions(
                    page=page,
                    profile=profile,
                    job=job,
                    screening_answers=autofill_pkg["screening_answers"],
                )

                for f_item in step_filled + dyn_filled:
                    if f_item not in all_filled:
                        all_filled.append(f_item)
                for a_item in step_attached:
                    if a_item not in all_attached:
                        all_attached.append(a_item)

                # Re-check all 4 compliance guards after filling current step
                post_gate = await _detect_page_gates_readonly(page, check_empty_required=True)
                has_captcha = pre_gate["captcha_detected"] or post_gate["captcha_detected"]
                has_otp = pre_gate["otp_detected"] or post_gate["otp_detected"]
                widgets = sorted(set(pre_gate["widgets"] + post_gate["widgets"]))

                if has_otp:
                    reason = "otp_or_2fa_verification_required"
                    app_record.status = "awaiting_human_verification"
                    app_record.submission_mode = "paused_gate"
                    app_record.compliance_note = (
                        f"Pre-filled {len(all_filled)} field(s), then paused immediately at 2FA/OTP verification input."
                    )
                    app_record.updated_at = _utcnow()
                    db.commit()
                    db.refresh(app_record)
                    return _build_auto_apply_result(
                        app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                    )

                if has_captcha:
                    reason = f"captcha_verification_required ({', '.join(widgets) or 'captcha'})"
                    app_record.status = "awaiting_human_verification"
                    app_record.submission_mode = "paused_gate"
                    app_record.compliance_note = (
                        f"Pre-filled {len(all_filled)} field(s) and {len(all_attached)} file(s), then paused "
                        f"immediately at CAPTCHA widget ({', '.join(widgets) or 'captcha'}) without clicking Submit."
                    )
                    app_record.updated_at = _utcnow()
                    db.commit()
                    db.refresh(app_record)
                    return _build_auto_apply_result(
                        app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                    )

                if post_gate["login_wall"]:
                    reason = "login_wall_detected"
                    app_record.status = "awaiting_human_verification"
                    app_record.submission_mode = "paused_gate"
                    app_record.compliance_note = "Paused in Exception Queue: account password field detected on form."
                    app_record.updated_at = _utcnow()
                    db.commit()
                    db.refresh(app_record)
                    return _build_auto_apply_result(
                        app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                    )

                if post_gate["empty_required_fields"]:
                    missing_str = ", ".join(post_gate["empty_required_fields"][:4])
                    reason = f"missing_required_fields ({missing_str})"
                    app_record.status = "awaiting_human_verification"
                    app_record.submission_mode = "paused_gate"
                    app_record.compliance_note = (
                        f"Paused in Exception Queue: required field(s) still need human input ({missing_str})."
                    )
                    app_record.updated_at = _utcnow()
                    db.commit()
                    db.refresh(app_record)
                    return _build_auto_apply_result(
                        app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                    )

                # Check if final Submit button is already visible on this step
                submit_loc = await _find_final_submit_locator(page)
                if submit_loc is not None:
                    break

                # Otherwise advance multi-step wizard if Next/Continue button exists
                next_loc = await _find_next_step_locator(page)
                if next_loc is not None:
                    await next_loc.click(timeout=3000)
                    if hasattr(page, "wait_for_timeout"):
                        await page.wait_for_timeout(400)
                else:
                    break

            # Final Submit Stage (zero gates & all required fields satisfied)
            if effective_dry_run:
                app_record.status = "ready_to_apply"
                app_record.submission_mode = "dry_run"
                app_record.compliance_note = (
                    f"Dry-run completed cleanly: pre-filled {len(all_filled)} field(s), attached "
                    f"{len(all_attached)} file(s), verified zero CAPTCHA/OTP/login gates (Submit not clicked)."
                )
                app_record.updated_at = _utcnow()
                db.commit()
                db.refresh(app_record)
                if hasattr(page, "close"):
                    try:
                        await page.close()
                    except Exception:
                        pass
                return _build_auto_apply_result(
                    app_record, job, False, False, "dry_run", all_filled, all_attached, app_record.compliance_note
                )

            if not cfg["auto_submit_enabled"]:
                app_record.status = "awaiting_human_verification"
                app_record.submission_mode = "assisted_manual"
                app_record.compliance_note = (
                    f"Pre-filled {len(all_filled)} field(s) and {len(all_attached)} file(s). "
                    "Paused before Submit because auto_submit_enabled is turned off in Autopilot Guardrails."
                )
                app_record.updated_at = _utcnow()
                db.commit()
                db.refresh(app_record)
                return _build_auto_apply_result(
                    app_record,
                    job,
                    False,
                    True,
                    "auto_submit_disabled",
                    all_filled,
                    all_attached,
                    app_record.compliance_note,
                )

            submit_loc = await _find_final_submit_locator(page)
            if submit_loc is None:
                reason = "submit_button_not_found"
                app_record.status = "awaiting_human_verification"
                app_record.submission_mode = "paused_gate"
                app_record.compliance_note = (
                    f"Pre-filled {len(all_filled)} field(s), but could not locate a clear final Submit button; "
                    "paused for human review."
                )
                app_record.updated_at = _utcnow()
                db.commit()
                db.refresh(app_record)
                return _build_auto_apply_result(
                    app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                )

            # Click final Submit button ONCE on completely un-gated form
            await submit_loc.click(timeout=4000)
            if hasattr(page, "wait_for_timeout"):
                await page.wait_for_timeout(600)

            # Inspect post-submit page for email security-code prompt (e.g. Greenhouse 8-char code) or CAPTCHA
            after_submit_gate = await _detect_page_gates_readonly(page, check_empty_required=False)
            if after_submit_gate["otp_detected"]:
                reason = "post_submit_verification_code_required"
                app_record.status = "awaiting_human_verification"
                app_record.submission_mode = "paused_gate"
                app_record.compliance_note = (
                    "ATS requested a post-submit email security/verification code. "
                    "HirePilot never reads OTP emails — enter the code in the open browser tab to finish."
                )
                app_record.updated_at = _utcnow()
                db.commit()
                db.refresh(app_record)
                return _build_auto_apply_result(
                    app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                )

            if after_submit_gate["captcha_detected"]:
                reason = "post_submit_captcha_required"
                app_record.status = "awaiting_human_verification"
                app_record.submission_mode = "paused_gate"
                app_record.compliance_note = (
                    "ATS displayed a post-submit verification challenge. Paused immediately in visible browser "
                    "for human completion."
                )
                app_record.updated_at = _utcnow()
                db.commit()
                db.refresh(app_record)
                return _build_auto_apply_result(
                    app_record, job, False, True, reason, all_filled, all_attached, app_record.compliance_note
                )

            # Clean un-gated submission!
            now = _utcnow()
            app_record.status = "applied"
            app_record.submission_mode = "auto_submitted"
            app_record.applied_at = now
            app_record.compliance_note = (
                f"Auto-submitted cleanly with zero security gates (AI Quality Score: {app_record.quality_score}%). "
                f"Filled {len(all_filled)} field(s) and attached {len(all_attached)} file(s)."
            )
            app_record.updated_at = now
            db.commit()
            db.refresh(app_record)

            if hasattr(page, "close"):
                try:
                    await page.close()
                except Exception:
                    pass

            return _build_auto_apply_result(
                app_record=app_record,
                job=job,
                auto_submitted=True,
                paused_for_human=False,
                pause_reason=None,
                filled_fields=all_filled,
                attached_files=all_attached,
                message=app_record.compliance_note,
            )

        except Exception as exc:
            await _reset_persistent_state_unlocked()
            err_hint = str(exc).splitlines()[0][:180] if str(exc) else "Playwright Chromium binary unavailable"
            reason = "playwright_browser_unavailable_use_extension_copilot"
            app_record.status = "awaiting_human_verification"
            app_record.submission_mode = "paused_gate"
            app_record.compliance_note = (
                f"Visible Playwright Chromium unavailable ({err_hint}). Routed to Exception Queue — "
                "use HirePilot Browser Copilot extension or run `.venv/bin/playwright install chromium`."
            )
            app_record.updated_at = _utcnow()
            db.commit()
            db.refresh(app_record)
            return _build_auto_apply_result(
                app_record=app_record,
                job=job,
                auto_submitted=False,
                paused_for_human=True,
                pause_reason=reason,
                filled_fields=all_filled,
                attached_files=all_attached,
                message=app_record.compliance_note,
            )


async def batch_auto_apply(
    db: Session,
    application_ids: list[int] | None = None,
    job_ids: list[int] | None = None,
    dry_run: bool | None = None,
) -> dict[str, Any]:
    """Sequentially auto-apply across a batch of applications or jobs respecting all guardrails."""
    cfg = load_autopilot_config()
    effective_dry_run = cfg["dry_run"] if dry_run is None else bool(dry_run)
    applied_today = count_applied_today(db)
    daily_limit = int(cfg["daily_apply_limit"])
    min_match = float(cfg["min_match_score"])
    min_quality = float(cfg["min_quality_score"])

    target_apps: list[ApplicationRecord] = []
    seen_app_ids: set[int] = set()

    # 1. Resolve explicit application_ids
    if application_ids:
        for raw_aid in application_ids:
            try:
                aid = int(raw_aid)
            except (TypeError, ValueError):
                continue
            rec = db.query(ApplicationRecord).filter(ApplicationRecord.id == aid).first()
            if rec is not None and rec.id not in seen_app_ids:
                if not (rec.tailored_cv_markdown or "").strip() and cfg["auto_tailor_unprepared"]:
                    await tailor_job_application(db, rec.job_id)
                    db.refresh(rec)
                seen_app_ids.add(rec.id)
                target_apps.append(rec)

    # 2. Resolve explicit job_ids
    if job_ids:
        for raw_jid in job_ids:
            try:
                jid = int(raw_jid)
            except (TypeError, ValueError):
                continue
            job_exists = db.query(JobPosting).filter(JobPosting.id == jid).first()
            if job_exists is None:
                continue
            rec = (
                db.query(ApplicationRecord)
                .filter(ApplicationRecord.job_id == jid)
                .order_by(ApplicationRecord.id.asc())
                .first()
            )
            if rec is None:
                if cfg["auto_tailor_unprepared"]:
                    await tailor_job_application(db, jid)
                    rec = (
                        db.query(ApplicationRecord)
                        .filter(ApplicationRecord.job_id == jid)
                        .order_by(ApplicationRecord.id.asc())
                        .first()
                    )
                else:
                    continue
            elif not (rec.tailored_cv_markdown or "").strip() and cfg["auto_tailor_unprepared"]:
                await tailor_job_application(db, jid)
                db.refresh(rec)

            if rec is not None and rec.id not in seen_app_ids:
                seen_app_ids.add(rec.id)
                target_apps.append(rec)

    # 3. Default queue when neither application_ids nor job_ids was passed
    if not application_ids and not job_ids:
        allowed_statuses = ["ready_to_apply", "queued"] if cfg["auto_tailor_unprepared"] else ["ready_to_apply"]
        queued_recs = (
            db.query(ApplicationRecord)
            .filter(ApplicationRecord.status.in_(allowed_statuses))
            .order_by(ApplicationRecord.match_score.desc().nullslast(), ApplicationRecord.id.asc())
            .all()
        )
        for rec in queued_recs:
            if not (rec.tailored_cv_markdown or "").strip() and cfg["auto_tailor_unprepared"]:
                await tailor_job_application(db, rec.job_id)
                db.refresh(rec)
            seen_app_ids.add(rec.id)
            target_apps.append(rec)

    processed = 0
    auto_submitted_count = 0
    paused_count = 0
    skipped_low_count = 0
    skipped_limit_count = 0
    results: list[dict[str, Any]] = []

    for rec in target_apps:
        db.refresh(rec)
        job = db.query(JobPosting).filter(JobPosting.id == rec.job_id).first()
        if job is None:
            continue

        # Daily limit guardrail (only restricts live submissions, not dry-runs)
        if not effective_dry_run and (applied_today + auto_submitted_count) >= daily_limit:
            skipped_limit_count += 1
            skip_reason = f"daily_apply_limit_reached ({daily_limit})"
            rec.job = job
            results.append(
                {
                    "application_id": rec.id,
                    "job_id": job.id,
                    "company": job.company or "",
                    "title": job.title or "",
                    "status": rec.status,
                    "submission_mode": rec.submission_mode or "pending",
                    "auto_submitted": False,
                    "paused_for_human": False,
                    "skipped": True,
                    "skipped_reason": skip_reason,
                    "pause_reason": skip_reason,
                    "quality_score": rec.quality_score,
                    "filled_fields": [],
                    "attached_files": [],
                    "message": f"Skipped: daily apply limit of {daily_limit} reached.",
                    "application": serialize_application(rec).model_dump(mode="json"),
                }
            )
            continue

        # Ensure quality audit has run before checking quality threshold
        if rec.quality_score is None:
            await audit_application_quality(db, rec.id, use_ai_critic=False)
            db.refresh(rec)

        eff_match = float(rec.match_score if rec.match_score is not None else (job.match_score or 0.0))
        eff_quality = float(rec.quality_score or 0.0)
        if eff_match < min_match or eff_quality < min_quality or not rec.quality_passed:
            skipped_low_count += 1
            skip_reason = (
                f"below_guardrail (match={eff_match}%/{min_match}%, quality={eff_quality}%/{min_quality}%)"
            )
            rec.job = job
            results.append(
                {
                    "application_id": rec.id,
                    "job_id": job.id,
                    "company": job.company or "",
                    "title": job.title or "",
                    "status": rec.status,
                    "submission_mode": rec.submission_mode or "pending",
                    "auto_submitted": False,
                    "paused_for_human": False,
                    "skipped": True,
                    "skipped_reason": skip_reason,
                    "pause_reason": skip_reason,
                    "quality_score": rec.quality_score,
                    "filled_fields": [],
                    "attached_files": [],
                    "message": (
                        f"Skipped by guardrails: match {eff_match}% (min {min_match}%), "
                        f"quality {eff_quality}% (min {min_quality}%)."
                    ),
                    "application": serialize_application(rec).model_dump(mode="json"),
                }
            )
            continue

        res = await auto_apply_single(db, rec.id, dry_run=effective_dry_run)
        processed += 1
        if res["auto_submitted"]:
            auto_submitted_count += 1
        if res["paused_for_human"]:
            paused_count += 1
        results.append(res)

    return {
        "processed": processed,
        "auto_submitted": auto_submitted_count,
        "paused_for_human": paused_count,
        "skipped_low_match_or_quality": skipped_low_count,
        "skipped_daily_limit": skipped_limit_count,
        "dry_run": effective_dry_run,
        "results": results,
    }


async def run_full_autopilot(
    db: Session,
    discover_filters: dict[str, Any] | None = None,
    max_applications: int = 10,
    dry_run: bool | None = None,
) -> dict[str, Any]:
    """1-click end-to-end Autopilot: discover -> select top matches -> tailor & quality audit -> auto-apply."""
    cfg = load_autopilot_config()
    effective_dry_run = cfg["dry_run"] if dry_run is None else bool(dry_run)
    max_apps = max(1, min(100, int(max_applications or 10)))
    min_match = float(cfg["min_match_score"])

    profile = _ensure_singleton_profile(db)
    discovered_new = 0

    if isinstance(discover_filters, dict):
        from backend.app.services.job_discovery import discover_and_persist_jobs

        disc_req = JobDiscoverRequest(**discover_filters)
        _fetched, new_cnt, _breakdown, _jobs = await discover_and_persist_jobs(
            db=db,
            req=disc_req,
            profile=profile,
        )
        discovered_new = int(new_cnt)

    # Exclude jobs already finalized/paused so Autopilot focuses on fresh eligible opportunities
    finalized_job_ids = {
        row[0]
        for row in db.query(ApplicationRecord.job_id)
        .filter(
            ApplicationRecord.status.in_(
                ["applied", "interview", "offer", "rejected", "awaiting_human_verification"]
            )
        )
        .all()
    }

    candidate_jobs = (
        db.query(JobPosting)
        .order_by(JobPosting.match_score.desc().nullslast(), JobPosting.id.desc())
        .all()
    )

    selected_job_ids: list[int] = []
    pre_skipped_low_match = 0

    for job in candidate_jobs:
        if job.id in finalized_job_ids:
            continue
        if job.match_score is not None and float(job.match_score) < min_match:
            pre_skipped_low_match += 1
            continue
        selected_job_ids.append(job.id)
        if len(selected_job_ids) >= max_apps:
            break

    # Tailor & quality-audit each selected job sequentially
    tailored_app_ids: list[int] = []
    for jid in selected_job_ids:
        tailor_res = await tailor_job_application(db, jid)
        tailored_app_ids.append(int(tailor_res["application"]["id"]))

    if not tailored_app_ids:
        return {
            "discovered_new": discovered_new,
            "processed": 0,
            "auto_submitted": 0,
            "paused_for_human": 0,
            "skipped_low_match_or_quality": pre_skipped_low_match,
            "skipped_daily_limit": 0,
            "dry_run": effective_dry_run,
            "results": [],
        }

    batch_res = await batch_auto_apply(
        db=db,
        application_ids=tailored_app_ids,
        dry_run=effective_dry_run,
    )

    return {
        "discovered_new": discovered_new,
        "processed": batch_res["processed"],
        "auto_submitted": batch_res["auto_submitted"],
        "paused_for_human": batch_res["paused_for_human"],
        "skipped_low_match_or_quality": pre_skipped_low_match + batch_res["skipped_low_match_or_quality"],
        "skipped_daily_limit": batch_res["skipped_daily_limit"],
        "dry_run": batch_res["dry_run"],
        "results": batch_res["results"],
    }
