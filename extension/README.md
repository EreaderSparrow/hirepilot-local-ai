# HirePilot Local AI — Browser Copilot Extension (Manifest V3)

A privacy-first, **human-in-the-loop** Chrome / Chromium / Edge / Brave extension that connects to your local **HirePilot Local AI** backend (`http://127.0.0.1:8000`) to clip open job postings, generate tailored CVs & Letters of Introduction locally, and pre-fill ATS application forms with tailored PDF attachments.

## Strict Compliance & Privacy Guarantees

- **100% User-Initiated**: Runs on the active tab *only* when you explicitly click a button in the popup (`activeTab` + `scripting`). Never performs background crawling or automated scraping of LinkedIn, Indeed, or any other site.
- **Zero CAPTCHA / 2FA / Login Bypasses**: Passively detects CAPTCHAs (Cloudflare Turnstile, reCAPTCHA, hCaptcha, generic CAPTCHAs), 2FA/OTP verification code inputs, login password walls, and empty required fields — and never interacts with or bypasses them. Instead, it pauses cleanly, alerts you to complete verification manually, and sets the application status to `awaiting_human_verification` (`submission_mode: "paused_gate"`).
- **Manual-First with Optional Un-Gated Auto-Submit**: By default, HirePilot pre-fills fields, attaches tailored PDFs/documents, and highlights the Submit button with a green outline so you review and click Submit yourself. If you explicitly toggle **"Auto-Submit if Un-Gated (No CAPTCHA / 2FA / Missing Required Fields)"** ON, it clicks Submit *only* when zero security gates exist, zero visible required fields are empty, and the AI Quality Audit did not fail.
- **AI Quality Audit Transparency**: Displays `quality_score` and `quality_passed` status from HirePilot's AI CV Quality Self-Auditor directly on the selected application card.
- **Local-Only Communication**: Communicates exclusively with your configurable local HirePilot backend (default `http://127.0.0.1:8000`).

---

## Installation (Load Unpacked)

1. Start your local HirePilot backend (`./start.sh` or `uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`).
2. Open your Chromium-based browser and navigate to:
   - Chrome: `chrome://extensions`
   - Edge: `edge://extensions`
   - Brave: `brave://extensions`
3. Toggle **Developer mode** ON (top right).
4. Click **Load unpacked** and select this `extension/` folder.
5. Pin **HirePilot Local AI Copilot** to your toolbar for 1-click access.

---

## How to Use

### 1. Clip a Job (or Clip + Tailor with Local AI)
1. Open any job posting in your browser — supported sites include **LinkedIn**, **Indeed**, **Greenhouse**, **Lever**, **Ashby**, **Workday**, and generic company career pages (with JSON-LD `JobPosting` and semantic HTML support).
2. Click the **HirePilot** toolbar icon.
3. Click **Clip Job from This Tab** to save it to HirePilot, or **Clip + Tailor CV & Intro Letter with Local AI** to immediately generate a tailored CV PDF, tailored Letter of Introduction PDF, screening answers, and vault attachment matches.

### 2. Autofill Form & Attach Tailored Documents
1. Open the job's application page in your browser.
2. In the HirePilot popup, select your `"ready_to_apply"` application from the dropdown (you can also preview/download the **Tailored CV PDF** and **Intro Letter PDF** right from the card).
3. Click **Autofill Current Application Page**.
   - Standard candidate fields (name, email, phone, location, LinkedIn, GitHub, portfolio, cover letter/summary) and matched screening questions are pre-filled using React/Workday/Greenhouse/Lever/Ashby-compatible `input` & `change` events.
   - Base64-decoded **Tailored CV PDF**, **Tailored Letter of Introduction PDF**, and matched **Vault Attachments** are attached into the page's `<input type="file">` fields via `DataTransfer`.
   - If a CAPTCHA or verification check is present, HirePilot pauses cleanly and reminds you to complete it manually.
4. Review every pre-filled field, complete any verification check, and click the highlighted **Submit** button yourself.
5. Click **Mark as Applied** in the popup to update your HirePilot pipeline (`PATCH /api/applications/{id}`).

---

## Files

- `manifest.json` — Manifest V3 descriptor (`permissions`: `activeTab`, `scripting`, `storage`; `host_permissions`: local backend only)
- `background.js` — Service worker for backend URL configuration and on-demand `content.js` injection
- `content.js` — Active-tab job reader, framework-safe autofill + `DataTransfer` PDF attachment, passive verification detector, and review toast
- `popup.html` / `popup.css` / `popup.js` — Extension popup UI
- `icons/icon16.png`, `icons/icon48.png`, `icons/icon128.png` — Extension icons
