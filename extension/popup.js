/**
 * HirePilot Local AI — Popup Controller
 *
 * Strictly user-initiated Human-in-the-Loop Copilot UI:
 * - Checks local backend health (/api/health) & local AI engine status (/api/ai/status).
 * - Clips the visible job posting from the active tab (/api/jobs/clip) with optional
 *   1-click Local AI CV + Letter of Introduction tailoring (/api/ai/tailor/{job_id}).
 * - Lists "ready_to_apply" applications (/api/applications) with match score badges
 *   and quick PDF download links.
 * - Pre-fills candidate inputs & attaches tailored PDFs/vault docs on the active tab
 *   via /api/assist/prepare-autofill/{app_id}, pausing cleanly for human verification
 *   and manual Submit.
 * - Marks applications as applied via PATCH /api/applications/{id}.
 */

const DEFAULT_BACKEND_URL = "http://127.0.0.1:8000";

const state = {
  backendUrl: DEFAULT_BACKEND_URL,
  backendOnline: false,
  aiRouterLoaded: false,
  activeTab: null,
  allApplications: [],
  filteredApplications: [],
  selectedAppId: null,
  autoSubmitIfUngated: false,
  busy: false,
};

const dom = {
  btnRefresh: document.getElementById("btn-refresh"),
  btnSettings: document.getElementById("btn-settings"),
  settingsPanel: document.getElementById("settings-panel"),
  inputBackendUrl: document.getElementById("input-backend-url"),
  btnSaveSettings: document.getElementById("btn-save-settings"),
  pillBackend: document.getElementById("pill-backend"),
  backendStatusText: document.getElementById("backend-status-text"),
  pillAi: document.getElementById("pill-ai"),
  aiStatusText: document.getElementById("ai-status-text"),
  captchaBanner: document.getElementById("captcha-banner"),
  captchaBannerText: document.getElementById("captcha-banner-text"),
  feedbackBanner: document.getElementById("feedback-banner"),
  feedbackText: document.getElementById("feedback-text"),
  activeTabHost: document.getElementById("active-tab-host"),
  activeTabTitle: document.getElementById("active-tab-title"),
  btnClipSearchPage: document.getElementById("btn-clip-search-page"),
  btnClipOnly: document.getElementById("btn-clip-only"),
  btnClipTailor: document.getElementById("btn-clip-tailor"),
  appsCountBadge: document.getElementById("apps-count-badge"),
  selectApplication: document.getElementById("select-application"),
  chkShowAllActive: document.getElementById("chk-show-all-active"),
  chkAutoSubmitUngated: document.getElementById("chk-auto-submit-ungated"),
  selectedAppCard: document.getElementById("selected-app-card"),
  detailTitle: document.getElementById("detail-title"),
  detailCompany: document.getElementById("detail-company"),
  detailScore: document.getElementById("detail-score"),
  detailStatus: document.getElementById("detail-status"),
  detailAts: document.getElementById("detail-ats"),
  detailAttachments: document.getElementById("detail-attachments"),
  detailQualityBadge: document.getElementById("detail-quality-badge"),
  detailQualityNote: document.getElementById("detail-quality-note"),
  linkCvPdf: document.getElementById("link-cv-pdf"),
  linkIntroPdf: document.getElementById("link-intro-pdf"),
  linkApplyUrl: document.getElementById("link-apply-url"),
  btnAutofill: document.getElementById("btn-autofill"),
  btnMarkApplied: document.getElementById("btn-mark-applied"),
};

/* -------------------------------------------------------------------------
 * Helpers
 * ------------------------------------------------------------------------- */
function normalizeUrl(raw) {
  const cleaned = (raw || DEFAULT_BACKEND_URL).trim().replace(/\/+$/, "");
  try {
    const u = new URL(cleaned);
    return `${u.protocol}//${u.host}`;
  } catch {
    return DEFAULT_BACKEND_URL;
  }
}

function resolveApiAssetUrl(pathOrUrl) {
  if (!pathOrUrl) return null;
  if (/^https?:\/\//i.test(pathOrUrl)) return pathOrUrl;
  const suffix = pathOrUrl.startsWith("/") ? pathOrUrl : `/${pathOrUrl}`;
  return `${state.backendUrl}${suffix}`;
}

function setPill(pillEl, textEl, statusClass, text) {
  pillEl.className = `status-pill ${statusClass}`;
  textEl.textContent = text;
}

function showFeedback(message, variant = "info") {
  dom.feedbackBanner.className = `banner banner-${variant}`;
  dom.feedbackText.textContent = message;
  dom.feedbackBanner.classList.remove("hidden");
}

function clearFeedback() {
  dom.feedbackBanner.classList.add("hidden");
}

function showCaptchaBanner(reasonText = "") {
  const suffix = reasonText ? ` (${reasonText})` : "";
  dom.captchaBannerText.textContent = `Fields & tailored documents pre-filled! Paused for human verification${suffix} — please complete the check / missing fields and review before clicking Submit.`;
  dom.captchaBanner.classList.remove("hidden");
}

function hideCaptchaBanner() {
  dom.captchaBanner.classList.add("hidden");
}

function setBusy(busy) {
  state.busy = busy;
  if (dom.btnClipSearchPage) {
    dom.btnClipSearchPage.disabled = busy || !state.backendOnline || !state.activeTab;
  }
  dom.btnClipOnly.disabled = busy || !state.backendOnline || !state.activeTab;
  dom.btnClipTailor.disabled = busy || !state.backendOnline || !state.activeTab;
  const hasApp = Boolean(getSelectedApplication());
  dom.btnAutofill.disabled = busy || !state.backendOnline || !hasApp || !state.activeTab;
  dom.btnMarkApplied.disabled = busy || !state.backendOnline || !hasApp;
  dom.selectApplication.disabled = busy || !state.backendOnline || state.filteredApplications.length === 0;
}

async function apiFetch(path, options = {}) {
  const url = `${state.backendUrl}${path}`;
  const controller = new AbortController();
  const timeoutMs = options.timeoutMs || 180000;
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const headers = { ...(options.headers || {}) };
    if (options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const response = await fetch(url, {
      method: options.method || "GET",
      headers,
      body: options.body,
      signal: controller.signal,
    });
    const text = await response.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = { detail: text };
    }
    if (!response.ok) {
      const detail =
        data?.detail || data?.message || `HTTP ${response.status} ${response.statusText}`;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

function sendBackgroundMessage(message) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage(message, (response) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      resolve(response);
    });
  });
}

async function runTabAction(payload) {
  if (!state.activeTab || typeof state.activeTab.id !== "number") {
    throw new Error("No active browser tab found.");
  }
  const resp = await sendBackgroundMessage({
    type: "TAB_ACTION",
    tabId: state.activeTab.id,
    payload,
  });
  if (!resp || !resp.ok) {
    throw new Error(resp?.error || "Could not communicate with the active tab.");
  }
  return resp;
}

/* -------------------------------------------------------------------------
 * Active Tab Info
 * ------------------------------------------------------------------------- */
async function loadActiveTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0] ? tabs[0] : null;
  state.activeTab = tab;

  if (!tab || !tab.url) {
    dom.activeTabHost.textContent = "No active tab";
    dom.activeTabTitle.textContent = "Open a job posting or application page to use HirePilot Copilot.";
    return;
  }

  try {
    const parsed = new URL(tab.url);
    dom.activeTabHost.textContent = parsed.hostname || parsed.protocol;
  } catch {
    dom.activeTabHost.textContent = "Active tab";
  }
  dom.activeTabTitle.textContent = tab.title || tab.url;
}

/* -------------------------------------------------------------------------
 * Backend Health & Local AI Status
 * ------------------------------------------------------------------------- */
async function checkBackendAndAiStatus() {
  setPill(dom.pillBackend, dom.backendStatusText, "status-pending", "Backend: Checking…");
  setPill(dom.pillAi, dom.aiStatusText, "status-pending", "Local AI: Checking…");

  try {
    const health = await apiFetch("/api/health", { timeoutMs: 5000 });
    state.backendOnline = health?.status === "ok";
    state.aiRouterLoaded = Boolean(health?.ai_router_loaded);

    if (state.backendOnline) {
      setPill(dom.pillBackend, dom.backendStatusText, "status-ok", "Backend: Connected");
    } else {
      setPill(dom.pillBackend, dom.backendStatusText, "status-err", "Backend: Unhealthy");
    }
  } catch {
    state.backendOnline = false;
    state.aiRouterLoaded = false;
    setPill(dom.pillBackend, dom.backendStatusText, "status-err", "Backend: Offline");
    setPill(dom.pillAi, dom.aiStatusText, "status-err", "Local AI: Offline");
    showFeedback(
      `Cannot reach HirePilot backend at ${state.backendUrl}. Start it via ./start.sh (or uvicorn backend.app.main:app).`,
      "error"
    );
    setBusy(false);
    return false;
  }

  try {
    const aiStatus = await apiFetch("/api/ai/status", { timeoutMs: 6000 });
    if (aiStatus?.connected) {
      const modelLabel = aiStatus.active_model || aiStatus.provider || "Ready";
      setPill(dom.pillAi, dom.aiStatusText, "status-ok", `AI: ${modelLabel}`);
    } else {
      setPill(dom.pillAi, dom.aiStatusText, "status-warn", "AI: Offline Fallback");
    }
  } catch {
    setPill(dom.pillAi, dom.aiStatusText, "status-warn", "AI: Unavailable");
  }

  return state.backendOnline;
}

/* -------------------------------------------------------------------------
 * Applications Dropdown & Detail View
 * ------------------------------------------------------------------------- */
function getSelectedApplication() {
  if (!state.selectedAppId) return null;
  return (
    state.filteredApplications.find((a) => String(a.id) === String(state.selectedAppId)) ||
    null
  );
}

function applyApplicationFilter() {
  const includeAllActive = dom.chkShowAllActive.checked;
  const readyApps = state.allApplications.filter((a) => a.status === "ready_to_apply");

  dom.appsCountBadge.textContent = `${readyApps.length} ready`;
  sendBackgroundMessage({ type: "SET_BADGE", count: readyApps.length }).catch(() => {});

  if (includeAllActive) {
    state.filteredApplications = state.allApplications.filter(
      (a) => a.status !== "applied" && a.status !== "rejected" && a.status !== "archived"
    );
  } else {
    state.filteredApplications = readyApps;
  }

  renderApplicationsDropdown();
}

function renderApplicationsDropdown() {
  const select = dom.selectApplication;
  select.innerHTML = "";

  if (state.filteredApplications.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = dom.chkShowAllActive.checked
      ? "No active tailored applications found."
      : 'No "ready_to_apply" applications yet — clip & tailor a job above!';
    select.appendChild(opt);
    state.selectedAppId = null;
    renderSelectedApplicationDetail();
    setBusy(state.busy);
    return;
  }

  for (const app of state.filteredApplications) {
    const opt = document.createElement("option");
    opt.value = String(app.id);
    const title = app.job?.title || `Job #${app.job_id}`;
    const company = app.job?.company || "Unknown Company";
    const score =
      typeof app.match_score === "number"
        ? Math.round(app.match_score)
        : typeof app.job?.match_score === "number"
          ? Math.round(app.job.match_score)
          : null;
    const scoreText = score !== null ? ` [${score}%]` : "";
    opt.textContent = `${title} @ ${company}${scoreText}`;
    select.appendChild(opt);
  }

  // Keep previous selection if still available, else select first
  const stillExists = state.filteredApplications.some(
    (a) => String(a.id) === String(state.selectedAppId)
  );
  if (!stillExists) {
    state.selectedAppId = String(state.filteredApplications[0].id);
  }
  select.value = String(state.selectedAppId);
  chrome.storage.local.set({ selectedAppId: state.selectedAppId });

  renderSelectedApplicationDetail();
  setBusy(state.busy);
}

function setAnchorLink(el, url) {
  if (url) {
    el.href = url;
    el.classList.remove("disabled");
  } else {
    el.href = "#";
    el.classList.add("disabled");
  }
}

function renderSelectedApplicationDetail() {
  const app = getSelectedApplication();
  if (!app) {
    dom.selectedAppCard.classList.add("hidden");
    return;
  }

  dom.selectedAppCard.classList.remove("hidden");
  dom.detailTitle.textContent = app.job?.title || `Job #${app.job_id}`;
  dom.detailCompany.textContent = [app.job?.company, app.job?.location]
    .filter(Boolean)
    .join(" • ");

  const rawScore =
    typeof app.match_score === "number"
      ? app.match_score
      : typeof app.job?.match_score === "number"
        ? app.job.match_score
        : null;

  if (rawScore !== null) {
    const rounded = Math.round(rawScore);
    dom.detailScore.textContent = `${rounded}% match`;
    dom.detailScore.className = `score-badge ${
      rounded >= 75 ? "score-high" : rounded >= 50 ? "score-mid" : "score-low"
    }`;
  } else {
    dom.detailScore.textContent = "Unscored";
    dom.detailScore.className = "score-badge score-low";
  }

  dom.detailStatus.textContent = (app.status || "ready_to_apply").replace(/_/g, " ");
  dom.detailAts.textContent = app.job?.ats_type || app.job?.source || "web";

  const attachedCount = Array.isArray(app.attached_document_ids_json)
    ? app.attached_document_ids_json.length
    : 0;
  dom.detailAttachments.textContent = `${attachedCount} vault doc${attachedCount === 1 ? "" : "s"}`;

  // AI Quality Audit Badge
  const qScore = typeof app.quality_score === "number" ? Math.round(app.quality_score) : null;
  const qPassed = app.quality_passed;
  const qAudit = app.quality_audit_json && typeof app.quality_audit_json === "object"
    ? app.quality_audit_json
    : null;
  const qIssues = Array.isArray(qAudit?.issues) ? qAudit.issues : [];

  if (qScore !== null && qPassed === true) {
    dom.detailQualityBadge.textContent = `AI Quality Audit: ${qScore}% Passed`;
    dom.detailQualityBadge.className = "quality-badge quality-pass";
    dom.detailQualityNote.classList.add("hidden");
    dom.detailQualityNote.textContent = "";
  } else if (qScore !== null && qPassed === false) {
    dom.detailQualityBadge.textContent = `AI Quality Audit: ${qScore}% Needs Review`;
    dom.detailQualityBadge.className = "quality-badge quality-warn";
    if (qIssues.length > 0) {
      dom.detailQualityNote.textContent = `Warning: ${String(qIssues[0])}${qIssues.length > 1 ? ` (+${qIssues.length - 1} more)` : ""}`;
      dom.detailQualityNote.classList.remove("hidden");
    } else {
      dom.detailQualityNote.textContent = "Review tailored CV & Intro Letter before submitting.";
      dom.detailQualityNote.classList.remove("hidden");
    }
  } else if (qScore !== null) {
    dom.detailQualityBadge.textContent = `AI Quality Audit: ${qScore}%`;
    dom.detailQualityBadge.className = "quality-badge quality-neutral";
    dom.detailQualityNote.classList.add("hidden");
    dom.detailQualityNote.textContent = "";
  } else if (qPassed === true) {
    dom.detailQualityBadge.textContent = "AI Quality Audit: Passed";
    dom.detailQualityBadge.className = "quality-badge quality-pass";
    dom.detailQualityNote.classList.add("hidden");
    dom.detailQualityNote.textContent = "";
  } else {
    dom.detailQualityBadge.textContent = "AI Quality Audit: Not audited";
    dom.detailQualityBadge.className = "quality-badge quality-neutral";
    dom.detailQualityNote.classList.add("hidden");
    dom.detailQualityNote.textContent = "";
  }

  const cvUrl = resolveApiAssetUrl(app.download_urls?.cv_pdf);
  const introUrl = resolveApiAssetUrl(app.download_urls?.intro_letter_pdf);
  const applyUrl = app.job?.apply_url || app.job?.url || null;

  setAnchorLink(dom.linkCvPdf, cvUrl);
  setAnchorLink(dom.linkIntroPdf, introUrl);
  setAnchorLink(dom.linkApplyUrl, applyUrl);
}

async function loadApplications(preferredAppId = null) {
  if (!state.backendOnline) return;
  try {
    const resp = await apiFetch("/api/applications", { timeoutMs: 10000 });
    const list = Array.isArray(resp)
      ? resp
      : Array.isArray(resp?.applications)
        ? resp.applications
        : [];
    state.allApplications = list;
    if (preferredAppId) {
      state.selectedAppId = String(preferredAppId);
    }
    applyApplicationFilter();
  } catch (err) {
    showFeedback(
      `Failed to load applications: ${err instanceof Error ? err.message : String(err)}`,
      "error"
    );
  }
}

/* -------------------------------------------------------------------------
 * User-Initiated Copilot Actions
 * ------------------------------------------------------------------------- */
async function handleClipJob({ tailorAfterClip }) {
  clearFeedback();
  hideCaptchaBanner();
  setBusy(true);

  try {
    showFeedback("Reading job details from the active tab…", "info");
    const clipRes = await runTabAction({ type: "CLIP_CURRENT_JOB" });
    const jobPayload = clipRes.job;

    showFeedback(`Saving "${jobPayload.title}" to HirePilot…`, "info");
    const savedJob = await apiFetch("/api/jobs/clip", {
      method: "POST",
      body: JSON.stringify(jobPayload),
      timeoutMs: 15000,
    });

    if (!tailorAfterClip) {
      showFeedback(
        `Clipped "${savedJob.title || jobPayload.title}" at ${savedJob.company || jobPayload.company} (Job #${savedJob.id}).`,
        "success"
      );
      return;
    }

    showFeedback(
      `Job #${savedJob.id} clipped! Tailoring CV & Letter of Introduction with Local AI…`,
      "info"
    );
    const tailorResp = await apiFetch(`/api/ai/tailor/${savedJob.id}`, {
      method: "POST",
      timeoutMs: 240000,
    });

    const newApp = tailorResp?.application || tailorResp;
    const modelNote = tailorResp?.ai_used
      ? `via ${tailorResp.model_used || "Local AI"}`
      : "(offline template fallback)";

    await loadApplications(newApp?.id || null);
    showFeedback(
      `Tailored CV & Intro Letter ready ${modelNote}! Match: ${Math.round(
        newApp?.match_score ?? 0
      )}%.`,
      "success"
    );
  } catch (err) {
    showFeedback(
      err instanceof Error ? err.message : String(err),
      "error"
    );
  } finally {
    setBusy(false);
  }
}

async function handleAutofill() {
  const app = getSelectedApplication();
  if (!app) {
    showFeedback("Select a tailored application first.", "warning");
    return;
  }

  clearFeedback();
  hideCaptchaBanner();
  setBusy(true);

  try {
    showFeedback("Fetching tailored fields & PDF documents from local backend…", "info");
    const autofillPayload = await apiFetch(`/api/assist/prepare-autofill/${app.id}`, {
      method: "POST",
      timeoutMs: 30000,
    });

    showFeedback("Pre-filling application form & attaching tailored documents…", "info");
    const result = await runTabAction({
      type: "AUTOFILL_APPLICATION",
      payload: autofillPayload,
      options: {
        autoSubmitIfUngated: state.autoSubmitIfUngated,
        qualityPassed: app.quality_passed,
      },
    });

    const fileNames = (result.attachedFiles || []).map((f) => f.filename).join(", ");
    const filesSummary = fileNames ? ` Attached: ${fileNames}.` : "";

    if (result.pausedForGate) {
      const reason =
        result.pauseReason ||
        [
          ...(result.gateTypes || result.captchaTypes || []),
          ...(result.missingRequiredFields?.length
            ? [`${result.missingRequiredFields.length} empty required field(s)`]
            : []),
        ].join(" + ");

      showCaptchaBanner(reason);
      try {
        await apiFetch(`/api/applications/${app.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            status: "awaiting_human_verification",
            submission_mode: "paused_gate",
          }),
          timeoutMs: 10000,
        });
        await loadApplications(app.id);
      } catch {
        // Keep warning visible even if status sync fails
      }
      showFeedback(
        `Pre-filled ${result.filledCount} field(s) & attached ${result.attachedCount} file(s).${filesSummary} Status set to awaiting_human_verification (paused_gate).`,
        "info"
      );
    } else if (result.autoSubmitted) {
      try {
        await apiFetch(`/api/applications/${app.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            status: "applied",
            submission_mode: "auto_submitted",
          }),
          timeoutMs: 10000,
        });
      } catch {
        // Non-fatal if status update fails after submission
      }
      showFeedback(
        `Auto-submitted cleanly (un-gated)! Pre-filled ${result.filledCount} field(s) & attached ${result.attachedCount} file(s).${filesSummary} Marked as Applied.`,
        "success"
      );
      await loadApplications();
    } else if (result.blockedByQuality) {
      showFeedback(
        `Pre-filled ${result.filledCount} field(s) & attached ${result.attachedCount} file(s).${filesSummary} Auto-submit skipped because AI Quality Audit did not pass — please review and submit manually.`,
        "warning"
      );
    } else {
      showFeedback(
        `Pre-filled ${result.filledCount} field(s) & attached ${result.attachedCount} file(s).${filesSummary} Review the highlighted Submit button and submit manually.`,
        "success"
      );
    }
  } catch (err) {
    showFeedback(
      `Autofill failed: ${err instanceof Error ? err.message : String(err)}`,
      "error"
    );
  } finally {
    setBusy(false);
  }
}

async function handleMarkApplied() {
  const app = getSelectedApplication();
  if (!app) return;

  clearFeedback();
  setBusy(true);

  try {
    await apiFetch(`/api/applications/${app.id}`, {
      method: "PATCH",
      body: JSON.stringify({
        status: "applied",
        submission_mode: "assisted_manual",
      }),
      timeoutMs: 10000,
    });

    showFeedback(
      `Marked "${app.job?.title || `Application #${app.id}`}" as Applied!`,
      "success"
    );
    await loadApplications();
  } catch (err) {
    showFeedback(
      `Could not update status: ${err instanceof Error ? err.message : String(err)}`,
      "error"
    );
  } finally {
    setBusy(false);
  }
}

/* -------------------------------------------------------------------------
 * Initialization & Event Wiring
 * ------------------------------------------------------------------------- */
async function init() {
  const config = await sendBackgroundMessage({ type: "GET_CONFIG" }).catch(() => ({
    backendUrl: DEFAULT_BACKEND_URL,
    selectedAppId: null,
    autoSubmitIfUngated: false,
  }));

  state.backendUrl = normalizeUrl(config?.backendUrl || DEFAULT_BACKEND_URL);
  state.selectedAppId = config?.selectedAppId || null;
  state.autoSubmitIfUngated = Boolean(config?.autoSubmitIfUngated);
  dom.inputBackendUrl.value = state.backendUrl;
  dom.chkAutoSubmitUngated.checked = state.autoSubmitIfUngated;

  await loadActiveTab();
  const online = await checkBackendAndAiStatus();
  if (online) {
    await loadApplications(state.selectedAppId);
  }
  setBusy(false);
}

dom.btnSettings.addEventListener("click", () => {
  dom.settingsPanel.classList.toggle("hidden");
});

dom.btnSaveSettings.addEventListener("click", async () => {
  const nextUrl = normalizeUrl(dom.inputBackendUrl.value);
  dom.inputBackendUrl.value = nextUrl;
  state.backendUrl = nextUrl;
  await sendBackgroundMessage({ type: "SET_CONFIG", backendUrl: nextUrl }).catch(() => {});
  clearFeedback();
  const online = await checkBackendAndAiStatus();
  if (online) {
    await loadApplications();
    showFeedback(`Connected to ${nextUrl}`, "success");
  }
  setBusy(false);
});

dom.btnRefresh.addEventListener("click", async () => {
  clearFeedback();
  hideCaptchaBanner();
  await loadActiveTab();
  const online = await checkBackendAndAiStatus();
  if (online) {
    await loadApplications(state.selectedAppId);
  }
  setBusy(false);
});

dom.selectApplication.addEventListener("change", () => {
  state.selectedAppId = dom.selectApplication.value || null;
  chrome.storage.local.set({ selectedAppId: state.selectedAppId });
  renderSelectedApplicationDetail();
  setBusy(state.busy);
});

dom.chkShowAllActive.addEventListener("change", () => {
  applyApplicationFilter();
});

dom.chkAutoSubmitUngated.addEventListener("change", () => {
  state.autoSubmitIfUngated = Boolean(dom.chkAutoSubmitUngated.checked);
  sendBackgroundMessage({
    type: "SET_CONFIG",
    autoSubmitIfUngated: state.autoSubmitIfUngated,
  }).catch(() => {});
  chrome.storage.local.set({ autoSubmitIfUngated: state.autoSubmitIfUngated });
});

async function handleBulkClipSearchPage() {
  clearFeedback();
  hideCaptchaBanner();
  setBusy(true);

  try {
    showFeedback("Scanning visible job listings on this search results page…", "info");
    const res = await runTabAction({ type: "CLIP_SEARCH_RESULTS_PAGE" });
    const jobsList = Array.isArray(res.jobs) ? res.jobs : [];
    if (jobsList.length === 0) {
      showFeedback("No job listings found on this page.", "warning");
      return;
    }

    showFeedback(`Importing ${jobsList.length} listings into HirePilot…`, "info");
    const saved = await apiFetch("/api/jobs/clip-batch", {
      method: "POST",
      body: JSON.stringify({ jobs: jobsList }),
      timeoutMs: 30000,
    });

    showFeedback(
      `Imported ${saved.imported_count} listings (${saved.new_count} new, ${saved.updated_count} updated) into HirePilot Job Discovery!`,
      "success"
    );
  } catch (err) {
    showFeedback(err instanceof Error ? err.message : String(err), "error");
  } finally {
    setBusy(false);
  }
}

if (dom.btnClipSearchPage) {
  dom.btnClipSearchPage.addEventListener("click", handleBulkClipSearchPage);
}
dom.btnClipOnly.addEventListener("click", () => handleClipJob({ tailorAfterClip: false }));
dom.btnClipTailor.addEventListener("click", () => handleClipJob({ tailorAfterClip: true }));
dom.btnAutofill.addEventListener("click", handleAutofill);
dom.btnMarkApplied.addEventListener("click", handleMarkApplied);

init();
