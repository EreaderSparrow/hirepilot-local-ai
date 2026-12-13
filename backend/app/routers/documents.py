"""Profile document attachment vault endpoints (upload, text extraction, download, delete)."""

import mimetypes
import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from backend.app import database
from backend.app.database import get_db
from backend.app.models import ProfileDocument, utcnow
from backend.app.schemas import DocumentOut, DocumentUpdate, serialize_document
from backend.app.services.document_parser import extract_text_from_bytes

router = APIRouter(prefix="/api/documents", tags=["documents"])


def _sanitize_filename(filename: str) -> str:
    """Strip directory components and unsafe characters from an uploaded filename."""
    base = Path(filename or "document.bin").name
    cleaned = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip()
    return cleaned or "document.bin"


@router.get("", response_model=list[DocumentOut])
def list_documents(
    category: Optional[str] = Query(default=None),
    section_key: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    """List uploaded vault documents, optionally filtered by category and/or section_key."""
    query = db.query(ProfileDocument)
    if category and category.strip() and category.strip().lower() != "all":
        query = query.filter(ProfileDocument.category == category.strip())
    if section_key and section_key.strip() and section_key.strip().lower() != "all":
        query = query.filter(ProfileDocument.section_key == section_key.strip())

    docs = query.order_by(
        ProfileDocument.is_primary.desc(),
        ProfileDocument.created_at.desc(),
        ProfileDocument.id.desc(),
    ).all()
    return [serialize_document(doc) for doc in docs]


@router.post("", response_model=DocumentOut)
async def upload_document(
    file: UploadFile = File(...),
    category: str = Form("general"),
    section_key: str = Form("personal"),
    label: str = Form(""),
    is_primary: bool = Form(False),
    db: Session = Depends(get_db),
) -> DocumentOut:
    """Store an uploaded candidate attachment in UPLOADS_DIR and extract searchable text."""
    raw_bytes = await file.read()
    if raw_bytes is None:
        raise HTTPException(status_code=400, detail="Invalid file upload.")

    safe_name = _sanitize_filename(file.filename or "document.bin")
    guessed_mime, _ = mimetypes.guess_type(safe_name)
    mime_type = file.content_type or guessed_mime or "application/octet-stream"

    uploads_dir = Path(database.UPLOADS_DIR)
    uploads_dir.mkdir(parents=True, exist_ok=True)
    unique_name = f"{uuid.uuid4().hex[:12]}_{safe_name}"
    stored_file_path = uploads_dir / unique_name
    stored_file_path.write_bytes(raw_bytes)

    extracted_text = extract_text_from_bytes(raw_bytes, safe_name, mime_type)

    clean_cat = (category or "general").strip() or "general"
    clean_sec = (section_key or "personal").strip() or "personal"
    clean_label = (label or "").strip() or Path(safe_name).stem

    if is_primary:
        (
            db.query(ProfileDocument)
            .filter(ProfileDocument.section_key == clean_sec)
            .update({ProfileDocument.is_primary: False}, synchronize_session=False)
        )

    doc = ProfileDocument(
        category=clean_cat,
        section_key=clean_sec,
        label=clean_label,
        filename=safe_name,
        stored_path=str(stored_file_path),
        mime_type=mime_type,
        file_size=len(raw_bytes),
        extracted_text=extracted_text,
        is_primary=bool(is_primary),
        created_at=utcnow(),
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return serialize_document(doc)


@router.patch("/{doc_id}", response_model=DocumentOut)
def update_document_metadata(
    doc_id: int,
    payload: DocumentUpdate,
    db: Session = Depends(get_db),
) -> DocumentOut:
    """Update label, category, section_key, or primary status for an uploaded document."""
    doc = db.query(ProfileDocument).filter(ProfileDocument.id == doc_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document {doc_id} not found.")

    updates = payload.model_dump(exclude_unset=True)
    target_section = updates.get("section_key") or doc.section_key

    if updates.get("is_primary") is True:
        (
            db.query(ProfileDocument)
            .filter(ProfileDocument.section_key == target_section, ProfileDocument.id != doc_id)
            .update({ProfileDocument.is_primary: False}, synchronize_session=False)
        )

    for key, val in updates.items():
        if val is not None:
            setattr(doc, key, val)

    db.commit()
    db.refresh(doc)
    return serialize_document(doc)


@router.get("/{doc_id}/download")
def download_document(doc_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """Download a stored candidate document from the attachment vault."""
    doc = db.query(ProfileDocument).filter(ProfileDocument.id == doc_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document {doc_id} not found.")

    file_path = Path(doc.stored_path)
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Stored document file is missing on disk.")

    return FileResponse(
        path=str(file_path),
        media_type=doc.mime_type or "application/octet-stream",
        filename=doc.filename or file_path.name,
    )


@router.delete("/{doc_id}")
def delete_document(doc_id: int, db: Session = Depends(get_db)) -> dict[str, object]:
    """Delete a candidate attachment from both disk and SQLite."""
    doc = db.query(ProfileDocument).filter(ProfileDocument.id == doc_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Document {doc_id} not found.")

    if doc.stored_path:
        try:
            Path(doc.stored_path).unlink(missing_ok=True)
        except OSError:
            pass

    db.delete(doc)
    db.commit()
    return {"status": "deleted", "id": doc_id}
