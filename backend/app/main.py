"""FastAPI application entry point for HirePilot Local AI."""

from contextlib import asynccontextmanager
import logging
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app import database
from backend.app import models  # noqa: F401 - register ORM models on Base.metadata
from backend.app.database import Base
from backend.app.routers import applications, documents, jobs, profile
from backend.app.schemas import HealthResponse

logger = logging.getLogger(__name__)

AI_ROUTER_LOADED = False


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
    """Initialize SQLite tables and ensure ai_engine router is mounted on startup."""
    Base.metadata.create_all(bind=database.engine)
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
app.include_router(applications.router)

_try_mount_ai_router(app)


@app.get("/api/health", response_model=HealthResponse, tags=["system"])
def health_check() -> HealthResponse:
    """Health check endpoint reporting server readiness and ai_engine router status."""
    loaded = _try_mount_ai_router(app)
    return HealthResponse(status="ok", ai_router_loaded=loaded)
