# HirePilot Local AI — System Architecture & Compliance Specification

**Scope:** End-to-end technical architecture, local data flow, API surface, and explicit security, privacy, and platform-compliance guarantees for **HirePilot Local AI**.

---

## 1. Architectural Philosophy

HirePilot Local AI is built around four non-negotiable architectural pillars:

1. **Local-First Sovereignty:** All candidate data, uploaded personal documents, SQLite databases, generated PDFs, and LLM inference stay exclusively on `127.0.0.1`. Zero PII is transmitted to external SaaS clouds or third-party LLM APIs.
2. **Legitimate Job Discovery Only:** Live postings are retrieved exclusively via documented public JSON job APIs and public ATS board endpoints, supplemented by explicit user-initiated clipping of the currently viewed tab.
3. **High-Precision Per-Listing Tailoring:** Local instruction LLMs customize the CV, Letter of Introduction, and screening Q&A for every specific listing while automatically bundling matching supporting documents from the user's Section-by-Section Vault.
4. **Strict Human-in-the-Loop Assisted Apply:** Assisted form filling pre-populates standard candidate fields and attaches tailored PDFs to eliminate repetitive typing, then **unconditionally pauses and hands control to the human user** before any authentication wall, verification widget, or final Submit button.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Discovery["1. Compliant Job Discovery & Clipping"]
        APIs["Public Job & ATS JSON APIs<br/>(Remotive, Arbeitnow, The Muse,<br/>Greenhouse, Lever, Ashby, Adzuna)"]
        ExtClip["Chrome Extension Job Clipper<br/>(User-Initiated Active Tab Read)"]
    end

    subgraph Core["2. Local FastAPI Server (127.0.0.1:8000) & Vault"]
        API["FastAPI Application<br/>(backend/app/main.py + ai_engine/router.py)"]
        SQLite[("Local SQLite DB<br/>backend/data/app.db")]
        Vault[("Local File Vault<br/>uploads/ & generated/")]
    end

    subgraph AI["3. Local AI Engine (Zero Cloud Calls)"]
        LLM["Local LLM Runtime (127.0.0.1)<br/>Ollama / LM Studio / Apple MLX"]
        Tailor["Tailoring & Vault Auto-Matcher<br/>(CV, Intro Letter, Q&A, Match Score)"]
        PDF["ATS PDF Generator<br/>(fpdf2 Unicode-Safe Renderer)"]
        HW["Hardware Advisor<br/>(16GB Win GPU / 18GB Mac RAM)"]
    end

    subgraph UI["4. Local Web Workspace (127.0.0.1:5173)"]
        WebApp["React + TypeScript + Vite UI<br/>(Discovery, Profile Vault, Tailoring Studio, AI Hub)"]
    end

    subgraph Assist["5. Compliant Human-in-the-Loop Assisted Apply"]
        ExtFill["Manifest V3 Extension Copilot<br/>(DataTransfer File Attach + Controlled Input Fill)"]
        Playwright["Visible Playwright Prefiller<br/>(headless=False, Optional)"]
        Human["Human Review, Verification Check & Manual Submit"]
    end

    APIs -->|"httpx Async JSON Fetch"| API
    ExtClip -->|"POST /api/jobs/clip"| API
    WebApp <-->|"REST /api/*"| API
    API <--> SQLite
    API <--> Vault
    API <--> Tailor
    Tailor <-->|"localhost HTTP"| LLM
    Tailor --> PDF
    PDF -->|"Save Tailored PDFs"| Vault
    API <--> HW
    API -->|"POST /api/assist/prepare-autofill/{id}"| ExtFill
    API -->|"POST /api/assist/launch-session/{id}"| Playwright
    ExtFill -->|"Highlights Submit / Pauses at Gates"| Human
    Playwright -->|"Status: awaiting_human_verification"| Human
    Human -->|"Manual Click Submit & Mark Applied"| WebApp
```

---

## 3. End-to-End Application Workflow & Data Flow

```mermaid
sequenceDiagram
    actor User
    participant UI as React Web App (localhost:5173)
    participant API as FastAPI + SQLite (localhost:8000)
    participant LLM as Local LLM (Ollama / LM Studio / MLX)
    participant Assist as Extension Copilot / Visible Browser
    participant ATS as Employer ATS Portal

    User->>UI: Upload Master CV & Vault Docs (Transcript, Intro Letter, Certs)
    UI->>API: POST /api/profile/parse-cv & POST /api/documents
    API->>LLM: POST /api/ai/extract-profile (JSON mode, temp=0.2)
    LLM-->>API: Structured UserProfile JSON
    API-->>UI: Populated Profile + Vault File Inventory

    User->>UI: Filter & Click "Discover All Matching Jobs Online"
    UI->>API: POST /api/jobs/discover
    API-->>UI: Deduplicated, Scored JobPostings from Public JSON APIs

    User->>UI: Select Jobs -> "Tailor CV & Intro Letter" (or Batch Tailor)
    UI->>API: POST /api/ai/tailor/{job_id}
    API->>LLM: Grounded Tailoring Prompt (Profile + Vault Text + Job Description)
    LLM-->>API: Match Score, Missing Keywords, Tailored CV, Intro Letter, Q&A
    API->>API: Auto-match required Vault attachments & render ATS PDFs (fpdf2)
    API-->>UI: ApplicationRecord (status="ready_to_apply") + PDF Download URLs

    User->>UI: Review/Edit Tailored Docs & Click Autofill / Launch Assisted Apply
    UI->>Assist: Fetch POST /api/assist/prepare-autofill/{app_id} (or launch-session)
    Assist->>ATS: Pre-fill standard candidate inputs & attach tailored PDFs
    Assist->>ATS: Inspect page for Login Wall, Verification Widget, or Submit Button
    Note over Assist,ATS: NEVER interacts with verification widgets.<br/>NEVER clicks final Submit automatically.
    Assist-->>User: Pause & Notify ("awaiting_human_verification")
    User->>ATS: Review populated form, complete any verification check, click Submit
    User->>UI: Mark Application as "Applied" (PATCH /api/applications/{id})
```

---

## 4. Component & Data Model Blueprint

### 4.1 Local SQLite Schema (`backend/app/models.py`)
All persistent state is stored locally in `backend/data/app.db`:

* **`UserProfile`:** Singleton candidate record (`id=1`) holding identity/contact links, search preferences (`target_titles`, `target_fields`, `target_locations`, `work_modes`, `min_salary`), structured JSON arrays (`experience_json`, `education_json`, `skills_json`, `projects_json`, `certifications_json`, `languages_json`), `screening_answers_json`, and `default_intro_letter_template`.
* **`ProfileDocument`:** Section-by-section attachment vault (`category`, `section_key`, `label`, `filename`, `stored_path`, `mime_type`, `file_size`, `extracted_text`, `is_primary`). Supports dedicated attachments across every profile domain (`personal`, `cv`, `intro_letter`, `experience`, `education`/`transcript`, `portfolio`, `certifications`, `work_authorization`).
* **`JobPosting`:** Normalized job listings deduplicated by `(source, external_id)` or `url`, storing `work_mode`, `employment_type`, `experience_level`, `field_category`, salary range, requirements, `ats_type`, `apply_url`, and initial `match_score`.
* **`ApplicationRecord`:** Links `job_id` to pipeline `status` (`queued`, `ready_to_apply`, `awaiting_human_verification`, `applied`, `interview`, `offer`, `rejected`), AI analysis (`match_score`, `match_reasoning`, `missing_keywords_json`), tailored text & PDF paths (`tailored_cv_markdown`, `tailored_cv_pdf_path`, `tailored_intro_letter_text`, `tailored_intro_letter_pdf_path`), `screening_answers_generated_json`, `attached_document_ids_json`, and `compliance_note`.

### 4.2 Core Local REST API Surface (`http://127.0.0.1:8000`)

| Subsystem | Key Endpoints | Function |
| :--- | :--- | :--- |
| **Health** | `GET /api/health` | Verifies server status and confirms `ai_engine.router` is mounted (`ai_router_loaded: true`). |
| **Profile & Vault** | `GET/PUT /api/profile`, `POST /api/profile/parse-cv`, `GET/POST/DELETE /api/documents`, `GET /api/documents/{id}/download` | Manages candidate profile, PDF/DOCX text extraction, and section-mapped file storage in `backend/data/uploads/`. |
| **Job Discovery** | `POST /api/jobs/discover`, `GET /api/jobs`, `GET/DELETE /api/jobs/{id}`, `POST /api/jobs/clip` | Concurrent public API ingestion (Remotive, Arbeitnow, The Muse, Greenhouse, Lever, Ashby, optional Adzuna), multi-filter querying, and active-tab extension clipping. |
| **Local AI & Tailoring** | `GET /api/ai/status`, `PUT /api/ai/config`, `POST /api/ai/pull-model`, `POST /api/ai/extract-profile`, `POST /api/ai/tailor/{job_id}`, `POST /api/ai/batch-tailor` | Connects to local Ollama / LM Studio / MLX, provides hardware sizing advice, executes sequential per-listing tailoring, auto-matches Vault attachments, and renders ATS PDFs into `backend/data/generated/`. |
| **Applications** | `GET/POST /api/applications`, `POST /api/applications/batch-queue`, `PATCH /api/applications/{id}`, `GET /api/applications/{id}/download/{doc_type}` | Tracks pipeline stage transitions, manual edits, and serves generated `cv_pdf` / `intro_letter_pdf` downloads. |
| **Assisted Apply** | `POST /api/assist/prepare-autofill/{app_id}`, `POST /api/assist/launch-session/{app_id}` | Packages candidate fields, Q&A, and base64-encoded PDF attachments for the Chrome Extension Copilot, or launches a visible Playwright session (`headless=False`) that pauses for human verification. |

---

## 5. Explicit Security, Privacy & Compliance Guarantees

HirePilot Local AI enforces strict technical guardrails to protect both the user's sensitive data and their standing with employers and job platforms:

### 5.1 Zero Gate-Evasion & Zero Anti-Bot Circumvention
* **No Automated Verification Bypass:** The codebase contains **zero** automated challenge solvers, **zero** integrations with third-party solving services, **zero** browser fingerprint-evasion plugins, and **zero** automated clicking on human-verification widgets (reCAPTCHA, hCaptcha, Cloudflare Turnstile, or similar checks).
* **Read-Only Gate Detection:** Both `extension/content.js` and `ai_engine/assisted_applier.py` only *inspect* the DOM for verification iframes, login walls, or submit controls so they can **immediately stop and alert the user** to take over manually.

### 5.2 Authorized Data Access Only
* **Public Endpoints Exclusively:** `POST /api/jobs/discover` queries only unauthenticated, publicly documented JSON feeds (Remotive, Arbeitnow, The Muse, Greenhouse Public Boards API, Lever Public Postings API, Ashby Public Job Board API, and optional user-keyed Adzuna API) with polite timeouts and per-source fault isolation.
* **No Unauthorized Background Crawling:** HirePilot never logs into LinkedIn, Indeed, or Glassdoor in the background, never harvests session cookies, and never executes automated pagination scraping behind login walls.
* **User-Initiated Active-Tab Clipping:** The Chrome Extension (`extension/`) requests minimal Manifest V3 permissions (`activeTab`, `scripting`, `storage`) and `host_permissions` restricted strictly to `http://127.0.0.1:8000/*` and `http://localhost:8000/*`. It reads DOM text on a job page **only** when the user explicitly clicks *"Clip Job from This Tab"*.

### 5.3 Mandatory Human-in-the-Loop Submission Control
* **Visible Execution Only:** Playwright assisted sessions (`ai_engine/assisted_applier.py`) are hardcoded to **`headless=False`**. No hidden/headless submission workflows exist.
* **Never Auto-Submits:** Neither the Chrome Extension nor the Playwright helper clicks the final *"Submit Application"* button. Instead, the form is populated, tailored PDFs are attached, the Submit control is visually highlighted, and the application moves to `status="awaiting_human_verification"` with an explicit `compliance_note` confirming human review is required.
* **Truthfulness & Anti-Fabrication:** The AI tailoring prompt instructs the local model never to invent employment history, titles, dates, degrees, or metrics. The Tailoring Studio exposes editable Markdown/text previews before PDF export so the candidate retains 100% editorial authority.

### 5.4 100% Local Data Sovereignty & Repository Hygiene
* **Localhost-Only Binding:** The FastAPI backend binds to `127.0.0.1:8000`, Vite binds locally to `5173`, and all LLM calls target local endpoints (`127.0.0.1:11434` for Ollama or `127.0.0.1:1234/v1` for LM Studio / MLX).
* **Zero Telemetry & Zero Cloud AI Keys Required:** Candidate resumes, transcripts, work permits, and cover letters never leave the machine's local filesystem (`backend/data/`).
* **Git Privacy Protection:** The repository root `.gitignore` explicitly excludes `backend/data/`, `*.db`, `*.sqlite*`, `.env`, `.venv/`, `node_modules/`, and `frontend/dist/`, ensuring personal uploads, SQLite databases, and generated tailored PDFs can never be accidentally committed or pushed to GitHub.

### 5.5 Operational Safeguards Summary

| Risk Vector | Mitigation Implemented in HirePilot Local AI |
| :--- | :--- |
| **PII Leakage to Cloud LLMs** | 100% local inference via Ollama / LM Studio / MLX on `127.0.0.1`; deterministic local fallback when offline. |
| **Platform Account Suspension** | Zero automated LinkedIn/Indeed click-bots; public API discovery + user-triggered active-tab clipping + manual final submit. |
| **Accidental Bad Submission** | Human review mandatory before Submit; editable Tailoring Studio; Vault document checklist per application. |
| **GPU / Unified RAM OOM Crash** | Sequential `batch-tailor` queue, `num_ctx=8192`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`. |
| **Accidental Personal Data Commit** | Strict `.gitignore` blocking `backend/data/`, `*.db`, and `.env`; isolated temporary test databases in `pytest`. |
| **Malformed File Path / Encoding** | Sanitized upload storage inside `backend/data/uploads/`; Unicode-safe `fpdf2` rendering for international characters. |
