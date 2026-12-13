"""AI CV & Document Quality Self-Auditor for HirePilot Local AI.

Runs automatically inside tailor_job_application after PDF generation and on-demand
via POST /api/ai/audit/{app_id}.

Two-layer quality audit:
1. Deterministic Grounding & Integrity Audit:
   - Placeholder scan & auto-remediation ([Company], [Your Name], [Role], TODO,
     <insert...>, Lorem ipsum) with automatic PDF re-rendering when fixes are applied.
   - Anti-hallucination grounding check: verifies candidate identity/email match
     UserProfile and verifies employers/institutions in tailored_cv_markdown are
     grounded in the candidate's factual profile or uploaded Master CV (flagging any
     ungrounded/fabricated employer such as falsely claiming past employment at the
     target job's company).
   - ATS keyword alignment check against JobPosting requirements.
   - Physical PDF integrity check (both CV and Intro Letter PDFs exist on disk, non-empty,
     and begin with valid %PDF- magic bytes).
   - Vault attachment coverage check against documents requested in the job posting.
2. Optional Local AI Critic Pass (when Ollama / OpenAI-compatible server is connected):
   - Evaluates executive clarity, tone, and tailoring sharpness in JSON mode without ever
     overriding deterministic grounding or PDF safety checks.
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
from ai_engine.local_llm import generate_local_json, load_ai_config, probe_local_server
from ai_engine.pdf_generator import render_cv_pdf, render_intro_letter_pdf
from backend.app.models import ApplicationRecord, JobPosting, ProfileDocument, UserProfile
from backend.app.schemas import serialize_application

_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")


def _get_data_dir() -> Path:
    path = Path(getattr(_db_module, "DATA_DIR"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _get_generated_dir() -> Path:
    path = Path(getattr(_db_module, "GENERATED_DIR"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read_min_quality_threshold() -> float:
    """Read min_quality_score from autopilot_config.json if present (default 75.0)."""
    cfg_path = _get_data_dir() / "autopilot_config.json"
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("min_quality_score") is not None:
                return max(0.0, min(100.0, float(data["min_quality_score"])))
        except Exception:
            pass
    return 75.0


def _remediate_placeholders(
    text: str,
    doc_label: str,
    candidate_name: str,
    company_name: str,
    job_title: str,
    fixes_applied: list[str],
) -> tuple[str, bool]:
    """Scan and auto-replace leftover template placeholders. Returns (cleaned_text, was_modified)."""
    if not text:
        return text, False

    working = text
    modified = False

    replacement_rules: list[tuple[str, str, str]] = [
        (r"\[(?:Company|Company Name|Employer|Organization)\]", company_name, "[Company]"),
        (r"\{\{\s*company\s*\}\}|\{\s*company\s*\}", company_name, "{company}"),
        (r"<\s*(?:insert\s+)?company(?:\s+name)?\s*>", company_name, "<company>"),
        (
            r"\[(?:Your Name|Candidate Name|Full Name|Name)\]",
            candidate_name,
            "[Your Name]",
        ),
        (
            r"\{\{\s*(?:name|full_name)\s*\}\}|\{\s*(?:name|full_name)\s*\}",
            candidate_name,
            "{name}",
        ),
        (r"<\s*(?:insert\s+)?(?:your\s+)?name\s*>", candidate_name, "<insert name>"),
        (
            r"\[(?:Role|Job Title|Position|Target Role)\]",
            job_title,
            "[Role]",
        ),
        (
            r"\{\{\s*(?:role|title|job_title)\s*\}\}|\{\s*(?:role|title|job_title)\s*\}",
            job_title,
            "{role}",
        ),
        (r"<\s*(?:insert\s+)?(?:role|job\s+title|position)\s*>", job_title, "<insert role>"),
    ]

    for pattern, replacement_val, label_token in replacement_rules:
        if replacement_val and re.search(pattern, working, flags=re.IGNORECASE):
            working = re.sub(pattern, replacement_val, working, flags=re.IGNORECASE)
            modified = True
            fixes_applied.append(
                f"Auto-replaced placeholder {label_token} with '{replacement_val}' in {doc_label}."
            )

    # Generic leftover markers: <insert ...>, [insert ...], TODO:, Lorem ipsum
    generic_patterns: list[tuple[str, str]] = [
        (r"<insert[^>]*>", "<insert...>"),
        (r"\[insert[^\]]*\]", "[insert...]"),
        (r"\bTODO\s*:?[^\n]*", "TODO"),
        (r"\bLorem ipsum(?:\s+dolor\s+sit\s+amet)?[^\n.]*\.?", "Lorem ipsum"),
    ]
    for pattern, marker_name in generic_patterns:
        if re.search(pattern, working, flags=re.IGNORECASE):
            working = re.sub(pattern, "", working, flags=re.IGNORECASE)
            working = re.sub(r"[ \t]{2,}", " ", working)
            working = re.sub(r"\n{3,}", "\n\n", working).strip()
            modified = True
            fixes_applied.append(f"Removed leftover placeholder '{marker_name}' from {doc_label}.")

    return working, modified


def _has_residual_placeholders(text: str) -> bool:
    if not text:
        return False
    residual_patterns = (
        r"\[(?:Company|Your Name|Candidate Name|Job Title|Role|Insert[^\]]*)\]",
        r"<insert[^>]*>",
        r"\bLorem ipsum\b",
        r"\bTODO\s*:",
    )
    return any(re.search(pat, text, flags=re.IGNORECASE) for pat in residual_patterns)


def _check_grounding(
    cv_md: str,
    profile: UserProfile | None,
    documents: list[ProfileDocument],
    job: JobPosting,
) -> tuple[bool, list[str]]:
    """Verify tailored CV facts are grounded in UserProfile & Master CV without hallucinated employers/emails."""
    issues: list[str] = []
    if not (cv_md or "").strip():
        return False, ["Tailored CV Markdown is empty."]

    cv_lower = cv_md.lower()

    # Build factual candidate grounding corpus
    grounded_parts: list[str] = []
    candidate_name = ""
    candidate_email = ""

    if profile is not None:
        candidate_name = (profile.full_name or "").strip()
        candidate_email = (profile.email or "").strip()
        grounded_parts.extend(
            [
                candidate_name,
                candidate_email,
                profile.headline or "",
                profile.summary or "",
                json.dumps(profile.experience_json or []),
                json.dumps(profile.education_json or []),
                json.dumps(profile.projects_json or []),
                json.dumps(profile.certifications_json or []),
                json.dumps(profile.skills_json or []),
            ]
        )

    for doc in documents:
        if doc.extracted_text:
            grounded_parts.append(doc.extracted_text)

    grounded_corpus = "\n".join(grounded_parts).lower()

    # 1. Candidate name check (when user configured a non-placeholder name)
    if candidate_name and candidate_name.lower() not in {"candidate", ""}:
        name_tokens = [tok.lower() for tok in re.split(r"[\s\-]+", candidate_name) if len(tok) >= 2]
        if name_tokens and not any(tok in cv_lower for tok in name_tokens):
            issues.append(f"Candidate name '{candidate_name}' is missing from tailored CV.")

    # 2. Foreign email anti-hallucination check
    emails_in_cv = {e.lower() for e in _EMAIL_RE.findall(cv_md)}
    if candidate_email:
        allowed_emails = {candidate_email.lower()}
        allowed_emails.update(e.lower() for e in _EMAIL_RE.findall(grounded_corpus))
        foreign_emails = emails_in_cv - allowed_emails
        if foreign_emails:
            issues.append(
                f"Ungrounded email address detected in tailored CV: {', '.join(sorted(foreign_emails))}."
            )

    # 3. Experience employer grounding check inside ## Professional Experience
    exp_section_match = re.search(
        r"##\s+(?:Professional\s+Experience|Work\s+Experience|Experience)\s*\n(.+?)(?:\n##\s+|\Z)",
        cv_md,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if exp_section_match:
        exp_block = exp_section_match.group(1)
        role_headers = re.findall(r"^###\s+(.+)$", exp_block, flags=re.MULTILINE)

        known_employers: list[str] = []
        if profile and isinstance(profile.experience_json, list):
            for item in profile.experience_json:
                if isinstance(item, dict) and str(item.get("company") or "").strip():
                    known_employers.append(str(item["company"]).strip())

        target_company = (job.company or "").strip()
        target_company_in_grounding = (
            bool(target_company) and target_company.lower() in grounded_corpus
        )

        for header in role_headers:
            parts = [p.strip() for p in header.split("|") if p.strip()]
            # First check: did the LLM fabricate past employment at the target job's company?
            if (
                target_company
                and len(target_company) >= 3
                and not target_company_in_grounding
                and len(parts) >= 2
                and target_company.lower() == parts[1].lower()
            ):
                issues.append(
                    f"Hallucinated employment detected: target employer '{target_company}' listed as past work experience."
                )
                continue

            # Second check: if candidate has structured employers in profile, verify employer segment is grounded
            if known_employers and len(parts) >= 2:
                employer_seg = parts[1].lower()
                employer_tokens = [
                    w for w in re.findall(r"[a-z0-9]+", employer_seg) if len(w) >= 3
                ]
                is_grounded = (
                    employer_seg in grounded_corpus
                    or any(emp.lower() in employer_seg or employer_seg in emp.lower() for emp in known_employers)
                    or (employer_tokens and any(tok in grounded_corpus for tok in employer_tokens))
                )
                if not is_grounded:
                    issues.append(
                        f"Ungrounded employer '{parts[1]}' in tailored CV does not appear in candidate profile or Master CV."
                    )

    return len(issues) == 0, issues


def _verify_pdf_file(path_str: str | None) -> bool:
    if not path_str:
        return False
    p = Path(path_str)
    if not p.exists() or not p.is_file():
        return False
    try:
        data = p.read_bytes()
        return len(data) > 350 and data.startswith(b"%PDF-")
    except Exception:
        return False


async def audit_application_quality(
    db: Session,
    app_id: int,
    use_ai_critic: bool = True,
) -> dict[str, Any]:
    """Run two-layer quality & anti-hallucination audit on ApplicationRecord, saving audit fields."""
    from ai_engine.tailor_service import _extract_keywords_from_text, auto_select_vault_documents

    app_record = db.query(ApplicationRecord).filter(ApplicationRecord.id == app_id).first()
    if app_record is None:
        raise HTTPException(status_code=404, detail=f"ApplicationRecord {app_id} not found")

    job = db.query(JobPosting).filter(JobPosting.id == app_record.job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail=f"JobPosting {app_record.job_id} not found")

    profile = db.query(UserProfile).order_by(UserProfile.id.asc()).first()
    documents = (
        db.query(ProfileDocument)
        .order_by(ProfileDocument.is_primary.desc(), ProfileDocument.id.asc())
        .all()
    )

    candidate_name = (profile.full_name if profile and profile.full_name else "Candidate").strip()
    company_name = (job.company or "Hiring Organization").strip()
    job_title = (job.title or "Open Position").strip()
    contact_line = ""
    if profile:
        contact_line = " | ".join(
            b for b in [profile.email, profile.phone, profile.location, profile.linkedin_url] if b
        )

    issues: list[str] = []
    fixes_applied: list[str] = []

    # 1. Placeholder Scan & Auto-Remediation
    cv_md = app_record.tailored_cv_markdown or ""
    intro_txt = app_record.tailored_intro_letter_text or ""

    new_cv_md, cv_fixed = _remediate_placeholders(
        cv_md, "Tailored CV", candidate_name, company_name, job_title, fixes_applied
    )
    new_intro_txt, intro_fixed = _remediate_placeholders(
        intro_txt, "Letter of Introduction", candidate_name, company_name, job_title, fixes_applied
    )

    gen_dir = _get_generated_dir()
    cv_pdf_path = (
        Path(app_record.tailored_cv_pdf_path)
        if app_record.tailored_cv_pdf_path
        else (gen_dir / f"tailored_cv_job_{job.id}.pdf")
    )
    intro_pdf_path = (
        Path(app_record.tailored_intro_letter_pdf_path)
        if app_record.tailored_intro_letter_pdf_path
        else (gen_dir / f"intro_letter_job_{job.id}.pdf")
    )

    if cv_fixed:
        app_record.tailored_cv_markdown = new_cv_md
        cv_md = new_cv_md
        if cv_md.strip():
            render_cv_pdf(cv_md, cv_pdf_path, candidate_name=candidate_name)
            app_record.tailored_cv_pdf_path = str(cv_pdf_path)
            fixes_applied.append("Re-rendered Tailored CV PDF after placeholder remediation.")

    if intro_fixed:
        app_record.tailored_intro_letter_text = new_intro_txt
        intro_txt = new_intro_txt
        if intro_txt.strip():
            render_intro_letter_pdf(
                intro_txt,
                intro_pdf_path,
                candidate_name=candidate_name,
                contact_line=contact_line,
                company=company_name,
                job_title=job_title,
            )
            app_record.tailored_intro_letter_pdf_path = str(intro_pdf_path)
            fixes_applied.append("Re-rendered Letter of Introduction PDF after placeholder remediation.")

    no_placeholders_ok = not _has_residual_placeholders(cv_md) and not _has_residual_placeholders(intro_txt)
    if not no_placeholders_ok:
        issues.append("Unresolved template placeholder detected in tailored CV or Letter of Introduction.")

    # 2. Grounding & Anti-Hallucination Check
    grounding_ok, grounding_issues = _check_grounding(cv_md, profile, documents, job)
    issues.extend(grounding_issues)
    if not intro_txt.strip():
        grounding_ok = False
        issues.append("Tailored Letter of Introduction text is empty.")

    # 3. PDF Integrity Check (auto-render if markdown exists but PDF was missing on disk)
    if cv_md.strip() and not _verify_pdf_file(app_record.tailored_cv_pdf_path):
        try:
            render_cv_pdf(cv_md, cv_pdf_path, candidate_name=candidate_name)
            app_record.tailored_cv_pdf_path = str(cv_pdf_path)
            fixes_applied.append("Generated missing Tailored CV PDF on disk.")
        except Exception as exc:
            issues.append(f"Failed to render Tailored CV PDF: {exc}")

    if intro_txt.strip() and not _verify_pdf_file(app_record.tailored_intro_letter_pdf_path):
        try:
            render_intro_letter_pdf(
                intro_txt,
                intro_pdf_path,
                candidate_name=candidate_name,
                contact_line=contact_line,
                company=company_name,
                job_title=job_title,
            )
            app_record.tailored_intro_letter_pdf_path = str(intro_pdf_path)
            fixes_applied.append("Generated missing Letter of Introduction PDF on disk.")
        except Exception as exc:
            issues.append(f"Failed to render Letter of Introduction PDF: {exc}")

    pdfs_valid_ok = _verify_pdf_file(app_record.tailored_cv_pdf_path) and _verify_pdf_file(
        app_record.tailored_intro_letter_pdf_path
    )
    if not pdfs_valid_ok:
        issues.append("One or both tailored PDF files are missing or failed %PDF- header validation.")

    # 4. ATS Keyword Coverage Check
    reqs = job.requirements_json if isinstance(job.requirements_json, list) else []
    job_corpus = f"{job.title or ''}\n{job.description_text or ''}\n" + "\n".join(str(r) for r in reqs)
    job_keywords = _extract_keywords_from_text(job_corpus)
    combined_tailored = f"{cv_md}\n{intro_txt}".lower()

    if job_keywords:
        covered = [kw for kw in job_keywords if kw.lower() in combined_tailored]
        kw_ratio = len(covered) / len(job_keywords)
    else:
        kw_ratio = 0.85 if len(cv_md) >= 120 else 0.3

    company_mentioned = (not job.company) or (job.company.strip().lower() in combined_tailored)
    ats_keywords_ok = kw_ratio >= 0.25 and len(cv_md.strip()) >= 100
    if not ats_keywords_ok:
        issues.append(
            "Low ATS keyword density in tailored package relative to job requirements."
        )
    if not company_mentioned:
        issues.append(f"Target company '{job.company}' is not referenced in Letter of Introduction.")

    # 5. Vault Attachment Coverage Check
    expected_doc_ids = set(auto_select_vault_documents(job, documents))
    current_ids = set(
        int(i)
        for i in (app_record.attached_document_ids_json or [])
        if str(i).isdigit()
    )
    valid_vault_ids = {d.id for d in documents}
    # Auto-link any missing vault document that exists in the user's vault
    missing_from_bundle = (expected_doc_ids & valid_vault_ids) - current_ids
    if missing_from_bundle:
        merged_ids = sorted(current_ids | missing_from_bundle)
        app_record.attached_document_ids_json = merged_ids
        current_ids = set(merged_ids)
        fixes_applied.append(
            f"Auto-linked {len(missing_from_bundle)} requested Vault attachment(s): {sorted(missing_from_bundle)}."
        )

    # Check if every linked document actually exists in DB
    dangling_ids = current_ids - valid_vault_ids
    if dangling_ids:
        cleaned_ids = sorted(current_ids - dangling_ids)
        app_record.attached_document_ids_json = cleaned_ids
        current_ids = set(cleaned_ids)
        fixes_applied.append(f"Removed stale document reference(s): {sorted(dangling_ids)}.")

    attachments_ready_ok = expected_doc_ids.issubset(current_ids)

    # Compute deterministic score (0..100)
    det_score = 0.0
    if grounding_ok:
        det_score += 32.0
    if no_placeholders_ok:
        det_score += 20.0
    if pdfs_valid_ok:
        det_score += 20.0
    if ats_keywords_ok:
        det_score += min(18.0, 10.0 + kw_ratio * 8.0) + (2.0 if company_mentioned else 0.0)
    else:
        det_score += max(2.0, kw_ratio * 10.0)
    if attachments_ready_ok:
        det_score += 8.0

    final_score = round(min(100.0, max(0.0, det_score)), 1)

    # Optional Layer 2: Local AI Critic Pass when server is online and deterministic fundamentals passed
    if use_ai_critic and grounding_ok and pdfs_valid_ok:
        cfg = load_ai_config()
        connected, _models = await probe_local_server(cfg)
        if connected:
            critic_sys = (
                "You are an executive ATS resume quality auditor. Review the tailored CV and Letter of Introduction "
                "for clarity, specificity, and professional tone. Respond strictly in JSON with keys: "
                '{"critic_score": <number 0-100>, "critic_notes": [<optional short improvement strings>]}.'
            )
            critic_user = (
                f"Job: {job_title} at {company_name}\n\n"
                f"Tailored CV:\n{cv_md[:3000]}\n\n"
                f"Letter of Introduction:\n{intro_txt[:2000]}"
            )
            critic_json, critic_used, _critic_model = await generate_local_json(
                system_prompt=critic_sys,
                user_prompt=critic_user,
                timeout_seconds=25.0,
            )
            if critic_used and isinstance(critic_json, dict):
                raw_cs = critic_json.get("critic_score")
                if isinstance(raw_cs, (int, float)):
                    clamped_cs = max(0.0, min(100.0, float(raw_cs)))
                    final_score = round(0.8 * final_score + 0.2 * clamped_cs, 1)

    min_quality_score = _read_min_quality_threshold()
    checks = {
        "grounding": bool(grounding_ok),
        "no_placeholders": bool(no_placeholders_ok),
        "ats_keywords": bool(ats_keywords_ok),
        "pdfs_valid": bool(pdfs_valid_ok),
        "attachments_ready": bool(attachments_ready_ok),
    }
    quality_passed = bool(
        final_score >= min_quality_score
        and checks["grounding"]
        and checks["no_placeholders"]
        and checks["pdfs_valid"]
    )

    audit_payload: dict[str, Any] = {
        "score": final_score,
        "passed": quality_passed,
        "min_required_score": min_quality_score,
        "checks": checks,
        "issues": issues,
        "fixes_applied": fixes_applied,
        "audited_at": datetime.now(timezone.utc).isoformat(),
    }

    app_record.quality_score = final_score
    app_record.quality_passed = quality_passed
    app_record.quality_audit_json = audit_payload
    db.commit()
    db.refresh(app_record)
    app_record.job = job

    return {
        "application": serialize_application(app_record).model_dump(mode="json"),
        "audit": audit_payload,
    }
