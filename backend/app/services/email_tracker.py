"""Compliant Read-Only IMAP Email Application Status Tracker.

Strict Compliance & Privacy Guarantees:
- Connects via `imaplib.IMAP4_SSL` and selects the mailbox strictly with `readonly=True`
  (`imap.select(folder, readonly=True)`), never modifying, deleting, or marking user emails.
- HARD OTP / 2FA EXCLUSION: Immediately skips and counts (`skipped_security_emails`) any email
  matching OTP, 2FA, MFA, verification code, security code, login code, one-time passcode,
  magic link, or password-reset patterns. Never extracts, parses, logs, stores, or returns
  any verification or authentication code.
- Detects ONLY job application lifecycle events: confirmation receipts (`applied`),
  interview invitations (`interview`), offers (`offer`), and rejections (`rejected`).
"""

from datetime import datetime, timedelta, timezone
import email
from email.header import decode_header
from email.message import Message
from email.utils import parsedate_to_datetime
import imaplib
import json
import logging
from pathlib import Path
import re
from typing import Any, Optional

from bs4 import BeautifulSoup
from sqlalchemy.orm import Session, joinedload

from backend.app import database
from backend.app.models import ApplicationRecord, JobPosting, utcnow

logger = logging.getLogger(__name__)

IMAP_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

# Hard exclusion pattern for OTP / 2FA / verification / password-reset emails
SECURITY_OTP_EXCLUSION_RE = re.compile(
    r"(?:"
    r"\botp\b"
    r"|\b2fa\b"
    r"|\bmfa\b"
    r"|two[- ]factor"
    r"|multi[- ]factor"
    r"|verification\s+code"
    r"|security\s+code"
    r"|login\s+code"
    r"|sign[- ]?in\s+code"
    r"|access\s+code"
    r"|confirmation\s+code"
    r"|authentication\s+code"
    r"|auth\s+code"
    r"|one[- ]time\s+(?:password|passcode|code|pin)"
    r"|\bpasscode\b"
    r"|single[- ]use\s+code"
    r"|password\s+reset"
    r"|reset\s+your\s+password"
    r"|verify\s+your\s+(?:email|identity|account|login|sign[- ]?in)"
    r"|security\s+alert"
    r"|magic\s+link"
    r")",
    re.IGNORECASE,
)

OFFER_PATTERNS = re.compile(
    r"(?:"
    r"offer\s+of\s+employment"
    r"|formal\s+offer"
    r"|job\s+offer"
    r"|offer\s+letter"
    r"|pleased\s+to\s+(?:extend|offer)\s+you"
    r"|extend\s+(?:an|a\s+formal)\s+offer"
    r"|delighted\s+to\s+offer\s+you"
    r")",
    re.IGNORECASE,
)

INTERVIEW_PATTERNS = re.compile(
    r"(?:"
    r"interview\s+invitation"
    r"|invite\s+you\s+to\s+(?:an?\s+)?interview"
    r"|schedule\s+(?:an?|your)\s+(?:interview|phone\s+screen|technical\s+screen|introductory\s+call|recruiter\s+call|call)"
    r"|availability\s+for\s+(?:an?\s+)?(?:interview|phone\s+screen|call)"
    r"|next\s+steps\s*[:\-–—]\s*interview"
    r"|technical\s+interview"
    r"|hiring\s+manager\s+(?:interview|screen)"
    r"|phone\s+interview"
    r")",
    re.IGNORECASE,
)

REJECTION_PATTERNS = re.compile(
    r"(?:"
    r"unfortunately[,\s]+we\s+(?:will\s+not|won't|are\s+not|have\s+decided\s+not|cannot)"
    r"|decided\s+to\s+(?:move|proceed)\s+forward\s+with\s+other\s+candidates"
    r"|pursue\s+other\s+candidates"
    r"|not\s+(?:be\s+)?moving\s+forward\s+with\s+your\s+application"
    r"|will\s+not\s+be\s+proceeding\s+with\s+your"
    r"|regret\s+to\s+inform\s+you"
    r"|position\s+has\s+been\s+filled"
    r")",
    re.IGNORECASE,
)

APPLIED_CONFIRMATION_PATTERNS = re.compile(
    r"(?:"
    r"thank\s+you\s+for\s+applying"
    r"|thanks\s+for\s+applying"
    r"|thank\s+you\s+for\s+your\s+application"
    r"|application\s+(?:received|confirmation|submitted)"
    r"|we(?:'ve|\s+have)\s+received\s+your\s+application"
    r"|confirming\s+(?:receipt\s+of\s+)?your\s+application"
    r"|your\s+application\s+(?:to|for|at)\b.*?(?:was\s+submitted|has\s+been\s+received)"
    r"|successfully\s+submitted\s+your\s+application"
    r")",
    re.IGNORECASE,
)

STATUS_PROGRESSION_RANK: dict[str, int] = {
    "queued": 0,
    "ready_to_apply": 1,
    "awaiting_human_verification": 1,
    "applied": 2,
    "interview": 3,
    "offer": 4,
}

COMPANY_SUFFIX_RE = re.compile(
    r"\b(?:inc\.?|llc\.?|ltd\.?|corp\.?|corporation|co\.?|gmbh|plc|technologies|labs)\b",
    re.IGNORECASE,
)


def _config_file_path() -> Path:
    data_dir = Path(database.DATA_DIR)
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "email_config.json"


def default_email_config() -> dict[str, Any]:
    return {
        "enabled": False,
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "email_address": "",
        "app_password": "",
        "folder": "INBOX",
        "lookback_days": 14,
        "last_sync_at": None,
        "last_sync_summary": None,
    }


def load_raw_email_config() -> dict[str, Any]:
    """Load full persisted email configuration from DATA_DIR / 'email_config.json'."""
    cfg = default_email_config()
    path = _config_file_path()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception as exc:
            logger.warning("Failed reading email_config.json: %s", exc)
    return cfg


def mask_email_config(raw_cfg: dict[str, Any]) -> dict[str, Any]:
    """Return masked email configuration (never exposing plaintext app_password)."""
    has_pw = bool(str(raw_cfg.get("app_password") or "").strip())
    return {
        "enabled": bool(raw_cfg.get("enabled", False)),
        "imap_host": str(raw_cfg.get("imap_host") or "imap.gmail.com"),
        "imap_port": int(raw_cfg.get("imap_port") or 993),
        "email_address": str(raw_cfg.get("email_address") or ""),
        "folder": str(raw_cfg.get("folder") or "INBOX"),
        "has_password": has_pw,
        "lookback_days": max(1, int(raw_cfg.get("lookback_days") or 14)),
        "last_sync_at": raw_cfg.get("last_sync_at"),
        "last_sync_summary": raw_cfg.get("last_sync_summary"),
    }


def get_masked_email_config() -> dict[str, Any]:
    return mask_email_config(load_raw_email_config())


def save_email_config(updates: dict[str, Any]) -> dict[str, Any]:
    """Persist updated IMAP settings and return the masked configuration dict."""
    current = load_raw_email_config()

    if "enabled" in updates and updates["enabled"] is not None:
        current["enabled"] = bool(updates["enabled"])
    if "imap_host" in updates and updates["imap_host"] is not None:
        current["imap_host"] = str(updates["imap_host"]).strip() or "imap.gmail.com"
    if "imap_port" in updates and updates["imap_port"] is not None:
        current["imap_port"] = int(updates["imap_port"])
    if "email_address" in updates and updates["email_address"] is not None:
        current["email_address"] = str(updates["email_address"]).strip()
    if "folder" in updates and updates["folder"] is not None:
        current["folder"] = str(updates["folder"]).strip() or "INBOX"
    if "lookback_days" in updates and updates["lookback_days"] is not None:
        current["lookback_days"] = max(1, min(180, int(updates["lookback_days"])))

    if "app_password" in updates:
        raw_pw = updates["app_password"]
        if isinstance(raw_pw, str) and raw_pw.strip():
            current["app_password"] = raw_pw.strip()

    _config_file_path().write_text(json.dumps(current, indent=2), encoding="utf-8")
    return mask_email_config(current)


def _record_sync_summary(summary: dict[str, Any]) -> None:
    current = load_raw_email_config()
    current["last_sync_at"] = utcnow().isoformat() + "Z"
    current["last_sync_summary"] = {
        "synced": summary.get("synced", False),
        "scanned_count": summary.get("scanned_count", 0),
        "skipped_security_emails": summary.get("skipped_security_emails", 0),
        "matched_count": len(summary.get("matched_updates") or []),
        "message": summary.get("message", ""),
    }
    try:
        _config_file_path().write_text(json.dumps(current, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("Could not persist last_sync_summary: %s", exc)


def _decode_mime_header(raw_header: Optional[str]) -> str:
    if not raw_header:
        return ""
    decoded_parts: list[str] = []
    for fragment, charset in decode_header(raw_header):
        if isinstance(fragment, bytes):
            enc = charset or "utf-8"
            try:
                decoded_parts.append(fragment.decode(enc, errors="replace"))
            except LookupError:
                decoded_parts.append(fragment.decode("utf-8", errors="replace"))
        else:
            decoded_parts.append(str(fragment))
    return " ".join(part.strip() for part in decoded_parts if part).strip()


def _extract_email_body_text(msg: Message) -> str:
    """Extract plain text from a MIME email message without executing or storing attachments."""
    plain_chunks: list[str] = []
    html_chunks: list[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in disp:
                continue
            ctype = (part.get_content_type() or "").lower()
            payload = part.get_payload(decode=True)
            if not isinstance(payload, (bytes, bytearray)):
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                decoded = bytes(payload).decode(charset, errors="replace")
            except LookupError:
                decoded = bytes(payload).decode("utf-8", errors="replace")
            if ctype == "text/plain":
                plain_chunks.append(decoded)
            elif ctype == "text/html":
                html_chunks.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if isinstance(payload, (bytes, bytearray)):
            charset = msg.get_content_charset() or "utf-8"
            try:
                decoded = bytes(payload).decode(charset, errors="replace")
            except LookupError:
                decoded = bytes(payload).decode("utf-8", errors="replace")
            if (msg.get_content_type() or "").lower() == "text/html":
                html_chunks.append(decoded)
            else:
                plain_chunks.append(decoded)

    if plain_chunks:
        return "\n".join(plain_chunks)[:6000].strip()
    if html_chunks:
        soup = BeautifulSoup("\n".join(html_chunks)[:25000], "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return soup.get_text(separator=" ")[:6000].strip()
    return ""


def is_security_or_otp_email(subject: str, body_snippet: str = "") -> bool:
    """Return True if an email matches OTP, 2FA, verification-code, or password-reset patterns."""
    if SECURITY_OTP_EXCLUSION_RE.search(subject or ""):
        return True
    if body_snippet and SECURITY_OTP_EXCLUSION_RE.search(body_snippet[:2500]):
        return True
    return False


def classify_lifecycle_event(subject: str, body_text: str) -> Optional[str]:
    """Classify a non-security job email into 'offer', 'interview', 'rejected', or 'applied'."""
    combined = f"{subject}\n{body_text[:3500]}"
    if OFFER_PATTERNS.search(combined):
        return "offer"
    if INTERVIEW_PATTERNS.search(combined):
        return "interview"
    if REJECTION_PATTERNS.search(combined):
        return "rejected"
    if APPLIED_CONFIRMATION_PATTERNS.search(combined):
        return "applied"
    return None


def _should_transition_status(old_status: str, new_status: str) -> bool:
    """Enforce monotonic lifecycle progression so interview/offer are never downgraded to applied."""
    old = (old_status or "queued").strip().lower()
    new = (new_status or "").strip().lower()
    if not new or old == new:
        return False

    if new == "rejected":
        # Do not overwrite an accepted/extended offer with a stale rejection
        return old not in {"offer", "rejected"}

    if old == "rejected":
        # Only upgrade out of rejected if a subsequent interview or offer arrives
        return new in {"interview", "offer"}

    old_rank = STATUS_PROGRESSION_RANK.get(old, 0)
    new_rank = STATUS_PROGRESSION_RANK.get(new, 0)
    return new_rank > old_rank


def _match_application_record(
    applications: list[ApplicationRecord],
    sender: str,
    subject: str,
    body_text: str,
) -> Optional[ApplicationRecord]:
    """Match a lifecycle email to the best-fitting tracked ApplicationRecord + JobPosting."""
    sender_low = (sender or "").lower()
    subject_low = (subject or "").lower()
    body_low = (body_text or "")[:3000].lower()

    best_app: Optional[ApplicationRecord] = None
    best_score = 0.0

    for rec in applications:
        job: Optional[JobPosting] = rec.job
        if job is None:
            continue

        raw_company = (job.company or "").strip()
        if not raw_company or raw_company.lower() == "unknown company":
            continue

        comp_full = raw_company.lower()
        comp_core = re.sub(r"\s+", " ", COMPANY_SUFFIX_RE.sub("", comp_full)).strip(" ,.-()")
        comp_slug = re.sub(r"[^a-z0-9]", "", comp_core or comp_full)

        score = 0.0
        if comp_core and len(comp_core) >= 2:
            if comp_core in subject_low:
                score += 6.0
            if comp_core in sender_low:
                score += 6.0
            if comp_core in body_low:
                score += 3.0
        if comp_slug and len(comp_slug) >= 3 and f"@{comp_slug}." in sender_low:
            score += 7.0

        if score <= 0.0:
            continue

        # Disambiguate multiple roles at the same company via job title overlap
        title_tokens = [
            tok
            for tok in re.findall(r"[a-z0-9+#.]{3,}", (job.title or "").lower())
            if tok not in {"and", "the", "for", "with", "remote"}
        ]
        if title_tokens:
            matched_toks = sum(1 for tok in title_tokens if tok in subject_low or tok in body_low)
            score += (matched_toks / len(title_tokens)) * 4.0

        if score > best_score:
            best_score = score
            best_app = rec

    return best_app if best_score >= 3.0 else None


def _parse_received_datetime(raw_date_header: Optional[str]) -> datetime:
    if raw_date_header:
        try:
            dt = parsedate_to_datetime(raw_date_header)
            if dt.tzinfo is not None:
                return dt.astimezone(timezone.utc).replace(tzinfo=None)
            return dt
        except Exception:
            pass
    return utcnow()


def _extract_raw_bytes_from_fetch(fetch_data: Any) -> Optional[bytes]:
    """Extract raw RFC822 message bytes from imaplib.fetch response tuples."""
    if not isinstance(fetch_data, list):
        return None
    for item in fetch_data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
            return bytes(item[1])
        if isinstance(item, (bytes, bytearray)) and len(item) > 40:
            return bytes(item)
    return None


def sync_inbox_statuses(db: Session) -> dict[str, Any]:
    """Scan recent inbox emails in strict read-only mode and update tracked ApplicationRecords."""
    cfg = load_raw_email_config()
    host = str(cfg.get("imap_host") or "").strip()
    port = int(cfg.get("imap_port") or 993)
    email_addr = str(cfg.get("email_address") or "").strip()
    app_pw = str(cfg.get("app_password") or "").strip()
    folder = str(cfg.get("folder") or "INBOX").strip() or "INBOX"
    lookback_days = max(1, int(cfg.get("lookback_days") or 14))

    if not host or not email_addr or not app_pw:
        result = {
            "synced": False,
            "scanned_count": 0,
            "skipped_security_emails": 0,
            "matched_updates": [],
            "message": (
                "Email status sync is not configured yet. Enter your IMAP host, email address, "
                "and App Password in Read-Only Email Tracker settings."
            ),
        }
        return result

    since_dt = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    imap_since_str = f"{since_dt.day:02d}-{IMAP_MONTHS[since_dt.month - 1]}-{since_dt.year}"

    imap: Optional[imaplib.IMAP4_SSL] = None
    parsed_emails: list[tuple[datetime, str, str, str]] = []
    scanned_count = 0
    skipped_security = 0

    try:
        imap = imaplib.IMAP4_SSL(host, port)
        imap.login(email_addr, app_pw)

        # NON-NEGOTIABLE COMPLIANCE: strictly open folder with readonly=True
        sel_status, _ = imap.select(folder, readonly=True)
        if sel_status != "OK":
            result = {
                "synced": False,
                "scanned_count": 0,
                "skipped_security_emails": 0,
                "matched_updates": [],
                "message": f"Could not open mailbox folder '{folder}' in read-only mode.",
            }
            _record_sync_summary(result)
            return result

        search_status, search_data = imap.search(None, f'(SINCE "{imap_since_str}")')
        if search_status != "OK" or not search_data:
            msg_ids: list[bytes] = []
        else:
            raw_ids = search_data[0]
            if isinstance(raw_ids, bytes):
                msg_ids = [mid for mid in raw_ids.split() if mid]
            elif isinstance(raw_ids, str):
                msg_ids = [mid.encode("ascii") for mid in raw_ids.split() if mid]
            else:
                msg_ids = []

        # Inspect up to the 100 most recent messages within lookback window
        recent_ids = msg_ids[-100:]
        for mid in recent_ids:
            mid_arg = mid.decode("ascii", errors="ignore") if isinstance(mid, bytes) else str(mid)
            fetch_status, fetch_data = imap.fetch(mid_arg, "(RFC822)")
            if fetch_status != "OK":
                continue
            raw_bytes = _extract_raw_bytes_from_fetch(fetch_data)
            if not raw_bytes:
                continue

            scanned_count += 1
            msg = email.message_from_bytes(raw_bytes)
            subject = _decode_mime_header(msg.get("Subject"))
            sender = _decode_mime_header(msg.get("From"))

            # HARD OTP / 2FA EXCLUSION PASS 1: Check subject before touching body
            if is_security_or_otp_email(subject):
                skipped_security += 1
                continue

            body_text = _extract_email_body_text(msg)
            # HARD OTP / 2FA EXCLUSION PASS 2: Check body snippet and discard immediately
            if is_security_or_otp_email(subject, body_text):
                skipped_security += 1
                continue

            received_dt = _parse_received_datetime(msg.get("Date"))
            parsed_emails.append((received_dt, sender, subject, body_text))

    except Exception as exc:
        logger.warning("Read-only IMAP sync error: %s", exc)
        result = {
            "synced": False,
            "scanned_count": scanned_count,
            "skipped_security_emails": skipped_security,
            "matched_updates": [],
            "message": f"IMAP connection failed: {exc}",
        }
        _record_sync_summary(result)
        return result
    finally:
        if imap is not None:
            try:
                imap.close()
            except Exception:
                pass
            try:
                imap.logout()
            except Exception:
                pass

    # Process oldest -> newest so multi-email progressions (e.g. applied -> interview) flow cleanly
    parsed_emails.sort(key=lambda item: item[0])

    applications = (
        db.query(ApplicationRecord)
        .options(joinedload(ApplicationRecord.job))
        .all()
    )

    matched_updates: list[dict[str, Any]] = []
    for received_dt, sender, subject, body_text in parsed_emails:
        new_status = classify_lifecycle_event(subject, body_text)
        if new_status is None:
            continue

        target_app = _match_application_record(applications, sender, subject, body_text)
        if target_app is None:
            continue

        old_status = target_app.status or "queued"
        if not _should_transition_status(old_status, new_status):
            continue

        target_app.status = new_status
        if new_status in {"applied", "interview", "offer"} and target_app.applied_at is None:
            target_app.applied_at = received_dt
        target_app.updated_at = utcnow()

        clean_subj = re.sub(r"\s+", " ", subject).strip()[:90]
        note_line = f"[Inbox Sync] Updated {old_status} -> {new_status} via read-only email ('{clean_subj}')."
        existing_note = (target_app.compliance_note or "").strip()
        if note_line not in existing_note:
            target_app.compliance_note = f"{existing_note} | {note_line}".strip(" |")

        job_obj = target_app.job
        matched_updates.append(
            {
                "application_id": target_app.id,
                "company": (job_obj.company if job_obj else "") or "",
                "title": (job_obj.title if job_obj else "") or "",
                "old_status": old_status,
                "new_status": new_status,
                "subject": clean_subj,
                "received_at": received_dt.isoformat() + "Z",
            }
        )

    if matched_updates:
        db.commit()

    result = {
        "synced": True,
        "scanned_count": scanned_count,
        "skipped_security_emails": skipped_security,
        "matched_updates": matched_updates,
        "message": (
            f"Scanned {scanned_count} email(s) in read-only mode "
            f"(skipped {skipped_security} security/OTP email(s)); "
            f"applied {len(matched_updates)} application status update(s)."
        ),
    }
    _record_sync_summary(result)
    return result
