"""Application tracking, batch queueing, partial updates, and tailored PDF download endpoints."""

import logging
import re
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session, joinedload

from backend.app import database
from backend.app.database import get_db
from backend.app.models import ApplicationRecord, JobPosting, UserProfile, utcnow
from backend.app.schemas import (
    ApplicationBatchQueueRequest,
    ApplicationBatchQueueResponse,
    ApplicationCreateRequest,
    ApplicationOut,
    ApplicationPatchRequest,
    serialize_application,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/applications", tags=["applications"])


def _safe_slug(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (text or "").strip())
    return cleaned.strip("_")[:40] or "Application"


@router.get("", response_model=list[ApplicationOut])
def list_applications(
    status: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> list[ApplicationOut]:
    """List all application records (with nested JobOut and download_urls), newest updated first."""
    query = db.query(ApplicationRecord).options(joinedload(ApplicationRecord.job))
    if status and status.strip() and status.strip().lower() != "all":
        query = query.filter(ApplicationRecord.status == status.strip())

    records = query.order_by(
        ApplicationRecord.updated_at.desc(),
        ApplicationRecord.id.desc(),
    ).all()
    return [serialize_application(rec) for rec in records]


@router.get("/{app_id}", response_model=ApplicationOut)
def get_application(app_id: int, db: Session = Depends(get_db)) -> ApplicationOut:
    """Return a single application record with nested job details and PDF download links."""
    rec = (
        db.query(ApplicationRecord)
        .options(joinedload(ApplicationRecord.job))
        .filter(ApplicationRecord.id == app_id)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Application {app_id} not found.")
    return serialize_application(rec)


@router.post("", response_model=ApplicationOut)
def create_application(
    payload: ApplicationCreateRequest,
    db: Session = Depends(get_db),
) -> ApplicationOut:
    """Create (or fetch existing) application record for a job_id."""
    job = db.query(JobPosting).filter(JobPosting.id == payload.job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {payload.job_id} not found.")

    existing = (
        db.query(ApplicationRecord)
        .options(joinedload(ApplicationRecord.job))
        .filter(ApplicationRecord.job_id == payload.job_id)
        .first()
    )
    if existing is not None:
        if payload.status:
            existing.status = payload.status
            existing.updated_at = utcnow()
            db.commit()
            db.refresh(existing)
        return serialize_application(existing)

    now = utcnow()
    rec = ApplicationRecord(
        job_id=job.id,
        status=payload.status or "queued",
        match_score=job.match_score,
        match_reasoning="",
        missing_keywords_json=[],
        tailored_cv_markdown="",
        tailored_cv_pdf_path=None,
        tailored_intro_letter_text="",
        tailored_intro_letter_pdf_path=None,
        screening_answers_generated_json={},
        attached_document_ids_json=[],
        quality_score=None,
        quality_passed=False,
        quality_audit_json={},
        submission_mode="pending",
        compliance_note="Human-in-the-loop review required before submission.",
        created_at=now,
        updated_at=now,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    rec.job = job
    return serialize_application(rec)


@router.post("/batch-queue", response_model=ApplicationBatchQueueResponse)
def batch_queue_applications(
    payload: ApplicationBatchQueueRequest,
    db: Session = Depends(get_db),
) -> ApplicationBatchQueueResponse:
    """Queue multiple job IDs into the application pipeline without creating duplicates."""
    unique_ids = list(dict.fromkeys(payload.job_ids))
    if not unique_ids:
        return ApplicationBatchQueueResponse(queued_count=0, created_count=0, applications=[])

    jobs_by_id = {
        j.id: j
        for j in db.query(JobPosting).filter(JobPosting.id.in_(unique_ids)).all()
    }
    existing_by_job_id = {
        rec.job_id: rec
        for rec in (
            db.query(ApplicationRecord)
            .options(joinedload(ApplicationRecord.job))
            .filter(ApplicationRecord.job_id.in_(unique_ids))
            .all()
        )
    }

    now = utcnow()
    created_count = 0
    results: list[ApplicationRecord] = []

    for jid in unique_ids:
        job = jobs_by_id.get(jid)
        if job is None:
            continue
        if jid in existing_by_job_id:
            results.append(existing_by_job_id[jid])
            continue

        rec = ApplicationRecord(
            job_id=job.id,
            status="queued",
            match_score=job.match_score,
            match_reasoning="",
            missing_keywords_json=[],
            tailored_cv_markdown="",
            tailored_cv_pdf_path=None,
            tailored_intro_letter_text="",
            tailored_intro_letter_pdf_path=None,
            screening_answers_generated_json={},
            attached_document_ids_json=[],
            compliance_note="Human-in-the-loop review required before submission.",
            created_at=now,
            updated_at=now,
        )
        db.add(rec)
        rec.job = job
        results.append(rec)
        created_count += 1

    db.commit()
    for rec in results:
        db.refresh(rec)

    return ApplicationBatchQueueResponse(
        queued_count=len(results),
        created_count=created_count,
        applications=[serialize_application(rec) for rec in results],
    )


@router.patch("/{app_id}", response_model=ApplicationOut)
def patch_application(
    app_id: int,
    payload: ApplicationPatchRequest,
    db: Session = Depends(get_db),
) -> ApplicationOut:
    """Partially update an application record (status, edited CV/intro letter, vault attachments, etc.)."""
    rec = (
        db.query(ApplicationRecord)
        .options(joinedload(ApplicationRecord.job))
        .filter(ApplicationRecord.id == app_id)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Application {app_id} not found.")

    updates = payload.model_dump(exclude_unset=True)
    for field_name, value in updates.items():
        setattr(rec, field_name, value)

    if updates.get("status") == "applied" and rec.applied_at is None:
        rec.applied_at = utcnow()

    # Keep generated PDFs on disk synchronized when user edits CV or Intro Letter in Tailoring Studio
    cv_edited = "tailored_cv_markdown" in updates and bool((rec.tailored_cv_markdown or "").strip())
    intro_edited = "tailored_intro_letter_text" in updates and bool(
        (rec.tailored_intro_letter_text or "").strip()
    )
    if cv_edited or intro_edited:
        try:
            from ai_engine.pdf_generator import render_cv_pdf, render_intro_letter_pdf

            profile = db.query(UserProfile).order_by(UserProfile.id.asc()).first()
            cand_name = (profile.full_name or "") if profile else ""
            contact_parts = (
                [
                    profile.email or "",
                    profile.phone or "",
                    profile.location or "",
                    profile.linkedin_url or "",
                ]
                if profile
                else []
            )
            contact_line = " | ".join(p for p in contact_parts if p)
            company_name = (rec.job.company or "") if rec.job else ""
            role_title = (rec.job.title or "") if rec.job else ""

            gen_dir = Path(database.GENERATED_DIR)
            gen_dir.mkdir(parents=True, exist_ok=True)

            if cv_edited:
                cv_target = (
                    Path(rec.tailored_cv_pdf_path)
                    if rec.tailored_cv_pdf_path
                    else (gen_dir / f"tailored_cv_job_{rec.job_id}.pdf")
                )
                rendered_cv = render_cv_pdf(
                    cv_markdown=rec.tailored_cv_markdown or "",
                    output_path=cv_target,
                    candidate_name=cand_name,
                )
                rec.tailored_cv_pdf_path = str(rendered_cv)

            if intro_edited:
                intro_target = (
                    Path(rec.tailored_intro_letter_pdf_path)
                    if rec.tailored_intro_letter_pdf_path
                    else (gen_dir / f"intro_letter_job_{rec.job_id}.pdf")
                )
                rendered_intro = render_intro_letter_pdf(
                    letter_text=rec.tailored_intro_letter_text or "",
                    output_path=intro_target,
                    candidate_name=cand_name,
                    contact_line=contact_line,
                    company=company_name,
                    job_title=role_title,
                )
                rec.tailored_intro_letter_pdf_path = str(rendered_intro)
        except Exception as exc:
            logger.warning("Could not regenerate tailored PDFs during PATCH: %s", exc)

    rec.updated_at = utcnow()
    db.commit()
    db.refresh(rec)
    return serialize_application(rec)


@router.delete("/{app_id}")
def delete_application(app_id: int, db: Session = Depends(get_db)) -> dict[str, object]:
    """Remove an application record from the pipeline."""
    rec = db.query(ApplicationRecord).filter(ApplicationRecord.id == app_id).first()
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Application {app_id} not found.")
    db.delete(rec)
    db.commit()
    return {"status": "deleted", "id": app_id}


@router.get("/{app_id}/download/{doc_type}")
def download_tailored_application_pdf(
    app_id: int,
    doc_type: str,
    db: Session = Depends(get_db),
) -> FileResponse:
    """Serve generated tailored CV PDF ('cv_pdf') or Letter of Introduction PDF ('intro_letter_pdf')."""
    if doc_type not in {"cv_pdf", "intro_letter_pdf"}:
        raise HTTPException(
            status_code=400,
            detail="doc_type must be either 'cv_pdf' or 'intro_letter_pdf'.",
        )

    rec = (
        db.query(ApplicationRecord)
        .options(joinedload(ApplicationRecord.job))
        .filter(ApplicationRecord.id == app_id)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Application {app_id} not found.")

    raw_path = (
        rec.tailored_cv_pdf_path
        if doc_type == "cv_pdf"
        else rec.tailored_intro_letter_pdf_path
    )
    if not raw_path:
        raise HTTPException(
            status_code=404,
            detail=f"No generated {doc_type} is attached to application {app_id} yet.",
        )

    file_path = Path(raw_path)
    if not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail=f"Generated {doc_type} file does not exist on disk.",
        )

    company_slug = _safe_slug(rec.job.company if rec.job else f"Job_{rec.job_id}")
    prefix = "Tailored_CV" if doc_type == "cv_pdf" else "Letter_of_Introduction"
    download_name = f"{prefix}_{company_slug}_{rec.job_id}.pdf"

    return FileResponse(
        path=str(file_path),
        media_type="application/pdf",
        filename=download_name,
    )
