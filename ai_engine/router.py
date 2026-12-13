"""FastAPI router for HirePilot Local AI Tailoring, Hardware Advisor & Compliant Assisted Apply."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ai_engine.assisted_applier import launch_assisted_session, prepare_autofill_package
from ai_engine.local_llm import (
    extract_profile_from_text,
    get_ai_status,
    pull_ollama_model,
    save_ai_config,
)
from ai_engine.tailor_service import batch_tailor_applications, tailor_job_application
from backend.app.database import get_db

router = APIRouter()


class AIConfigRequest(BaseModel):
    provider: Optional[str] = None
    base_url: Optional[str] = None
    active_model: Optional[str] = None
    temperature: Optional[float] = None
    num_ctx: Optional[int] = None


class PullModelRequest(BaseModel):
    model: str


class ExtractProfileRequest(BaseModel):
    raw_text: str = ""


class BatchTailorRequest(BaseModel):
    job_ids: list[int] = Field(default_factory=list)


@router.get("/api/ai/status", tags=["Local AI"])
async def ai_status_get() -> dict[str, Any]:
    """Return Local AI connection status, active configuration, host hardware & recommended models."""
    return await get_ai_status()


@router.post("/api/ai/status", include_in_schema=False)
async def ai_status_post_alias() -> dict[str, Any]:
    """POST alias for /api/ai/status for smoke-test compatibility."""
    return await get_ai_status()


@router.put("/api/ai/config", tags=["Local AI"])
async def update_ai_config(payload: AIConfigRequest) -> dict[str, Any]:
    """Persist updated Local AI configuration and return updated status shape."""
    updates = payload.model_dump(exclude_none=True)
    save_ai_config(updates)
    return await get_ai_status()


@router.post("/api/ai/pull-model", tags=["Local AI"])
async def pull_model_endpoint(payload: PullModelRequest) -> dict[str, Any]:
    """Trigger Ollama model check/pull or return exact CLI command when Ollama is offline."""
    return await pull_ollama_model(payload.model)


@router.post("/api/ai/extract-profile", tags=["Local AI"])
async def extract_profile_endpoint(payload: ExtractProfileRequest) -> dict[str, Any]:
    """Parse raw CV text into structured UserProfile fields via Local AI with deterministic fallback."""
    return await extract_profile_from_text(payload.raw_text)


@router.post("/api/ai/tailor/{job_id}", tags=["Tailoring"])
async def tailor_single_job_endpoint(
    job_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Tailor CV, Letter of Introduction, screening answers & ATS PDFs for a single job posting."""
    return await tailor_job_application(db, job_id)


@router.post("/api/ai/batch-tailor", tags=["Tailoring"])
async def batch_tailor_jobs_endpoint(
    payload: BatchTailorRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Sequentially tailor CVs & Letters of Introduction for multiple jobs without GPU/RAM OOM."""
    return await batch_tailor_applications(db, payload.job_ids)


@router.post("/api/assist/prepare-autofill/{app_id}", tags=["Assisted Apply"])
async def prepare_autofill_endpoint(
    app_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Prepare complete autofill & base64 PDF/vault attachment payload for Browser Copilot."""
    return await prepare_autofill_package(db, app_id)


@router.post("/api/assist/launch-session/{app_id}", tags=["Assisted Apply"])
async def launch_assisted_session_endpoint(
    app_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Launch visible Playwright browser, pre-fill standard fields, and pause for human verification."""
    return await launch_assisted_session(db, app_id)
