/**
 * HirePilot Local AI — User-Initiated Content Script
 *
 * Strictly Compliant Human-in-the-Loop Browser Copilot:
 * 1. Reads the currently visible job posting on the active tab ONLY when the
 *    user clicks "Clip Job" or "Clip + Tailor" in the popup.
 * 2. Pre-fills candidate form fields and attaches tailored PDFs/documents via
 *    DataTransfer ONLY when the user clicks "Autofill" in the popup.
 * 3. Passively detects CAPTCHAs, 2FA/OTP verification inputs, login password
 *    walls, and empty required fields — NEVER interacts with or bypasses gates.
 * 4. By default highlights the Submit button for manual review; if the user
 *    explicitly enables "Auto-Submit if Un-Gated", clicks Submit ONLY when
 *    zero security gates exist, zero visible required fields are empty, and
 *    AI Quality Audit did not fail.
 */

(() => {
  if (window.__HIREPILOT_COPILOT_LOADED__) {
    return;
  }
  window.__HIREPILOT_COPILOT_LOADED__ = true;

  const CAPTCHA_SELECTORS = [
    'iframe[src*="recaptcha" i]',
    'iframe[src*="hcaptcha" i]',
    'iframe[src*="turnstile" i]',
    'iframe[src*="challenges.cloudflare.com" i]',
    ".cf-turnstile",
    ".g-recaptcha",
    ".h-captcha",
    '[id*="captcha" i]',
    '[class*="captcha" i]',
    '[data-sitekey][class*="turnstile" i]',
    '[data-sitekey][class*="recaptcha" i]',
    '[data-sitekey][class*="hcaptcha" i]',
  ];

  const OTP_SELECTORS = [
    'input[autocomplete="one-time-code"]',
    'input[name*="otp" i]',
    'input[id*="otp" i]',
    'input[name*="verification" i]',
    'input[id*="verification" i]',
    'input[placeholder*="verification code" i]',
    'input[placeholder*="one-time" i]',
    'input[aria-label*="verification code" i]',
    'input[aria-label*="one-time" i]',
  ];

  const LOGIN_PASSWORD_SELECTORS = ['input[type="password"]'];

  function cleanText(str) {
    if (!str) return "";
    return String(str)
      .replace(/\u00a0/g, " ")
      .replace(/[ \t]+/g, " ")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  function firstText(selectors, root = document) {
    for (const sel of selectors) {
      try {
        const el = root.querySelector(sel);
        if (el) {
          const text = cleanText(el.innerText || el.textContent || "");
          if (text) return text;
        }
      } catch {
        // Ignore invalid selector in older engines
      }
    }
    return "";
  }

  function metaContent(names) {
    for (const name of names) {
      const el =
        document.querySelector(`meta[property="${name}"]`) ||
        document.querySelector(`meta[name="${name}"]`);
      if (el && el.getAttribute("content")) {
        const val = cleanText(el.getAttribute("content"));
        if (val) return val;
      }
    }
    return "";
  }

  function parseJsonLdJobPosting() {
    const scripts = document.querySelectorAll('script[type="application/ld+json"]');
    for (const script of scripts) {
      try {
        const raw = script.textContent || "";
        if (!raw.trim()) continue;
        const parsed = JSON.parse(raw);
        const candidates = [];
        if (Array.isArray(parsed)) {
          candidates.push(...parsed);
        } else if (parsed && typeof parsed === "object") {
          candidates.push(parsed);
          if (Array.isArray(parsed["@graph"])) {
            candidates.push(...parsed["@graph"]);
          }
        }
        for (const item of candidates) {
          if (!item || typeof item !== "object") continue;
          const t = item["@type"];
          const isJob =
            t === "JobPosting" ||
            (Array.isArray(t) && t.includes("JobPosting"));
          if (!isJob) continue;

          const title = cleanText(item.title || item.name || "");
          const company = cleanText(
            item.hiringOrganization?.name ||
              (typeof item.hiringOrganization === "string"
                ? item.hiringOrganization
                : "")
          );

          let location = "";
          if (item.jobLocationType === "TELECOMMUTE") {
            location = "Remote";
          }
          const loc = Array.isArray(item.jobLocation)
            ? item.jobLocation[0]
            : item.jobLocation;
          if (loc && loc.address) {
            const addr = loc.address;
            const parts = [
              addr.addressLocality,
              addr.addressRegion,
              addr.addressCountry,
            ].filter(Boolean);
            if (parts.length > 0) {
              const joined = parts.join(", ");
              location = location ? `${location} (${joined})` : joined;
            }
          }

          let description = "";
          if (item.description) {
            const tmp = document.createElement("div");
            tmp.innerHTML = String(item.description);
            description = cleanText(tmp.innerText || tmp.textContent || "");
          }

          return {
            title,
            company,
            location,
            description,
            employmentType: Array.isArray(item.employmentType)
              ? item.employmentType.join(" ")
              : String(item.employmentType || ""),
          };
        }
      } catch {
        // Malformed JSON-LD on host page — ignore gracefully
      }
    }
    return null;
  }

  function detectSourceAndSite(hostname, href) {
    const h = hostname.toLowerCase();
    const u = href.toLowerCase();
    if (h.includes("linkedin.com")) return "linkedin_clip";
    if (h.includes("indeed.com")) return "indeed_clip";
    if (h.includes("greenhouse.io") || u.includes("gh_jid=")) return "greenhouse_clip";
    if (h.includes("lever.co")) return "lever_clip";
    if (h.includes("ashbyhq.com")) return "ashby_clip";
    if (h.includes("myworkdayjobs.com") || h.includes("myworkdaysite.com")) return "workday_clip";
    return "browser_clip";
  }

  function inferWorkMode(text) {
    const lower = (text || "").toLowerCase();
    if (/\b(remote|work from home|wfh|telecommute|distributed)\b/.test(lower)) {
      if (/\bhybrid\b/.test(lower)) return "hybrid";
      return "remote";
    }
    if (/\bhybrid\b/.test(lower)) return "hybrid";
    if (/\b(on-?site|in-?office|in person)\b/.test(lower)) return "onsite";
    return "onsite";
  }

  function inferEmploymentType(text) {
    const lower = (text || "").toLowerCase();
    if (/\b(intern|internship|co-?op)\b/.test(lower)) return "internship";
    if (/\b(contract|contractor|freelance|temporary|temp)\b/.test(lower)) return "contract";
    if (/\b(part-?time)\b/.test(lower)) return "part-time";
    return "full-time";
  }

  function guessCompanyFromHostname(hostname, pathname) {
    const h = hostname.toLowerCase();
    const segments = pathname.split("/").filter(Boolean);
    if (h.includes("greenhouse.io") || h.includes("lever.co") || h.includes("ashbyhq.com")) {
      if (segments[0] && segments[0] !== "jobs" && segments[0] !== "embed") {
        return segments[0]
          .replace(/[-_]+/g, " ")
          .replace(/\b\w/g, (c) => c.toUpperCase());
      }
    }
    if (h.includes("myworkdayjobs.com")) {
      const sub = h.split(".")[0];
      if (sub && !/^wd\d+$/.test(sub)) {
        return sub.replace(/[-_]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
      }
    }
    const cleanHost = h.replace(/^(www|jobs|careers|apply|boards)\./, "");
    const base = cleanHost.split(".")[0] || "";
    return base ? base.charAt(0).toUpperCase() + base.slice(1) : "Unknown Company";
  }

  function extractCurrentJob() {
    const url = window.location.href;
    const hostname = window.location.hostname;
    const pathname = window.location.pathname;
    const source = detectSourceAndSite(hostname, url);
    const jsonLd = parseJsonLdJobPosting();

    let title = "";
    let company = "";
    let location = "";
    let description = "";
    let applyUrl = url;

    if (source === "linkedin_clip") {
      title = firstText([
        ".job-details-jobs-unified-top-card__job-title h1",
        ".job-details-jobs-unified-top-card__job-title",
        ".jobs-unified-top-card__job-title",
        ".top-card-layout__title",
        "h1.t-24",
        "h1",
      ]);
      company = firstText([
        ".job-details-jobs-unified-top-card__company-name a",
        ".job-details-jobs-unified-top-card__company-name",
        ".jobs-unified-top-card__company-name a",
        ".jobs-unified-top-card__company-name",
        ".topcard__org-name-link",
      ]);
      location = firstText([
        ".job-details-jobs-unified-top-card__primary-description-container .tvm__text",
        ".jobs-unified-top-card__bullet",
        ".topcard__flavor--bullet",
      ]);
      description = firstText([
        "#job-details",
        ".jobs-description__content",
        ".jobs-description-content__text",
        ".show-more-less-html__markup",
      ]);
    } else if (source === "indeed_clip") {
      title = firstText([
        'h1[data-testid="jobsearch-JobInfoHeader-title"]',
        ".jobsearch-JobInfoHeader-title",
        "h1",
      ]);
      company = firstText([
        '[data-testid="inlineHeader-companyName"] a',
        '[data-testid="inlineHeader-companyName"]',
        ".jobsearch-InlineCompanyRating-companyHeader",
      ]);
      location = firstText([
        '[data-testid="inlineHeader-companyLocation"]',
        '[data-testid="job-location"]',
        ".jobsearch-JobInfoHeader-subtitle > div:nth-child(2)",
      ]);
      description = firstText([
        "#jobDescriptionText",
        ".jobsearch-jobDescriptionText",
      ]);
      const applyBtn = document.querySelector(
        '#applyButtonLinkContainer a[href], a[href*="applystart"]'
      );
      if (applyBtn && applyBtn.href) {
        applyUrl = applyBtn.href;
      }
    } else if (source === "greenhouse_clip") {
      title = firstText(["h1.app-title", "h1.section-header", ".job__title h1", "h1"]);
      company = firstText([".company-name"]).replace(/^at\s+/i, "");
      location = firstText([".location", ".job__location"]);
      description = firstText(["#content", ".job__description", ".content"]);
    } else if (source === "lever_clip") {
      title = firstText([".posting-headline h2", "h1"]);
      location = firstText([
        ".posting-categories .location",
        ".posting-categories .sort-by-time",
      ]);
      description = firstText([
        ".section-wrapper.page-full-width .content",
        ".posting-page .content",
        "main",
      ]);
      const applyLink = document.querySelector('a.postings-btn[href*="/apply"]');
      if (applyLink && applyLink.href) {
        applyUrl = applyLink.href;
      }
    } else if (source === "ashby_clip") {
      title = firstText(["h1.ashby-job-posting-heading", "h1"]);
      location = firstText([
        ".ashby-job-posting-brief-list",
        '[class*="location" i]',
      ]);
      description = firstText([
        ".ashby-job-posting-brief-description",
        '[class*="job-posting" i]',
        "main",
      ]);
    } else if (source === "workday_clip") {
      title = firstText(['h2[data-automation-id="jobPostingHeader"]', "h1"]);
      location = firstText([
        '[data-automation-id="locations"] dd',
        '[data-automation-id="locations"]',
      ]);
      description = firstText([
        '[data-automation-id="jobPostingDescription"]',
        "main",
      ]);
    }

    // Merge JSON-LD and generic fallbacks for missing fields
    if (!title && jsonLd?.title) title = jsonLd.title;
    if (!company && jsonLd?.company) company = jsonLd.company;
    if (!location && jsonLd?.location) location = jsonLd.location;
    if (!description && jsonLd?.description) description = jsonLd.description;

    if (!title) {
      title =
        firstText(["h1", '[class*="job-title" i]', '[class*="jobTitle" i]']) ||
        metaContent(["og:title"]) ||
        cleanText(document.title.split(/[|\-–—]/)[0] || document.title);
    }

    if (!company) {
      company =
        metaContent(["og:site_name"]) ||
        guessCompanyFromHostname(hostname, pathname);
    }

    if (!location) {
      location =
        firstText([
          '[data-testid*="location" i]',
          '[class*="location" i]',
        ]) || "Not specified";
    }

    if (!description) {
      description =
        firstText([
          '[id*="job-description" i]',
          '[class*="job-description" i]',
          '[class*="jobDescription" i]',
          "main",
          "article",
        ]) || cleanText(document.body?.innerText || "");
    }

    // Strip excessive length while preserving key requirements
    if (description.length > 25000) {
      description = description.slice(0, 25000);
    }

    // Clean LinkedIn title suffixes if any
    title = title.replace(/\s*\|\s*LinkedIn.*$/i, "").trim();
    if (location.length > 140) {
      location = location.slice(0, 140).trim();
    }

    const combinedHints = `${title} ${location} ${jsonLd?.employmentType || ""} ${description.slice(0, 1500)}`;

    return {
      title: title || "Untitled Role",
      company: company || "Unknown Company",
      location: location || "Not specified",
      url,
      apply_url: applyUrl || url,
      description_text: description || `${title} at ${company}`,
      source,
      work_mode: inferWorkMode(`${location} ${description.slice(0, 1200)}`),
      employment_type: inferEmploymentType(combinedHints),
    };
  }

  function extractSearchResultsJobs() {
    const hostname = window.location.hostname.toLowerCase();
    const origin = window.location.origin;
    const jobs = [];
    const seenUrls = new Set();

    function pushJob(raw) {
      const title = cleanText(raw.title || "").split("\n")[0].trim();
      let href = (raw.url || "").trim();
      if (!title || !href) return;
      try {
        href = new URL(href, origin).href.split("?trk=")[0];
      } catch {
        return;
      }
      if (seenUrls.has(href)) return;
      seenUrls.add(href);
      const company = cleanText(raw.company || "Unknown Company") || "Unknown Company";
      const location = cleanText(raw.location || "Montréal, QC, Canada") || "Montréal, QC, Canada";
      const snippet = cleanText(raw.snippet || "").slice(0, 800);
      const salaryText = cleanText(raw.salary || "");
      jobs.push({
        external_id: raw.external_id || href,
        title,
        company,
        location,
        url: href,
        apply_url: href,
        description_text: [snippet, salaryText].filter(Boolean).join("\n") || `${title} at ${company} (${location})`,
        salary_text: salaryText || undefined,
        source: raw.source || "browser_clip",
        work_mode: inferWorkMode(`${location} ${snippet}`),
        employment_type: inferEmploymentType(`${title} ${salaryText} ${snippet}`),
      });
    }

    if (hostname.includes("linkedin.com")) {
      // 1. LinkedIn 2026 SDUI LazyColumn job cards
      const sduiCards = document.querySelectorAll('[componentkey^="job-card-component-ref-"]');
      for (const card of sduiCards) {
        const ck = card.getAttribute("componentkey") || "";
        const jobId = ck.replace("job-card-component-ref-", "").trim();
        if (!jobId) continue;
        const lines = (card.innerText || "")
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean);
        if (lines.length < 2) continue;
        let idx = 0;
        if (
          lines.length >= 3 &&
          (lines[0].startsWith("Selected,") ||
            lines[0].includes("(Verified job)") ||
            (lines[1].length >= 4 && lines[0].includes(lines[1])))
        ) {
          idx = 1;
        }
        const title = (lines[idx] || "").replace(/\s*\(Verified job\)\s*$/i, "").trim();
        const company = (lines[idx + 1] || "").trim();
        const location = (lines[idx + 2] || "").trim();
        const salLine =
          lines.slice(idx + 3).find((l) => /(\$|CA\$|CAD|USD|€|£|\d+\s*[kK]\b|\/yr|\/hr)/i.test(l)) || "";
        pushJob({
          external_id: `li:${jobId}`,
          source: "linkedin",
          title,
          company,
          location,
          salary: salLine,
          snippet: lines.slice(idx).join(" · "),
          url: `https://www.linkedin.com/jobs/view/${jobId}/`,
        });
      }

      // 2. Legacy LinkedIn job cards
      const cards = document.querySelectorAll(
        "li[data-occludable-job-id], div.job-card-container, div.base-search-card, li.jobs-search-results__list-item"
      );
      for (const card of cards) {
        const jobId =
          card.getAttribute("data-occludable-job-id") ||
          card.getAttribute("data-job-id") ||
          card.getAttribute("data-entity-urn") ||
          "";
        const linkEl = card.querySelector(
          'a.job-card-container__link, a.job-card-list__title--link, a.base-card__full-link, a[href*="/jobs/view/"]'
        );
        const titleEl = card.querySelector(
          '.job-card-list__title, .base-search-card__title, a.job-card-container__link strong, a[href*="/jobs/view/"]'
        );
        const compEl = card.querySelector(
          ".artdeco-entity-lockup__subtitle, .job-card-container__primary-description, .base-search-card__subtitle"
        );
        const locEl = card.querySelector(
          ".job-card-container__metadata-item, .artdeco-entity-lockup__caption, .job-search-card__location"
        );
        const salEl = card.querySelector(
          ".job-card-container__salary-info, .artdeco-entity-lockup__metadata"
        );
        pushJob({
          external_id: jobId ? `li:${jobId}` : "",
          source: "linkedin",
          title: titleEl ? titleEl.innerText || titleEl.textContent : "",
          company: compEl ? compEl.innerText || compEl.textContent : "",
          location: locEl ? locEl.innerText || locEl.textContent : "",
          salary: salEl ? salEl.innerText || salEl.textContent : "",
          snippet: card.innerText || "",
          url: linkEl ? linkEl.getAttribute("href") : "",
        });
      }
    } else if (hostname.includes("indeed.com")) {
      const cards = document.querySelectorAll("div.job_seen_beacon, td.resultContent, [data-jk]");
      for (const el of cards) {
        const root = el.closest("div.job_seen_beacon") || el.closest("li") || el;
        const jkEl = root.querySelector("[data-jk]") || (root.hasAttribute("data-jk") ? root : null);
        const jk = jkEl ? jkEl.getAttribute("data-jk") : "";
        const titleEl = root.querySelector("h2.jobTitle span[title], h2.jobTitle a span, h2.jobTitle");
        const linkEl = root.querySelector("h2.jobTitle a, a.jcs-JobTitle, a[data-jk]");
        const compEl = root.querySelector('[data-testid="company-name"], span.companyName');
        const locEl = root.querySelector('[data-testid="text-location"], div.companyLocation');
        const salEl = root.querySelector('[data-testid="attribute_snippet_testid"], .salary-snippet-container');
        const snipEl = root.querySelector('.job-snippet, [data-testid="jobsnippet_footer"]');
        pushJob({
          external_id: jk ? `indeed:${jk}` : "",
          source: "indeed",
          title: titleEl ? titleEl.getAttribute("title") || titleEl.innerText : "",
          company: compEl ? compEl.innerText : "",
          location: locEl ? locEl.innerText : "",
          salary: salEl ? salEl.innerText : "",
          snippet: snipEl ? snipEl.innerText : "",
          url: linkEl ? linkEl.getAttribute("href") : jk ? `/viewjob?jk=${jk}` : "",
        });
      }
    } else if (hostname.includes("jobillico.com")) {
      const cards = document.querySelectorAll("article.card--job, div[class*='job-card'], li[class*='job']");
      for (const card of cards) {
        const linkEl = card.querySelector("h2 a, h3 a, a[href*='/see-job/'], a[href*='/voir-offre/']");
        const compEl = card.querySelector("[class*='company'], .link--company");
        const locEl = card.querySelector("[class*='location'], [class*='city']");
        pushJob({
          source: "jobillico",
          title: linkEl ? linkEl.innerText : "",
          company: compEl ? compEl.innerText : "",
          location: locEl ? locEl.innerText : "Québec, Canada",
          snippet: card.innerText || "",
          url: linkEl ? linkEl.getAttribute("href") : "",
        });
      }
    } else if (hostname.includes("jobbank.gc.ca") || hostname.includes("guichetemplois.gc.ca")) {
      const articles = document.querySelectorAll("article[id^='article-']");
      for (const art of articles) {
        const linkEl = art.querySelector("a.resultJobItem");
        const titleEl = art.querySelector(".noctitle");
        const compEl = art.querySelector("li.business");
        const locEl = art.querySelector("li.location");
        const salEl = art.querySelector("li.salary");
        pushJob({
          external_id: art.id ? `jb:${art.id.replace("article-", "")}` : "",
          source: "jobbank",
          title: titleEl ? titleEl.innerText : "",
          company: compEl ? compEl.innerText : "",
          location: locEl ? locEl.innerText.replace(/^(Location|Lieu)\s*/i, "") : "Québec, Canada",
          salary: salEl ? salEl.innerText : "",
          snippet: art.innerText || "",
          url: linkEl ? linkEl.getAttribute("href").split(";jsessionid=")[0] : "",
        });
      }
    }

    return jobs;
  }

  /* -------------------------------------------------------------------------
   * Passive Security Gate Detection (Read-Only — NEVER Interact or Bypass)
   * Detects CAPTCHAs, 2FA/OTP verification code inputs, and login password walls.
   * ------------------------------------------------------------------------- */
  function detectSecurityGates() {
    const captchaTypes = new Set();
    const gateTypes = new Set();
    let firstElement = null;
    let otpDetected = false;
    let loginWallDetected = false;

    for (const selector of CAPTCHA_SELECTORS) {
      let matches = [];
      try {
        matches = Array.from(document.querySelectorAll(selector));
      } catch {
        continue;
      }
      for (const el of matches) {
        if (!firstElement) firstElement = el;
        const src = (el.getAttribute("src") || "").toLowerCase();
        const cls = (el.className && typeof el.className === "string"
          ? el.className
          : ""
        ).toLowerCase();
        const id = (el.id || "").toLowerCase();

        if (src.includes("turnstile") || src.includes("cloudflare") || cls.includes("turnstile")) {
          captchaTypes.add("Cloudflare Turnstile");
          gateTypes.add("Cloudflare Turnstile");
        } else if (src.includes("hcaptcha") || cls.includes("h-captcha")) {
          captchaTypes.add("hCaptcha");
          gateTypes.add("hCaptcha");
        } else if (src.includes("recaptcha") || cls.includes("g-recaptcha")) {
          captchaTypes.add("reCAPTCHA");
          gateTypes.add("reCAPTCHA");
        } else if (id.includes("captcha") || cls.includes("captcha")) {
          captchaTypes.add("CAPTCHA Verification");
          gateTypes.add("CAPTCHA Verification");
        }
      }
    }

    for (const selector of OTP_SELECTORS) {
      let matches = [];
      try {
        matches = Array.from(document.querySelectorAll(selector));
      } catch {
        continue;
      }
      for (const el of matches) {
        if (!el.disabled && isElementVisible(el)) {
          otpDetected = true;
          gateTypes.add("2FA / OTP Verification Code");
          if (!firstElement) firstElement = el;
        }
      }
    }

    for (const selector of LOGIN_PASSWORD_SELECTORS) {
      let matches = [];
      try {
        matches = Array.from(document.querySelectorAll(selector));
      } catch {
        continue;
      }
      for (const el of matches) {
        if (!el.disabled && isElementVisible(el)) {
          loginWallDetected = true;
          gateTypes.add("Login / Password Wall");
          if (!firstElement) firstElement = el;
        }
      }
    }

    const captchaDetected = captchaTypes.size > 0;
    return {
      detected: captchaDetected || otpDetected || loginWallDetected,
      captchaDetected,
      captchaTypes: Array.from(captchaTypes),
      otpDetected,
      loginWallDetected,
      gateTypes: Array.from(gateTypes),
      element: firstElement,
    };
  }

  function isInsideVerificationContainer(el) {
    if (!el || !el.closest) return false;
    try {
      return Boolean(
        el.closest(
          '.cf-turnstile, .g-recaptcha, .h-captcha, [id*="captcha" i], [class*="captcha" i]'
        )
      );
    } catch {
      return false;
    }
  }

  function isSecurityGateInput(el) {
    if (!el || el.tagName?.toLowerCase() !== "input") return false;
    const type = (el.getAttribute("type") || "").toLowerCase();
    if (type === "password") return true;
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (ac === "one-time-code") return true;
    const meta = [
      el.getAttribute("name") || "",
      el.getAttribute("id") || "",
      el.getAttribute("placeholder") || "",
      el.getAttribute("aria-label") || "",
    ]
      .join(" ")
      .toLowerCase();
    return /\b(otp|one-?time|2fa|two-?factor|verification[\s_-]?code|security[\s_-]?code)\b/.test(
      meta
    );
  }

  function findEmptyVisibleRequiredFields() {
    const missing = [];
    const checkedRadioGroups = new Set();
    let requiredEls = [];
    try {
      requiredEls = Array.from(
        document.querySelectorAll('[required], [aria-required="true"]')
      );
    } catch {
      return missing;
    }

    for (const el of requiredEls) {
      const tag = (el.tagName || "").toLowerCase();
      if (!["input", "textarea", "select"].includes(tag)) continue;
      if (el.disabled || el.readOnly) continue;
      if (isInsideVerificationContainer(el) || isSecurityGateInput(el)) continue;

      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (["hidden", "submit", "button", "image", "reset", "password"].includes(type)) {
        continue;
      }

      // File inputs are often visually hidden inside custom dropzones; check them if enabled
      if (tag === "input" && type === "file") {
        if (!el.files || el.files.length === 0) {
          const label = cleanText(getFieldDescriptor(el)).slice(0, 48) || "required file upload";
          missing.push(label);
        }
        continue;
      }

      if (!isElementVisible(el)) continue;

      if (tag === "input" && type === "radio") {
        const groupName = el.getAttribute("name") || "";
        if (groupName) {
          if (checkedRadioGroups.has(groupName)) continue;
          checkedRadioGroups.add(groupName);
          const group = Array.from(
            document.querySelectorAll(`input[type="radio"][name="${CSS.escape ? CSS.escape(groupName) : groupName}"]`)
          );
          if (!group.some((r) => r.checked)) {
            missing.push(cleanText(getFieldDescriptor(el)).slice(0, 48) || groupName);
          }
        } else if (!el.checked) {
          missing.push(cleanText(getFieldDescriptor(el)).slice(0, 48) || "required option");
        }
        continue;
      }

      if (tag === "input" && type === "checkbox") {
        if (!el.checked) {
          missing.push(cleanText(getFieldDescriptor(el)).slice(0, 48) || "required checkbox");
        }
        continue;
      }

      const val = String(el.value ?? "").trim();
      if (!val) {
        missing.push(cleanText(getFieldDescriptor(el)).slice(0, 48) || el.name || el.id || "required field");
      }
    }

    return Array.from(new Set(missing));
  }

  /* -------------------------------------------------------------------------
   * Controlled Form Input Dispatching (React / Workday / Greenhouse / Lever / Ashby)
   * ------------------------------------------------------------------------- */
  function setNativeValue(el, value) {
    const strVal = String(value ?? "");
    const tag = el.tagName.toLowerCase();

    let proto = null;
    if (tag === "input") proto = window.HTMLInputElement.prototype;
    else if (tag === "textarea") proto = window.HTMLTextAreaElement.prototype;
    else if (tag === "select") proto = window.HTMLSelectElement.prototype;

    const descriptor = proto ? Object.getOwnPropertyDescriptor(proto, "value") : null;
    el.focus();
    if (descriptor && typeof descriptor.set === "function") {
      descriptor.set.call(el, strVal);
    } else {
      el.value = strVal;
    }

    el.dispatchEvent(new Event("input", { bubbles: true, cancelable: true }));
    el.dispatchEvent(new Event("change", { bubbles: true, cancelable: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
  }

  function markElementFilled(el) {
    try {
      el.style.transition = "box-shadow 0.25s ease, border-color 0.25s ease";
      el.style.boxShadow = "0 0 0 2px rgba(16, 185, 129, 0.45)";
    } catch {
      // Non-critical styling
    }
  }

  function isElementVisible(el) {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function getFieldDescriptor(el) {
    const parts = [];
    const attrs = [
      "name",
      "id",
      "autocomplete",
      "placeholder",
      "aria-label",
      "data-automation-id",
      "data-testid",
      "title",
    ];
    for (const attr of attrs) {
      const val = el.getAttribute(attr);
      if (val) parts.push(val);
    }

    // Explicit <label for="id">
    if (el.id) {
      try {
        const escapedId = CSS.escape ? CSS.escape(el.id) : el.id;
        const label = document.querySelector(`label[for="${escapedId}"]`);
        if (label) parts.push(cleanText(label.innerText || label.textContent || ""));
      } catch {
        // Ignore invalid CSS escape
      }
    }

    // aria-labelledby
    const labelledBy = el.getAttribute("aria-labelledby");
    if (labelledBy) {
      for (const refId of labelledBy.split(/\s+/)) {
        const refEl = document.getElementById(refId);
        if (refEl) parts.push(cleanText(refEl.innerText || refEl.textContent || ""));
      }
    }

    // Wrapping <label>
    const parentLabel = el.closest("label");
    if (parentLabel) {
      parts.push(cleanText(parentLabel.innerText || parentLabel.textContent || ""));
    }

    // Nearby container label/legend (common in Greenhouse, Lever, Ashby, Workday)
    const fieldWrapper = el.closest(
      '.field, .application-field, .form-group, [class*="field" i], [class*="question" i], [data-automation-id], fieldset, li, tr'
    );
    if (fieldWrapper) {
      const labelEl = fieldWrapper.querySelector(
        'label, legend, [class*="label" i], [class*="question" i], h3, h4, p'
      );
      if (labelEl) {
        const txt = cleanText(labelEl.innerText || labelEl.textContent || "");
        if (txt && txt.length <= 240) parts.push(txt);
      }
    }

    return parts.join(" ").toLowerCase();
  }

  function normalizeTokens(text) {
    return (text || "")
      .toLowerCase()
      .replace(/[^a-z0-9\s]/g, " ")
      .split(/\s+/)
      .filter((w) => w.length > 2 && !STOP_WORDS.has(w));
  }

  const STOP_WORDS = new Set([
    "the",
    "and",
    "for",
    "are",
    "you",
    "your",
    "with",
    "that",
    "this",
    "have",
    "from",
    "what",
    "please",
    "enter",
    "provide",
    "required",
    "optional",
  ]);

  function normalizeScreeningAnswers(raw) {
    const entries = [];
    if (!raw) return entries;
    if (Array.isArray(raw)) {
      for (const item of raw) {
        if (item && typeof item === "object") {
          const q = cleanText(item.question || item.label || item.key || "");
          const a = cleanText(item.answer ?? item.value ?? "");
          if (q && a) entries.push({ question: q, answer: a, tokens: normalizeTokens(q) });
        }
      }
    } else if (typeof raw === "object") {
      for (const [k, v] of Object.entries(raw)) {
        if (v === null || v === undefined) continue;
        const q = cleanText(k.replace(/[_-]+/g, " "));
        const a = typeof v === "boolean" ? (v ? "Yes" : "No") : cleanText(String(v));
        if (q && a) entries.push({ question: q, answer: a, tokens: normalizeTokens(q) });
      }
    }
    return entries;
  }

  function matchScreeningAnswer(descriptor, screeningEntries) {
    if (!descriptor || !screeningEntries.length) return null;
    const descTokens = new Set(normalizeTokens(descriptor));
    if (descTokens.size === 0) return null;

    let best = null;
    let bestScore = 0;

    for (const entry of screeningEntries) {
      if (!entry.tokens.length) continue;
      let hits = 0;
      for (const tok of entry.tokens) {
        if (descTokens.has(tok) || descriptor.includes(tok)) {
          hits += 1;
        }
      }
      const ratio = hits / entry.tokens.length;
      if (hits >= 2 && ratio >= 0.45 && ratio > bestScore) {
        bestScore = ratio;
        best = entry;
      } else if (entry.tokens.length === 1 && hits === 1 && descriptor.includes(entry.tokens[0])) {
        if (0.5 > bestScore) {
          bestScore = 0.5;
          best = entry;
        }
      }
    }
    return best;
  }

  function fillSelectElement(selectEl, rawValue) {
    const target = String(rawValue || "").trim().toLowerCase();
    if (!target) return false;
    const options = Array.from(selectEl.options || []);
    let matched = options.find(
      (opt) =>
        opt.value.trim().toLowerCase() === target ||
        opt.text.trim().toLowerCase() === target
    );
    if (!matched) {
      matched = options.find(
        (opt) =>
          opt.text.trim().toLowerCase().includes(target) ||
          target.includes(opt.text.trim().toLowerCase())
      );
    }
    if (matched && matched.value !== "") {
      setNativeValue(selectEl, matched.value);
      markElementFilled(selectEl);
      return true;
    }
    return false;
  }

  function resolveStandardFieldValue(el, descriptor, fields) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute("type") || "text").toLowerCase();
    const d = descriptor;

    const fullName = cleanText(fields.full_name || "");
    let firstName = cleanText(fields.first_name || "");
    let lastName = cleanText(fields.last_name || "");
    if (!firstName && fullName) {
      const parts = fullName.split(/\s+/);
      firstName = parts[0] || "";
      lastName = lastName || parts.slice(1).join(" ");
    }

    if (tag === "textarea") {
      if (/(cover[\s_-]?letter|letter of introduction|intro[\s_-]?letter|motivation)/.test(d)) {
        return { key: "cover_letter", value: fields.cover_letter || fields.summary || "" };
      }
      if (/(summary|about you|bio|additional information|notes|why do you want)/.test(d)) {
        return { key: "summary", value: fields.cover_letter || fields.summary || "" };
      }
      return null;
    }

    // Specific URL fields first (before generic name/text)
    if (/linkedin/.test(d)) return { key: "linkedin_url", value: fields.linkedin_url };
    if (/github/.test(d)) return { key: "github_url", value: fields.github_url };
    if (/portfolio/.test(d)) return { key: "portfolio_url", value: fields.portfolio_url || fields.website_url };
    if (/(website|personal[\s_-]?site|blog|homepage|\burl\b)/.test(d) && !/linkedin|github/.test(d)) {
      return { key: "website_url", value: fields.website_url || fields.portfolio_url };
    }

    // Contact fields
    if (type === "email" || /\be-?mail\b/.test(d)) {
      return { key: "email", value: fields.email };
    }
    if (type === "tel" || /\b(phone|mobile|telephone|cell)\b/.test(d)) {
      return { key: "phone", value: fields.phone };
    }

    // Name fields
    if (/(first[\s_-]?name|given[\s_-]?name|fname)/.test(d)) {
      return { key: "first_name", value: firstName };
    }
    if (/(last[\s_-]?name|family[\s_-]?name|surname|lname)/.test(d)) {
      return { key: "last_name", value: lastName };
    }
    if (
      /(full[\s_-]?name|your[\s_-]?name|candidate[\s_-]?name|legal[\s_-]?name)/.test(d) ||
      (/\bname\b/.test(d) && !/(company|employer|school|university|file|user|middle|preferred|reference)/.test(d))
    ) {
      return { key: "full_name", value: fullName || `${firstName} ${lastName}`.trim() };
    }

    // Location
    if (/(location|city|address|where are you based|current[\s_-]?city)/.test(d) && !/(email|url|website)/.test(d)) {
      return { key: "location", value: fields.location };
    }

    return null;
  }

  /* -------------------------------------------------------------------------
   * Base64 PDF / Document Attachment into <input type="file">
   * ------------------------------------------------------------------------- */
  function base64ToFile(base64Data, filename, mimeType) {
    const cleaned = String(base64Data || "").replace(/^data:[^;]+;base64,/, "").replace(/\s+/g, "");
    const binary = atob(cleaned);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    return new File([bytes], filename || "document.pdf", {
      type: mimeType || "application/pdf",
      lastModified: Date.now(),
    });
  }

  function classifyAttachmentRole(fileEntry) {
    const role = String(
      fileEntry.role || fileEntry.category || fileEntry.kind || fileEntry.type || ""
    ).toLowerCase();
    const name = String(fileEntry.filename || "").toLowerCase();

    // Check explicit supporting / Vault document markers FIRST so Vault files
    // (e.g. a supporting reference/intro PDF with document_id) never collide
    // with primary tailored CV / intro letter filename heuristics.
    if (
      fileEntry.document_id != null ||
      role.includes("supporting") ||
      role.includes("attachment") ||
      [
        "transcript",
        "portfolio",
        "certification",
        "reference",
        "work_authorization",
        "personal",
        "experience",
        "education",
      ].includes(role)
    ) {
      return "supporting";
    }

    if (
      role.includes("intro") ||
      role.includes("cover") ||
      name.includes("intro_letter") ||
      name.includes("cover_letter") ||
      name.includes("letter_of_introduction")
    ) {
      return "cover_letter";
    }
    if (
      role.includes("cv") ||
      role.includes("resume") ||
      name.includes("tailored_cv") ||
      name.includes("resume") ||
      name.includes("_cv")
    ) {
      return "resume";
    }
    return "supporting";
  }

  function classifyFileInput(inputEl) {
    const desc = getFieldDescriptor(inputEl);
    if (/(cover[\s_-]?letter|intro[\s_-]?letter|letter of introduction|motivation)/.test(desc)) {
      return "cover_letter";
    }
    if (/(resume|\bcv\b|curriculum[\s_-]?vitae)/.test(desc)) {
      return "resume";
    }
    if (/(additional|supporting|other|transcript|portfolio|certificate|attachment|document)/.test(desc)) {
      return "supporting";
    }
    return "generic";
  }

  function attachFilesToInput(inputEl, filesList) {
    if (!filesList || !filesList.length) return false;
    try {
      const dt = new DataTransfer();
      const maxFiles = inputEl.multiple ? filesList.length : 1;
      for (let i = 0; i < maxFiles; i += 1) {
        dt.items.add(filesList[i]);
      }
      inputEl.files = dt.files;
      inputEl.dispatchEvent(new Event("input", { bubbles: true, cancelable: true }));
      inputEl.dispatchEvent(new Event("change", { bubbles: true, cancelable: true }));
      return true;
    } catch {
      return false;
    }
  }

  function attachPreparedFiles(rawFiles) {
    const attachedReport = [];
    if (!Array.isArray(rawFiles) || rawFiles.length === 0) {
      return attachedReport;
    }

    const bucket = {
      resume: [],
      cover_letter: [],
      supporting: [],
    };

    for (const item of rawFiles) {
      if (!item || typeof item !== "object") continue;
      const b64 = item.content_base64 || item.base64 || item.data_base64 || item.data;
      if (!b64) continue;
      try {
        const fileObj = base64ToFile(
          b64,
          item.filename || "document.pdf",
          item.mime_type || "application/pdf"
        );
        const role = classifyAttachmentRole(item);
        bucket[role].push(fileObj);
      } catch {
        // Skip invalid base64 gracefully
      }
    }

    const fileInputs = Array.from(document.querySelectorAll('input[type="file"]')).filter(
      (el) => !el.disabled && !isInsideVerificationContainer(el)
    );

    if (fileInputs.length === 0) {
      return attachedReport;
    }

    const usedInputs = new Set();

    // Pass 1: Match explicitly typed resume inputs
    let resumeAttached = false;
    if (bucket.resume.length > 0) {
      const resumeInput =
        fileInputs.find((el) => classifyFileInput(el) === "resume") ||
        fileInputs.find((el) => classifyFileInput(el) === "generic");
      if (resumeInput && attachFilesToInput(resumeInput, [bucket.resume[0]])) {
        usedInputs.add(resumeInput);
        resumeAttached = true;
        attachedReport.push({
          filename: bucket.resume[0].name,
          slot: "resume",
        });
      }
    }

    // Pass 2: Match cover letter / letter of introduction inputs
    let coverAttached = false;
    if (bucket.cover_letter.length > 0) {
      const coverInput = fileInputs.find(
        (el) => !usedInputs.has(el) && classifyFileInput(el) === "cover_letter"
      );
      if (coverInput && attachFilesToInput(coverInput, [bucket.cover_letter[0]])) {
        usedInputs.add(coverInput);
        coverAttached = true;
        attachedReport.push({
          filename: bucket.cover_letter[0].name,
          slot: "cover_letter",
        });
      }
    }

    // Pass 3: Attach all remaining unattached files (unmatched cover letter/resume
    // plus any extra resume/cover-letter files and all supporting Vault attachments)
    const remainingFiles = [
      ...(coverAttached ? bucket.cover_letter.slice(1) : bucket.cover_letter),
      ...(resumeAttached ? bucket.resume.slice(1) : bucket.resume),
      ...bucket.supporting,
    ];

    if (remainingFiles.length > 0) {
      const supportInputs = fileInputs.filter((el) => !usedInputs.has(el));
      let fileIdx = 0;
      for (const inp of supportInputs) {
        if (fileIdx >= remainingFiles.length) break;
        if (inp.multiple) {
          const slice = remainingFiles.slice(fileIdx);
          if (attachFilesToInput(inp, slice)) {
            usedInputs.add(inp);
            for (const f of slice) {
              attachedReport.push({ filename: f.name, slot: "supporting" });
            }
            fileIdx = remainingFiles.length;
          }
        } else {
          const f = remainingFiles[fileIdx];
          if (attachFilesToInput(inp, [f])) {
            usedInputs.add(inp);
            attachedReport.push({ filename: f.name, slot: "supporting" });
            fileIdx += 1;
          }
        }
      }
    }

    return attachedReport;
  }

  /* -------------------------------------------------------------------------
   * Highlight Submit Button (NEVER Click) & On-Page Toast
   * ------------------------------------------------------------------------- */
  function highlightSubmitButton() {
    const candidates = Array.from(
      document.querySelectorAll(
        'button[type="submit"], input[type="submit"], button[data-automation-id*="submit" i], button[data-testid*="submit" i], button'
      )
    ).filter((el) => isElementVisible(el) && !el.disabled && !isInsideVerificationContainer(el));

    const submitBtn =
      candidates.find((el) => {
        const txt = cleanText(el.innerText || el.value || el.getAttribute("aria-label") || "").toLowerCase();
        return /\b(submit application|submit|send application|apply now|complete application)\b/.test(txt);
      }) ||
      candidates.find((el) => (el.getAttribute("type") || "").toLowerCase() === "submit");

    if (submitBtn) {
      submitBtn.style.outline = "3px solid #10b981";
      submitBtn.style.outlineOffset = "3px";
      submitBtn.style.boxShadow = "0 0 0 6px rgba(16, 185, 129, 0.24)";
      submitBtn.setAttribute("data-hirepilot-review-target", "true");
      return submitBtn;
    }
    return null;
  }

  function showCopilotToast(title, message, variant = "success") {
    const existing = document.getElementById("hirepilot-copilot-toast");
    if (existing) existing.remove();

    const toast = document.createElement("div");
    toast.id = "hirepilot-copilot-toast";
    const borderColor = variant === "warning" ? "#f59e0b" : "#10b981";
    const badgeColor = variant === "warning" ? "#fef3c7" : "#d1fae5";
    const badgeTextColor = variant === "warning" ? "#92400e" : "#065f46";

    Object.assign(toast.style, {
      position: "fixed",
      bottom: "20px",
      right: "20px",
      zIndex: "2147483647",
      maxWidth: "380px",
      background: "#0f172a",
      color: "#f8fafc",
      border: `2px solid ${borderColor}`,
      borderRadius: "12px",
      padding: "14px 16px",
      boxShadow: "0 16px 36px rgba(15, 23, 42, 0.45)",
      fontFamily:
        '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif',
      fontSize: "13px",
      lineHeight: "1.45",
    });

    const header = document.createElement("div");
    Object.assign(header.style, {
      display: "flex",
      alignItems: "center",
      justifyContent: "space-between",
      gap: "8px",
      marginBottom: "6px",
    });

    const pill = document.createElement("span");
    pill.textContent = title;
    Object.assign(pill.style, {
      background: badgeColor,
      color: badgeTextColor,
      fontWeight: "700",
      fontSize: "11px",
      padding: "2px 8px",
      borderRadius: "999px",
      letterSpacing: "0.02em",
    });

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.textContent = "×";
    closeBtn.setAttribute("aria-label", "Close HirePilot notice");
    Object.assign(closeBtn.style, {
      background: "transparent",
      border: "none",
      color: "#94a3b8",
      fontSize: "18px",
      cursor: "pointer",
      padding: "0 4px",
      lineHeight: "1",
    });
    closeBtn.addEventListener("click", () => toast.remove());

    const body = document.createElement("div");
    body.textContent = message;
    Object.assign(body.style, {
      color: "#e2e8f0",
      fontSize: "12.5px",
    });

    header.appendChild(pill);
    header.appendChild(closeBtn);
    toast.appendChild(header);
    toast.appendChild(body);
    document.body.appendChild(toast);

    setTimeout(() => {
      if (toast.isConnected) toast.remove();
    }, 15000);
  }

  /* -------------------------------------------------------------------------
   * Main Autofill Orchestrator
   * ------------------------------------------------------------------------- */
  function runAutofill(payload, options = {}) {
    const fields = payload?.fields || {};
    const screeningEntries = normalizeScreeningAnswers(payload?.screening_answers);
    const filledFields = [];

    const inputs = Array.from(
      document.querySelectorAll("input, textarea, select")
    ).filter((el) => {
      if (el.disabled || el.readOnly) return false;
      if (isInsideVerificationContainer(el) || isSecurityGateInput(el)) return false;
      const tag = el.tagName.toLowerCase();
      if (tag === "input") {
        const t = (el.getAttribute("type") || "text").toLowerCase();
        if (["hidden", "file", "submit", "button", "image", "reset", "password"].includes(t)) {
          return false;
        }
      }
      return isElementVisible(el);
    });

    for (const el of inputs) {
      const tag = el.tagName.toLowerCase();
      const type = (el.getAttribute("type") || "text").toLowerCase();
      const descriptor = getFieldDescriptor(el);
      if (!descriptor) continue;

      // Handle radio buttons via screening answers (e.g., Yes/No)
      if (tag === "input" && type === "radio") {
        const matched = matchScreeningAnswer(descriptor, screeningEntries);
        if (matched) {
          const optLabel = cleanText(
            el.closest("label")?.innerText ||
              document.querySelector(`label[for="${el.id}"]`)?.innerText ||
              el.value ||
              ""
          ).toLowerCase();
          const ans = matched.answer.toLowerCase();
          if (optLabel && (optLabel === ans || optLabel.startsWith(ans))) {
            el.checked = true;
            el.dispatchEvent(new Event("change", { bubbles: true }));
            filledFields.push(`screening:${matched.question.slice(0, 32)}`);
          }
        }
        continue;
      }

      if (tag === "input" && type === "checkbox") {
        continue;
      }

      // 1. Standard candidate profile fields
      const stdMatch = resolveStandardFieldValue(el, descriptor, fields);
      if (stdMatch && stdMatch.value) {
        if (tag === "select") {
          if (fillSelectElement(el, stdMatch.value)) {
            filledFields.push(stdMatch.key);
          }
        } else {
          setNativeValue(el, stdMatch.value);
          markElementFilled(el);
          filledFields.push(stdMatch.key);
        }
        continue;
      }

      // 2. Screening question matching
      const screenMatch = matchScreeningAnswer(descriptor, screeningEntries);
      if (screenMatch && screenMatch.answer) {
        if (tag === "select") {
          if (fillSelectElement(el, screenMatch.answer)) {
            filledFields.push(`screening:${screenMatch.question.slice(0, 32)}`);
          }
        } else if (!el.value) {
          setNativeValue(el, screenMatch.answer);
          markElementFilled(el);
          filledFields.push(`screening:${screenMatch.question.slice(0, 32)}`);
        }
      }
    }

    // 3. Attach tailored CV PDF, Intro Letter PDF & Vault Attachments
    const attachedFiles = attachPreparedFiles(payload?.files || []);

    // 4. Passive Security Gate Check (CAPTCHA / 2FA OTP / Login Wall — NEVER interact!)
    const gates = detectSecurityGates();

    // 5. Check for any still-empty visible required fields after autofill
    const missingRequiredFields = findEmptyVisibleRequiredFields();

    // 6. Highlight Submit button and evaluate optional un-gated auto-submit
    const submitBtn = highlightSubmitButton();
    const autoSubmitRequested = Boolean(options?.autoSubmitIfUngated);
    const qualityPassed = options?.qualityPassed !== false;
    const hasMissingRequired = missingRequiredFields.length > 0;
    const pausedForGate = gates.detected || hasMissingRequired;

    let autoSubmitted = false;
    let blockedByQuality = false;
    let pauseReason = null;

    if (pausedForGate) {
      const reasons = [...gates.gateTypes];
      if (hasMissingRequired) {
        reasons.push(`${missingRequiredFields.length} empty required field(s)`);
      }
      pauseReason = reasons.join(" + ");

      if (gates.element) {
        try {
          gates.element.scrollIntoView({ behavior: "smooth", block: "center" });
        } catch {
          // Ignore scroll errors
        }
      } else if (submitBtn) {
        try {
          submitBtn.scrollIntoView({ behavior: "smooth", block: "center" });
        } catch {
          // Ignore scroll errors
        }
      }

      showCopilotToast(
        "HirePilot Copilot • Human Verification Required",
        `Fields & tailored documents pre-filled! Paused (${pauseReason}) — please complete the check / missing fields and review before clicking Submit.`,
        "warning"
      );
    } else if (autoSubmitRequested && !qualityPassed) {
      blockedByQuality = true;
      if (submitBtn) {
        try {
          submitBtn.scrollIntoView({ behavior: "smooth", block: "center" });
        } catch {
          // Ignore scroll errors
        }
      }
      showCopilotToast(
        "HirePilot Copilot • Quality Review Required",
        "Fields & documents pre-filled, but AI Quality Audit did not pass — auto-submit was skipped so you can review and click Submit manually.",
        "warning"
      );
    } else if (autoSubmitRequested && submitBtn) {
      // Strictly un-gated (zero CAPTCHA, zero 2FA/OTP, zero password wall,
      // zero empty required fields) AND quality_passed !== false.
      submitBtn.click();
      autoSubmitted = true;
      showCopilotToast(
        "HirePilot Copilot • Auto-Submitted (Un-Gated)",
        `Pre-filled ${filledFields.length} field(s), attached ${attachedFiles.length} document(s), and submitted cleanly with zero security gates detected.`,
        "success"
      );
    } else {
      if (submitBtn) {
        try {
          submitBtn.scrollIntoView({ behavior: "smooth", block: "center" });
        } catch {
          // Ignore scroll errors
        }
      }
      const summaryLine = `Pre-filled ${filledFields.length} field(s) and attached ${attachedFiles.length} document(s). Please review everything and click Submit when ready.`;
      showCopilotToast("HirePilot Copilot • Ready for Review", summaryLine, "success");
    }

    return {
      ok: true,
      filledCount: filledFields.length,
      filledFields: Array.from(new Set(filledFields)),
      attachedCount: attachedFiles.length,
      attachedFiles,
      captchaDetected: gates.captchaDetected,
      captchaTypes: gates.captchaTypes,
      otpDetected: gates.otpDetected,
      loginWallDetected: gates.loginWallDetected,
      gateTypes: gates.gateTypes,
      missingRequiredFields,
      pausedForGate,
      pauseReason,
      autoSubmitted,
      blockedByQuality,
      submitHighlighted: Boolean(submitBtn),
    };
  }

  /* -------------------------------------------------------------------------
   * Message Listener (Only responds to explicit Popup / Background actions)
   * ------------------------------------------------------------------------- */
  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || typeof message !== "object") {
      return false;
    }

    if (message.type === "CLIP_CURRENT_JOB") {
      try {
        const job = extractCurrentJob();
        showCopilotToast(
          "HirePilot Copilot • Job Clipped",
          `Captured "${job.title}" at ${job.company}. Sending to your local HirePilot workspace.`,
          "success"
        );
        sendResponse({ ok: true, job });
      } catch (err) {
        sendResponse({
          ok: false,
          error: err instanceof Error ? err.message : String(err),
        });
      }
      return false;
    }

    if (message.type === "CLIP_SEARCH_RESULTS_PAGE") {
      try {
        const jobs = extractSearchResultsJobs();
        if (jobs.length === 0) {
          const single = extractCurrentJob();
          sendResponse({ ok: true, jobs: [single] });
        } else {
          showCopilotToast(
            "HirePilot Copilot • Search Page Imported",
            `Captured ${jobs.length} visible job listings from this search page.`,
            "success"
          );
          sendResponse({ ok: true, jobs });
        }
      } catch (err) {
        sendResponse({
          ok: false,
          error: err instanceof Error ? err.message : String(err),
        });
      }
      return false;
    }

    if (message.type === "AUTOFILL_APPLICATION") {
      try {
        const result = runAutofill(message.payload, message.options || {});
        sendResponse(result);
      } catch (err) {
        sendResponse({
          ok: false,
          error: err instanceof Error ? err.message : String(err),
        });
      }
      return false;
    }

    return false;
  });
})();
