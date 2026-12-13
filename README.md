# HirePilot Local AI

**Privacy-first, Local-AI job discovery, Candidate Document Vault, per-listing CV & Letter of Introduction tailoring, AI Quality Self-Auditor, Persistent Portal Sessions, Autonomous Un-Gated Autopilot with Smart Exception Queue, and Read-Only Email Status Sync.**

Everything runs locally on `127.0.0.1` — your CV, personal documents, SQLite database (`backend/data/app.db`), browser session cookies (`backend/data/browser_profile/`), generated PDFs, and LLM inference never leave your machine.

---

## Core Architecture & Strict Compliance Guarantees

HirePilot Local AI is engineered around **four non-negotiable compliance and privacy pillars**:

1. **Zero CAPTCHA, 2FA/OTP, or Anti-Bot Bypasses**: HirePilot contains **zero** CAPTCHA solvers, Turnstile/reCAPTCHA/hCaptcha bypasses, stealth browser fingerprint evasion, or automated bot-wall evasion. Neither Playwright automation nor the Read-Only Email Tracker ever extracts or enters 2FA/OTP verification codes. Whenever a verification widget, OTP prompt, login wall, or unfilled required field is detected, Autopilot and the Chrome Extension **unconditionally pause** into the **Smart Exception Queue** (`awaiting_human_verification`) and hand control to you.
2. **Legitimate Public Job Discovery & User-Initiated Clipping**: Live jobs are fetched from documented public JSON job APIs and public ATS endpoints (Remotive, Arbeitnow, The Muse, Greenhouse, Lever, Ashby, and optional Adzuna), or clipped on demand from the browser tab you are currently viewing via the Manifest V3 Chrome Extension (`activeTab`).
3. **100% Local AI Inference & Data Sovereignty**: All CV parsing, job-specific CV rewriting, Letter of Introduction drafting, AI Quality Self-Auditing, dynamic screening Q&A, and PDF rendering execute locally via **Ollama**, **LM Studio**, or **Apple MLX** (with a deterministic template fallback when no local LLM is running). Zero cloud LLM calls, zero telemetry, zero SaaS lock-in.
4. **Strict Guardrails & Un-Gated-Only Automation**: You choose between **Assisted Review Mode** (default — highlights the Submit button for manual click) or **Autonomous Autopilot Mode** (auto-submits *only* in a visible `headless=False` browser when `quality_passed=True`, zero security/CAPTCHA/2FA/login gates exist, and all visible required fields are populated).

For full architectural diagrams, API contracts, and security guarantees, see [docs/ARCHITECTURE_AND_COMPLIANCE.md](docs/ARCHITECTURE_AND_COMPLIANCE.md).

---

## Features

### 1. Job Discovery & Multi-Source Filtering
- **Public API & ATS Aggregation**: Query Remotive, Arbeitnow, The Muse, Greenhouse, Lever, Ashby, and optional Adzuna boards in parallel.
- **Deep Filtering**: Filter by job titles/keywords, location, remote/hybrid/onsite mode, minimum match score, experience level, visa sponsorship, salary floor, and exclusion terms.
- **Deterministic Match Scoring (0–100)**: Transparent scoring against your Candidate Profile skills, target titles, and location preferences, plus a **Clip from Browser / URL** option.

### 2. Candidate Profile & Section-by-Section Document Vault
- **CV Auto-Parser**: Upload an existing PDF, DOCX, or TXT resume (`POST /api/profile/parse-cv`) to extract text and populate structured contact info, summary, skills, experience, education, links, and screening answers.
- **Document Attachment Vault**: Store and organize supporting files by section — `cv` (Master CV), `intro_letter` (Letter of Introduction templates), `transcript` (Academic Transcripts), `portfolio` / `work_sample`, `certificate`, and `reference` — with extracted text search and automatic linking during tailoring.

### 3. Local AI Tailoring Studio & AI Quality Self-Auditor
- **Per-Listing Customization**: Generates an ATS-safe **Tailored CV PDF**, a bespoke **Tailored Letter of Introduction PDF**, keyword gap analysis, and job-specific **Screening Q&A** answers using your local LLM.
- **AI CV & Document Quality Self-Auditor (`ai_engine/quality_auditor.py`)**: Runs automatically after PDF generation (and on demand via `POST /api/ai/audit/{app_id}`):
  - **Two-Layer Anti-Hallucination & Grounding Check**: Verifies candidate identity, employers, and degrees match `UserProfile` / Master CV text.
  - **Placeholder Auto-Remediation**: Detects leftover template placeholders (e.g., `[Company]`, `[Your Name]`, `TODO:`), replaces them with verified profile/job metadata, and automatically re-renders PDFs on disk.
  - **ATS Keyword & `%PDF-` Integrity Gate**: Verifies non-empty, valid `%PDF-` files and Vault attachment readiness, persisting `quality_score`, `quality_passed`, and `quality_audit_json`. Autopilot will not submit any application with `quality_passed=false`.
- **Live Edit & Batch Queue**: Edit tailored CV markdown or letters directly in the Tailoring Studio with instant PDF re-rendering, or batch-tailor queued jobs sequentially under a single-inference lock.

### 4. Persistent Portal Sessions ("Sign In Once, Stay Logged In")
- **Local Persistent Browser Profile (`backend/data/browser_profile/`)**: Powered by Playwright `launch_persistent_context(..., headless=False)` inside the **Autopilot & Accounts** tab.
- **1-Click Portal Sign-In**: Open a visible browser window for **LinkedIn**, **Indeed**, **Workday**, **Greenhouse**, **Lever**, **Ashby**, or any custom career URL, sign in once normally, and close the window — session cookies stay safely on local disk (excluded from Git via `.gitignore`) across runs without storing plaintext passwords.

### 5. Autonomous Autopilot Mode & Smart Exception Queue
- **Configurable Guardrails (`GET/PUT /api/assist/autopilot-config`)**: Set `auto_submit_enabled`, `dry_run` (preview fills without clicking Submit), `min_match_score`, `min_quality_score`, `daily_apply_limit`, and `auto_tailor_unprepared`.
- **Multi-Step Autonomous Engine (`ai_engine/autopilot.py`)**: Navigates multi-step ATS forms, attaches Tailored CV PDF + Letter of Introduction PDF + matched Vault documents, fills standard fields/dropdowns/radios, and answers custom screening questions via Local AI + profile lookup.
- **Smart Exception Queue (`awaiting_human_verification`)**: Before clicking Submit (and again immediately post-click to catch post-submit email-code prompts), Autopilot passively checks for CAPTCHAs, Turnstile/reCAPTCHA/hCaptcha, 2FA/OTP inputs, login password walls, or empty `[required]` fields. If any appear, it **pauses immediately** (`submission_mode="paused_gate"`), logs the exact `pause_reason`, places the application in **Needs Your Input (Exception Queue)** for 1-click human completion, and advances to the next job.

### 6. Read-Only Email Status Sync (IMAP Tracker)
- **Strictly Read-Only (`backend/app/services/email_tracker.py`)**: Connects via `imaplib.IMAP4_SSL` and opens your mailbox with `readonly=True` (`imap.select(folder, readonly=True)`). Config is stored locally in `backend/data/email_config.json` (off-Git) with `app_password` strictly masked in API responses (`has_password: bool`).
- **Hard OTP / 2FA Exclusion**: Any message matching OTP, 2FA, verification code, security code, login code, one-time passcode, or password reset patterns is immediately skipped (`skipped_security_emails`) and **never** parsed, stored, or returned.
- **Automatic Pipeline Updates**: Matches confirmation receipts (`applied`), interview invitations (`interview`), job offers (`offer`), and rejections (`rejected`) against your applications without downgrading higher stages (`interview` / `offer`).

### 7. Chrome / Chromium Extension Copilot (`extension/`)
- **Manifest V3 Active-Tab Copilot**: Clip open job postings, trigger Local AI tailoring, inspect the **AI Quality Audit** badge (`Passed` / `Needs Review`), attach base64-decoded Tailored CV PDF + Intro Letter PDF + Vault PDFs via `DataTransfer`, and fill React/Workday/Greenhouse/Lever/Ashby inputs safely.
- **Opt-In Un-Gated Auto-Submit Toggle**: Disabled by default (green-outline manual Submit review). When enabled, checks `quality_passed`, passive CAPTCHA/2FA/password gates, and empty required fields before clicking Submit once — immediately pausing to `awaiting_human_verification` if any gate is present.

---

## Quickstart

### Prerequisites
- **Python 3.11+** (tested with Python 3.13)
- **Node.js 20+** and **npm** (for the Vite + React frontend)
- **Local LLM Runtime**: [Ollama](https://ollama.com/), [LM Studio](https://lmstudio.ai/), or [Apple MLX (`mlx-lm`)](https://github.com/ml-explore/mlx-examples)

### 1. macOS Setup (18GB Unified RAM — Apple Silicon M3 Pro)

Recommended Ollama environment flags to keep Metal working set safely within 18GB Unified Memory while running FastAPI, Vite, and your browser smoothly:

```bash
# Configure persistent Ollama Metal memory optimizations
launchctl setenv OLLAMA_FLASH_ATTENTION 1
launchctl setenv OLLAMA_KV_CACHE_TYPE q8_0
launchctl setenv OLLAMA_MAX_LOADED_MODELS 1
launchctl setenv OLLAMA_NUM_PARALLEL 1

# Pull primary recommended model (max quality) or fast multitasking model
ollama pull qwen2.5:14b-instruct-q4_K_M
# Optional faster multitasking alternative (~6.6 GB weights):
ollama pull llama3.1:8b-instruct-q6_K
```

Clone, set up `.venv`, and launch both Backend (`127.0.0.1:8000`) and Frontend (`localhost:5173`):

```bash
cp .env.example .env
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/playwright install chromium
npm --prefix frontend install

# Start Backend API + Frontend UI together
./start.sh
```

> **Optional Apple MLX Server**: If you prefer `mlx_lm.server` on port `8080`, select **MLX (OpenAI-compatible)** in the **Local AI Control** tab (`http://127.0.0.1:8080/v1`).

---

### 2. Windows Setup (16GB Dedicated GPU VRAM — CUDA / ROCm)

Recommended Ollama environment variables (PowerShell) to keep 14B Q4_K_M + 8K context comfortably inside 16GB dedicated VRAM without PCIe spill:

```powershell
[System.Environment]::SetEnvironmentVariable("OLLAMA_FLASH_ATTENTION", "1", "User")
[System.Environment]::SetEnvironmentVariable("OLLAMA_KV_CACHE_TYPE", "q8_0", "User")
[System.Environment]::SetEnvironmentVariable("OLLAMA_MAX_LOADED_MODELS", "1", "User")
[System.Environment]::SetEnvironmentVariable("OLLAMA_NUM_PARALLEL", "1", "User")

# Restart Ollama, then pull the recommended 16GB VRAM model
ollama pull qwen2.5:14b-instruct-q4_K_M
# Alternative JSON-strict batch model:
ollama pull llama3.1:8b-instruct-q8_0
```

Create `.venv`, install dependencies, and launch with `start.bat`:

```powershell
copy .env.example .env
python -m venv .venv
.venv\Scripts\pip install --upgrade pip
.venv\Scripts\pip install -r backend\requirements.txt
.venv\Scripts\playwright install chromium
npm --prefix frontend install

start.bat
```

- **Backend API & Swagger Docs**: `http://127.0.0.1:8000/docs`
- **Frontend Workspace**: `http://localhost:5173`

> **LM Studio Support**: Enable LM Studio's Local Server on `http://127.0.0.1:1234/v1` and select **LM Studio** inside the **Local AI Control** tab.

---

## Installing the Chrome / Chromium Browser Extension (`extension/`)

1. Start HirePilot Local AI (`./start.sh` on macOS/Linux or `start.bat` on Windows).
2. Open your Chromium-based browser (`chrome://extensions`, `edge://extensions`, or `brave://extensions`).
3. Enable **Developer mode** (top-right toggle).
4. Click **Load unpacked** and select the `extension/` folder inside this repository.
5. Pin **HirePilot Local AI Copilot** to your browser toolbar.
6. On any job listing, click **Clip Job from This Tab** or **Clip + Tailor CV & Intro Letter with Local AI**. On an application page, select your ready application, review the **AI Quality Audit** badge, optionally toggle **Auto-Submit if Un-Gated**, and click **Autofill Current Application Page**.

---

## Verification & Useful Commands

A root `Makefile` is included for convenience:

```bash
make test    # Run pytest (backend/tests + ai_engine/tests) & extension JS syntax checks
make build   # Type-check & build production Vite bundle in frontend/dist
make dev     # Launch FastAPI + Vite via ./start.sh
```

Validate the extension manifest and JavaScript files directly:

```bash
node --check extension/popup.js
node --check extension/content.js
node --check extension/background.js
```

---

## Documentation

- [docs/MARKET_ANALYSIS.md](docs/MARKET_ANALYSIS.md) — Competitive benchmark of Simplify Copilot, Teal, Jobright.ai, Careerflow, LoopCV, LazyApply, and Sonara, plus why tailored human-in-the-loop workflows outperform auto-spam bots.
- [docs/LOCAL_AI_HARDWARE_GUIDE.md](docs/LOCAL_AI_HARDWARE_GUIDE.md) — Exact memory math, quantization selection, context sizing (`num_ctx=8192`), and runtime tuning for **Windows 16GB GPU VRAM** and **macOS 18GB Unified Memory**.
- [docs/ARCHITECTURE_AND_COMPLIANCE.md](docs/ARCHITECTURE_AND_COMPLIANCE.md) — Phase 2 system architecture diagrams, SQLite schema, complete REST API surface, and compliance/privacy guarantees.

---

## Repository Layout

```text
.
├── ai_engine/          # Local LLM router, hardware advisor, CV/Intro Letter tailor, Quality Self-Auditor, fpdf2 PDF generator, Autopilot & Playwright prefiller
├── backend/            # FastAPI app, SQLite ORM models, Discovery aggregator, Document Vault, Read-Only IMAP Email Tracker, Applications API
├── docs/               # Market analysis, 16GB/18GB hardware guide, architecture & compliance spec
├── extension/          # Manifest V3 Chrome/Edge/Brave Copilot (activeTab clipper, AI Quality badge, DataTransfer PDF autofill, un-gated toggle)
├── frontend/           # React + TypeScript + Vite + Tailwind workspace UI (Discovery, Profile Vault, Tailoring Studio, Autopilot & Accounts, Local AI Control)
├── .env.example        # Environment configuration template
├── .gitignore          # Excludes .venv, node_modules, frontend/dist, *.db, .env, and backend/data/ (app.db, uploads/, generated/, browser_profile/, email_config.json, autopilot_config.json)
├── Makefile            # Setup, dev, test, build targets
├── start.sh            # macOS/Linux one-command launcher
└── start.bat           # Windows one-command launcher
```
