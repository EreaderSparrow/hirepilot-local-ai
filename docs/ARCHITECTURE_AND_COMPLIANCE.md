# HirePilot Local AI — System Architecture & Compliance Specification

**Scope:** End-to-end technical architecture (Phase 1 Core + Phase 2 Autonomous Autopilot Pipeline), local data flow, API surface, and explicit security, privacy, and platform-compliance guarantees for **HirePilot Local AI**.

---

## 1. Architectural Philosophy

HirePilot Local AI is built around four non-negotiable architectural pillars:

1. **Local-First Sovereignty:** All candidate data, uploaded personal documents, SQLite databases, persistent browser session cookies, IMAP credentials, generated PDFs, and LLM inference stay exclusively on `127.0.0.1` inside `backend/data/` (off-Git). Zero PII is transmitted to external SaaS clouds or third-party LLM APIs.
2. **Legitimate Job Discovery Only:** Live postings are retrieved exclusively via documented public JSON job APIs and public ATS board endpoints, supplemented by explicit user-initiated clipping of the currently viewed tab.
3. **Quality-Gated Per-Listing Tailoring:** Local instruction LLMs customize the CV, Letter of Introduction, and screening Q&A for every specific listing, bundle matching supporting Vault documents, and pass every generated package through an **AI CV & Document Quality Self-Auditor** before any submission is permitted.
4. **Compliant Autonomous Autopilot with Smart Exception Queue:** When zero security gates exist and all quality/required-field checks pass, HirePilot can autonomously complete and submit multi-step applications using the user's persistent signed-in local browser profile. Whenever **any** security gate (CAPTCHA, Turnstile, reCAPTCHA, hCaptcha, 2FA/OTP verification code prompt, unauthenticated login wall, or missing required field) appears, the engine **unconditionally pauses without touching the gate**, routes the application to the **`awaiting_human_verification` Smart Exception Queue**, and advances cleanly to the next job.

---

## 2. High-Level System Architecture (Phase 1 + Phase 2)

```mermaid
flowchart TB
    subgraph Discovery["1. Compliant Job Discovery & Clipping"]
        APIs["Public Job & ATS JSON APIs<br/>(Remotive, Arbeitnow, The Muse,<br/>Greenhouse, Lever, Ashby, Adzuna)"]
        ExtClip["Chrome Extension Job Clipper<br/>(User-Initiated Active Tab Read)"]
    end

    subgraph Core["2. Local FastAPI Server (127.0.0.1:8000) & Local Storage"]
        API["FastAPI Application<br/>(backend/app/main.py + ai_engine/router.py)"]
        SQLite[("Local SQLite DB<br/>backend/data/app.db")]
        Vault[("Local Vault & Configs<br/>uploads/, generated/,<br/>autopilot_config.json, email_config.json")]
        Inbox["Read-Only IMAP Tracker<br/>(services/email_tracker.py)<br/>readonly=True, Hard OTP Exclusion"]
    end

    subgraph AI["3. Local AI Tailoring & Quality Audit Engine"]
        LLM["Local LLM Runtime (127.0.0.1)<br/>Ollama / LM Studio / Apple MLX"]
        Tailor["Tailoring & Vault Auto-Matcher<br/>(CV, Intro Letter, Q&A, Match Score)"]
        PDF["ATS PDF Generator<br/>(fpdf2 Unicode-Safe Renderer)"]
        Auditor["AI Quality Self-Auditor<br/>(ai_engine/quality_auditor.py)<br/>Grounding, Placeholders, ATS & %PDF"]
        HW["Hardware Advisor<br/>(16GB Win GPU / 18GB Mac RAM)"]
    end

    subgraph UI["4. Local Web Workspace (127.0.0.1:5173)"]
        WebApp["React + TypeScript + Vite UI<br/>(Discovery, Profile Vault, Tailoring Studio,<br/>Autopilot & Accounts, Local AI Hub)"]
    end

    subgraph Auto["5. Autonomous Batch Auto-Apply & Smart Exception Queue"]
        Autopilot["Autopilot Engine<br/>(ai_engine/autopilot.py + assisted_applier.py)<br/>Multi-Step Fill & Guardrail Enforcement"]
        Profile[("Persistent Signed-In Profile<br/>backend/data/browser_profile/<br/>(Playwright launch_persistent_context)")]
        ExtFill["Manifest V3 Extension Copilot<br/>(Optional Un-Gated Auto-Submit Toggle)"]
        AutoSub["Un-Gated Auto-Submit<br/>(status=applied, mode=auto_submitted)"]
        ExQueue["Smart Exception Queue<br/>(status=awaiting_human_verification)<br/>Human Resolves Gates & Submits"]
    end

    APIs -->|"httpx Async JSON Fetch"| API
    ExtClip -->|"POST /api/jobs/clip"| API
    WebApp <-->|"REST /api/*"| API
    API <--> SQLite
    API <--> Vault
    Inbox -->|"IMAP4_SSL readonly=True<br/>Lifecycle Updates Only"| SQLite
    API <--> Tailor
    Tailor <-->|"localhost HTTP"| LLM
    Tailor --> PDF
    PDF -->|"Save Tailored PDFs"| Vault
    PDF --> Auditor
    Auditor <-->|"Optional Critic Pass"| LLM
    Auditor -->|"quality_score & quality_passed"| SQLite
    API <--> HW
    API -->|"POST /api/assist/autopilot-run<br/>auto-apply / batch-auto-apply"| Autopilot
    Autopilot <--> Profile
    Autopilot <-->|"On-the-Fly Q&A"| LLM
    API -->|"POST /api/assist/prepare-autofill/{id}"| ExtFill
    Autopilot -->|"0 Gates + Quality Passed + All Required Filled"| AutoSub
    Autopilot -->|"CAPTCHA / 2FA-OTP / Login Wall / Empty Required"| ExQueue
    ExtFill -->|"0 Gates & Toggle On"| AutoSub
    ExtFill -->|"Any Gate or Toggle Off"| ExQueue
    ExQueue -->|"Human Review & Manual Submit"| WebApp
```

---

## 3. End-to-End Autonomous & Exception-Queue Data Flow

```mermaid
sequenceDiagram
    actor User
    participant UI as React Web App (localhost:5173)
    participant API as FastAPI + SQLite (localhost:8000)
    participant LLM as Local LLM (Ollama / LM Studio / MLX)
    participant Audit as Quality Self-Auditor
    participant Auto as Autopilot + Persistent Browser
    participant ATS as Employer ATS Portal
    participant IMAP as Read-Only IMAP Tracker

    User->>UI: Sign In Once via "Autopilot & Accounts" -> Open Portal Session
    UI->>API: POST /api/assist/portal-session/open
    API->>Auto: launch_persistent_context(backend/data/browser_profile/, headless=False)
    User->>ATS: Normal manual sign-in (cookies saved locally off-Git)

    User->>UI: Click "Run Full Autopilot" (or Batch Auto-Apply)
    UI->>API: POST /api/assist/autopilot-run
    API->>API: Discover public jobs & filter >= min_match_score (respect daily_apply_limit)
    loop Sequential Per-Job Pipeline (Prevents 16GB/18GB OOM)
        API->>LLM: Grounded Tailoring (Profile + Vault Docs + Job Description)
        LLM-->>API: Tailored CV, Letter of Introduction, Screening Q&A, Match Score
        API->>API: Render ATS PDFs (fpdf2) & auto-match Vault attachments
        API->>Audit: Run Two-Layer Quality Self-Audit (ai_engine/quality_auditor.py)
        Audit-->>API: Grounding, Placeholder Auto-Fix + PDF Re-Render, %PDF Check -> quality_passed
        alt quality_passed == True
            API->>Auto: Open apply_url in persistent visible Chromium context
            Auto->>ATS: Multi-step fill (inputs, selects, radios, files, AI Q&A)
            Auto->>ATS: Passive Gate Inspection (CAPTCHA, Turnstile, 2FA/OTP, Login Wall, Empty Required)
            alt Zero Gates AND All Required Fields Filled AND dry_run == False
                Auto->>ATS: Click Final Submit Button & Verify No Post-Submit OTP Gate
                Auto-->>API: status="applied", submission_mode="auto_submitted", applied_at=utcnow()
            else Any Security Gate, OTP Prompt, Login Wall, or Empty Required Field
                Note over Auto,ATS: NEVER solves CAPTCHAs, NEVER reads OTP codes,<br/>NEVER clicks Submit when any gate is present.
                Auto-->>API: status="awaiting_human_verification", submission_mode="paused_gate"
                Note over Auto: Log exact pause_reason -> Advance batch to next job
            end
        else quality_passed == False
            API-->>UI: Skip submission (counted in skipped_low_match_or_quality)
        end
    end

    User->>UI: Review "Needs Your Input (Exception Queue)" & Resolve Paused Apps
    User->>UI: Click "Sync Confirmations & Interview Invites Now"
    UI->>API: POST /api/inbox/sync
    API->>IMAP: IMAP4_SSL select(folder, readonly=True)
    IMAP->>IMAP: Hard-skip OTP / 2FA / security-code / password-reset emails
    IMAP-->>API: Match receipts/interviews/offers/rejections -> Update ApplicationRecord.status
```

---

## 4. Phase 2 Autonomous Pipeline Subsystems

### 4.1 AI CV & Document Quality Self-Auditor (`ai_engine/quality_auditor.py`)
Runs automatically inside `tailor_job_application` immediately after PDF rendering and on-demand via `POST /api/ai/audit/{app_id}`. Uses a **two-layer audit** (deterministic integrity/grounding checks + optional Local AI critic pass when connected):

* **Grounding & Anti-Hallucination Check (`checks.grounding`):** Verifies candidate identity (name/email) matches `UserProfile` and checks that employers and degrees appearing in `tailored_cv_markdown` are grounded in `UserProfile` or uploaded Master CV text rather than fabricated.
* **Placeholder Detection & Auto-Remediation (`checks.no_placeholders`):** Scans `tailored_cv_markdown` and `tailored_intro_letter_text` for leftover template tokens (e.g., `[Company]`, `[Your Name]`, `TODO`, `<insert>`, `Lorem ipsum`). If detected, automatically remediates them using real profile/job metadata, logs each repair in `fixes_applied`, and re-renders the affected PDFs on disk.
* **ATS Keyword Alignment (`checks.ats_keywords`):** Evaluates keyword coverage against `JobPosting` requirements.
* **PDF & Attachment Integrity (`checks.pdfs_valid`, `checks.attachments_ready`):** Confirms both `tailored_cv_pdf_path` and `tailored_intro_letter_pdf_path` exist on disk with non-zero size and valid `%PDF-` headers, and confirms `attached_document_ids_json` covers requested supporting documents.
* **Gate Enforcement:** Persists `quality_score` (`0–100`), `quality_passed` (`score >= min_quality_score` and zero critical grounding/PDF errors), and `quality_audit_json` on `ApplicationRecord`. Autopilot refuses to submit any application where `quality_passed` is `False`.

### 4.2 Persistent Signed-In Browser Profile (`backend/data/browser_profile/`)
Eliminates repetitive portal logins without ever storing user passwords in plaintext or automating authentication walls:

* Powered by Playwright `launch_persistent_context(user_data_dir=str(DATA_DIR / "browser_profile"), headless=False)`, guarded by an `asyncio.Lock` and shared active-context manager to prevent profile lock collisions across concurrent requests.
* Exposed through **Autopilot & Accounts** (`GET /api/assist/portal-session/status`, `POST /api/assist/portal-session/open`, `POST /api/assist/portal-session/close`) with 1-click sign-in cards for LinkedIn, Indeed, Workday, Greenhouse, Lever, Ashby, and custom employer URLs.
* Users sign in once normally inside the visible browser window. Session cookies remain strictly on local disk inside `backend/data/browser_profile/`, excluded from Git via `.gitignore`, and are preserved across runs even after closing the browser window.

### 4.3 Autonomous Batch Auto-Apply & Smart Exception Queue (`ai_engine/autopilot.py` + `ai_engine/assisted_applier.py`)
Automates repetitive un-gated submissions while enforcing hard safety guardrails persisted in `backend/data/autopilot_config.json`:

* **Configurable Guardrails (`GET/PUT /api/assist/autopilot-config`):** `auto_submit_enabled`, `min_match_score` (default `60.0`), `min_quality_score` (default `75.0`), `daily_apply_limit` (default `25`), `dry_run`, `auto_tailor_unprepared`, and live `applied_today_count`.
* **Multi-Step Autonomous Form Engine:** Navigates up to 5 multi-step wizard screens (`Next`, `Continue`, `Review`), populates standard text/email/phone/URL inputs, `<select>` dropdowns, radio/checkbox groups, and `<input type="file">` attachments (Tailored CV PDF, Letter of Introduction PDF, and linked Vault documents), and answers unfamiliar custom screening labels via Local AI + deterministic profile lookup.
* **Strict Unconditional Pause Rules (Smart Exception Queue):** Before clicking Submit (and again immediately after clicking Submit to catch post-submit verification screens such as Greenhouse email-code prompts), the engine passively inspects the DOM for:
  1. **Human-verification widgets:** reCAPTCHA, hCaptcha, Cloudflare Turnstile, or generic CAPTCHA containers/iframes.
  2. **2FA / OTP / Verification-Code prompts:** `autocomplete="one-time-code"`, `name*="otp"`, `name*="verification"`, or visible `"verification code"` / `"two-factor"` prompts.
  3. **Unauthenticated login password walls:** visible `input[type="password"]` or sign-in prompts.
  4. **Unfilled mandatory fields:** any visible `[required]` or `[aria-required="true"]` field still empty after autofill.
  * When **any** condition triggers, the engine does **not** touch the gate and does **not** click Submit; it sets `status="awaiting_human_verification"`, `submission_mode="paused_gate"`, records the exact `pause_reason` in `compliance_note`, and in batch/autopilot mode proceeds immediately to the next application so zero time is wasted waiting.
* **Un-Gated Auto-Submit & Dry-Run Mode:** Only when zero gates exist, zero required fields remain empty, and `quality_passed` is `True`:
  * If `dry_run=True`: fills the form without submitting (`submission_mode="dry_run"`, `status="ready_to_apply"`).
  * If `dry_run=False`: clicks the Submit button, verifies no post-submit OTP/validation gate appeared, and records `status="applied"`, `submission_mode="auto_submitted"`, and `applied_at=utcnow()`.
* **Extension Alignment:** The Manifest V3 Browser Extension (`extension/`) mirrors these exact guardrails via an opt-in `"Auto-Submit if Un-Gated"` toggle (default `false`), checking quality audit status, CAPTCHA/OTP/login gates, and required fields before ever clicking Submit.

### 4.4 Read-Only IMAP Application Status Tracker (`backend/app/services/email_tracker.py` & `backend/app/routers/inbox.py`)
Automatically keeps the application pipeline synchronized with real employer responses while strictly protecting account security:

* **Strictly Read-Only Access:** Connects via `imaplib.IMAP4_SSL` and opens the configured folder with **`readonly=True`** (`imap.select(folder, readonly=True)`), ensuring HirePilot can never modify, mark read, delete, or send emails.
* **Hard OTP / 2FA Security Exclusion:** Every scanned message is first checked against security/authentication patterns (`OTP`, `2FA`, `verification code`, `security code`, `login code`, `one-time passcode`, `password reset`). Matching messages are **immediately skipped and never parsed, stored, or returned**—only incremented in the `skipped_security_emails` audit counter.
* **Lifecycle Matching & Non-Downgrading State Machine:** Scans only job-application receipts (`applied`), interview invitations (`interview`), job offers (`offer`), and rejections (`rejected`), matching against `ApplicationRecord` + `JobPosting` (company name, domain, job title). Status updates respect progression ordering (never downgrading `interview` or `offer` back to `applied`), populate `applied_at` when newly confirmed, and append a concise audit note to `compliance_note`.
* **Credential Masking:** Persists IMAP settings locally in `backend/data/email_config.json` (off-Git) and **never** returns plaintext `app_password` from `GET /api/inbox/config` (exposes `has_password: bool` only).

---

## 5. Component & Data Model Blueprint

### 5.1 Local SQLite Schema (`backend/app/models.py`)
All persistent state is stored locally in `backend/data/app.db` (with idempotent `PRAGMA table_info` + `ALTER TABLE` startup migration in `backend/app/main.py` so existing local databases upgrade seamlessly):

* **`UserProfile`:** Singleton candidate record (`id=1`) holding identity/contact links, search preferences (`target_titles`, `target_fields`, `target_locations`, `work_modes`, `min_salary`), structured JSON arrays (`experience_json`, `education_json`, `skills_json`, `projects_json`, `certifications_json`, `languages_json`), `screening_answers_json`, and `default_intro_letter_template`.
* **`ProfileDocument`:** Section-by-section attachment vault (`category`, `section_key`, `label`, `filename`, `stored_path`, `mime_type`, `file_size`, `extracted_text`, `is_primary`). Supports dedicated attachments across every profile domain (`personal`, `cv`, `intro_letter`, `experience`, `education`/`transcript`, `portfolio`, `certifications`, `work_authorization`).
* **`JobPosting`:** Normalized job listings deduplicated by `(source, external_id)` or `url`, storing `work_mode`, `employment_type`, `experience_level`, `field_category`, salary range, requirements, `ats_type`, `apply_url`, and initial `match_score`.
* **`ApplicationRecord`:** Links `job_id` to pipeline `status` (`queued`, `ready_to_apply`, `awaiting_human_verification`, `applied`, `interview`, `offer`, `rejected`), AI analysis (`match_score`, `match_reasoning`, `missing_keywords_json`), tailored text & PDF paths (`tailored_cv_markdown`, `tailored_cv_pdf_path`, `tailored_intro_letter_text`, `tailored_intro_letter_pdf_path`), `screening_answers_generated_json`, `attached_document_ids_json`, `compliance_note`, and Phase 2 audit/autopilot fields:
  * `quality_score` (`Float`, nullable)
  * `quality_passed` (`Boolean`, default `False`)
  * `quality_audit_json` (`JSON`, storing `score`, `passed`, `checks`, `issues`, `fixes_applied`, `audited_at`)
  * `submission_mode` (`String`, default `"pending"` — values: `"pending"`, `"auto_submitted"`, `"assisted_manual"`, `"paused_gate"`, `"dry_run"`)

### 5.2 Complete Local REST API Surface (`http://127.0.0.1:8000`)

| Subsystem | Key Endpoints | Function |
| :--- | :--- | :--- |
| **Health** | `GET /api/health` | Verifies server status and confirms `ai_engine.router` is mounted (`ai_router_loaded: true`). |
| **Profile & Vault** | `GET/PUT /api/profile`, `POST /api/profile/parse-cv`, `GET/POST/PATCH/DELETE /api/documents`, `GET /api/documents/{id}/download` | Manages candidate profile, PDF/DOCX text extraction, and section-mapped file storage in `backend/data/uploads/`. |
| **Job Discovery** | `POST /api/jobs/discover`, `GET /api/jobs`, `GET/DELETE /api/jobs/{id}`, `POST /api/jobs/clip` | Concurrent public API ingestion (Remotive, Arbeitnow, The Muse, Greenhouse, Lever, Ashby, optional Adzuna), multi-filter querying, and active-tab extension clipping. |
| **Local AI, Tailoring & Quality Audit** | `GET/POST /api/ai/status`, `PUT /api/ai/config`, `POST /api/ai/pull-model`, `POST /api/ai/extract-profile`, `POST /api/ai/tailor/{job_id}`, `POST /api/ai/batch-tailor`, `POST /api/ai/audit/{app_id}` | Connects to local Ollama / LM Studio / MLX, provides hardware sizing advice, executes sequential per-listing tailoring, renders ATS PDFs, and runs the two-layer AI Quality Self-Auditor. |
| **Applications** | `GET/POST/DELETE /api/applications`, `POST /api/applications/batch-queue`, `PATCH /api/applications/{id}`, `GET /api/applications/{id}/download/{doc_type}` | Tracks pipeline stages, syncs Tailoring Studio PDF edits on disk, and serves `cv_pdf` / `intro_letter_pdf` downloads. |
| **Assisted & Autonomous Autopilot** | `POST /api/assist/prepare-autofill/{app_id}`, `POST /api/assist/launch-session/{app_id}`, `GET/PUT /api/assist/autopilot-config`, `GET /api/assist/portal-session/status`, `POST /api/assist/portal-session/open`, `POST /api/assist/portal-session/close`, `POST /api/assist/auto-apply/{app_id}`, `POST /api/assist/batch-auto-apply`, `POST /api/assist/autopilot-run` | Manages persistent browser sign-in sessions, Autopilot guardrails, 1-click Extension autofill packages, single/batch auto-apply with Smart Exception Queue pausing, and end-to-end Autopilot runs. |
| **Read-Only Inbox Sync** | `GET/PUT /api/inbox/config`, `POST /api/inbox/sync` | Configures masked local IMAP credentials and executes read-only (`readonly=True`) application lifecycle syncing with hard OTP/2FA exclusion. |

---

## 6. Explicit Security, Privacy & Compliance Guarantees

HirePilot Local AI enforces strict technical guardrails to protect user credentials, personal career documents, and standing with employers and job platforms:

### 6.1 Zero Gate-Evasion & Zero Anti-Bot Circumvention
* **No Automated Verification Circumvention:** The codebase contains **zero** automated challenge solvers, **zero** integrations with third-party solving services, **zero** browser fingerprint-evasion plugins, and **zero** automated clicking on human-verification widgets (reCAPTCHA, hCaptcha, Cloudflare Turnstile, or similar checks).
* **No Automated 2FA / OTP Harvesting:** Neither Playwright automation nor the Read-Only IMAP Tracker ever reads, parses, or submits one-time passcodes, email verification codes, or two-factor authentication tokens.
* **Read-Only Gate Detection:** Both `ai_engine/assisted_applier.py` and `extension/content.js` only *inspect* the DOM for verification widgets, OTP/2FA prompts, login password walls, and empty required fields so they can **unconditionally pause** into `awaiting_human_verification` (`submission_mode="paused_gate"`) and alert the user.

### 6.2 Authorized Data Access Only
* **Public Endpoints Exclusively:** `POST /api/jobs/discover` queries only unauthenticated, publicly documented JSON feeds (Remotive, Arbeitnow, The Muse, Greenhouse Public Boards API, Lever Public Postings API, Ashby Public Job Board API, and optional user-keyed Adzuna API) with polite timeouts and per-source fault isolation.
* **No Unauthorized Background Crawling:** HirePilot never runs background scrapers behind LinkedIn, Indeed, or Glassdoor login walls.
* **User-Initiated Active-Tab Clipping:** The Chrome Extension (`extension/`) requests minimal Manifest V3 permissions (`activeTab`, `scripting`, `storage`) and `host_permissions` restricted strictly to `http://127.0.0.1:8000/*` and `http://localhost:8000/*`.

### 6.3 Visible Execution, Guardrails & Truthfulness
* **Visible Browser Only:** Both persistent portal sessions and Autopilot browser sessions execute strictly with **`headless=False`**, keeping all actions transparent and allowing immediate human takeover on any paused exception.
* **Quality-Gated Submission:** Autopilot enforces `min_match_score`, `min_quality_score`, `daily_apply_limit`, `dry_run`, and `quality_passed == True` before attempting submission.
* **Anti-Fabrication Grounding:** Tailoring prompts forbid inventing employers, dates, degrees, or metrics, and `ai_engine/quality_auditor.py` verifies grounding and removes placeholders before PDF submission.

### 6.4 100% Local Data Sovereignty & Repository Hygiene
* **Localhost-Only Execution:** FastAPI binds to `127.0.0.1:8000`, Vite binds locally to `5173`, and all LLM inference targets local loopback endpoints (`127.0.0.1:11434` or `127.0.0.1:1234/v1`).
* **Off-Git Local Data Isolation:** The repository root `.gitignore` excludes the entire `backend/data/` directory—protecting `app.db`, `uploads/`, `generated/`, `browser_profile/` (saved session cookies), `ai_config.json`, `autopilot_config.json`, and `email_config.json` (IMAP App Password)—as well as `.env`, `.venv/`, `node_modules/`, and `frontend/dist/`.

### 6.5 Operational Safeguards Summary

| Risk Vector | Mitigation Implemented in HirePilot Local AI |
| :--- | :--- |
| **PII Leakage to Cloud LLMs** | 100% local inference via Ollama / LM Studio / MLX on `127.0.0.1`; deterministic local fallback when offline. |
| **Hallucinated / Template-Broken CV** | Two-layer `quality_auditor.py` grounding check, placeholder auto-remediation + PDF re-render, and `%PDF-` integrity gate before any submission. |
| **Platform Account Suspension** | Public API discovery only, user-controlled persistent browser profile, daily apply cap (`daily_apply_limit`), zero stealth/gate-evasion logic. |
| **Security Gate / 2FA Collision** | Passive DOM gate detection unconditionally pauses into `awaiting_human_verification` Exception Queue; never clicks Submit when any gate or missing required field exists. |
| **Email / OTP Security Exposure** | `imaplib.IMAP4_SSL` opened strictly `readonly=True`; OTP/2FA/security-code/reset emails hard-skipped (`skipped_security_emails`); IMAP App Password masked in API responses (`has_password`). |
| **GPU / Unified RAM OOM Crash** | Sequential `batch-tailor` & `batch-auto-apply` execution, `num_ctx=8192`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`. |
| **Accidental Personal Data / Cookie Commit** | Strict `.gitignore` excluding `backend/data/` (including `browser_profile/`, `email_config.json`, `autopilot_config.json`, `app.db`, uploads, PDFs) and `.env`. |
