"""FastAPI application entry point for HirePilot Local AI."""

from contextlib import asynccontextmanager
import logging
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine, text

from backend.app import database
from backend.app import models  # noqa: F401 - register ORM models on Base.metadata
from backend.app.database import Base
from backend.app.routers import applications, documents, inbox, jobs, locations, profile
from backend.app.schemas import HealthResponse

logger = logging.getLogger(__name__)

AI_ROUTER_LOADED = False


def ensure_sqlite_schema_upgrades(target_engine: Engine | None = None) -> list[str]:
    """Idempotently add Phase 2 columns to existing SQLite tables without dropping data."""
    eng = target_engine or database.engine
    added_columns: list[str] = []
    phase2_columns = [
        ("quality_score", "FLOAT"),
        ("quality_passed", "BOOLEAN DEFAULT 0"),
        ("quality_audit_json", "JSON DEFAULT '{}'"),
        ("submission_mode", "VARCHAR DEFAULT 'pending'"),
    ]
    with eng.begin() as conn:
        table_rows = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='application_records'")
        ).fetchall()
        if not table_rows:
            return added_columns

        existing_cols = {
            str(row[1])
            for row in conn.execute(text("PRAGMA table_info(application_records)")).fetchall()
        }
        for col_name, col_ddl in phase2_columns:
            if col_name not in existing_cols:
                conn.execute(
                    text(f"ALTER TABLE application_records ADD COLUMN {col_name} {col_ddl}")
                )
                added_columns.append(col_name)
    return added_columns


def _try_mount_ai_router(target_app: FastAPI) -> bool:
    """Dynamically mount ai_engine.router if present without failing if still being built."""
    global AI_ROUTER_LOADED
    if AI_ROUTER_LOADED:
        return True
    try:
        from ai_engine.router import router as ai_router

        target_app.include_router(ai_router)
        AI_ROUTER_LOADED = True
        return True
    except Exception as exc:
        logger.warning("ai_engine.router not available yet: %s", exc)
        return False


@asynccontextmanager
async def lifespan(target_app: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite tables, apply idempotent column migrations, and mount ai_engine router."""
    Base.metadata.create_all(bind=database.engine)
    ensure_sqlite_schema_upgrades(database.engine)
    _try_mount_ai_router(target_app)
    yield


app = FastAPI(
    title="HirePilot Local AI API",
    description="Compliant Local-AI Job Discovery, Candidate Document Vault, CV/Intro Letter Tailoring & Human-in-the-Loop Assisted Apply API.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(profile.router)
app.include_router(documents.router)
app.include_router(jobs.router)
app.include_router(locations.router)
app.include_router(applications.router)
app.include_router(inbox.router)

_try_mount_ai_router(app)


@app.get("/api/health", response_model=HealthResponse, tags=["system"])
def health_check() -> HealthResponse:
    """Health check endpoint reporting server readiness and ai_engine router status."""
    loaded = _try_mount_ai_router(app)
    return HealthResponse(status="ok", ai_router_loaded=loaded)
