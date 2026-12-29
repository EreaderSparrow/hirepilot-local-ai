"""Comprehensive unit & integration tests for ai_engine/."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import ai_engine.assisted_applier as applier_mod
import ai_engine.local_llm as llm_mod
import ai_engine.tailor_service as tailor_mod
import backend.app.database as db_mod
from ai_engine.hardware_advisor import detect_host_hardware, get_recommended_models
from ai_engine.pdf_generator import render_cv_pdf, render_intro_letter_pdf, sanitize_for_pdf
from ai_engine.router import router as ai_router
from backend.app.database import Base, get_db
from backend.app.models import ApplicationRecord, JobPosting, ProfileDocument, UserProfile


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Provide an isolated temp SQLite database and temp data/generated directories."""
    data_dir = tmp_path / "data"
    uploads_dir = data_dir / "uploads"
    generated_dir = data_dir / "generated"
    for d in (data_dir, uploads_dir, generated_dir):
        d.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(db_mod, "DATA_DIR", data_dir)
    monkeypatch.setattr(db_mod, "UPLOADS_DIR", uploads_dir)
    monkeypatch.setattr(db_mod, "GENERATED_DIR", generated_dir)
    monkeypatch.setattr(llm_mod, "DATA_DIR", data_dir)
    monkeypatch.setattr(tailor_mod, "GENERATED_DIR", generated_dir)
    monkeypatch.setattr(applier_mod, "BROWSER_PROFILE_DIR", data_dir / "browser_profile")
    applier_mod._PERSISTENT_SESSION.update({"playwright": None, "browser": None, "context": None})
    applier_mod._ACTIVE_SESSIONS.clear()

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    app = FastAPI()
    app.include_router(ai_router)

    def _override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)

    yield SimpleNamespace(
        client=client,
        SessionLocal=TestingSessionLocal,
        data_dir=data_dir,
        uploads_dir=uploads_dir,
        generated_dir=generated_dir,
    )

    applier_mod._PERSISTENT_SESSION.update({"playwright": None, "browser": None, "context": None})
    applier_mod._ACTIVE_SESSIONS.clear()
    test_engine.dispose()


def _seed_candidate_and_job(
    db: Session,
    uploads_dir: Path,
    job_description: str | None = None,
) -> tuple[UserProfile, JobPosting, dict[str, ProfileDocument]]:
    """Seed realistic UserProfile, Vault ProfileDocuments, and a target JobPosting."""
    profile = UserProfile(
        full_name="Élodie Márquez-Chen",
        email="elodie.chen@example.com",
        phone="+1 (415) 555-0192",
        location="San Francisco, CA",
        headline="Senior AI & Backend Systems Engineer",
        summary=(
            "Backend and applied AI engineer with 6+ years building scalable Python, FastAPI, "
            "and distributed PostgreSQL platforms."
        ),
        linkedin_url="https://www.linkedin.com/in/elodie-marquez-chen",
        github_url="https://github.com/elodie-chen",
        portfolio_url="https://elodie.dev",
        website_url="https://elodie.dev",
        target_titles=["Senior AI Engineer", "Staff Backend Engineer"],
        target_fields=["AI", "Engineering"],
        target_locations=["Remote", "San Francisco, CA"],
        work_modes=["remote", "hybrid"],
        skills_json=["Docker", "Git", "Python", "SQLite", "FastAPI", "PostgreSQL", "PyTorch", "RAG"],
        experience_json=[
            {
                "role": "Senior Backend Engineer",
                "company": "Nimbus Data Systems",
                "location": "San Francisco, CA",
                "start_date": "2022",
                "end_date": "Present",
                "current": True,
                "bullets": [
                    "Maintained internal billing cron workflows and documentation.",
                    "Architected FastAPI and Python RAG inference microservices serving 40k daily requests on PostgreSQL.",
                ],
            }
        ],
        education_json=[
            {
                "institution": "UC Berkeley",
                "degree": "M.S.",
                "field_of_study": "Computer Science",
                "end_date": "2020",
                "gpa": "3.9",
            }
        ],
        projects_json=[
            {
                "name": "LocalRAG Studio",
                "tech_stack": "Python, FastAPI, Ollama, React",
                "description": "Privacy-first local document retrieval engine.",
                "highlights": ["Built streaming RAG pipeline running on 16GB GPUs and 18GB Apple Silicon."],
            }
        ],
        certifications_json=[{"name": "AWS Certified Machine Learning", "issuer": "AWS", "date": "2024"}],
        languages_json=[{"language": "English", "proficiency": "Native"}, {"language": "Spanish", "proficiency": "Fluent"}],
        screening_answers_json={
            "work_authorization": "Authorized to work in the US without restriction",
            "requires_sponsorship": "No",
            "notice_period": "2 weeks",
            "custom_qa": [
                {"question": "Preferred work environment", "answer": "Remote or hybrid collaborative engineering teams"}
            ],
        },
        default_intro_letter_template="",
    )
    db.add(profile)

    # Create physical vault files on disk
    docs_map: dict[str, ProfileDocument] = {}
    vault_specs = [
        ("cv", "cv", "Master CV", "master_cv.pdf", b"%PDF-1.4\n%Master CV bytes", "Élodie Márquez-Chen\nPython FastAPI Docker", True),
        ("transcript", "education", "UC Berkeley Official Transcript", "berkeley_transcript.pdf", b"%PDF-1.4\n%Transcript bytes", "UC Berkeley Official Academic Transcript GPA 3.9", False),
        ("portfolio", "portfolio", "AI Architecture Portfolio", "ai_portfolio.pdf", b"%PDF-1.4\n%Portfolio bytes", "Portfolio of RAG & LLM systems", False),
        ("certification", "certifications", "AWS ML Certificate", "aws_ml_cert.pdf", b"%PDF-1.4\n%Cert bytes", "AWS Certified Machine Learning Specialty", False),
        ("work_authorization", "work_authorization", "US Work Authorization", "work_auth.pdf", b"%PDF-1.4\n%Work Auth bytes", "Employment Authorization Document", False),
    ]

    for category, section_key, label, fname, raw_bytes, ext_text, is_prim in vault_specs:
        fpath = uploads_dir / fname
        fpath.write_bytes(raw_bytes)
        doc = ProfileDocument(
            category=category,
            section_key=section_key,
            label=label,
            filename=fname,
            stored_path=str(fpath),
            mime_type="application/pdf",
            file_size=len(raw_bytes),
            extracted_text=ext_text,
            is_primary=is_prim,
        )
        db.add(doc)
        db.flush()
        docs_map[category] = doc

    desc = job_description or (
        "We are hiring a Senior AI Platform Engineer at Acme Robotics to build Python, FastAPI, "
        "RAG, PostgreSQL, and Kubernetes inference services. Candidates should attach an official "
        "transcript and a portfolio or code sample demonstrating LLM system design."
    )
    job = JobPosting(
        external_id="gh-9912",
        source="greenhouse",
        title="Senior AI Platform Engineer",
        company="Acme Robotics",
        location="San Francisco, CA (Hybrid)",
        work_mode="hybrid",
        employment_type="full-time",
        experience_level="senior",
        field_category="AI",
        salary_min=185000,
        salary_max=230000,
        salary_currency="USD",
        description_text=desc,
        requirements_json=["Python", "FastAPI", "RAG", "PostgreSQL", "Kubernetes", "Terraform"],
        url="https://boards.greenhouse.io/acmerobotics/jobs/9912",
        apply_url="https://boards.greenhouse.io/acmerobotics/jobs/9912#app",
        ats_type="greenhouse",
    )
    db.add(job)
    db.commit()
    db.refresh(profile)
    db.refresh(job)
    return profile, job, docs_map


# ---------------------------------------------------------------------------
# 1. Hardware Advisor Tests (16GB Windows GPU & 18GB macOS Unified RAM)
# ---------------------------------------------------------------------------

def test_hardware_advisor_detects_host_and_recommends_16gb_win_and_18gb_mac_models():
    hw = detect_host_hardware()
    assert isinstance(hw["os"], str) and hw["os"]
    assert isinstance(hw["total_ram_gb"], float) and hw["total_ram_gb"] > 0
    assert hw["recommended_num_ctx"] == 8192
    assert hw["recommended_concurrency"] == 1
    assert "windows_16gb_gpu" in hw["hardware_profiles"]
    assert "macos_18gb_ram" in hw["hardware_profiles"]

    recs = get_recommended_models(hw)
    assert len(recs) >= 6

    win_models = {m["model"] for m in recs if m["hardware_profile"] == "windows_16gb_gpu"}
    mac_models = {m["model"] for m in recs if m["hardware_profile"] == "macos_18gb_ram"}

    assert {
        "qwen2.5:14b-instruct-q4_K_M",
        "llama3.1:8b-instruct-q8_0",
        "gemma2:9b-instruct-q6_K",
    }.issubset(win_models)

    assert {
        "qwen2.5:14b-instruct-q4_K_M",
        "llama3.1:8b-instruct-q6_K",
        "qwen2.5:7b-instruct-q8_0",
    }.issubset(mac_models)


# ---------------------------------------------------------------------------
# 2. Local AI Status, Config Persistence, Pull Model & Profile Extraction
# ---------------------------------------------------------------------------

def test_ai_status_and_config_persistence_offline_and_mocked(isolated_env, monkeypatch: pytest.MonkeyPatch):
    client: TestClient = isolated_env.client

    # Force offline connection error
    async def _mock_offline_get(self, url: str, *args, **kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx.AsyncClient, "get", _mock_offline_get)

    resp = client.get("/api/ai/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["connected"] is False
    assert body["provider"] == "ollama"
    assert body["base_url"] == "http://127.0.0.1:11434"
    assert body["active_model"] == "qwen2.5:14b-instruct-q4_K_M"
    assert body["temperature"] == 0.2
    assert body["num_ctx"] == 8192
    assert isinstance(body["host_hardware"], dict)
    assert isinstance(body["recommended_models"], list) and len(body["recommended_models"]) >= 6

    # Verify POST /api/ai/status alias also returns identical status structure
    post_status = client.post("/api/ai/status")
    assert post_status.status_code == 200
    assert post_status.json()["active_model"] == "qwen2.5:14b-instruct-q4_K_M"

    # Update config to OpenAI-compatible LM Studio / MLX server and mock /v1/models
    async def _mock_openai_get(self, url: str, *args, **kwargs):
        assert url == "http://127.0.0.1:1234/v1/models"
        req = httpx.Request("GET", url)
        return httpx.Response(
            200,
            json={"data": [{"id": "qwen2.5-14b-instruct-mlx"}, {"id": "llama-3.1-8b-q6"}]},
            request=req,
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", _mock_openai_get)

    put_resp = client.put(
        "/api/ai/config",
        json={
            "provider": "openai_compatible",
            "base_url": "http://127.0.0.1:1234/v1",
            "active_model": "qwen2.5-14b-instruct-mlx",
            "temperature": 0.15,
            "num_ctx": 8192,
        },
    )
    assert put_resp.status_code == 200
    updated = put_resp.json()
    assert updated["connected"] is True
    assert updated["provider"] == "openai_compatible"
    assert updated["available_models"] == ["qwen2.5-14b-instruct-mlx", "llama-3.1-8b-q6"]

    cfg_file = isolated_env.data_dir / "ai_config.json"
    assert cfg_file.exists()
    saved = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert saved["active_model"] == "qwen2.5-14b-instruct-mlx"
    assert saved["temperature"] == 0.15


def test_pull_model_offline_cli_fallback_and_mocked_ollama_pull(isolated_env, monkeypatch: pytest.MonkeyPatch):
    client: TestClient = isolated_env.client

    async def _offline_req(self, *args, **kwargs):
        raise httpx.ConnectError("Ollama not running")

    monkeypatch.setattr(httpx.AsyncClient, "get", _offline_req)
    monkeypatch.setattr(httpx.AsyncClient, "post", _offline_req)

    res_offline = client.post("/api/ai/pull-model", json={"model": "llama3.1:8b-instruct-q6_K"})
    assert res_offline.status_code == 200
    off_data = res_offline.json()
    assert off_data["status"] == "offline"
    assert "ollama pull llama3.1:8b-instruct-q6_K" in off_data["command"]
    assert "ollama pull llama3.1:8b-instruct-q6_K" in off_data["message"]

    # Now mock live Ollama /api/tags and /api/pull
    async def _online_get(self, url: str, *args, **kwargs):
        return httpx.Response(200, json={"models": []}, request=httpx.Request("GET", url))

    async def _online_post(self, url: str, *args, **kwargs):
        assert url.endswith("/api/pull")
        payload = kwargs.get("json", {})
        assert payload["stream"] is False
        return httpx.Response(200, json={"status": "success"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", _online_get)
    monkeypatch.setattr(httpx.AsyncClient, "post", _online_post)

    res_online = client.post("/api/ai/pull-model", json={"model": "qwen2.5:14b-instruct-q4_K_M"})
    assert res_online.status_code == 200
    on_data = res_online.json()
    assert on_data["ok"] is True
    assert on_data["status"] == "success"


def test_extract_profile_offline_fallback_and_mocked_ai(isolated_env, monkeypatch: pytest.MonkeyPatch):
    client: TestClient = isolated_env.client

    sample_cv = """
    Jordan Rivera
    Staff Machine Learning Engineer | Seattle, WA
    jordan.rivera@domain.io | (206) 555-0144 | linkedin.com/in/jordanrivera | github.com/jrivera

    SUMMARY
    ML systems engineer building low-latency LLM serving and data pipelines.

    SKILLS
    Python, PyTorch, FastAPI, Docker, Kubernetes, PostgreSQL, RAG

    EXPERIENCE
    Staff ML Engineer | Hyperion AI | Jan 2021 – Present
    • Built RAG indexing service handling 12M documents with PostgreSQL and Python.
    • Reduced GPU inference latency by 42% using quantized models.

    EDUCATION
    M.S. Computer Science | University of Washington | 2020
    """

    async def _offline_req(self, *args, **kwargs):
        raise httpx.ConnectError("Offline")

    monkeypatch.setattr(httpx.AsyncClient, "get", _offline_req)
    monkeypatch.setattr(httpx.AsyncClient, "post", _offline_req)

    resp = client.post("/api/ai/extract-profile", json={"raw_text": sample_cv})
    assert resp.status_code == 200
    parsed = resp.json()
    assert parsed["ai_used"] is False
    assert parsed["full_name"] == "Jordan Rivera"
    assert parsed["email"] == "jordan.rivera@domain.io"
    assert "linkedin.com/in/jordanrivera" in parsed["linkedin_url"]
    assert "github.com/jrivera" in parsed["github_url"]
    assert "Python" in parsed["skills_json"]
    assert "PyTorch" in parsed["skills_json"]
    assert len(parsed["experience_json"]) >= 1
    assert len(parsed["education_json"]) >= 1


# ---------------------------------------------------------------------------
# 3. Unicode-Safe ATS PDF Rendering Tests
# ---------------------------------------------------------------------------

def test_unicode_safe_pdf_rendering_never_crashes_latin1(tmp_path: Path):
    torture_md = (
        "# Élodie Márquez-Chen — Łukasz Černý\n"
        "San Francisco, CA • elodie@example.com • €190k+ • “Smart Quotes” & ‘Apostrophes’\n\n"
        "## Professional Summary\n"
        "Led end-to-end AI architecture → 99.98% uptime ≥ SLA across Zürich & São Paulo 🚀.\n"
        "Control chars test:\x85\x93\x94\u200b and ultra-long URL: "
        "https://careers.example.com/applications/super/long/unbroken/path/" + ("segment_" * 14) + "\n\n"
        "## Core Skills\n"
        "- **Languages & Frameworks:** Python, TypeScript, FastAPI, PyTorch\n"
        "• Bullet with Unicode dot and em-dash — zero Latin-1 encoding failure\n"
    )
    sanitized = sanitize_for_pdf(torture_md)
    # Must encode cleanly to latin-1 without any UnicodeEncodeError
    sanitized.encode("latin-1")

    cv_pdf = render_cv_pdf(torture_md, tmp_path / "unicode_cv.pdf", candidate_name="Élodie Márquez-Chen")
    intro_pdf = render_intro_letter_pdf(
        "Dear Hiring Team —\n\nI’m thrilled to apply for “Senior AI Engineer” at Zürcher Tech (€180k) → 🚀!\n\nSincerely,\nÉlodie Márquez-Chen",
        tmp_path / "unicode_intro.pdf",
        candidate_name="Élodie Márquez-Chen",
        contact_line="elodie@example.com • +1 415-555-0192",
        company="Zürcher Tech",
        job_title="Senior AI Engineer",
    )

    for pdf_path in (cv_pdf, intro_pdf):
        assert pdf_path.exists()
        raw = pdf_path.read_bytes()
        assert raw.startswith(b"%PDF-")
        assert len(raw) > 800
        reader = PdfReader(str(pdf_path))
        assert len(reader.pages) >= 1
        extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
        assert "Márquez-Chen" in extracted or "Marquez-Chen" in extracted


# ---------------------------------------------------------------------------
# 4. Tailoring, Vault Attachment Auto-Selection & Mocked Ollama / Batch Tests
# ---------------------------------------------------------------------------

def test_offline_tailoring_reorders_skills_selects_vault_docs_and_renders_pdfs(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    async def _offline_req(self, *args, **kwargs):
        raise httpx.ConnectError("Offline")

    monkeypatch.setattr(httpx.AsyncClient, "get", _offline_req)
    monkeypatch.setattr(httpx.AsyncClient, "post", _offline_req)

    with isolated_env.SessionLocal() as db:
        _profile, job, docs_map = _seed_candidate_and_job(db, isolated_env.uploads_dir)
        job_id = job.id
        transcript_id = docs_map["transcript"].id
        portfolio_id = docs_map["portfolio"].id
        work_auth_id = docs_map["work_authorization"].id
        cv_doc_id = docs_map["cv"].id

    resp = isolated_env.client.post(f"/api/ai/tailor/{job_id}")
    assert resp.status_code == 200
    payload = resp.json()

    assert payload["ai_used"] is False
    assert payload["model_used"] == "deterministic-ats-fallback"

    app_data = payload["application"]
    assert app_data["status"] == "ready_to_apply"
    assert 50.0 <= app_data["match_score"] <= 100.0
    assert "Kubernetes" in app_data["missing_keywords_json"]
    assert "Terraform" in app_data["missing_keywords_json"]

    # Verify truthful tailoring: real employer preserved, role-aligned skills highlighted, company named in letter
    assert "Nimbus Data Systems" in app_data["tailored_cv_markdown"]
    assert "Role-Aligned Competencies" in app_data["tailored_cv_markdown"]
    assert "Acme Robotics" in app_data["tailored_intro_letter_text"]
    assert "Senior AI Platform Engineer" in app_data["tailored_intro_letter_text"]

    # Verify Vault Attachment Auto-Matching: transcript + portfolio selected; unrequested work_auth & master cv excluded
    attached_ids = set(app_data["attached_document_ids_json"])
    assert transcript_id in attached_ids
    assert portfolio_id in attached_ids
    assert work_auth_id not in attached_ids
    assert cv_doc_id not in attached_ids

    # Verify nested job & download_urls contract
    assert app_data["job"]["id"] == job_id
    assert app_data["download_urls"]["cv_pdf"] == f"/api/applications/{app_data['id']}/download/cv_pdf"
    assert (
        app_data["download_urls"]["intro_letter_pdf"]
        == f"/api/applications/{app_data['id']}/download/intro_letter_pdf"
    )

    # Verify physical PDFs exist in GENERATED_DIR and are valid %PDF documents
    cv_pdf = isolated_env.generated_dir / f"tailored_cv_job_{job_id}.pdf"
    intro_pdf = isolated_env.generated_dir / f"intro_letter_job_{job_id}.pdf"
    assert cv_pdf.exists() and cv_pdf.read_bytes().startswith(b"%PDF-")
    assert intro_pdf.exists() and intro_pdf.read_bytes().startswith(b"%PDF-")


def test_mocked_ollama_tailoring_and_sequential_batch_tailor(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    with isolated_env.SessionLocal() as db:
        _profile, job1, _docs = _seed_candidate_and_job(db, isolated_env.uploads_dir)
        job2 = JobPosting(
            external_id="lv-202",
            source="lever",
            title="Staff Backend Engineer (Python)",
            company=" Zephyr Cloud ",
            location="Remote",
            work_mode="remote",
            employment_type="full-time",
            experience_level="senior",
            field_category="Engineering",
            description_text="Looking for Staff Backend Engineer skilled in Python, FastAPI, Docker, and AWS certification.",
            requirements_json=["Python", "FastAPI", "Docker", "AWS"],
            url="https://jobs.lever.co/zephyr/202",
            apply_url="https://jobs.lever.co/zephyr/202/apply",
            ats_type="lever",
        )
        db.add(job2)
        db.commit()
        db.refresh(job2)
        j1_id, j2_id = job1.id, job2.id

    call_sequence: list[str] = []

    async def _mock_ollama_get(self, url: str, *args, **kwargs):
        return httpx.Response(
            200,
            json={"models": [{"name": "qwen2.5:14b-instruct-q4_K_M"}]},
            request=httpx.Request("GET", url),
        )

    async def _mock_ollama_post(self, url: str, *args, **kwargs):
        assert url.endswith("/api/chat")
        req_json = kwargs.get("json", {})
        assert req_json["format"] == "json"
        assert req_json["options"]["num_ctx"] == 8192
        call_sequence.append(req_json["model"])

        llm_reply = {
            "match_score": 91.5,
            "match_reasoning": "Exceptional match across Python, FastAPI, RAG, and production microservices.",
            "missing_keywords": ["Helm"],
            "tailored_cv_markdown": (
                "# Élodie Márquez-Chen\n"
                "San Francisco, CA | elodie.chen@example.com\n\n"
                "## Professional Summary\n"
                "Senior AI & Backend Systems Engineer tailored specifically via Local Qwen 2.5 14B.\n\n"
                "## Core Skills & Technologies\n"
                "- **Primary:** Python, FastAPI, RAG, PostgreSQL, Docker\n\n"
                "## Professional Experience\n"
                "### Senior Backend Engineer | Nimbus Data Systems | 2022 - Present\n"
                "- Architected FastAPI and Python RAG inference microservices serving 40k daily requests.\n"
            ),
            "tailored_intro_letter_text": (
                "Dear Hiring Team,\n\n"
                "I am excited to submit my tailored application generated locally via Qwen 2.5 14B, "
                "highlighting my production FastAPI and RAG architecture work at Nimbus Data Systems.\n\n"
                "Sincerely,\nÉlodie Márquez-Chen"
            ),
            "screening_answers": {
                "Why this role?": "Direct alignment with my local AI and FastAPI systems expertise."
            },
        }
        return httpx.Response(
            200,
            json={
                "model": "qwen2.5:14b-instruct-q4_K_M",
                "message": {"role": "assistant", "content": json.dumps(llm_reply)},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", _mock_ollama_get)
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_ollama_post)

    batch_resp = isolated_env.client.post(
        "/api/ai/batch-tailor",
        json={"job_ids": [j1_id, j2_id]},
    )
    assert batch_resp.status_code == 200
    bdata = batch_resp.json()
    assert bdata["completed_count"] == 2
    assert bdata["failed_count"] == 0
    assert bdata["ai_used"] is True
    assert bdata["model_used"] == "qwen2.5:14b-instruct-q4_K_M"
    assert len(call_sequence) == 2
    assert bdata["applications"][0]["match_score"] == 91.5


# ---------------------------------------------------------------------------
# 5. Autofill Package & Compliant Assisted-Apply Tests
# ---------------------------------------------------------------------------

def test_prepare_autofill_package_bundles_fields_pdfs_and_vault_attachments(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    async def _offline_req(self, *args, **kwargs):
        raise httpx.ConnectError("Offline")

    monkeypatch.setattr(httpx.AsyncClient, "get", _offline_req)
    monkeypatch.setattr(httpx.AsyncClient, "post", _offline_req)

    with isolated_env.SessionLocal() as db:
        _profile, job, _docs = _seed_candidate_and_job(
            db,
            isolated_env.uploads_dir,
            job_description=(
                "Senior AI Platform Engineer at Acme Robotics. Please attach a Letter of Introduction, "
                "your official transcript, and a portfolio of LLM work."
            ),
        )
        intro_vault_path = isolated_env.uploads_dir / "Elena_Letter_of_Introduction.pdf"
        intro_vault_path.write_bytes(b"%PDF-1.4\n%Vault intro letter bytes")
        intro_vault_doc = ProfileDocument(
            category="intro_letter",
            section_key="intro_letter",
            label="Elena Letter of Introduction",
            filename="Elena_Letter_of_Introduction.pdf",
            stored_path=str(intro_vault_path),
            mime_type="application/pdf",
            file_size=36,
            extracted_text="Dear Hiring Manager, sample vault intro letter.",
            is_primary=True,
        )
        db.add(intro_vault_doc)
        db.commit()
        db.refresh(intro_vault_doc)
        intro_vault_id = intro_vault_doc.id
        job_id = job.id

    tailor_res = isolated_env.client.post(f"/api/ai/tailor/{job_id}").json()
    app_id = tailor_res["application"]["id"]
    assert intro_vault_id in tailor_res["application"]["attached_document_ids_json"]

    autofill_resp = isolated_env.client.post(f"/api/assist/prepare-autofill/{app_id}")
    assert autofill_resp.status_code == 200
    pkg = autofill_resp.json()

    # Check candidate fields
    fields = pkg["fields"]
    assert fields["first_name"] == "Élodie"
    assert fields["last_name"] == "Márquez-Chen"
    assert fields["full_name"] == "Élodie Márquez-Chen"
    assert fields["email"] == "elodie.chen@example.com"
    assert fields["phone"] == "+1 (415) 555-0192"
    assert fields["linkedin_url"] == "https://www.linkedin.com/in/elodie-marquez-chen"
    assert fields["github_url"] == "https://github.com/elodie-chen"
    assert fields["portfolio_url"] == "https://elodie.dev"
    assert "Acme Robotics" in fields["cover_letter"]

    # Check unpacked flat screening answers (no nested [object Object])
    sa = pkg["screening_answers"]
    assert sa["requires_sponsorship"] == "No"
    assert sa["Preferred work environment"].startswith("Remote")
    assert all(isinstance(v, str) for v in sa.values())

    # Check files: Tailored CV PDF + Tailored Intro Letter PDF + matched Vault docs (intro_letter, transcript, portfolio)
    roles = [f["role"] for f in pkg["files"]]
    assert roles[0] == "cv"
    assert roles[1] == "intro_letter"
    assert "supporting_document" in roles
    assert "transcript" in roles
    assert "portfolio" in roles

    vault_intro_entry = next(f for f in pkg["files"] if f.get("document_id") == intro_vault_id)
    assert vault_intro_entry["role"] == "supporting_document"
    assert "letter_of_introduction" not in vault_intro_entry["filename"].lower()
    assert "supporting_attachment" in vault_intro_entry["filename"].lower()

    for f_item in pkg["files"]:
        raw_bytes = base64.b64decode(f_item["base64"])
        assert raw_bytes.startswith(b"%PDF-")

    # Check mandatory compliance rules
    assert pkg["compliance_rules"]["human_review_required"] is True
    assert pkg["compliance_rules"]["never_bypass_captcha_or_gates"] is True


def test_assisted_launch_session_visible_browser_captcha_pause_and_missing_binary_fallback(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    async def _offline_req(self, *args, **kwargs):
        raise httpx.ConnectError("Offline")

    monkeypatch.setattr(httpx.AsyncClient, "get", _offline_req)
    monkeypatch.setattr(httpx.AsyncClient, "post", _offline_req)

    with isolated_env.SessionLocal() as db:
        _profile, job, _docs = _seed_candidate_and_job(db, isolated_env.uploads_dir)
        job_id = job.id

    app_id = isolated_env.client.post(f"/api/ai/tailor/{job_id}").json()["application"]["id"]

    # Case A: Mocked Playwright with Greenhouse form + Cloudflare Turnstile widget on page
    launch_kwargs_captured: dict[str, Any] = {}
    filled_actions: list[tuple[str, str]] = []
    uploaded_actions: list[tuple[str, str]] = []
    clicked_selectors: list[str] = []

    class _FakeLocator:
        def __init__(self, selector: str):
            self.selector = selector

        @property
        def first(self):
            return self

        def nth(self, idx: int):
            return _FakeLocator(f"{self.selector}>>nth={idx}")

        async def count(self) -> int:
            present = {
                "#first_name",
                "#last_name",
                "#email",
                "#phone",
                'input[type="file"]#resume',
                'input[type="file"]#cover_letter',
                ".cf-turnstile",
                "body",
            }
            if self.selector in present:
                return 1
            if self.selector == 'input[type="file"]':
                return 3
            return 0

        async def is_visible(self) -> bool:
            return True

        async def fill(self, value: str, timeout: int = 2000):
            filled_actions.append((self.selector, value))

        async def set_input_files(self, filepath: str, timeout: int = 3000):
            uploaded_actions.append((self.selector, filepath))

        async def click(self, *args, **kwargs):
            clicked_selectors.append(self.selector)

        async def inner_text(self, timeout: int = 1500) -> str:
            return "Greenhouse job application form for Acme Robotics"

    class _FakePage:
        url = "https://boards.greenhouse.io/acmerobotics/jobs/9912#app"

        async def goto(self, url: str, **kwargs):
            self.url = url

        def locator(self, selector: str) -> _FakeLocator:
            return _FakeLocator(selector)

    class _FakeContext:
        async def new_page(self):
            return _FakePage()

        async def close(self):
            pass

    class _FakeBrowser:
        async def new_context(self):
            return _FakeContext()

        async def close(self):
            pass

    class _FakeChromium:
        async def launch(self, **kwargs):
            launch_kwargs_captured.update(kwargs)
            return _FakeBrowser()

    class _FakePlaywrightInstance:
        chromium = _FakeChromium()

        async def stop(self):
            pass

    class _FakeAsyncPlaywrightCM:
        async def start(self):
            return _FakePlaywrightInstance()

    fake_pw_module = SimpleNamespace(async_playwright=lambda: _FakeAsyncPlaywrightCM())
    monkeypatch.setitem(sys.modules, "playwright.async_api", fake_pw_module)

    applier_mod._ACTIVE_SESSIONS.clear()
    res_a = isolated_env.client.post(f"/api/assist/launch-session/{app_id}")
    assert res_a.status_code == 200
    data_a = res_a.json()

    # STRICT COMPLIANCE VERIFICATIONS:
    # 1. Must launch visible browser (headless=False)
    assert launch_kwargs_captured.get("headless") is False
    # 2. Must NEVER click any CAPTCHA widget or Submit button
    assert clicked_selectors == []
    # 3. Standard fields and tailored PDFs filled, then immediately paused for human verification
    assert "first_name" in data_a["filled_fields"]
    assert "last_name" in data_a["filled_fields"]
    assert "email" in data_a["filled_fields"]
    assert len(data_a["attached_files"]) >= 2
    assert data_a["status"] == "awaiting_human_verification"
    assert data_a["paused_for_human"] is True
    assert "captcha" in data_a["pause_reason"]
    isolated_env.client.post("/api/assist/portal-session/close")

    # Case B: Missing Playwright Chromium binary fallback (must not crash!)
    class _MissingBinaryChromium:
        async def launch(self, **kwargs):
            raise RuntimeError("Executable doesn't exist at /ms-playwright/chromium/chrome")

    class _MissingBinaryPW:
        chromium = _MissingBinaryChromium()

    class _MissingBinaryCM:
        async def start(self):
            return _MissingBinaryPW()

    monkeypatch.setitem(
        sys.modules,
        "playwright.async_api",
        SimpleNamespace(async_playwright=lambda: _MissingBinaryCM()),
    )

    res_b = isolated_env.client.post(f"/api/assist/launch-session/{app_id}")
    assert res_b.status_code == 200
    data_b = res_b.json()
    assert data_b["status"] == "awaiting_human_verification"
    assert data_b["paused_for_human"] is True
    assert data_b["fallback_mode"] == "browser_extension"
    assert "Browser Copilot" in data_b["message"]


def test_assisted_launch_session_pauses_immediately_at_login_wall(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    async def _offline_req(self, *args, **kwargs):
        raise httpx.ConnectError("Offline")

    monkeypatch.setattr(httpx.AsyncClient, "get", _offline_req)
    monkeypatch.setattr(httpx.AsyncClient, "post", _offline_req)

    with isolated_env.SessionLocal() as db:
        _profile, job, _docs = _seed_candidate_and_job(db, isolated_env.uploads_dir)
        job.apply_url = "https://company.myworkdayjobs.com/en-US/careers/login"
        db.commit()
        job_id = job.id

    app_id = isolated_env.client.post(f"/api/ai/tailor/{job_id}").json()["application"]["id"]

    filled_attempts: list[str] = []

    class _LoginLocator:
        def __init__(self, selector: str):
            self.selector = selector

        @property
        def first(self):
            return self

        async def count(self) -> int:
            if "password" in self.selector or self.selector == "body":
                return 1
            return 0

        async def fill(self, value: str, timeout: int = 2000):
            filled_attempts.append(self.selector)

        async def inner_text(self, timeout: int = 1500) -> str:
            return "Sign in to your candidate account"

    class _LoginPage:
        url = "https://company.myworkdayjobs.com/en-US/careers/login"

        async def goto(self, url: str, **kwargs):
            self.url = url

        def locator(self, selector: str):
            return _LoginLocator(selector)

    class _LoginContext:
        async def new_page(self):
            return _LoginPage()

    class _LoginBrowser:
        async def new_context(self):
            return _LoginContext()

    class _LoginChromium:
        async def launch(self, **kwargs):
            assert kwargs.get("headless") is False
            return _LoginBrowser()

    class _LoginPW:
        chromium = _LoginChromium()

    class _LoginCM:
        async def start(self):
            return _LoginPW()

    monkeypatch.setitem(
        sys.modules,
        "playwright.async_api",
        SimpleNamespace(async_playwright=lambda: _LoginCM()),
    )

    applier_mod._ACTIVE_SESSIONS.clear()
    res = isolated_env.client.post(f"/api/assist/launch-session/{app_id}")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "awaiting_human_verification"
    assert body["paused_for_human"] is True
    assert body["pause_reason"] == "login_wall_detected"
    assert body["filled_fields"] == []
    assert filled_attempts == []
    applier_mod._ACTIVE_SESSIONS.clear()


def test_quality_auditor_auto_fixes_placeholders_rerenders_pdfs_and_catches_hallucinations(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    """Verify two-layer quality self-auditor: auto-fix placeholders + regenerate PDF, and block ungrounded employers."""
    async def _offline_req(self, *args, **kwargs):
        raise httpx.ConnectError("Offline")

    monkeypatch.setattr(httpx.AsyncClient, "get", _offline_req)
    monkeypatch.setattr(httpx.AsyncClient, "post", _offline_req)

    with isolated_env.SessionLocal() as db:
        _profile, job, _docs = _seed_candidate_and_job(db, isolated_env.uploads_dir)
        job_id = job.id

    # 1. Tailoring automatically runs quality auditor and passes
    tailor_res = isolated_env.client.post(f"/api/ai/tailor/{job_id}").json()
    app_data = tailor_res["application"]
    app_id = app_data["id"]
    assert app_data["quality_passed"] is True
    assert app_data["quality_score"] >= 80.0
    assert app_data["quality_audit_json"]["checks"] == {
        "grounding": True,
        "no_placeholders": True,
        "ats_keywords": True,
        "pdfs_valid": True,
        "attachments_ready": True,
    }

    # 2. Inject leftover placeholders into CV & Intro Letter -> POST /api/ai/audit/{app_id} must auto-fix & re-render PDF
    with isolated_env.SessionLocal() as db:
        rec = db.query(ApplicationRecord).filter(ApplicationRecord.id == app_id).first()
        assert rec is not None
        rec.tailored_cv_markdown = (
            "# [Your Name]\n"
            "elodie.chen@example.com | San Francisco, CA\n\n"
            "## Professional Summary\n"
            "Applying for [Role] at [Company] specializing in Python, FastAPI, RAG, and PostgreSQL.\n"
            "TODO: remove draft note\n\n"
            "## Professional Experience\n"
            "### Senior Backend Engineer | Nimbus Data Systems | 2022 - Present\n"
            "- Built Python and FastAPI RAG platforms on PostgreSQL.\n"
        )
        rec.tailored_intro_letter_text = (
            "Dear Hiring Team at [Company],\n\n"
            "I am excited to apply for [Role]. Lorem ipsum dolor sit amet.\n\n"
            "Sincerely,\n[Your Name]"
        )
        db.commit()

    audit_resp = isolated_env.client.post(f"/api/ai/audit/{app_id}")
    assert audit_resp.status_code == 200
    audit_body = audit_resp.json()
    audit_info = audit_body["audit"]
    fixed_app = audit_body["application"]

    assert audit_info["passed"] is True
    assert audit_info["checks"]["no_placeholders"] is True
    assert len(audit_info["fixes_applied"]) >= 3
    assert "[Company]" not in fixed_app["tailored_cv_markdown"]
    assert "Acme Robotics" in fixed_app["tailored_cv_markdown"]
    assert "Acme Robotics" in fixed_app["tailored_intro_letter_text"]
    assert "Lorem ipsum" not in fixed_app["tailored_intro_letter_text"]

    # Confirm regenerated PDF on disk contains remediated text
    intro_pdf = Path(fixed_app["tailored_intro_letter_pdf_path"])
    reader = PdfReader(str(intro_pdf))
    pdf_txt = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "Acme Robotics" in pdf_txt
    assert "[Company]" not in pdf_txt

    # 3. Inject fabricated employer & foreign email -> grounding check MUST fail & block auto-submit
    with isolated_env.SessionLocal() as db:
        rec = db.query(ApplicationRecord).filter(ApplicationRecord.id == app_id).first()
        assert rec is not None
        rec.tailored_cv_markdown = (
            "# Élodie Márquez-Chen\n"
            "impostor@fabricated-mail.org\n\n"
            "## Professional Summary\n"
            "Python FastAPI RAG PostgreSQL engineer.\n\n"
            "## Professional Experience\n"
            "### Principal Architect | QuantumHallucinationCorp | 2021 - 2024\n"
            "- Invented fake employer credentials.\n"
        )
        db.commit()

    bad_audit = isolated_env.client.post(f"/api/ai/audit/{app_id}").json()
    assert bad_audit["audit"]["checks"]["grounding"] is False
    assert bad_audit["audit"]["passed"] is False
    assert bad_audit["application"]["quality_passed"] is False
    assert any("QuantumHallucinationCorp" in msg or "Ungrounded" in msg for msg in bad_audit["audit"]["issues"])


def test_portal_session_manager_and_autopilot_config(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    """Verify persistent browser profile session status/open/close and autopilot guardrail config."""
    client: TestClient = isolated_env.client

    # Autopilot config defaults & update
    cfg_get = client.get("/api/assist/autopilot-config")
    assert cfg_get.status_code == 200
    c_body = cfg_get.json()
    assert c_body["auto_submit_enabled"] is True
    assert c_body["min_match_score"] == 60.0
    assert c_body["min_quality_score"] == 75.0
    assert c_body["daily_apply_limit"] == 25
    assert c_body["dry_run"] is False
    assert c_body["applied_today_count"] == 0

    cfg_put = client.put(
        "/api/assist/autopilot-config",
        json={"min_match_score": 70.0, "daily_apply_limit": 15, "dry_run": True},
    )
    assert cfg_put.status_code == 200
    assert cfg_put.json()["min_match_score"] == 70.0
    assert cfg_put.json()["daily_apply_limit"] == 15
    assert cfg_put.json()["dry_run"] is True

    # Portal session status before initialization
    st = client.get("/api/assist/portal-session/status")
    assert st.status_code == 200
    st_data = st.json()
    assert st_data["session_open"] is False
    portal_ids = {p["id"] for p in st_data["supported_portals"]}
    assert {"linkedin", "indeed", "workday", "greenhouse", "lever", "ashby"} == portal_ids

    # Mock persistent Playwright context for open & close
    persistent_calls: list[dict[str, Any]] = []

    class _PortalPage:
        def __init__(self):
            self.url = "about:blank"

        async def goto(self, url: str, **kwargs):
            self.url = url

    class _PortalContext:
        def __init__(self):
            self.pages: list[_PortalPage] = []
            self.closed = False

        async def new_page(self):
            p = _PortalPage()
            self.pages.append(p)
            return p

        async def close(self):
            self.closed = True

    class _PortalChromium:
        async def launch_persistent_context(self, user_data_dir: str, **kwargs):
            assert kwargs.get("headless") is False
            Path(user_data_dir).mkdir(parents=True, exist_ok=True)
            (Path(user_data_dir) / "Cookies").write_text("persisted_cookie=1", encoding="utf-8")
            persistent_calls.append({"user_data_dir": user_data_dir, **kwargs})
            return _PortalContext()

    class _PortalPW:
        chromium = _PortalChromium()

        async def stop(self):
            pass

    class _PortalCM:
        async def start(self):
            return _PortalPW()

    monkeypatch.setitem(
        sys.modules,
        "playwright.async_api",
        SimpleNamespace(async_playwright=lambda: _PortalCM()),
    )

    open_res = client.post("/api/assist/portal-session/open", json={"portal_id": "linkedin"})
    assert open_res.status_code == 200
    open_data = open_res.json()
    assert open_data["opened"] is True
    assert open_data["session_open"] is True
    assert "https://www.linkedin.com/login" in open_data["active_urls"]
    assert len(persistent_calls) == 1

    close_res = client.post("/api/assist/portal-session/close")
    assert close_res.status_code == 200
    close_data = close_res.json()
    assert close_data["session_open"] is False
    # Cookies in browser_profile must remain persisted on disk after closing window
    assert close_data["profile_initialized"] is True


def test_auto_apply_ungated_autosubmit_vs_captcha_and_otp_pause_and_batch_autopilot(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    """Verify un-gated auto-submit, dry-run, strict pause on OTP/CAPTCHA gates, and batch/full autopilot."""
    async def _offline_req(self, *args, **kwargs):
        raise httpx.ConnectError("Offline")

    monkeypatch.setattr(httpx.AsyncClient, "get", _offline_req)
    monkeypatch.setattr(httpx.AsyncClient, "post", _offline_req)

    with isolated_env.SessionLocal() as db:
        _profile, job_ungated, _docs = _seed_candidate_and_job(db, isolated_env.uploads_dir)
        job_ungated.apply_url = "https://jobs.lever.co/acmerobotics/clean-form/apply"

        job_otp = JobPosting(
            external_id="gh-otp-2",
            source="greenhouse",
            title="Senior AI Systems Engineer",
            company="Bastion AI",
            location="Remote",
            work_mode="remote",
            employment_type="full-time",
            experience_level="senior",
            field_category="AI",
            description_text="Python FastAPI RAG PostgreSQL engineer.",
            requirements_json=["Python", "FastAPI", "RAG", "PostgreSQL"],
            url="https://boards.greenhouse.io/bastion/jobs/2",
            apply_url="https://boards.greenhouse.io/bastion/jobs/2#otp-form",
            ats_type="greenhouse",
            match_score=88.0,
        )
        job_captcha = JobPosting(
            external_id="gh-cap-3",
            source="greenhouse",
            title="AI Platform Engineer",
            company="Turnstile Labs",
            location="Remote",
            work_mode="remote",
            employment_type="full-time",
            experience_level="senior",
            field_category="AI",
            description_text="Python FastAPI RAG PostgreSQL engineer.",
            requirements_json=["Python", "FastAPI", "RAG"],
            url="https://boards.greenhouse.io/turnstile/jobs/3",
            apply_url="https://boards.greenhouse.io/turnstile/jobs/3#captcha-form",
            ats_type="greenhouse",
            match_score=85.0,
        )
        job_low_match = JobPosting(
            external_id="misc-4",
            source="manual",
            title="Dental Hygienist",
            company="Smile Clinic",
            location="Austin, TX",
            work_mode="onsite",
            employment_type="full-time",
            experience_level="mid",
            field_category="Healthcare",
            description_text="Clinical dental hygiene licensure and chairside care.",
            requirements_json=["Dental Hygiene License", "Periodontal Care", "Radiography", "CPR"],
            url="https://smile.example.com/jobs/4",
            apply_url="https://smile.example.com/jobs/4/apply",
            ats_type="generic",
            match_score=20.0,
        )
        db.add_all([job_otp, job_captcha, job_low_match])
        db.commit()
        db.refresh(job_ungated)
        db.refresh(job_otp)
        db.refresh(job_captcha)
        db.refresh(job_low_match)
        j_clean_id = job_ungated.id
        j_otp_id = job_otp.id
        j_cap_id = job_captcha.id
        j_low_id = job_low_match.id

    client: TestClient = isolated_env.client
    app_clean_id = client.post(f"/api/ai/tailor/{j_clean_id}").json()["application"]["id"]
    app_otp_id = client.post(f"/api/ai/tailor/{j_otp_id}").json()["application"]["id"]
    app_cap_id = client.post(f"/api/ai/tailor/{j_cap_id}").json()["application"]["id"]

    submit_clicks_by_url: list[str] = []
    otp_fill_attempts: list[str] = []

    class _DynamicAutoLocator:
        def __init__(self, page: "_DynamicAutoPage", selector: str):
            self.page = page
            self.selector = selector

        @property
        def first(self):
            return self

        def nth(self, idx: int):
            return _DynamicAutoLocator(self.page, f"{self.selector}>>nth={idx}")

        async def count(self) -> int:
            u = self.page.url
            base_fields = {
                "#first_name",
                "#last_name",
                "#email",
                "#phone",
                'input[type="file"]#resume',
                'input[type="file"]#cover_letter',
                'button[type="submit"]',
                "body",
            }
            if self.selector in base_fields:
                return 1
            if self.selector == 'input[type="file"]':
                return 2
            if "otp-form" in u and self.selector == 'input[autocomplete="one-time-code"]':
                return 1
            if "captcha-form" in u and self.selector == ".cf-turnstile":
                return 1
            return 0

        async def is_visible(self) -> bool:
            return True

        async def fill(self, value: str, timeout: int = 2000):
            if "one-time-code" in self.selector or "otp" in self.selector.lower():
                otp_fill_attempts.append(value)

        async def set_input_files(self, filepath: str, timeout: int = 3000):
            pass

        async def click(self, *args, **kwargs):
            if "submit" in self.selector:
                submit_clicks_by_url.append(self.page.url)

        async def inner_text(self, timeout: int = 1500) -> str:
            if "submit" in self.selector:
                return "Submit Application"
            return "Standard ATS Application Form"

        async def input_value(self) -> str:
            return "populated"

    class _DynamicAutoPage:
        def __init__(self):
            self.url = "about:blank"

        async def goto(self, url: str, **kwargs):
            self.url = url

        def locator(self, selector: str):
            return _DynamicAutoLocator(self, selector)

        async def wait_for_timeout(self, ms: int):
            pass

        async def close(self):
            pass

    class _DynamicAutoContext:
        def __init__(self):
            self.pages: list[_DynamicAutoPage] = []

        async def new_page(self):
            p = _DynamicAutoPage()
            self.pages.append(p)
            return p

        async def close(self):
            pass

    class _DynamicAutoChromium:
        async def launch_persistent_context(self, user_data_dir: str, **kwargs):
            assert kwargs.get("headless") is False
            return _DynamicAutoContext()

    class _DynamicAutoPW:
        chromium = _DynamicAutoChromium()

        async def stop(self):
            pass

    class _DynamicAutoCM:
        async def start(self):
            return _DynamicAutoPW()

    monkeypatch.setitem(
        sys.modules,
        "playwright.async_api",
        SimpleNamespace(async_playwright=lambda: _DynamicAutoCM()),
    )

    # A) Dry-run on un-gated form -> must NOT click Submit
    dry_res = client.post(f"/api/assist/auto-apply/{app_clean_id}", json={"dry_run": True})
    assert dry_res.status_code == 200
    dry_body = dry_res.json()
    assert dry_body["auto_submitted"] is False
    assert dry_body["submission_mode"] == "dry_run"
    assert dry_body["status"] == "ready_to_apply"
    assert submit_clicks_by_url == []

    # B) Live auto-apply on un-gated form -> MUST click Submit once and mark applied!
    live_res = client.post(f"/api/assist/auto-apply/{app_clean_id}", json={"dry_run": False})
    assert live_res.status_code == 200
    live_body = live_res.json()
    assert live_body["auto_submitted"] is True
    assert live_body["paused_for_human"] is False
    assert live_body["status"] == "applied"
    assert live_body["submission_mode"] == "auto_submitted"
    assert submit_clicks_by_url == ["https://jobs.lever.co/acmerobotics/clean-form/apply"]

    # Confirm applied_today_count incremented to 1
    assert client.get("/api/assist/autopilot-config").json()["applied_today_count"] == 1

    # C) Auto-apply on OTP-gated form -> MUST pause immediately, NEVER fill OTP, NEVER click Submit!
    otp_res = client.post(f"/api/assist/auto-apply/{app_otp_id}")
    assert otp_res.status_code == 200
    otp_body = otp_res.json()
    assert otp_body["auto_submitted"] is False
    assert otp_body["paused_for_human"] is True
    assert otp_body["status"] == "awaiting_human_verification"
    assert otp_body["submission_mode"] == "paused_gate"
    assert "otp" in (otp_body["pause_reason"] or "")
    assert otp_fill_attempts == []
    assert len(submit_clicks_by_url) == 1  # Still only the clean form!

    # D) Batch Auto-Apply across CAPTCHA form + low-match job -> CAPTCHA pauses, low-match skipped by guardrail
    client.put("/api/assist/autopilot-config", json={"min_match_score": 65.0})
    batch_res = client.post(
        "/api/assist/batch-auto-apply",
        json={"job_ids": [j_cap_id, j_low_id], "dry_run": False},
    )
    assert batch_res.status_code == 200
    b_body = batch_res.json()
    assert b_body["processed"] == 1
    assert b_body["auto_submitted"] == 0
    assert b_body["paused_for_human"] == 1
    assert b_body["skipped_low_match_or_quality"] == 1
    assert len(submit_clicks_by_url) == 1  # CAPTCHA form NEVER clicked Submit!

    # E) Full 1-click Autopilot run on newly posted un-gated job
    with isolated_env.SessionLocal() as db:
        job_fresh = JobPosting(
            external_id="lv-fresh-5",
            source="lever",
            title="Senior Python & FastAPI AI Engineer",
            company="Nova Systems",
            location="Remote",
            work_mode="remote",
            employment_type="full-time",
            experience_level="senior",
            field_category="AI",
            description_text="Python FastAPI RAG PostgreSQL Docker inference services.",
            requirements_json=["Python", "FastAPI", "RAG", "PostgreSQL", "Docker"],
            url="https://jobs.lever.co/nova/5",
            apply_url="https://jobs.lever.co/nova/5/apply",
            ats_type="lever",
            match_score=92.0,
        )
        db.add(job_fresh)
        db.commit()

    autopilot_res = client.post(
        "/api/assist/autopilot-run",
        json={"discover_filters": None, "max_applications": 3, "dry_run": False},
    )
    assert autopilot_res.status_code == 200
    ap_body = autopilot_res.json()
    assert ap_body["auto_submitted"] == 1
    assert "https://jobs.lever.co/nova/5/apply" in submit_clicks_by_url


def test_compliance_audit_and_backend_router_integration():
    """Verify ai_engine enforces visible-only browser rules and mounts all Phase 1 & Phase 2 routes."""
    forbidden_flag = "headless=" + "True"
    ai_dir = Path(__file__).resolve().parents[1]
    for py_file in ai_dir.glob("*.py"):
        src = py_file.read_text(encoding="utf-8")
        assert forbidden_flag not in src, f"Non-compliant headless flag found in {py_file.name}"

    from backend.app.main import app as main_app

    openapi_paths = set(main_app.openapi().get("paths", {}).keys())
    expected_paths = {
        "/api/health",
        "/api/ai/status",
        "/api/ai/config",
        "/api/ai/pull-model",
        "/api/ai/extract-profile",
        "/api/ai/tailor/{job_id}",
        "/api/ai/batch-tailor",
        "/api/ai/audit/{app_id}",
        "/api/assist/prepare-autofill/{app_id}",
        "/api/assist/launch-session/{app_id}",
        "/api/assist/portal-session/status",
        "/api/assist/portal-session/open",
        "/api/assist/portal-session/close",
        "/api/assist/browsers",
        "/api/assist/browsers/config",
        "/api/assist/open-url",
        "/api/assist/autopilot-config",
        "/api/assist/auto-apply/{app_id}",
        "/api/assist/batch-auto-apply",
        "/api/assist/autopilot-run",
    }
    assert expected_paths.issubset(openapi_paths)

    client = TestClient(main_app, raise_server_exceptions=True)
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok", "ai_router_loaded": True}


def test_browser_picker_config_and_external_launch(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    """Verify browser detection, config persistence, URL validation, and Brave launch."""
    launched_cmds: list[list[str]] = []

    def _fake_find(browser_id: str) -> str | None:
        return {
            "brave": r"C:\Fake\Brave\brave.exe",
            "brave_isolated": r"C:\Fake\Brave\brave.exe",
            "firefox": r"C:\Fake\Firefox\firefox.exe",
        }.get(browser_id)

    def _fake_popen(cmd, **kwargs):
        launched_cmds.append(list(cmd))
        return SimpleNamespace(pid=4242)

    monkeypatch.setattr(applier_mod, "_find_browser_executable", _fake_find)
    monkeypatch.setattr(applier_mod.subprocess, "Popen", _fake_popen)

    client = isolated_env.client

    # 1. List detected browsers & default settings (ask_every_time=True, default_browser=brave)
    res_list = client.get("/api/assist/browsers")
    assert res_list.status_code == 200
    body = res_list.json()
    ids = [b["id"] for b in body["browsers"]]
    assert ids == ["brave", "brave_isolated", "firefox", "playwright"]
    assert body["ask_every_time"] is True
    assert body["default_browser"] == "brave"

    # 2. Persist updated browser picker preference
    res_cfg = client.put(
        "/api/assist/browsers/config",
        json={"ask_every_time": False, "default_browser": "firefox"},
    )
    assert res_cfg.status_code == 200
    assert res_cfg.json()["ask_every_time"] is False
    assert res_cfg.json()["default_browser"] == "firefox"

    # Restore ask_every_time=True & default_browser=brave
    res_cfg2 = client.put(
        "/api/assist/browsers/config",
        json={"ask_every_time": True, "default_browser": "brave"},
    )
    assert res_cfg2.status_code == 200
    assert res_cfg2.json()["ask_every_time"] is True

    # 3. Open external job posting URL in regular Brave profile
    res_open = client.post(
        "/api/assist/open-url",
        json={"url": "https://www.linkedin.com/jobs/view/12345", "browser_id": "brave"},
    )
    assert res_open.status_code == 200
    open_body = res_open.json()
    assert open_body["opened"] is True
    assert open_body["browser_id"] == "brave"
    assert open_body["browser_name"] == "Brave"
    assert launched_cmds[-1] == [
        r"C:\Fake\Brave\brave.exe",
        "https://www.linkedin.com/jobs/view/12345",
    ]

    # 4. Open portal sign-in in regular Brave profile
    res_portal = client.post(
        "/api/assist/portal-session/open",
        json={"portal_id": "linkedin", "browser_id": "brave"},
    )
    assert res_portal.status_code == 200
    portal_body = res_portal.json()
    assert portal_body["opened"] is True
    assert portal_body["browser_id"] == "brave"
    assert launched_cmds[-1] == [
        r"C:\Fake\Brave\brave.exe",
        "https://www.linkedin.com/login",
    ]

    # 5. Reject non-http(s) URLs strictly
    res_bad = client.post(
        "/api/assist/open-url",
        json={"url": "javascript:alert(1)", "browser_id": "brave"},
    )
    assert res_bad.status_code == 400


