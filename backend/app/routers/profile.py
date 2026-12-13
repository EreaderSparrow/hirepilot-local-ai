"""Candidate profile CRUD and CV auto-parsing endpoints."""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models import JobPosting, UserProfile, utcnow
from backend.app.schemas import (
    CVParseResponse,
    ProfileOut,
    ProfileUpdate,
    serialize_profile,
)
from backend.app.services.document_parser import (
    extract_text_from_bytes,
    parse_cv_with_optional_ai,
)
from backend.app.services.job_scoring import compute_match_score

router = APIRouter(prefix="/api/profile", tags=["profile"])


def get_or_create_singleton_profile(db: Session) -> UserProfile:
    """Fetch singleton UserProfile (id=1) or create it with clean empty defaults."""
    profile = db.query(UserProfile).filter(UserProfile.id == 1).first()
    if profile is None:
        profile = db.query(UserProfile).order_by(UserProfile.id.asc()).first()
    if profile is None:
        profile = UserProfile(
            id=1,
            full_name="",
            email="",
            phone="",
            location="",
            headline="",
            summary="",
            linkedin_url="",
            github_url="",
            portfolio_url="",
            website_url="",
            target_titles=[],
            target_fields=[],
            target_locations=[],
            work_modes=[],
            min_salary=None,
            currency="USD",
            experience_json=[],
            education_json=[],
            skills_json=[],
            projects_json=[],
            certifications_json=[],
            languages_json=[],
            screening_answers_json={},
            default_intro_letter_template="",
            updated_at=utcnow(),
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@router.get("", response_model=ProfileOut)
def get_profile(db: Session = Depends(get_db)) -> ProfileOut:
    """Return the singleton candidate profile, creating id=1 automatically if missing."""
    profile = get_or_create_singleton_profile(db)
    return serialize_profile(profile)


@router.put("", response_model=ProfileOut)
def update_profile(payload: ProfileUpdate, db: Session = Depends(get_db)) -> ProfileOut:
    """Update the singleton candidate profile and refresh job match scores."""
    profile = get_or_create_singleton_profile(db)
    updates = payload.model_dump(exclude_unset=True)

    list_fields = {
        "target_titles",
        "target_fields",
        "target_locations",
        "work_modes",
        "experience_json",
        "education_json",
        "skills_json",
        "projects_json",
        "certifications_json",
        "languages_json",
    }
    str_fields = {
        "full_name",
        "email",
        "phone",
        "location",
        "headline",
        "summary",
        "linkedin_url",
        "github_url",
        "portfolio_url",
        "website_url",
        "currency",
        "default_intro_letter_template",
    }

    for field_name, value in updates.items():
        if field_name in list_fields and value is None:
            value = []
        elif field_name == "screening_answers_json" and value is None:
            value = {}
        elif field_name in str_fields and value is None:
            value = "USD" if field_name == "currency" else ""
        setattr(profile, field_name, value)

    profile.updated_at = utcnow()
    db.add(profile)

    # Refresh match scores for existing jobs so discovery list reflects updated profile
    existing_jobs = db.query(JobPosting).all()
    for job in existing_jobs:
        job.match_score = compute_match_score(job, profile=profile)

    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


@router.post("/parse-cv", response_model=CVParseResponse)
async def parse_uploaded_cv(file: UploadFile = File(...)) -> CVParseResponse:
    """Extract text from uploaded PDF/DOCX/TXT/MD CV and parse into structured profile fields."""
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded CV file is empty.")

    filename = file.filename or "uploaded_cv.txt"
    mime_type = file.content_type or ""
    extracted_text = extract_text_from_bytes(raw_bytes, filename, mime_type)
    parsed_profile = await parse_cv_with_optional_ai(extracted_text)

    return CVParseResponse(
        filename=filename,
        extracted_text=extracted_text,
        parsed_profile=parsed_profile,
    )
