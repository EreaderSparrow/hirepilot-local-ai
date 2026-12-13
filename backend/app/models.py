"""SQLAlchemy ORM models for HirePilot Local AI."""

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from backend.app.database import Base


def utcnow() -> datetime:
    """Return naive UTC datetime for consistent SQLite storage and comparison."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UserProfile(Base):
    """Singleton candidate profile and job-search preferences."""

    __tablename__ = "user_profiles"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, default="")
    email = Column(String, default="")
    phone = Column(String, default="")
    location = Column(String, default="")
    headline = Column(String, default="")
    summary = Column(Text, default="")
    linkedin_url = Column(String, default="")
    github_url = Column(String, default="")
    portfolio_url = Column(String, default="")
    website_url = Column(String, default="")

    target_titles = Column(JSON, default=list)
    target_fields = Column(JSON, default=list)
    target_locations = Column(JSON, default=list)
    work_modes = Column(JSON, default=list)
    min_salary = Column(Integer, nullable=True)
    currency = Column(String, default="USD")

    experience_json = Column(JSON, default=list)
    education_json = Column(JSON, default=list)
    skills_json = Column(JSON, default=list)
    projects_json = Column(JSON, default=list)
    certifications_json = Column(JSON, default=list)
    languages_json = Column(JSON, default=list)
    screening_answers_json = Column(JSON, default=dict)
    default_intro_letter_template = Column(Text, default="")

    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class ProfileDocument(Base):
    """Uploaded candidate files across profile vault sections (CV, intro letters, transcripts, etc.)."""

    __tablename__ = "profile_documents"

    id = Column(Integer, primary_key=True, index=True)
    category = Column(String, default="general", index=True)
    section_key = Column(String, default="personal", index=True)
    label = Column(String, default="")
    filename = Column(String, default="")
    stored_path = Column(String, default="")
    mime_type = Column(String, default="application/octet-stream")
    file_size = Column(Integer, default=0)
    extracted_text = Column(Text, default="")
    is_primary = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utcnow)


class JobPosting(Base):
    """Normalized job posting discovered from public APIs or clipped by the user."""

    __tablename__ = "job_postings"

    id = Column(Integer, primary_key=True, index=True)
    external_id = Column(String, index=True, nullable=True)
    source = Column(String, default="manual", index=True)
    title = Column(String, default="", index=True)
    company = Column(String, default="", index=True)
    location = Column(String, default="Remote", index=True)
    work_mode = Column(String, default="remote", index=True)
    employment_type = Column(String, default="full-time", index=True)
    experience_level = Column(String, default="mid", index=True)
    field_category = Column(String, default="Engineering", index=True)
    salary_min = Column(Integer, nullable=True)
    salary_max = Column(Integer, nullable=True)
    salary_currency = Column(String, default="USD", nullable=True)
    description_text = Column(Text, default="")
    description_html = Column(Text, default="", nullable=True)
    requirements_json = Column(JSON, default=list)
    url = Column(String, default="", index=True)
    apply_url = Column(String, default="")
    ats_type = Column(String, default="generic", index=True)
    posted_at = Column(DateTime, nullable=True)
    fetched_at = Column(DateTime, default=utcnow)
    match_score = Column(Float, nullable=True)

    applications = relationship(
        "ApplicationRecord",
        back_populates="job",
        cascade="all, delete-orphan",
    )


class ApplicationRecord(Base):
    """Tailored application package and compliant human-in-the-loop tracking record."""

    __tablename__ = "application_records"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(
        Integer,
        ForeignKey("job_postings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = Column(String, default="queued", index=True)
    match_score = Column(Float, nullable=True)
    match_reasoning = Column(Text, default="")
    missing_keywords_json = Column(JSON, default=list)
    tailored_cv_markdown = Column(Text, default="")
    tailored_cv_pdf_path = Column(String, nullable=True)
    tailored_intro_letter_text = Column(Text, default="")
    tailored_intro_letter_pdf_path = Column(String, nullable=True)
    screening_answers_generated_json = Column(JSON, default=dict)
    attached_document_ids_json = Column(JSON, default=list)
    quality_score = Column(Float, nullable=True)
    quality_passed = Column(Boolean, default=False)
    quality_audit_json = Column(JSON, default=dict)
    submission_mode = Column(String, default="pending")
    compliance_note = Column(Text, default="")
    applied_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    job = relationship("JobPosting", back_populates="applications")
