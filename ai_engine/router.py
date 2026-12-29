"""FastAPI router for HirePilot Local AI Tailoring, Quality Self-Auditor & Autonomous Autopilot."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ai_engine.assisted_applier import (
    close_portal_login_session,
    disconnect_portal_session,
    get_browsers_payload,
    get_portal_session_status,
    get_portal_session_status_async,
    launch_assisted_session,
    open_external_url,
    open_portal_login_session,
    prepare_autofill_package,
    save_browser_config,
)
from ai_engine.autopilot import (
    auto_apply_single,
    batch_auto_apply,
    get_autopilot_config_response,
    run_full_autopilot,
    save_autopilot_config,
)
from ai_engine.local_llm import (
    extract_profile_from_text,
    get_ai_status,
    pull_ollama_model,
    save_ai_config,
)
from ai_engine.quality_auditor import audit_application_quality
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


class PortalSessionOpenRequest(BaseModel):
    url: Optional[str] = None
    portal_id: Optional[str] = None
    browser_id: Optional[str] = None


class BrowserConfigRequest(BaseModel):
    ask_every_time: Optional[bool] = None
    default_browser: Optional[str] = None


class OpenExternalUrlRequest(BaseModel):
    url: str
    browser_id: Optional[str] = None
    portal_id: Optional[str] = None


class PortalSessionDisconnectRequest(BaseModel):
    portal_id: str


class AutopilotConfigRequest(BaseModel):
    auto_submit_enabled: Optional[bool] = None
    min_match_score: Optional[float] = None
    min_quality_score: Optional[float] = None
    daily_apply_limit: Optional[int] = None
    dry_run: Optional[bool] = None
    auto_tailor_unprepared: Optional[bool] = None


class AutoApplySingleRequest(BaseModel):
    dry_run: Optional[bool] = None


class BatchAutoApplyRequest(BaseModel):
    application_ids: Optional[list[int]] = None
    job_ids: Optional[list[int]] = None
    dry_run: Optional[bool] = None


class AutopilotRunRequest(BaseModel):
    discover_filters: Optional[dict[str, Any]] = None
    max_applications: int = 10
    dry_run: Optional[bool] = None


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
    """Tailor CV, Letter of Introduction, screening answers, ATS PDFs & Quality Audit for job_id."""
    return await tailor_job_application(db, job_id)


@router.post("/api/ai/batch-tailor", tags=["Tailoring"])
async def batch_tailor_jobs_endpoint(
    payload: BatchTailorRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Sequentially tailor CVs & Letters of Introduction for multiple jobs without GPU/RAM OOM."""
    return await batch_tailor_applications(db, payload.job_ids)


@router.post("/api/ai/audit/{app_id}", tags=["Quality Auditor"])
async def audit_application_endpoint(
    app_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run two-layer AI CV & Document Quality Self-Auditor (grounding, placeholder fix, PDFs, ATS keywords)."""
    return await audit_application_quality(db, app_id, use_ai_critic=True)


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


@router.get("/api/assist/portal-session/status", tags=["Persistent Portal Sessions"])
async def portal_session_status_endpoint() -> dict[str, Any]:
    """Return persistent browser profile status, active URLs, and real-time portal auth state."""
    return await get_portal_session_status_async()


@router.post("/api/assist/portal-session/open", tags=["Persistent Portal Sessions"])
async def portal_session_open_endpoint(
    payload: Optional[PortalSessionOpenRequest] = Body(default=None),
) -> dict[str, Any]:
    """Open a portal login URL in the chosen local browser or persistent visible browser."""
    req = payload or PortalSessionOpenRequest()
    return await open_portal_login_session(
        url=req.url,
        portal_id=req.portal_id,
        browser_id=req.browser_id,
    )


@router.get("/api/assist/browsers", tags=["Persistent Portal Sessions"])
async def list_browsers_endpoint() -> dict[str, Any]:
    """List installed local desktop browsers and persisted browser-picker settings."""
    return get_browsers_payload()


@router.put("/api/assist/browsers/config", tags=["Persistent Portal Sessions"])
async def update_browser_config_endpoint(
    payload: BrowserConfigRequest,
) -> dict[str, Any]:
    """Update ask_every_time and default_browser preferences."""
    return save_browser_config(payload.model_dump(exclude_none=True))


@router.post("/api/assist/open-url", tags=["Persistent Portal Sessions"])
async def open_external_url_endpoint(
    payload: OpenExternalUrlRequest,
) -> dict[str, Any]:
    """Open an external job posting, sign-up, or portal URL in the chosen local browser."""
    return await open_external_url(
        url=payload.url,
        browser_id=payload.browser_id,
        portal_id=payload.portal_id,
    )


@router.post("/api/assist/portal-session/close", tags=["Persistent Portal Sessions"])
async def portal_session_close_endpoint() -> dict[str, Any]:
    """Close open persistent browser window while keeping browser_profile/ login cookies on disk."""
    return await close_portal_login_session()


@router.post("/api/assist/portal-session/disconnect", tags=["Persistent Portal Sessions"])
async def portal_session_disconnect_endpoint(
    payload: PortalSessionDisconnectRequest,
) -> dict[str, Any]:
    """Clear verified state & domain cookies for a specific portal so the user can switch accounts."""
    return await disconnect_portal_session(payload.portal_id)


@router.get("/api/assist/autopilot-config", tags=["Autonomous Autopilot"])
async def get_autopilot_config_endpoint(
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return current Autopilot guardrails and today's applied count."""
    return get_autopilot_config_response(db)


@router.put("/api/assist/autopilot-config", tags=["Autonomous Autopilot"])
async def update_autopilot_config_endpoint(
    payload: AutopilotConfigRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update and persist Autopilot guardrails."""
    updates = payload.model_dump(exclude_none=True)
    return save_autopilot_config(db, updates)


@router.post("/api/assist/auto-apply/{app_id}", tags=["Autonomous Autopilot"])
async def auto_apply_single_endpoint(
    app_id: int,
    payload: Optional[AutoApplySingleRequest] = Body(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run autonomous multi-step fill & un-gated auto-submit (pausing strictly on any security gate)."""
    req = payload or AutoApplySingleRequest()
    return await auto_apply_single(db, app_id=app_id, dry_run=req.dry_run)


@router.post("/api/assist/batch-auto-apply", tags=["Autonomous Autopilot"])
async def batch_auto_apply_endpoint(
    payload: Optional[BatchAutoApplyRequest] = Body(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Sequentially auto-apply across applications/jobs respecting match, quality & daily limit guardrails."""
    req = payload or BatchAutoApplyRequest()
    return await batch_auto_apply(
        db=db,
        application_ids=req.application_ids,
        job_ids=req.job_ids,
        dry_run=req.dry_run,
    )


@router.post("/api/assist/autopilot-run", tags=["Autonomous Autopilot"])
async def autopilot_run_endpoint(
    payload: Optional[AutopilotRunRequest] = Body(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """1-click end-to-end Autopilot: discover -> tailor -> AI quality audit -> batch auto-apply."""
    req = payload or AutopilotRunRequest()
    return await run_full_autopilot(
        db=db,
        discover_filters=req.discover_filters,
        max_applications=req.max_applications,
        dry_run=req.dry_run,
    )
