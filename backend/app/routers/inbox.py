"""Read-Only Email Application Status Tracker API endpoints (/api/inbox/*)."""

from typing import Any, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.services.email_tracker import (
    get_masked_email_config,
    save_email_config,
    sync_inbox_statuses,
)

router = APIRouter(prefix="/api/inbox", tags=["inbox"])


class InboxConfigOut(BaseModel):
    enabled: bool = False
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    email_address: str = ""
    folder: str = "INBOX"
    has_password: bool = False
    lookback_days: int = 14
    last_sync_at: Optional[str] = None
    last_sync_summary: Optional[dict[str, Any]] = None


class InboxConfigUpdate(BaseModel):
    enabled: Optional[bool] = None
    imap_host: Optional[str] = None
    imap_port: Optional[int] = None
    email_address: Optional[str] = None
    app_password: Optional[str] = None
    folder: Optional[str] = None
    lookback_days: Optional[int] = None


class MatchedInboxUpdateOut(BaseModel):
    application_id: int
    company: str
    title: str
    old_status: str
    new_status: str
    subject: str
    received_at: str


class InboxSyncResponse(BaseModel):
    synced: bool
    scanned_count: int = 0
    skipped_security_emails: int = 0
    matched_updates: list[MatchedInboxUpdateOut] = Field(default_factory=list)
    message: str = ""


@router.get("/config", response_model=InboxConfigOut)
def read_inbox_config() -> InboxConfigOut:
    """Return masked read-only IMAP configuration (never exposing app_password)."""
    return InboxConfigOut(**get_masked_email_config())


@router.put("/config", response_model=InboxConfigOut)
def update_inbox_config(payload: InboxConfigUpdate) -> InboxConfigOut:
    """Save read-only IMAP configuration and return masked settings."""
    updates = payload.model_dump(exclude_unset=True)
    masked = save_email_config(updates)
    return InboxConfigOut(**masked)


@router.post("/sync", response_model=InboxSyncResponse)
def sync_inbox_endpoint(db: Session = Depends(get_db)) -> InboxSyncResponse:
    """Scan recent inbox messages in strict read-only mode (excluding all OTP/2FA emails)."""
    result = sync_inbox_statuses(db)
    return InboxSyncResponse(**result)
