/**
 * HirePilot Local AI — Manifest V3 Background Service Worker
 *
 * Strictly user-initiated helper:
 * - Persists local backend URL configuration (default: http://127.0.0.1:8000).
 * - Injects content.js on demand into the active tab ONLY when the user clicks
 *   a copilot action in the popup.
 * - Performs zero background scraping, zero scheduled crawling, and zero
 *   anti-bot/CAPTCHA interaction.
 */

const DEFAULT_BACKEND_URL = "http://127.0.0.1:8000";

function normalizeBackendUrl(rawUrl) {
  const trimmed = (rawUrl || DEFAULT_BACKEND_URL).trim().replace(/\/+$/, "");
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return DEFAULT_BACKEND_URL;
    }
    return `${parsed.protocol}//${parsed.host}`;
  } catch {
    return DEFAULT_BACKEND_URL;
  }
}

function isRestrictedTabUrl(url) {
  if (!url) return true;
  const blockedPrefixes = [
    "chrome://",
    "chrome-extension://",
    "edge://",
    "brave://",
    "about:",
    "view-source:",
    "devtools://",
    "https://chrome.google.com/webstore",
    "https://chromewebstore.google.com",
  ];
  return blockedPrefixes.some((prefix) => url.startsWith(prefix));
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.get(["backendUrl", "autoSubmitIfUngated"], (stored) => {
    const updates = {};
    if (!stored || !stored.backendUrl) {
      updates.backendUrl = DEFAULT_BACKEND_URL;
    }
    if (!stored || typeof stored.autoSubmitIfUngated !== "boolean") {
      updates.autoSubmitIfUngated = false;
    }
    if (Object.keys(updates).length > 0) {
      chrome.storage.local.set(updates);
    }
  });
});

async function ensureContentScriptInjected(tabId) {
  const tab = await chrome.tabs.get(tabId);
  if (!tab || isRestrictedTabUrl(tab.url || "")) {
    throw new Error(
      "Cannot run HirePilot Copilot on browser internal or Web Store pages. Open a job posting or application tab first."
    );
  }

  await chrome.scripting.executeScript({
    target: { tabId },
    files: ["content.js"],
  });
}

async function sendToActiveTab(tabId, message) {
  await ensureContentScriptInjected(tabId);
  return chrome.tabs.sendMessage(tabId, message);
}

chrome.runtime.onMessage.addListener((request, _sender, sendResponse) => {
  if (!request || typeof request !== "object") {
    return false;
  }

  if (request.type === "GET_CONFIG") {
    chrome.storage.local.get(
      ["backendUrl", "selectedAppId", "autoSubmitIfUngated"],
      (stored) => {
        sendResponse({
          ok: true,
          backendUrl: normalizeBackendUrl(stored?.backendUrl),
          selectedAppId: stored?.selectedAppId || null,
          autoSubmitIfUngated: Boolean(stored?.autoSubmitIfUngated),
        });
      }
    );
    return true;
  }

  if (request.type === "SET_CONFIG") {
    const updates = {};
    if (request.backendUrl !== undefined) {
      updates.backendUrl = normalizeBackendUrl(request.backendUrl);
    }
    if (typeof request.autoSubmitIfUngated === "boolean") {
      updates.autoSubmitIfUngated = request.autoSubmitIfUngated;
    }
    chrome.storage.local.set(updates, () => {
      sendResponse({ ok: true, ...updates });
    });
    return true;
  }

  if (request.type === "TAB_ACTION") {
    (async () => {
      try {
        const tabId = request.tabId;
        if (typeof tabId !== "number") {
          throw new Error("No active tab selected.");
        }
        const result = await sendToActiveTab(tabId, request.payload);
        sendResponse(result || { ok: false, error: "Empty response from tab." });
      } catch (err) {
        sendResponse({
          ok: false,
          error: err instanceof Error ? err.message : String(err),
        });
      }
    })();
    return true;
  }

  if (request.type === "SET_BADGE") {
    const count = Number(request.count) || 0;
    chrome.action.setBadgeText({ text: count > 0 ? String(count) : "" });
    chrome.action.setBadgeBackgroundColor({ color: "#4f46e5" });
    sendResponse({ ok: true });
    return false;
  }

  return false;
});
