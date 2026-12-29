"""Comprehensive unit and integration test suite for HirePilot Local AI backend."""

import io
from pathlib import Path
from typing import Generator

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from fpdf import FPDF
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app import database
from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models import ApplicationRecord
from backend.app.services.job_discovery import (
    parse_adzuna_payload,
    parse_arbeitnow_payload,
    parse_ashby_payload,
    parse_greenhouse_payload,
    parse_lever_payload,
    parse_remotive_payload,
    parse_themuse_payload,
)


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Provide an isolated SQLite DB and temporary uploads/generated folders per test."""
    test_data_dir = tmp_path / "data"
    test_uploads_dir = test_data_dir / "uploads"
    test_generated_dir = test_data_dir / "generated"
    for folder in (test_data_dir, test_uploads_dir, test_generated_dir):
        folder.mkdir(parents=True, exist_ok=True)

    test_db_path = test_data_dir / "test_app.db"
    test_engine = create_engine(
        f"sqlite:///{test_db_path}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    monkeypatch.setattr(database, "DATA_DIR", test_data_dir)
    monkeypatch.setattr(database, "UPLOADS_DIR", test_uploads_dir)
    monkeypatch.setattr(database, "GENERATED_DIR", test_generated_dir)
    monkeypatch.setattr(database, "engine", test_engine)
    monkeypatch.setattr(database, "SessionLocal", TestingSessionLocal)

    def _override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    yield {
        "data_dir": test_data_dir,
        "uploads_dir": test_uploads_dir,
        "generated_dir": test_generated_dir,
        "db_path": test_db_path,
    }
    app.dependency_overrides.clear()
    test_engine.dispose()


@pytest.fixture()
def client(isolated_env: dict[str, Path]) -> Generator[TestClient, None, None]:
    """Yield a FastAPI TestClient wired to the isolated temporary SQLite database."""
    with TestClient(app) as test_client:
        yield test_client


def _make_sample_pdf_bytes(lines: list[str]) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    for line in lines:
        pdf.cell(0, 7, text=line, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def _make_sample_docx_bytes(lines: list[str]) -> bytes:
    doc = DocxDocument()
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert isinstance(body["ai_router_loaded"], bool)


def test_profile_singleton_auto_create_and_update(client: TestClient) -> None:
    # Auto-creates singleton profile id=1 with clean empty defaults
    get_resp = client.get("/api/profile")
    assert get_resp.status_code == 200
    initial = get_resp.json()
    assert initial["id"] == 1
    assert initial["currency"] == "USD"
    assert initial["target_titles"] == []
    assert initial["skills_json"] == []
    assert initial["screening_answers_json"] == {}

    update_payload = {
        "full_name": "Alex Rivera",
        "email": "alex.rivera@example.com",
        "phone": "+1 (415) 555-0192",
        "location": "San Francisco, CA",
        "headline": "Senior AI & Backend Software Engineer",
        "summary": "Experienced backend and ML engineer building FastAPI and local LLM applications.",
        "linkedin_url": "https://linkedin.com/in/alexrivera",
        "github_url": "https://github.com/alexrivera",
        "target_titles": ["AI Engineer", "Senior Backend Engineer"],
        "target_fields": ["AI & Machine Learning", "Software Engineering"],
        "target_locations": ["Remote", "San Francisco, CA"],
        "work_modes": ["remote", "hybrid"],
        "min_salary": 150000,
        "skills_json": ["Python", "FastAPI", "PyTorch", "TypeScript", "React", "Docker", "SQL"],
        "experience_json": [
            {
                "title": "Senior Backend Engineer",
                "company": "CloudScale Labs",
                "start_date": "Jan 2022",
                "end_date": "Present",
                "bullets": ["Architected FastAPI microservices serving 2M daily requests."],
            }
        ],
        "education_json": [
            {
                "degree": "M.S. Computer Science",
                "institution": "Stanford University",
                "graduation_date": "2020",
            }
        ],
        "screening_answers_json": {
            "work_authorization": "Authorized to work in the US without sponsorship",
            "notice_period": "2 weeks",
        },
        "default_intro_letter_template": "Dear Hiring Team at {{company}}, I am excited to apply...",
    }

    put_resp = client.put("/api/profile", json=update_payload)
    assert put_resp.status_code == 200
    updated = put_resp.json()
    assert updated["id"] == 1
    assert updated["full_name"] == "Alex Rivera"
    assert updated["min_salary"] == 150000
    assert "FastAPI" in updated["skills_json"]
    assert updated["screening_answers_json"]["notice_period"] == "2 weeks"

    # Partial PUT preserves unset fields
    partial_resp = client.put("/api/profile", json={"headline": "Principal AI Systems Engineer"})
    assert partial_resp.status_code == 200
    assert partial_resp.json()["headline"] == "Principal AI Systems Engineer"
    assert partial_resp.json()["email"] == "alex.rivera@example.com"


def test_cv_parsing_pdf_docx_and_markdown(client: TestClient) -> None:
    cv_lines = [
        "Jordan Chen",
        "Senior Machine Learning Engineer | San Francisco, CA",
        "jordan.chen@example.com | +1 650-555-0144",
        "https://linkedin.com/in/jordanchen | https://github.com/jordanchen",
        "Summary",
        "Builder of production RAG, FastAPI backends, and distributed PyTorch pipelines.",
        "Skills",
        "Python, FastAPI, PyTorch, TypeScript, Docker, Kubernetes, PostgreSQL, LLMs",
        "Experience",
        "Senior Machine Learning Engineer at NeuralForge | Jan 2022 - Present",
        "- Built low-latency local LLM inference services using Python and FastAPI.",
        "Education",
        "B.S. in Computer Science | University of California, Berkeley | 2019",
    ]

    # 1. PDF CV parsing
    pdf_bytes = _make_sample_pdf_bytes(cv_lines)
    pdf_resp = client.post(
        "/api/profile/parse-cv",
        files={"file": ("jordan_cv.pdf", pdf_bytes, "application/pdf")},
    )
    assert pdf_resp.status_code == 200
    pdf_data = pdf_resp.json()
    assert pdf_data["filename"] == "jordan_cv.pdf"
    assert "Jordan Chen" in pdf_data["extracted_text"]
    parsed_pdf = pdf_data["parsed_profile"]
    assert parsed_pdf["email"] == "jordan.chen@example.com"
    assert "linkedin.com/in/jordanchen" in parsed_pdf["linkedin_url"]
    assert "github.com/jordanchen" in parsed_pdf["github_url"]
    assert "Python" in parsed_pdf["skills_json"]
    assert "FastAPI" in parsed_pdf["skills_json"]

    # 2. DOCX CV parsing
    docx_bytes = _make_sample_docx_bytes(cv_lines)
    docx_resp = client.post(
        "/api/profile/parse-cv",
        files={
            "file": (
                "jordan_cv.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert docx_resp.status_code == 200
    docx_data = docx_resp.json()
    assert "NeuralForge" in docx_data["extracted_text"]
    assert docx_data["parsed_profile"]["email"] == "jordan.chen@example.com"
    assert len(docx_data["parsed_profile"]["experience_json"]) >= 1
    assert len(docx_data["parsed_profile"]["education_json"]) >= 1

    # 3. Markdown CV parsing
    md_bytes = "\n".join(cv_lines).encode("utf-8")
    md_resp = client.post(
        "/api/profile/parse-cv",
        files={"file": ("resume.md", md_bytes, "text/markdown")},
    )
    assert md_resp.status_code == 200
    assert md_resp.json()["parsed_profile"]["full_name"] == "Jordan Chen"


def test_document_vault_upload_filter_primary_download_and_delete(
    client: TestClient,
    isolated_env: dict[str, Path],
) -> None:
    pdf_cv = _make_sample_pdf_bytes(["Master CV Content", "Skills: Python, SQL, FastAPI"])
    intro_txt = b"Dear Hiring Manager, This is my default Letter of Introduction attachment."
    transcript_pdf = _make_sample_pdf_bytes(["Official Academic Transcript - GPA 3.92/4.0"])

    # Upload Master CV (primary)
    r1 = client.post(
        "/api/documents",
        files={"file": ("master_cv.pdf", pdf_cv, "application/pdf")},
        data={
            "category": "cv",
            "section_key": "cv",
            "label": "Master Engineering CV",
            "is_primary": "true",
        },
    )
    assert r1.status_code == 200
    doc1 = r1.json()
    assert doc1["category"] == "cv"
    assert doc1["section_key"] == "cv"
    assert doc1["is_primary"] is True
    assert "Master CV Content" in doc1["extracted_text"]
    assert doc1["download_url"] == f"/api/documents/{doc1['id']}/download"

    # Upload second CV as primary in same section -> first one automatically unsets primary
    r2 = client.post(
        "/api/documents",
        files={"file": ("ai_specialist_cv.pdf", pdf_cv, "application/pdf")},
        data={
            "category": "cv",
            "section_key": "cv",
            "label": "AI Specialist CV",
            "is_primary": "true",
        },
    )
    assert r2.status_code == 200
    doc2 = r2.json()
    assert doc2["is_primary"] is True

    # Upload Letter of Introduction attachment
    r3 = client.post(
        "/api/documents",
        files={"file": ("intro_letter.txt", intro_txt, "text/plain")},
        data={
            "category": "intro_letter",
            "section_key": "intro_letter",
            "label": "Standard Letter of Introduction",
            "is_primary": "true",
        },
    )
    assert r3.status_code == 200
    doc3 = r3.json()
    assert "Letter of Introduction" in doc3["extracted_text"]

    # Upload Transcript in education section
    r4 = client.post(
        "/api/documents",
        files={"file": ("transcript.pdf", transcript_pdf, "application/pdf")},
        data={
            "category": "transcript",
            "section_key": "education",
            "label": "Official Transcript",
            "is_primary": "false",
        },
    )
    assert r4.status_code == 200
    doc4 = r4.json()
    assert "GPA 3.92" in doc4["extracted_text"]

    # Filter by section_key="cv" and verify primary demotion worked
    cv_docs = client.get("/api/documents", params={"section_key": "cv"}).json()
    assert len(cv_docs) == 2
    by_id = {d["id"]: d for d in cv_docs}
    assert by_id[doc2["id"]]["is_primary"] is True
    assert by_id[doc1["id"]]["is_primary"] is False

    # Filter by category="transcript"
    trans_docs = client.get("/api/documents", params={"category": "transcript"}).json()
    assert len(trans_docs) == 1
    assert trans_docs[0]["id"] == doc4["id"]

    # Download document and verify exact byte integrity
    dl_resp = client.get(doc3["download_url"])
    assert dl_resp.status_code == 200
    assert dl_resp.content == intro_txt

    # Delete document and verify file is removed from disk and DB
    stored_path = Path(doc3["stored_path"])
    assert stored_path.exists()
    del_resp = client.delete(f"/api/documents/{doc3['id']}")
    assert del_resp.status_code == 200
    assert not stored_path.exists()
    assert client.get(f"/api/documents/{doc3['id']}/download").status_code == 404


def test_public_source_parsers_unit() -> None:
    remotive = parse_remotive_payload(
        {
            "jobs": [
                {
                    "id": 901,
                    "url": "https://remotive.com/remote-jobs/software-dev/senior-ai-engineer-901",
                    "title": "Senior AI Engineer",
                    "company_name": "OrbitAI",
                    "category": "Software Development",
                    "tags": ["python", "fastapi", "llm"],
                    "job_type": "full_time",
                    "publication_date": "2026-12-10T10:00:00",
                    "candidate_required_location": "USA",
                    "salary": "$160,000 - $210,000",
                    "description": "<p>Build <b>FastAPI</b> &amp; PyTorch LLM agents.</p>",
                }
            ]
        }
    )
    assert len(remotive) == 1
    assert remotive[0]["work_mode"] == "remote"
    assert remotive[0]["employment_type"] == "full-time"
    assert remotive[0]["experience_level"] == "senior"
    assert remotive[0]["salary_min"] == 160000
    assert remotive[0]["salary_max"] == 210000
    assert "FastAPI" in remotive[0]["requirements_json"]

    arbeitnow = parse_arbeitnow_payload(
        {
            "data": [
                {
                    "slug": "backend-dev-berlin-1",
                    "company_name": "KlangTech",
                    "title": "Backend Python Developer",
                    "description": "<p>Compensation: €75,000 - €95,000. Hybrid in Berlin.</p>",
                    "remote": False,
                    "url": "https://www.arbeitnow.com/jobs/backend-dev-berlin-1",
                    "tags": ["Software Development"],
                    "job_types": ["Full Time"],
                    "location": "Berlin (Hybrid)",
                    "created_at": 1765000000,
                }
            ]
        }
    )
    assert len(arbeitnow) == 1
    assert arbeitnow[0]["work_mode"] == "hybrid"
    assert arbeitnow[0]["salary_min"] == 75000
    assert arbeitnow[0]["salary_currency"] == "EUR"

    themuse = parse_themuse_payload(
        {
            "results": [
                {
                    "id": 555,
                    "name": "Junior Data Analyst Intern",
                    "contents": "<p>SQL and Python analytics internship.</p>",
                    "publication_date": "2026-12-11T08:00:00Z",
                    "locations": [{"name": "Flexible / Remote"}],
                    "categories": [{"name": "Data and Analytics"}],
                    "levels": [{"name": "Internship", "short_name": "internship"}],
                    "company": {"name": "InsightCorp"},
                    "refs": {"landing_page": "https://www.themuse.com/jobs/insightcorp/555"},
                }
            ]
        }
    )
    assert len(themuse) == 1
    assert themuse[0]["employment_type"] == "internship"
    assert themuse[0]["experience_level"] == "entry"
    assert themuse[0]["work_mode"] == "remote"

    greenhouse = parse_greenhouse_payload(
        {
            "jobs": [
                {
                    "id": 7711,
                    "title": "Staff Distributed Systems Engineer",
                    "updated_at": "2026-12-12T12:00:00-05:00",
                    "location": {"name": "San Francisco, CA"},
                    "absolute_url": "https://boards.greenhouse.io/anthropic/jobs/7711",
                    "content": "&lt;p&gt;Build Kubernetes &amp; Rust infrastructure. Base pay range: $220,000 - $300,000.&lt;/p&gt;",
                    "departments": [{"name": "Infrastructure"}],
                }
            ]
        },
        slug="anthropic",
    )
    assert len(greenhouse) == 1
    assert greenhouse[0]["company"] == "Anthropic"
    assert greenhouse[0]["ats_type"] == "greenhouse"
    assert greenhouse[0]["experience_level"] == "lead"
    assert greenhouse[0]["salary_min"] == 220000
    assert "<p>" not in greenhouse[0]["description_text"]

    lever = parse_lever_payload(
        [
            {
                "id": "lev-001",
                "text": "Senior Full Stack Engineer",
                "hostedUrl": "https://jobs.lever.co/mistral/lev-001",
                "applyUrl": "https://jobs.lever.co/mistral/lev-001/apply",
                "createdAt": 1765400000000,
                "workplaceType": "remote",
                "categories": {
                    "commitment": "Full-time",
                    "department": "Engineering",
                    "location": "Remote - US",
                },
                "descriptionPlain": "TypeScript, React, and Python services.",
                "lists": [{"text": "Requirements", "content": "<li>5+ years React &amp; Python</li>"}],
                "salaryRange": {"min": 175000, "max": 225000, "currency": "USD"},
            }
        ],
        slug="mistral",
    )
    assert len(lever) == 1
    assert lever[0]["ats_type"] == "lever"
    assert lever[0]["salary_max"] == 225000

    ashby = parse_ashby_payload(
        {
            "jobs": [
                {
                    "id": "ash-101",
                    "title": "AI Product Engineer",
                    "department": "Engineering",
                    "employmentType": "FullTime",
                    "location": "San Francisco, CA",
                    "isRemote": True,
                    "workplaceType": "Remote",
                    "publishedAt": "2026-12-12T09:00:00Z",
                    "isListed": True,
                    "jobUrl": "https://jobs.ashbyhq.com/linear/ash-101",
                    "applyUrl": "https://jobs.ashbyhq.com/linear/ash-101/application",
                    "descriptionPlain": "Build AI developer workflows with TypeScript and React.",
                    "compensation": {"compensationTierSummary": "$180K – $240K"},
                }
            ]
        },
        slug="linear",
    )
    assert len(ashby) == 1
    assert ashby[0]["ats_type"] == "ashby"
    assert ashby[0]["salary_min"] == 180000
    assert ashby[0]["salary_max"] == 240000

    adzuna = parse_adzuna_payload(
        {
            "results": [
                {
                    "id": "adz-99",
                    "title": "Cloud Platform Engineer",
                    "company": {"display_name": "SkyGrid"},
                    "location": {"display_name": "Austin, TX"},
                    "description": "AWS, Terraform, and Docker automation.",
                    "redirect_url": "https://www.adzuna.com/details/adz-99",
                    "created": "2026-12-11T10:00:00Z",
                    "salary_min": 145000,
                    "salary_max": 175000,
                    "contract_time": "full_time",
                    "category": {"label": "IT Jobs"},
                }
            ]
        }
    )
    assert len(adzuna) == 1
    assert adzuna[0]["source"] == "adzuna"
    assert adzuna[0]["salary_max"] == 175000


def test_job_discovery_deduplication_filtering_clipping_and_pipeline(
    client: TestClient,
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Seed candidate profile first so match_score is computed against candidate skills/titles
    client.put(
        "/api/profile",
        json={
            "full_name": "Samira Patel",
            "target_titles": ["AI Engineer", "Software Engineer"],
            "work_modes": ["remote"],
            "skills_json": ["Python", "FastAPI", "PyTorch", "React", "TypeScript", "Docker"],
            "min_salary": 140000,
        },
    )

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "remotive.com" in url:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 1001,
                            "url": "https://remotive.com/remote-jobs/dev/ai-software-engineer-1001",
                            "title": "Senior AI Software Engineer",
                            "company_name": "SynthWave AI",
                            "category": "Software Development",
                            "tags": ["python", "fastapi", "pytorch"],
                            "job_type": "full_time",
                            "publication_date": "2026-12-12T12:00:00",
                            "candidate_required_location": "Remote",
                            "salary": "$165,000 - $205,000",
                            "description": "<p>Python, FastAPI, PyTorch, Docker systems.</p>",
                        },
                        {
                            "id": 1002,
                            "url": "https://remotive.com/remote-jobs/sales/account-executive-1002",
                            "title": "Enterprise Account Executive",
                            "company_name": "SalesFlow",
                            "category": "Sales",
                            "tags": ["crm"],
                            "job_type": "full_time",
                            "publication_date": "2026-12-12T12:00:00",
                            "candidate_required_location": "USA",
                            "salary": "$90,000 - $120,000",
                            "description": "<p>B2B SaaS outbound sales.</p>",
                        },
                    ]
                },
            )
        if "boards-api.greenhouse.io/v1/boards/anthropic/jobs" in url:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 2001,
                            "title": "Software Engineer, AI Platform",
                            "updated_at": "2026-12-12T15:00:00Z",
                            "location": {"name": "Remote - US"},
                            "absolute_url": "https://boards.greenhouse.io/anthropic/jobs/2001",
                            "content": "&lt;p&gt;Python, FastAPI, TypeScript, React. Pay range: $190,000 - $260,000.&lt;/p&gt;",
                            "departments": [{"name": "Engineering"}],
                        }
                    ]
                },
            )
        if "boards-api.greenhouse.io" in url:
            # Verify graceful 404 resilience on unknown/empty boards
            return httpx.Response(404, json={"error": "Board not found"})
        if "api.ashbyhq.com/posting-api/job-board/linear" in url:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": "3001",
                            "title": "Full-Stack Software Engineer",
                            "department": "Engineering",
                            "employmentType": "FullTime",
                            "location": "Remote",
                            "isRemote": True,
                            "workplaceType": "Remote",
                            "publishedAt": "2026-12-12T11:00:00Z",
                            "isListed": True,
                            "jobUrl": "https://jobs.ashbyhq.com/linear/3001",
                            "applyUrl": "https://jobs.ashbyhq.com/linear/3001/application",
                            "descriptionPlain": "TypeScript, React, Python product engineering.",
                            "compensation": {"compensationTierSummary": "$170K - $220K"},
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"jobs": [], "data": [], "results": []})

    real_async_client = httpx.AsyncClient

    def _patched_async_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(_mock_handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _patched_async_client)

    # 1. Discover matching Software/AI Engineer jobs
    disc_resp = client.post(
        "/api/jobs/discover",
        json={
            "titles": ["Software Engineer", "AI Engineer"],
            "work_modes": ["Remote"],
            "min_salary": 150000,
            "sources": ["Remotive", "Greenhouse Boards", "Ashby Boards"],
            "company_boards": {"greenhouse": ["anthropic", "nonexistentboard"], "ashby": ["linear"]},
        },
    )
    assert disc_resp.status_code == 200
    disc_data = disc_resp.json()
    assert disc_data["fetched_count"] == 4  # 2 remotive + 1 greenhouse + 1 ashby
    assert disc_data["total_matching"] == 3  # Sales role filtered out!
    assert disc_data["new_count"] == 3
    assert disc_data["source_breakdown"]["remotive"] == 2
    assert disc_data["source_breakdown"]["greenhouse"] == 1
    assert disc_data["source_breakdown"]["ashby"] == 1
    assert all(j["match_score"] >= 60.0 for j in disc_data["jobs"])

    # 2. Re-running identical discovery deduplicates cleanly (new_count == 0)
    disc_again = client.post(
        "/api/jobs/discover",
        json={
            "titles": ["Software Engineer"],
            "sources": ["remotive", "greenhouse", "ashby"],
            "company_boards": {"greenhouse": ["anthropic"], "ashby": ["linear"]},
        },
    )
    assert disc_again.status_code == 200
    assert disc_again.json()["new_count"] == 0

    # 3. Clip a job from Browser Extension Copilot
    clip_resp = client.post(
        "/api/jobs/clip",
        json={
            "title": "Applied AI Engineer",
            "company": "Stripe",
            "location": "San Francisco, CA (Hybrid)",
            "url": "https://boards.greenhouse.io/stripe/jobs/998877",
            "apply_url": "https://boards.greenhouse.io/stripe/jobs/998877#app",
            "description_text": "Build LLM fraud detection services using Python, PyTorch, and FastAPI. Salary: $185,000 - $245,000.",
            "source": "extension_clip",
            "work_mode": "hybrid",
            "employment_type": "full-time",
        },
    )
    assert clip_resp.status_code == 200
    clipped_job = clip_resp.json()
    assert clipped_job["ats_type"] == "greenhouse"
    assert clipped_job["work_mode"] == "hybrid"
    assert clipped_job["salary_min"] == 185000
    assert clipped_job["match_score"] is not None

    # 4. Rich GET /api/jobs filtering
    all_jobs = client.get("/api/jobs").json()
    assert all_jobs["total"] == 4

    hybrid_only = client.get("/api/jobs", params={"work_mode": "hybrid"}).json()
    assert hybrid_only["total"] == 1
    assert hybrid_only["jobs"][0]["company"] == "Stripe"

    high_pay = client.get("/api/jobs", params={"min_salary": "210000", "ats_type": "greenhouse"}).json()
    assert high_pay["total"] == 2  # Anthropic ($260k) & Stripe ($245k)

    # Empty query param values must not trigger 422
    empty_params_resp = client.get(
        "/api/jobs",
        params={"search": "", "min_salary": "", "min_match_score": "", "posted_within_days": "Any"},
    )
    assert empty_params_resp.status_code == 200
    assert empty_params_resp.json()["total"] == 4

    # Single job GET
    single_resp = client.get(f"/api/jobs/{clipped_job['id']}")
    assert single_resp.status_code == 200
    assert single_resp.json()["title"] == "Applied AI Engineer"

    # 5. Applications pipeline: POST single, POST batch-queue, PATCH, and PDF download
    job_ids = [j["id"] for j in all_jobs["jobs"]]
    create_app_resp = client.post("/api/applications", json={"job_id": job_ids[0]})
    assert create_app_resp.status_code == 200
    app1 = create_app_resp.json()
    assert app1["job"]["id"] == job_ids[0]
    assert app1["download_urls"] == {"cv_pdf": None, "intro_letter_pdf": None}

    batch_resp = client.post("/api/applications/batch-queue", json={"job_ids": job_ids[:3]})
    assert batch_resp.status_code == 200
    batch_data = batch_resp.json()
    assert batch_data["queued_count"] == 3
    assert batch_data["created_count"] == 2  # job_ids[0] was already queued

    # Attach generated PDFs to app1 and verify download endpoints + nested download_urls
    cv_pdf_path = isolated_env["generated_dir"] / f"tailored_cv_job_{job_ids[0]}.pdf"
    intro_pdf_path = isolated_env["generated_dir"] / f"intro_letter_job_{job_ids[0]}.pdf"
    cv_pdf_bytes = _make_sample_pdf_bytes(["Tailored CV for Samira Patel"])
    intro_pdf_bytes = _make_sample_pdf_bytes(["Tailored Letter of Introduction for Samira Patel"])
    cv_pdf_path.write_bytes(cv_pdf_bytes)
    intro_pdf_path.write_bytes(intro_pdf_bytes)

    patch_resp = client.patch(
        f"/api/applications/{app1['id']}",
        json={
            "status": "ready_to_apply",
            "tailored_cv_markdown": "# Samira Patel\nTailored CV",
            "tailored_cv_pdf_path": str(cv_pdf_path),
            "tailored_intro_letter_text": "Dear Hiring Team...",
            "tailored_intro_letter_pdf_path": str(intro_pdf_path),
            "attached_document_ids_json": [1, 2],
            "screening_answers_generated_json": {"why_company": "Mission alignment."},
        },
    )
    assert patch_resp.status_code == 200
    patched_app = patch_resp.json()
    assert patched_app["status"] == "ready_to_apply"
    assert patched_app["download_urls"]["cv_pdf"] == f"/api/applications/{app1['id']}/download/cv_pdf"
    assert (
        patched_app["download_urls"]["intro_letter_pdf"]
        == f"/api/applications/{app1['id']}/download/intro_letter_pdf"
    )

    cv_dl = client.get(patched_app["download_urls"]["cv_pdf"])
    assert cv_dl.status_code == 200
    assert cv_dl.headers["content-type"] == "application/pdf"
    assert cv_dl.content.startswith(b"%PDF")

    intro_dl = client.get(patched_app["download_urls"]["intro_letter_pdf"])
    assert intro_dl.status_code == 200
    assert intro_dl.content.startswith(b"%PDF")

    # Mark as applied -> sets applied_at timestamp automatically
    applied_resp = client.patch(f"/api/applications/{app1['id']}", json={"status": "applied"})
    assert applied_resp.status_code == 200
    assert applied_resp.json()["applied_at"] is not None

    # List applications & verify nested job + download_urls on every entry
    apps_list = client.get("/api/applications").json()
    assert len(apps_list) == 3
    assert all(item["job"] is not None and "download_urls" in item for item in apps_list)

    # Deleting a job cascades cleanly to its application record
    del_job_resp = client.delete(f"/api/jobs/{job_ids[0]}")
    assert del_job_resp.status_code == 200
    assert client.get(f"/api/applications/{app1['id']}").status_code == 404


def test_patch_application_syncs_edited_pdfs_on_disk(client: TestClient) -> None:
    from pypdf import PdfReader

    client.put(
        "/api/profile",
        json={
            "full_name": "Elena Rostova",
            "email": "elena@example.com",
            "location": "Boston, MA",
        },
    )
    job = client.post(
        "/api/jobs/clip",
        json={
            "title": "Principal ML Engineer",
            "company": "Databricks",
            "location": "Remote",
            "url": "https://boards.greenhouse.io/databricks/jobs/554433",
            "apply_url": "https://boards.greenhouse.io/databricks/jobs/554433",
            "description_text": "Python, PyTorch, Spark ML pipelines.",
            "source": "manual_clip",
            "work_mode": "remote",
            "employment_type": "full-time",
        },
    ).json()

    app_rec = client.post("/api/applications", json={"job_id": job["id"]}).json()

    # Edit CV Markdown & Intro Letter text via PATCH (simulating Tailoring Studio Save)
    patched = client.patch(
        f"/api/applications/{app_rec['id']}",
        json={
            "status": "ready_to_apply",
            "tailored_cv_markdown": "# Elena Rostova\n\n## Summary\nSTUDIO_EDITED_CV_MARKER_2026",
            "tailored_intro_letter_text": "Dear Databricks Team,\n\nSTUDIO_EDITED_LETTER_MARKER_2026",
        },
    )
    assert patched.status_code == 200
    patched_body = patched.json()
    assert patched_body["download_urls"]["cv_pdf"] is not None
    assert patched_body["download_urls"]["intro_letter_pdf"] is not None

    cv_bytes = client.get(patched_body["download_urls"]["cv_pdf"]).content
    assert cv_bytes.startswith(b"%PDF")
    cv_text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(cv_bytes)).pages)
    assert "STUDIO_EDITED_CV_MARKER_2026" in cv_text

    intro_bytes = client.get(patched_body["download_urls"]["intro_letter_pdf"]).content
    assert intro_bytes.startswith(b"%PDF")
    intro_text = "\n".join(
        p.extract_text() or "" for p in PdfReader(io.BytesIO(intro_bytes)).pages
    )
    assert "STUDIO_EDITED_LETTER_MARKER_2026" in intro_text


def test_phase2_application_columns_and_sqlite_migration(
    client: TestClient,
    tmp_path: Path,
) -> None:
    from sqlalchemy import text

    from backend.app.main import ensure_sqlite_schema_upgrades

    # 1. Verify idempotent ALTER TABLE migration on a legacy pre-Phase-2 SQLite table
    legacy_db_path = tmp_path / "legacy.db"
    legacy_engine = create_engine(
        f"sqlite:///{legacy_db_path}",
        connect_args={"check_same_thread": False},
    )
    with legacy_engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE application_records (
                    id INTEGER PRIMARY KEY,
                    job_id INTEGER NOT NULL,
                    status VARCHAR DEFAULT 'queued'
                )
                """
            )
        )
        conn.execute(
            text("INSERT INTO application_records (id, job_id, status) VALUES (1, 10, 'queued')")
        )

    added_first = ensure_sqlite_schema_upgrades(legacy_engine)
    assert set(added_first) == {
        "quality_score",
        "quality_passed",
        "quality_audit_json",
        "submission_mode",
    }
    # Second invocation must be completely idempotent
    assert ensure_sqlite_schema_upgrades(legacy_engine) == []

    with legacy_engine.begin() as conn:
        row = conn.execute(
            text(
                "SELECT status, submission_mode, quality_passed FROM application_records WHERE id = 1"
            )
        ).fetchone()
        assert row is not None
        assert row[0] == "queued"
        assert row[1] == "pending"
    legacy_engine.dispose()

    # 2. Verify ApplicationOut defaults and PATCH support for quality & submission_mode
    job = client.post(
        "/api/jobs/clip",
        json={
            "title": "Senior Backend Engineer",
            "company": "Cloudflare",
            "location": "Remote",
            "url": "https://boards.greenhouse.io/cloudflare/jobs/1122",
            "apply_url": "https://boards.greenhouse.io/cloudflare/jobs/1122",
            "description_text": "Go, Rust, Python distributed edge systems.",
            "source": "manual_clip",
            "work_mode": "remote",
            "employment_type": "full-time",
        },
    ).json()

    created_app = client.post("/api/applications", json={"job_id": job["id"]}).json()
    assert created_app["quality_score"] is None
    assert created_app["quality_passed"] is False
    assert created_app["quality_audit_json"] == {}
    assert created_app["submission_mode"] == "pending"

    audit_payload = {
        "score": 93.5,
        "passed": True,
        "checks": {
            "grounding": True,
            "no_placeholders": True,
            "ats_keywords": True,
            "pdfs_valid": True,
            "attachments_ready": True,
        },
        "issues": [],
        "fixes_applied": [],
    }
    patched_app = client.patch(
        f"/api/applications/{created_app['id']}",
        json={
            "status": "applied",
            "quality_score": 93.5,
            "quality_passed": True,
            "quality_audit_json": audit_payload,
            "submission_mode": "auto_submitted",
        },
    )
    assert patched_app.status_code == 200
    body = patched_app.json()
    assert body["quality_score"] == 93.5
    assert body["quality_passed"] is True
    assert body["quality_audit_json"]["checks"]["grounding"] is True
    assert body["submission_mode"] == "auto_submitted"


def test_inbox_config_password_masking_and_unconfigured_sync(client: TestClient) -> None:
    initial_cfg = client.get("/api/inbox/config")
    assert initial_cfg.status_code == 200
    cfg_data = initial_cfg.json()
    assert cfg_data["enabled"] is False
    assert cfg_data["has_password"] is False
    assert "app_password" not in cfg_data

    # Sync when unconfigured returns graceful synced=False payload
    unconf_sync = client.post("/api/inbox/sync")
    assert unconf_sync.status_code == 200
    assert unconf_sync.json()["synced"] is False

    secret_pw = "xxxx-yyyy-zzzz-wwww"
    updated_cfg = client.put(
        "/api/inbox/config",
        json={
            "enabled": True,
            "imap_host": "imap.gmail.com",
            "imap_port": 993,
            "email_address": "candidate@example.com",
            "app_password": secret_pw,
            "folder": "INBOX",
            "lookback_days": 21,
        },
    )
    assert updated_cfg.status_code == 200
    upd_body = updated_cfg.json()
    assert upd_body["enabled"] is True
    assert upd_body["has_password"] is True
    assert upd_body["lookback_days"] == 21
    assert "app_password" not in upd_body
    assert secret_pw not in updated_cfg.text

    # Subsequent update omitting app_password preserves stored secret
    preserve_cfg = client.put("/api/inbox/config", json={"lookback_days": 30})
    assert preserve_cfg.status_code == 200
    assert preserve_cfg.json()["has_password"] is True
    assert preserve_cfg.json()["lookback_days"] == 30


def test_inbox_sync_readonly_lifecycle_transitions_and_hard_otp_exclusion(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from email.message import EmailMessage
    import imaplib

    # Create two tracked jobs & applications:
    # App 1: Anthropic (starts in 'queued' -> should progress queued -> applied -> interview)
    # App 2: Stripe (starts in 'offer' -> must NOT be downgraded to 'applied' by a receipt email)
    anthropic_job = client.post(
        "/api/jobs/clip",
        json={
            "title": "AI Platform Engineer",
            "company": "Anthropic",
            "location": "Remote",
            "url": "https://boards.greenhouse.io/anthropic/jobs/8801",
            "apply_url": "https://boards.greenhouse.io/anthropic/jobs/8801",
            "description_text": "Python, FastAPI, distributed LLM inference.",
            "source": "manual_clip",
            "work_mode": "remote",
            "employment_type": "full-time",
        },
    ).json()
    stripe_job = client.post(
        "/api/jobs/clip",
        json={
            "title": "Staff Backend Engineer",
            "company": "Stripe",
            "location": "Remote",
            "url": "https://boards.greenhouse.io/stripe/jobs/8802",
            "apply_url": "https://boards.greenhouse.io/stripe/jobs/8802",
            "description_text": "Payment APIs and reliability.",
            "source": "manual_clip",
            "work_mode": "remote",
            "employment_type": "full-time",
        },
    ).json()

    app_anthropic = client.post("/api/applications", json={"job_id": anthropic_job["id"]}).json()
    app_stripe = client.post(
        "/api/applications",
        json={"job_id": stripe_job["id"], "status": "offer"},
    ).json()

    client.put(
        "/api/inbox/config",
        json={
            "enabled": True,
            "imap_host": "imap.example.com",
            "imap_port": 993,
            "email_address": "candidate@example.com",
            "app_password": "app-password-token",
            "folder": "INBOX",
            "lookback_days": 14,
        },
    )

    def _build_rfc822(sender: str, subject: str, date_str: str, body: str) -> bytes:
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = "candidate@example.com"
        msg["Subject"] = subject
        msg["Date"] = date_str
        msg.set_content(body)
        return msg.as_bytes()

    raw_messages: dict[str, bytes] = {
        "1": _build_rfc822(
            "no-reply@greenhouse.io",
            "Your Greenhouse security verification code",
            "Thu, 10 Dec 2026 09:00:00 +0000",
            "Your one-time verification code for Anthropic application is 739184.",
        ),
        "2": _build_rfc822(
            "security@anthropic.com",
            "Account update from Anthropic",
            "Thu, 10 Dec 2026 09:05:00 +0000",
            "Use this 2FA one-time passcode 552910 to verify your email sign-in.",
        ),
        "3": _build_rfc822(
            '"Anthropic Recruiting" <no-reply@us.greenhouse-mail.io>',
            "Thank you for applying to Anthropic - AI Platform Engineer",
            "Fri, 11 Dec 2026 10:00:00 +0000",
            "Hi! We have received your application for the AI Platform Engineer role at Anthropic.",
        ),
        "4": _build_rfc822(
            "recruiting@anthropic.com",
            "Interview Invitation: AI Platform Engineer at Anthropic",
            "Sat, 12 Dec 2026 15:30:00 +0000",
            "We would love to invite you to an interview and schedule a technical screen.",
        ),
        "5": _build_rfc822(
            '"Stripe Recruiting" <no-reply@greenhouse.io>',
            "Thank you for applying to Stripe",
            "Sun, 13 Dec 2026 08:00:00 +0000",
            "Thank you for your application to Stripe for Staff Backend Engineer.",
        ),
    }

    select_calls: list[tuple[str, bool]] = []

    class FakeIMAP4SSL:
        def __init__(self, host: str, port: int = 993) -> None:
            self.host = host
            self.port = port

        def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
            return "OK", [b"Logged in"]

        def select(self, mailbox: str = "INBOX", readonly: bool = False) -> tuple[str, list[bytes]]:
            select_calls.append((mailbox, readonly))
            return "OK", [b"5"]

        def search(self, charset: object, *criteria: str) -> tuple[str, list[bytes]]:
            return "OK", [b"1 2 3 4 5"]

        def fetch(self, message_set: str, message_parts: str) -> tuple[str, list[object]]:
            raw = raw_messages[str(message_set)]
            return "OK", [(b"RFC822", raw)]

        def close(self) -> tuple[str, list[bytes]]:
            return "OK", [b"Closed"]

        def logout(self) -> tuple[str, list[bytes]]:
            return "OK", [b"Bye"]

    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeIMAP4SSL)

    sync_resp = client.post("/api/inbox/sync")
    assert sync_resp.status_code == 200
    sync_body = sync_resp.json()

    # Verify strict readonly=True mailbox selection
    assert select_calls == [("INBOX", True)]

    assert sync_body["synced"] is True
    assert sync_body["scanned_count"] == 5
    # Both OTP/2FA messages (#1 subject match and #2 body match) strictly skipped!
    assert sync_body["skipped_security_emails"] == 2
    assert "739184" not in sync_resp.text
    assert "552910" not in sync_resp.text

    # Anthropic transitioned queued -> applied -> interview; Stripe stayed 'offer' (not downgraded)
    updates = sync_body["matched_updates"]
    assert len(updates) == 2
    assert updates[0]["application_id"] == app_anthropic["id"]
    assert updates[0]["old_status"] == "queued"
    assert updates[0]["new_status"] == "applied"
    assert updates[1]["application_id"] == app_anthropic["id"]
    assert updates[1]["old_status"] == "applied"
    assert updates[1]["new_status"] == "interview"

    refreshed_anthropic = client.get(f"/api/applications/{app_anthropic['id']}").json()
    assert refreshed_anthropic["status"] == "interview"
    assert refreshed_anthropic["applied_at"] is not None
    assert "[Inbox Sync]" in refreshed_anthropic["compliance_note"]

    refreshed_stripe = client.get(f"/api/applications/{app_stripe['id']}").json()
    assert refreshed_stripe["status"] == "offer"


def test_structured_location_autocomplete_google_maps_and_canada_postal(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Verify initial config masks secrets and defaults to canada_osm_hybrid
    cfg0 = client.get("/api/locations/config")
    assert cfg0.status_code == 200
    assert cfg0.json()["has_google_maps_key"] is False
    assert cfg0.json()["active_geocoder"] == "canada_osm_hybrid"

    # 2. Offline / mocked fallback: Canadian FSA ("H3B 4W5") & "Montréal" resolve via built-in gazetteer/postal index
    def _offline_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={})

    real_async_client = httpx.AsyncClient

    def _offline_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(_offline_handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _offline_client)

    ac_postal = client.get("/api/locations/autocomplete", params={"q": "H3B 4W5", "country": "CA"})
    assert ac_postal.status_code == 200
    postal_items = ac_postal.json()["suggestions"]
    assert len(postal_items) >= 1
    assert postal_items[0]["city"] == "Montréal"
    assert postal_items[0]["province_code"] == "QC"
    assert postal_items[0]["country_code"] == "CA"
    assert postal_items[0]["postal_code"] == "H3B 4W5"

    ac_city = client.get("/api/locations/autocomplete", params={"q": "Montreal"})
    assert ac_city.status_code == 200
    assert any(s["city"] == "Montréal" and s["province_code"] == "QC" for s in ac_city.json()["suggestions"])

    # 3. Connect Google Maps API Key via PUT /api/locations/config & verify Google Places Autocomplete + Details
    secret_gmaps = "AIzaSyTestSecretKey12345"
    put_cfg = client.put(
        "/api/locations/config",
        json={"google_maps_api_key": secret_gmaps, "jsearch_api_key": "rapid-test-key"},
    )
    assert put_cfg.status_code == 200
    assert put_cfg.json()["has_google_maps_key"] is True
    assert put_cfg.json()["has_jsearch_key"] is True
    assert put_cfg.json()["active_geocoder"] == "google_maps"
    assert secret_gmaps not in put_cfg.text

    def _gmaps_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "maps.googleapis.com/maps/api/place/autocomplete/json" in u:
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "predictions": [
                        {
                            "place_id": "ChIJDbdkHFQayUwR7-8fITgxTmU",
                            "description": "1000 Rue De La Gauchetière Ouest, Montréal, QC H3B 4W5, Canada",
                        }
                    ],
                },
            )
        if "maps.googleapis.com/maps/api/place/details/json" in u:
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "result": {
                        "formatted_address": "1000 Rue De La Gauchetière Ouest, Montréal, QC H3B 4W5, Canada",
                        "geometry": {"location": {"lat": 45.4982, "lng": -73.5665}},
                        "address_components": [
                            {"long_name": "1000", "short_name": "1000", "types": ["street_number"]},
                            {"long_name": "Rue De La Gauchetière Ouest", "short_name": "Rue De La Gauchetière O", "types": ["route"]},
                            {"long_name": "Montréal", "short_name": "Montréal", "types": ["locality"]},
                            {"long_name": "Québec", "short_name": "QC", "types": ["administrative_area_level_1"]},
                            {"long_name": "Canada", "short_name": "CA", "types": ["country"]},
                            {"long_name": "H3B 4W5", "short_name": "H3B 4W5", "types": ["postal_code"]},
                        ],
                    },
                },
            )
        return httpx.Response(200, json={})

    def _gmaps_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(_gmaps_handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _gmaps_client)

    ac_gmaps = client.get("/api/locations/autocomplete", params={"q": "1000 Gauchetiere", "country": "CA"})
    assert ac_gmaps.status_code == 200
    g_body = ac_gmaps.json()
    assert g_body["provider"] == "google_maps"
    assert g_body["google_maps_connected"] is True
    first = g_body["suggestions"][0]
    assert first["street_address"] == "1000 Rue De La Gauchetière Ouest"
    assert first["city"] == "Montréal"
    assert first["province_code"] == "QC"
    assert first["country_code"] == "CA"
    assert first["postal_code"] == "H3B 4W5"


def test_canada_quebec_parsers_bilingual_matching_and_batch_clip(
    client: TestClient,
) -> None:
    from backend.app.schemas import JobDiscoverRequest, StructuredLocationFilter
    from backend.app.services.job_discovery import (
        matches_discovery_filters,
        parse_jobbank_html,
        parse_jsearch_payload,
        parse_smartrecruiters_payload,
        parse_workday_payload,
    )

    sample_jb_html = """
    <article class="action-buttons" id="article-50942393">
      <a class="resultJobItem" href="/jobsearch/jobposting/50942393;jsessionid=ABC?source=searchresults">
        <h3 class="title">
          <span class="telework">Hybrid</span>
          <span class="job-source"><span class="wb-inv">Québec Placement en ligne</span></span>
          <span class="noctitle">développeur logiciel full stack</span>
        </h3>
        <ul class="list-unstyled">
          <li class="date">December 18, 2026</li>
          <li class="business">La Presse</li>
          <li class="location"><span class="wb-inv">Location</span>Montréal (QC)</li>
          <li class="salary">Salary $48.00 to $62.00 hourly</li>
        </ul>
      </a>
    </article>
    """
    jb_jobs = parse_jobbank_html(sample_jb_html)
    assert len(jb_jobs) == 1
    assert jb_jobs[0]["source"] == "jobbank"
    assert jb_jobs[0]["company"] == "La Presse"
    assert jb_jobs[0]["location"] == "Montréal, QC, Canada"
    assert jb_jobs[0]["work_mode"] == "hybrid"
    assert jb_jobs[0]["salary_min"] == 96000
    assert jb_jobs[0]["salary_max"] == 124000
    assert jb_jobs[0]["salary_currency"] == "CAD"
    assert jb_jobs[0]["url"] == "https://www.jobbank.gc.ca/jobsearch/jobposting/50942393"

    # Bilingual FR/EN title + Greater Montréal structured location matching
    req_mtl = JobDiscoverRequest(
        titles=["Software Developer"],
        structured_locations=[
            StructuredLocationFilter(
                city="Montréal",
                province_state="Québec",
                province_code="QC",
                country="Canada",
                country_code="CA",
                radius_km=25,
            )
        ],
        include_country_remote=True,
    )
    assert matches_discovery_filters(jb_jobs[0], req_mtl) is True

    # Greater Montréal suburb (Laval) matches when radius_km >= 15
    laval_job = {**jb_jobs[0], "location": "Laval, QC, Canada"}
    assert matches_discovery_filters(laval_job, req_mtl) is True

    # Canada-wide remote matches when include_country_remote=True, while US-only remote is rejected!
    ca_remote = {**jb_jobs[0], "location": "Remote - Canada", "work_mode": "remote"}
    us_remote = {**jb_jobs[0], "location": "Remote - US", "work_mode": "remote"}
    assert matches_discovery_filters(ca_remote, req_mtl) is True
    assert matches_discovery_filters(us_remote, req_mtl) is False

    # SmartRecruiters, Workday, and JSearch (LinkedIn + Indeed) parsers
    sr = parse_smartrecruiters_payload(
        {
            "content": [
                {
                    "id": "741234",
                    "name": "AI Gameplay Programmer",
                    "company": {"identifier": "Ubisoft2", "name": "Ubisoft Montreal"},
                    "location": {"city": "Montréal", "region": "QC", "country": "ca", "hybrid": True},
                    "department": {"label": "Engineering"},
                    "typeOfEmployment": {"label": "Full-time"},
                    "releasedDate": "2026-12-18T10:00:00Z",
                }
            ]
        },
        "Ubisoft2",
    )
    assert len(sr) == 1 and sr[0]["salary_currency"] == "CAD" and sr[0]["work_mode"] == "hybrid"

    wd = parse_workday_payload(
        {
            "jobPostings": [
                {
                    "title": "Ingénieur IA / Data Engineer",
                    "externalPath": "/job/Montreal/Ingenieur-IA_R12345",
                    "locationsText": "Montréal, QC",
                    "bulletFields": ["R12345", "Temps plein"],
                }
            ]
        },
        {"tenant": "desjardins", "wd": "wd10", "site": "Desjardins", "company": "Desjardins"},
    )
    assert len(wd) == 1 and wd[0]["ats_type"] == "workday" and wd[0]["salary_currency"] == "CAD"

    js = parse_jsearch_payload(
        {
            "data": [
                {
                    "job_id": "li-999",
                    "job_title": "Full Stack Developer",
                    "employer_name": "Hopper",
                    "job_publisher": "LinkedIn",
                    "job_city": "Montreal",
                    "job_state": "QC",
                    "job_country": "CA",
                    "job_apply_link": "https://ca.linkedin.com/jobs/view/999",
                    "job_description": "React, TypeScript, Python.",
                },
                {
                    "job_id": "ind-888",
                    "job_title": "Backend Python Developer",
                    "employer_name": "Coveo",
                    "job_publisher": "Indeed",
                    "job_city": "Montréal",
                    "job_state": "QC",
                    "job_country": "CA",
                    "job_apply_link": "https://ca.indeed.com/viewjob?jk=888",
                    "job_description": "Python, FastAPI, AWS.",
                },
            ]
        }
    )
    assert [x["source"] for x in js] == ["linkedin", "indeed"]

    # Bulk search-page clip endpoint (/api/jobs/clip-batch)
    batch_clip = client.post(
        "/api/jobs/clip-batch",
        json={
            "jobs": [
                {
                    "title": "Senior Python Engineer",
                    "company": "Coveo",
                    "location": "Montréal, QC, Canada",
                    "url": "https://ca.indeed.com/viewjob?jk=mtl101",
                    "source": "indeed",
                    "salary_text": "$135,000 - $165,000",
                },
                {
                    "title": "ML Platform Engineer",
                    "company": "Cohere",
                    "location": "Montréal, QC, Canada",
                    "url": "https://www.linkedin.com/jobs/view/mtl202",
                    "source": "linkedin",
                },
            ]
        },
    )
    assert batch_clip.status_code == 200
    bc_body = batch_clip.json()
    assert bc_body["imported_count"] == 2
    assert bc_body["new_count"] == 2
    assert bc_body["jobs"][0]["salary_currency"] == "CAD"



