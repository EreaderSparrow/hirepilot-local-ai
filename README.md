# HirePilot Local AI

**Privacy-first, Local-AI job discovery, Candidate Document Vault, per-listing CV & Letter of Introduction tailoring, and compliant Human-in-the-Loop Assisted Apply.**

Everything runs locally on `127.0.0.1` — your CV, personal documents, SQLite database (`backend/data/app.db`), generated PDFs, and LLM inference never leave your machine.

---

## Core Architecture & Strict Compliance Guarantees

HirePilot Local AI is engineered around **four non-negotiable compliance and privacy pillars**:

1. **Zero CAPTCHA or Anti-Bot Bypasses**: HirePilot contains **zero** CAPTCHA solvers, Turnstile/reCAPTCHA/hCaptcha bypasses, stealth browser fingerprint evasion, or automated bot-wall evasion. When a verification widget or login gate is detected, Assisted Apply pauses cleanly and hands control to you.
2. **Legitimate Public Job Discovery & User-Initiated Clipping**: Live jobs are fetched from documented public JSON job APIs and public ATS endpoints (Remotive, Arbeitnow, The Muse, Greenhouse, Lever, Ashby, and optional Adzuna), or clipped on demand from the browser tab you are currently viewing via the Manifest V3 Chrome Extension (`activeTab`).
3. **100% Local AI Inference & Data Sovereignty**: All CV parsing, job-specific CV rewriting, Letter of Introduction drafting, screening Q&A preparation, and PDF rendering execute locally via **Ollama**, **LM Studio**, or **Apple MLX** (with a deterministic template fallback when no local LLM is running). Zero cloud LLM calls, zero telemetry, zero SaaS lock-in.
4. **Strict Human-in-the-Loop Assisted Apply**: Pre-fills candidate fields and attaches your tailored PDFs + supporting vault documents to eliminate repetitive typing, highlights the **Submit** button, and **never** auto-clicks Submit. You always review every field and submit manually.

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

### 3. Local AI Tailoring Studio (CV + Letter of Introduction)
- **Per-Listing Customization**: Generates an ATS-safe **Tailored CV PDF**, a bespoke **Tailored Letter of Introduction PDF**, keyword gap analysis, and job-specific **Screening Q&A** answers using your local LLM.
- **Live Edit & PDF Re-Render**: Review and edit tailored CV bullets, summaries, or introduction letters directly in the Tailoring Studio and immediately re-render crisp, selectable-text PDFs (`fpdf2`).
- **Batch Queue & Auto-Matching**: Queue multiple high-match jobs, batch-tailor sequentially under a single-inference lock (preventing OOM on 16GB/18GB hardware), and auto-attach matching Vault documents (e.g., transcripts or certificates).

### 4. Assisted Apply & Chrome Extension Copilot
- **Manifest V3 Browser Copilot (`extension/`)**: Clip open job postings from LinkedIn, Indeed, Greenhouse, Lever, Ashby, Workday, or JSON-LD career pages, trigger Local AI tailoring, attach base64-decoded Tailored CV PDF + Intro Letter PDF + Vault PDFs directly into `<input type="file">` fields via `DataTransfer`, and fill React/Workday/Greenhouse/Lever/Ashby inputs safely.
- **Optional Visible Playwright Assisted Prefiller**: Launches a visible Chromium window (`headless=False`) for ATS pages, pauses immediately on login/CAPTCHA/verification gates, and leaves final submission to you.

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
6. On any job listing, click **Clip Job from This Tab** or **Clip + Tailor CV & Intro Letter with Local AI**. On an application page, select your ready application, click **Autofill Current Application Page**, review every field, complete any human verification, click the green-highlighted **Submit** button manually, and click **Mark as Applied**.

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
- [docs/ARCHITECTURE_AND_COMPLIANCE.md](docs/ARCHITECTURE_AND_COMPLIANCE.md) — System architecture diagrams, SQLite schema, REST API blueprint, and compliance/privacy guarantees.

---

## Repository Layout

```text
.
├── ai_engine/          # Local LLM router, hardware advisor, CV/Intro Letter tailor, fpdf2 PDF generator, Playwright prefiller
├── backend/            # FastAPI app, SQLite ORM models, Discovery aggregator, Document Vault, Applications API
├── docs/               # Market analysis, 16GB/18GB hardware guide, architecture & compliance spec
├── extension/          # Manifest V3 Chrome/Edge/Brave Copilot (activeTab clipper + DataTransfer PDF autofill)
├── frontend/           # React + TypeScript + Vite + Tailwind workspace UI
├── .env.example        # Environment configuration template
├── .gitignore          # Excludes .venv, node_modules, backend/data, *.db, .env, frontend/dist
├── Makefile            # Setup, dev, test, build targets
├── start.sh            # macOS/Linux one-command launcher
└── start.bat           # Windows one-command launcher
```
