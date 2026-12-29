"""Pydantic schemas and serialization helpers for HirePilot Local AI."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.models import ApplicationRecord, JobPosting, ProfileDocument, UserProfile


def parse_optional_int(value: Any) -> Optional[int]:
    """Safely parse optional integers from query or JSON inputs (handling empty strings)."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "").replace("$", "")
        if not cleaned or cleaned.lower() in {"any", "all", "none", "null"}:
            return None
        if cleaned.lower().endswith("k") and cleaned[:-1].replace(".", "", 1).isdigit():
            return int(float(cleaned[:-1]) * 1000)
        try:
            return int(float(cleaned))
        except ValueError:
            return None
    return None


def parse_posted_within_days(value: Any) -> Optional[int]:
    """Parse posted-within filter values like 7, '7', '24h', '3d', '7d', '14d', '30d', 'Any'."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        days = int(value)
        return days if days > 0 else None
    if isinstance(value, str):
        token = value.strip().lower()
        if not token or token in {"any", "all", "none", "null", "0"}:
            return None
        shorthand_map = {
            "24h": 1,
            "1d": 1,
            "3d": 3,
            "7d": 7,
            "1w": 7,
            "14d": 14,
            "2w": 14,
            "30d": 30,
            "1m": 30,
        }
        if token in shorthand_map:
            return shorthand_map[token]
        if token.endswith("h") and token[:-1].isdigit():
            hours = int(token[:-1])
            return max(1, (hours + 23) // 24)
        if token.endswith("d") and token[:-1].isdigit():
            days = int(token[:-1])
            return days if days > 0 else None
        try:
            days = int(float(token))
            return days if days > 0 else None
        except ValueError:
            return None
    return None


class HealthResponse(BaseModel):
    status: str = "ok"
    ai_router_loaded: bool = False


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    headline: str = ""
    summary: str = ""
    linkedin_url: str = ""
    github_url: str = ""
    portfolio_url: str = ""
    website_url: str = ""

    target_titles: list[str] = Field(default_factory=list)
    target_fields: list[str] = Field(default_factory=list)
    target_locations: list[str] = Field(default_factory=list)
    work_modes: list[str] = Field(default_factory=list)
    min_salary: Optional[int] = None
    currency: str = "USD"

    experience_json: list[Any] = Field(default_factory=list)
    education_json: list[Any] = Field(default_factory=list)
    skills_json: list[Any] = Field(default_factory=list)
    projects_json: list[Any] = Field(default_factory=list)
    certifications_json: list[Any] = Field(default_factory=list)
    languages_json: list[Any] = Field(default_factory=list)
    screening_answers_json: dict[str, Any] = Field(default_factory=dict)
    default_intro_letter_template: str = ""
    updated_at: Optional[datetime] = None


class ProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    location: Optional[str] = None
    headline: Optional[str] = None
    summary: Optional[str] = None
    linkedin_url: Optional[str] = None
    github_url: Optional[str] = None
    portfolio_url: Optional[str] = None
    website_url: Optional[str] = None

    target_titles: Optional[list[str]] = None
    target_fields: Optional[list[str]] = None
    target_locations: Optional[list[str]] = None
    work_modes: Optional[list[str]] = None
    min_salary: Optional[int] = None
    currency: Optional[str] = None

    experience_json: Optional[list[Any]] = None
    education_json: Optional[list[Any]] = None
    skills_json: Optional[list[Any]] = None
    projects_json: Optional[list[Any]] = None
    certifications_json: Optional[list[Any]] = None
    languages_json: Optional[list[Any]] = None
    screening_answers_json: Optional[Any] = None
    default_intro_letter_template: Optional[str] = None

    @field_validator("min_salary", mode="before")
    @classmethod
    def _validate_min_salary(cls, v: Any) -> Optional[int]:
        return parse_optional_int(v)

    @field_validator("screening_answers_json", mode="before")
    @classmethod
    def _validate_screening_answers(cls, v: Any) -> Optional[dict[str, Any]]:
        if v is None:
            return None
        if isinstance(v, dict):
            return v
        if isinstance(v, list):
            converted: dict[str, Any] = {}
            for idx, item in enumerate(v):
                if isinstance(item, dict):
                    key = str(item.get("question") or item.get("key") or f"question_{idx + 1}")
                    converted[key] = item.get("answer", item.get("value", ""))
            return converted
        return {}


class CVParseResponse(BaseModel):
    filename: str
    extracted_text: str
    parsed_profile: dict[str, Any]


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str = "general"
    section_key: str = "personal"
    label: str = ""
    filename: str = ""
    stored_path: str = ""
    mime_type: str = "application/octet-stream"
    file_size: int = 0
    extracted_text: str = ""
    is_primary: bool = False
    created_at: Optional[datetime] = None
    download_url: str = ""


class DocumentUpdate(BaseModel):
    category: Optional[str] = None
    section_key: Optional[str] = None
    label: Optional[str] = None
    is_primary: Optional[bool] = None


class CompanyBoardsConfig(BaseModel):
    greenhouse: list[str] = Field(default_factory=list)
    lever: list[str] = Field(default_factory=list)
    ashby: list[str] = Field(default_factory=list)
    smartrecruiters: list[str] = Field(default_factory=list)
    workable: list[str] = Field(default_factory=list)


class StructuredLocationFilter(BaseModel):
    street_address: str = ""
    city: str = ""
    province_state: str = ""
    province_code: str = ""
    country: str = ""
    country_code: str = ""
    postal_code: str = ""
    radius_km: int = 25
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    label: str = ""


class JobDiscoverRequest(BaseModel):
    titles: list[str] = Field(default_factory=list)
    fields: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    structured_locations: list[StructuredLocationFilter] = Field(default_factory=list)
    include_country_remote: bool = True
    target_volume: int = 1200
    work_modes: list[str] = Field(default_factory=list)
    employment_types: list[str] = Field(default_factory=list)
    experience_levels: list[str] = Field(default_factory=list)
    min_salary: Optional[int] = None
    keywords: list[str] = Field(default_factory=list)
    posted_within_days: Optional[int] = None
    sources: list[str] = Field(default_factory=list)
    company_boards: Optional[Any] = None

    @field_validator("min_salary", mode="before")
    @classmethod
    def _clean_min_salary(cls, v: Any) -> Optional[int]:
        return parse_optional_int(v)

    @field_validator("posted_within_days", mode="before")
    @classmethod
    def _clean_posted_days(cls, v: Any) -> Optional[int]:
        return parse_posted_within_days(v)

    @field_validator(
        "titles",
        "fields",
        "locations",
        "work_modes",
        "employment_types",
        "experience_levels",
        "keywords",
        "sources",
        mode="before",
    )
    @classmethod
    def _clean_str_list(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        if isinstance(v, list):
            return [str(item).strip() for item in v if str(item).strip()]
        return []


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    external_id: Optional[str] = None
    source: str = "manual"
    title: str = ""
    company: str = ""
    location: str = "Remote"
    work_mode: str = "remote"
    employment_type: str = "full-time"
    experience_level: str = "mid"
    field_category: str = "Engineering"
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = "USD"
    description_text: str = ""
    description_html: Optional[str] = ""
    requirements_json: list[str] = Field(default_factory=list)
    url: str = ""
    apply_url: str = ""
    ats_type: str = "generic"
    posted_at: Optional[datetime] = None
    fetched_at: Optional[datetime] = None
    match_score: Optional[float] = None


class JobDiscoverResponse(BaseModel):
    fetched_count: int
    new_count: int
    total_matching: int
    source_breakdown: dict[str, int]
    source_notes: dict[str, str] = Field(default_factory=dict)
    jobs: list[JobOut]


class JobBatchClipRequest(BaseModel):
    jobs: list["JobClipRequest"] = Field(default_factory=list)


class JobBatchClipResponse(BaseModel):
    imported_count: int
    new_count: int
    updated_count: int
    jobs: list[JobOut]


class JobListResponse(BaseModel):
    total: int
    jobs: list[JobOut]


class JobClipRequest(BaseModel):
    title: str = ""
    company: str = ""
    location: str = "Remote"
    url: str = ""
    apply_url: str = ""
    description_text: str = ""
    description_html: Optional[str] = ""
    source: str = "manual_clip"
    ats_type: Optional[str] = None
    work_mode: Optional[str] = None
    employment_type: Optional[str] = None
    experience_level: Optional[str] = None
    field_category: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = None
    salary_text: Optional[str] = None
    external_id: Optional[str] = None

    @field_validator("salary_min", "salary_max", mode="before")
    @classmethod
    def _clean_salaries(cls, v: Any) -> Optional[int]:
        return parse_optional_int(v)


class DownloadUrlsOut(BaseModel):
    cv_pdf: Optional[str] = None
    intro_letter_pdf: Optional[str] = None


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    status: str = "queued"
    match_score: Optional[float] = None
    match_reasoning: str = ""
    missing_keywords_json: list[str] = Field(default_factory=list)
    tailored_cv_markdown: str = ""
    tailored_cv_pdf_path: Optional[str] = None
    tailored_intro_letter_text: str = ""
    tailored_intro_letter_pdf_path: Optional[str] = None
    screening_answers_generated_json: dict[str, Any] = Field(default_factory=dict)
    attached_document_ids_json: list[int] = Field(default_factory=list)
    quality_score: Optional[float] = None
    quality_passed: bool = False
    quality_audit_json: dict[str, Any] = Field(default_factory=dict)
    submission_mode: str = "pending"
    compliance_note: str = ""
    applied_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    job: Optional[JobOut] = None
    download_urls: DownloadUrlsOut = Field(default_factory=DownloadUrlsOut)


class ApplicationCreateRequest(BaseModel):
    job_id: int
    status: Optional[str] = None


class ApplicationBatchQueueRequest(BaseModel):
    job_ids: list[int] = Field(default_factory=list)


class ApplicationBatchQueueResponse(BaseModel):
    queued_count: int
    created_count: int
    applications: list[ApplicationOut]


class ApplicationPatchRequest(BaseModel):
    status: Optional[str] = None
    match_score: Optional[float] = None
    match_reasoning: Optional[str] = None
    missing_keywords_json: Optional[list[str]] = None
    tailored_cv_markdown: Optional[str] = None
    tailored_cv_pdf_path: Optional[str] = None
    tailored_intro_letter_text: Optional[str] = None
    tailored_intro_letter_pdf_path: Optional[str] = None
    screening_answers_generated_json: Optional[Any] = None
    attached_document_ids_json: Optional[list[int]] = None
    quality_score: Optional[float] = None
    quality_passed: Optional[bool] = None
    quality_audit_json: Optional[dict[str, Any]] = None
    submission_mode: Optional[str] = None
    compliance_note: Optional[str] = None
    applied_at: Optional[datetime] = None

    @field_validator("screening_answers_generated_json", mode="before")
    @classmethod
    def _validate_app_screening_answers(cls, v: Any) -> Optional[dict[str, Any]]:
        if v is None:
            return None
        if isinstance(v, dict):
            return v
        if isinstance(v, list):
            converted: dict[str, Any] = {}
            for idx, item in enumerate(v):
                if isinstance(item, dict):
                    key = str(item.get("question") or item.get("key") or f"question_{idx + 1}")
                    converted[key] = item.get("answer", item.get("value", ""))
            return converted
        return {}


def serialize_profile(profile: UserProfile) -> ProfileOut:
    """Safely serialize UserProfile ORM object with guaranteed non-null collections/strings."""
    screening = profile.screening_answers_json
    if not isinstance(screening, dict):
        screening = {}
    return ProfileOut(
        id=profile.id,
        full_name=profile.full_name or "",
        email=profile.email or "",
        phone=profile.phone or "",
        location=profile.location or "",
        headline=profile.headline or "",
        summary=profile.summary or "",
        linkedin_url=profile.linkedin_url or "",
        github_url=profile.github_url or "",
        portfolio_url=profile.portfolio_url or "",
        website_url=profile.website_url or "",
        target_titles=list(profile.target_titles or []),
        target_fields=list(profile.target_fields or []),
        target_locations=list(profile.target_locations or []),
        work_modes=list(profile.work_modes or []),
        min_salary=profile.min_salary,
        currency=profile.currency or "USD",
        experience_json=list(profile.experience_json or []),
        education_json=list(profile.education_json or []),
        skills_json=list(profile.skills_json or []),
        projects_json=list(profile.projects_json or []),
        certifications_json=list(profile.certifications_json or []),
        languages_json=list(profile.languages_json or []),
        screening_answers_json=screening,
        default_intro_letter_template=profile.default_intro_letter_template or "",
        updated_at=profile.updated_at,
    )


def serialize_document(doc: ProfileDocument) -> DocumentOut:
    """Safely serialize ProfileDocument ORM object with computed download_url."""
    return DocumentOut(
        id=doc.id,
        category=doc.category or "general",
        section_key=doc.section_key or "personal",
        label=doc.label or doc.filename or "",
        filename=doc.filename or "",
        stored_path=doc.stored_path or "",
        mime_type=doc.mime_type or "application/octet-stream",
        file_size=doc.file_size or 0,
        extracted_text=doc.extracted_text or "",
        is_primary=bool(doc.is_primary),
        created_at=doc.created_at,
        download_url=f"/api/documents/{doc.id}/download",
    )


def serialize_job(job: JobPosting) -> JobOut:
    """Safely serialize JobPosting ORM object with guaranteed non-null fields."""
    reqs = job.requirements_json if isinstance(job.requirements_json, list) else []
    return JobOut(
        id=job.id,
        external_id=job.external_id,
        source=job.source or "manual",
        title=job.title or "",
        company=job.company or "Unknown Company",
        location=job.location or "Remote",
        work_mode=job.work_mode or "remote",
        employment_type=job.employment_type or "full-time",
        experience_level=job.experience_level or "mid",
        field_category=job.field_category or "Engineering",
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_currency=job.salary_currency or "USD",
        description_text=job.description_text or "",
        description_html=job.description_html or "",
        requirements_json=[str(r) for r in reqs if r],
        url=job.url or "",
        apply_url=job.apply_url or job.url or "",
        ats_type=job.ats_type or "generic",
        posted_at=job.posted_at,
        fetched_at=job.fetched_at,
        match_score=round(float(job.match_score), 1) if job.match_score is not None else None,
    )


def serialize_application(app: ApplicationRecord) -> ApplicationOut:
    """Safely serialize ApplicationRecord ORM object with nested JobOut and download_urls."""
    cv_url = f"/api/applications/{app.id}/download/cv_pdf" if app.tailored_cv_pdf_path else None
    intro_url = (
        f"/api/applications/{app.id}/download/intro_letter_pdf"
        if app.tailored_intro_letter_pdf_path
        else None
    )
    missing_kw = app.missing_keywords_json if isinstance(app.missing_keywords_json, list) else []
    screening = (
        app.screening_answers_generated_json
        if isinstance(app.screening_answers_generated_json, dict)
        else {}
    )
    attached_ids = []
    if isinstance(app.attached_document_ids_json, list):
        for raw_id in app.attached_document_ids_json:
            try:
                attached_ids.append(int(raw_id))
            except (TypeError, ValueError):
                continue

    quality_audit = (
        app.quality_audit_json if isinstance(app.quality_audit_json, dict) else {}
    )

    return ApplicationOut(
        id=app.id,
        job_id=app.job_id,
        status=app.status or "queued",
        match_score=round(float(app.match_score), 1) if app.match_score is not None else None,
        match_reasoning=app.match_reasoning or "",
        missing_keywords_json=[str(k) for k in missing_kw if k],
        tailored_cv_markdown=app.tailored_cv_markdown or "",
        tailored_cv_pdf_path=app.tailored_cv_pdf_path,
        tailored_intro_letter_text=app.tailored_intro_letter_text or "",
        tailored_intro_letter_pdf_path=app.tailored_intro_letter_pdf_path,
        screening_answers_generated_json=screening,
        attached_document_ids_json=attached_ids,
        quality_score=round(float(app.quality_score), 1) if app.quality_score is not None else None,
        quality_passed=bool(app.quality_passed),
        quality_audit_json=quality_audit,
        submission_mode=app.submission_mode or "pending",
        compliance_note=app.compliance_note or "",
        applied_at=app.applied_at,
        created_at=app.created_at,
        updated_at=app.updated_at,
        job=serialize_job(app.job) if app.job is not None else None,
        download_urls=DownloadUrlsOut(cv_pdf=cv_url, intro_letter_pdf=intro_url),
    )
