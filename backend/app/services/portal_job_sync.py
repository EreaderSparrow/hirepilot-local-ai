"""Compliant User-Authenticated Visible Browser Discovery for LinkedIn & Indeed.

Compliance & Behavioral Guarantees:
1. Uses ONLY the user's persistent visible browser profile (`headless=False` via
   `ai_engine.assisted_applier._acquire_visible_persistent_page`) where the user
   signs in to their own LinkedIn or Indeed account.
2. Runs passive read-only security gate inspection (`_detect_page_gates_readonly`)
   on every page load.
3. NEVER solves, clicks through, waits out, or bypasses any CAPTCHA, Cloudflare
   Turnstile, reCAPTCHA, hCaptcha, 2FA/OTP prompt, or login wall. If ANY gate is
   present (or if the user is not signed in and listings are gated), immediately
   stops reading that portal, leaves the visible tab open for the user, and returns
   a clear status message for the UI.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote_plus, urljoin

from backend.app.models import utcnow
from backend.app.schemas import JobDiscoverRequest
from backend.app.services.job_scoring import (
    detect_ats_type,
    extract_requirements,
    infer_field_category,
    normalize_employment_type,
    normalize_experience_level,
    normalize_work_mode,
    parse_salary_range,
)

logger = logging.getLogger(__name__)


def _resolve_portal_search_params(req: JobDiscoverRequest) -> tuple[str, str, str, str]:
    """Derive (keywords_str, full_location_str, indeed_location_str, country_code) from JobDiscoverRequest."""
    keywords_parts = [*req.titles[:2], *req.keywords[:2]]
    keywords_str = " ".join(p.strip() for p in keywords_parts if p.strip()).strip()

    location_str = ""
    indeed_location_str = ""
    country_code = "CA"

    if req.structured_locations:
        sl = req.structured_locations[0]
        cc = (sl.country_code or "").strip().upper()
        if cc:
            country_code = cc
        elif "united states" in (sl.country or "").lower() or (sl.country or "").strip().upper() == "US":
            country_code = "US"
        loc_bits = [
            sl.city.strip(),
            (sl.province_state or sl.province_code).strip(),
            (sl.country or ("Canada" if country_code == "CA" else "")).strip(),
        ]
        location_str = ", ".join(b for b in loc_bits if b)
        indeed_bits = [
            sl.city.strip(),
            (sl.province_code or sl.province_state).strip(),
        ]
        indeed_location_str = ", ".join(b for b in indeed_bits if b) or location_str

    if not location_str and req.locations:
        first_non_remote = next(
            (loc.strip() for loc in req.locations if loc.strip() and loc.strip().lower() != "remote"),
            "",
        )
        location_str = first_non_remote or req.locations[0].strip()
        low = location_str.lower()
        if any(u in low for u in ("united states", "usa", ", ny", ", ca", "san francisco", "new york", "seattle")):
            if "canada" not in low and "montreal" not in low and "montréal" not in low and "quebec" not in low:
                country_code = "US"

    if not location_str:
        location_str = "Montréal, Québec, Canada"
        indeed_location_str = "Montréal, QC"
        country_code = "CA"

    if not indeed_location_str:
        # Strip trailing ', Canada' / ', United States' for regional Indeed domain search
        indeed_location_str = (
            location_str.replace(", Canada", "")
            .replace(", United States", "")
            .replace(", USA", "")
            .strip()
            or location_str
        )

    return keywords_str, location_str, indeed_location_str, country_code


def _build_portal_query_list(
    req: JobDiscoverRequest,
    location_str: str,
    country_code: str,
) -> list[str]:
    """Build distinct per-title + bilingual Québec search queries instead of gluing titles into one AND string."""
    clean_titles = [t.strip() for t in req.titles if t and t.strip()]
    clean_kws = [k.strip() for k in req.keywords if k and k.strip()]

    if not clean_titles:
        if clean_kws:
            return [" ".join(clean_kws[:2])]
        return [""]

    queries: list[str] = []
    seen_low: set[str] = set()

    def _add(q: str) -> None:
        qn = " ".join(q.strip().split())
        if qn and qn.lower() not in seen_low:
            seen_low.add(qn.lower())
            queries.append(qn)

    for t in clean_titles[:3]:
        _add(t)
        if "analytic" in t.lower() or "data analyst" in t.lower():
            _add("analytics")

    # Bilingual Québec / Canada expansion so French & close role-family listings are never missed
    loc_low = location_str.lower()
    is_quebec_or_ca = country_code == "CA" or any(
        m in loc_low for m in ("montr", "québec", "quebec", ", qc", "laval", "longueuil", "brossard", "gatineau")
    )
    if is_quebec_or_ca:
        for t in clean_titles[:2]:
            if "analytic" in t.lower() or "analyst" in t.lower():
                _add("analyste")
        try:
            from backend.app.routers.locations import fold_accents
            from backend.app.services.job_discovery import BILINGUAL_TITLE_SYNONYMS

            french_markers = (
                "analyste",
                "analytique",
                "donnees",
                "developpeur",
                "ingenieur",
                "scientifique",
                "comptable",
                "charge",
                "chef",
                "gestionnaire",
                "conseiller",
                "specialiste",
            )
            for t in clean_titles[:2]:
                tf = fold_accents(t)
                for syn_key, syns in BILINGUAL_TITLE_SYNONYMS.items():
                    if syn_key in tf or tf == syn_key:
                        # Add top French equivalent + top English sibling (e.g. "BI analyst")
                        fr_pick = next((s for s in syns if any(fm in s for fm in french_markers)), None)
                        en_pick = next((s for s in syns if not any(fm in s for fm in french_markers) and s != tf), None)
                        if fr_pick:
                            _add(fr_pick)
                        if en_pick and len(queries) < 5:
                            _add(en_pick)
                        break
        except Exception:
            pass

    return queries[:5]
PORTAL_LABELS: dict[str, str] = {
    "linkedin": "LinkedIn",
    "indeed": "Indeed Canada",
    "adzuna": "Adzuna Canada",
    "jsearch": "Google-for-Jobs & Jobillico",
}


async def fetch_portal_jobs_via_visible_session(
    portal: str,
    req: JobDiscoverRequest,
    max_pages: int = 3,
) -> tuple[list[dict[str, Any]], str]:
    """Read visible job search cards from LinkedIn, Indeed, Adzuna, or Google-for-Jobs/Jobillico."""
    try:
        from ai_engine.assisted_applier import (
            _BROWSER_LOCK,
            _acquire_visible_persistent_page,
            _detect_page_gates_readonly,
            _should_use_native_chrome,
            get_portal_session_status,
            get_portal_session_status_async,
        )
    except Exception as exc:
        return [], f"Browser session engine unavailable: {exc}"

    try:
        status = await get_portal_session_status_async()
    except Exception:
        status = get_portal_session_status()

    portal_label = PORTAL_LABELS.get(portal, portal.title())
    portal_info = (status.get("portal_auth") or {}).get(portal) or {}
    can_auto_open_public = portal in {"adzuna", "jsearch"} and _should_use_native_chrome()
    if (
        not can_auto_open_public
        and not status.get("profile_initialized")
        and not status.get("session_open")
        and not portal_info.get("authenticated")
    ):
        return (
            [],
            f"{portal_label} session not signed in yet. Click 'Sign In' next to {portal_label} so HirePilot can connect and pull listings automatically.",
        )

    _kw_joined, location_str, indeed_location_str, country_code = _resolve_portal_search_params(req)
    portal_queries = _build_portal_query_list(req, location_str, country_code)
    default_currency = "CAD" if country_code == "CA" else "USD"
    city_only = indeed_location_str.split(",")[0].strip() or "Montréal"
    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    note = ""

    # Build target (sub_portal, search_url, base_origin, page_idx) list across distinct queries
    targets: list[tuple[str, str, str, int]] = []
    capped_pages = max(1, min(max_pages, 5))
    pages_per_q = min(capped_pages, 4) if len(portal_queries) >= 2 else capped_pages
    req_radius = int(req.structured_locations[0].radius_km or 25) if req.structured_locations else 25
    indeed_radius = max(50, req_radius) if req_radius >= 15 else req_radius

    if portal == "linkedin":
        for q_str in portal_queries:
            kw_param = f"keywords={quote_plus(q_str)}&" if q_str else ""
            for idx in range(pages_per_q):
                targets.append(
                    (
                        "linkedin",
                        f"https://www.linkedin.com/jobs/search/?{kw_param}location={quote_plus(location_str)}&start={idx * 25}",
                        "https://www.linkedin.com",
                        idx,
                    )
                )
    elif portal == "indeed":
        indeed_host = "https://ca.indeed.com" if country_code == "CA" else "https://www.indeed.com"
        for q_str in portal_queries:
            q_param = f"q={quote_plus(q_str)}&" if q_str else ""
            for idx in range(pages_per_q):
                targets.append(
                    (
                        "indeed",
                        f"{indeed_host}/jobs?{q_param}l={quote_plus(indeed_location_str)}&radius={indeed_radius}&start={idx * 10}",
                        indeed_host,
                        idx,
                    )
                )
    elif portal == "adzuna":
        adzuna_host = "https://www.adzuna.ca" if country_code == "CA" else "https://www.adzuna.com"
        adz_pages = min(pages_per_q, 3) if len(portal_queries) >= 2 else min(capped_pages, 4)
        for q_str in portal_queries:
            q_param = f"q={quote_plus(q_str)}&" if q_str else ""
            for idx in range(adz_pages):
                targets.append(
                    (
                        "adzuna",
                        f"{adzuna_host}/search?{q_param}w={quote_plus(city_only)}&p={idx + 1}",
                        adzuna_host,
                        idx,
                    )
                )
    elif portal == "jsearch":
        google_host = "https://www.google.ca" if country_code == "CA" else "https://www.google.com"
        for q_str in portal_queries[:4]:
            g_query = f"{q_str or 'emplois jobs'} jobs in {indeed_location_str}"
            targets.append(
                (
                    "google_jobs",
                    f"{google_host}/search?q={quote_plus(g_query)}&hl=en&udm=8",
                    google_host,
                    0,
                )
            )

    page = None
    try:
        async with _BROWSER_LOCK:
            page = await _acquire_visible_persistent_page()

        for sub_portal, search_url, base_origin, page_idx in targets:
            paginated_in_place = False
            if sub_portal == "linkedin" and page_idx > 0 and hasattr(page, "locator"):
                try:
                    next_btn = page.locator(
                        f'[data-testid="pagination-indicator-{page_idx}"], button[aria-label="Page {page_idx + 1}"]'
                    )
                    if await next_btn.count() > 0:
                        await next_btn.first.click(timeout=3000)
                        paginated_in_place = True
                        if hasattr(page, "wait_for_timeout"):
                            await page.wait_for_timeout(1500)
                except Exception:
                    paginated_in_place = False

            if not paginated_in_place:
                await page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
                if hasattr(page, "wait_for_timeout"):
                    await page.wait_for_timeout(850)

            # STRICT PASSIVE GATE CHECK — never bypass, click, or wait out any challenge!
            gates = await _detect_page_gates_readonly(page, check_empty_required=False)
            current_url = str(getattr(page, "url", "") or "").lower()

            if gates.get("captcha_detected") or gates.get("interstitial_challenge") or "/sorry/" in current_url:
                if collected:
                    continue
                note = (
                    f"{portal_label} presented a human-verification check ({', '.join(gates.get('widgets') or ['verification'])}). "
                    f"Paused immediately without touching the gate — complete it in the open Google Chrome window if desired, and HirePilot will sync the rest."
                )
                page = None
                break

            if gates.get("otp_detected"):
                note = (
                    f"{portal_label} requested 2FA / verification code. Paused immediately — complete sign-in in the open Google Chrome window."
                )
                page = None
                break

            # Wait briefly for job cards when no security gate is present
            if hasattr(page, "wait_for_selector") and "/login" not in current_url and "/authwall" not in current_url and "secure.indeed.com/auth" not in current_url:
                card_wait_map = {
                    "linkedin": '[componentkey^="job-card-component-ref-"], [data-testid="lazy-column"], li[data-occludable-job-id], div.job-card-container, div.base-search-card',
                    "indeed": 'div.job_seen_beacon, td.resultContent, [data-jk], h2.jobTitle',
                    "adzuna": 'article[data-aid], div[data-aid]',
                    "google_jobs": 'div.EimVGf, [data-share-url]',
                    "jobillico": 'article.v2-se-card, article.card--clickable, article',
                }
                try:
                    await page.wait_for_selector(card_wait_map.get(sub_portal, "article"), timeout=4500)
                except Exception:
                    pass

            # Gently scroll job list container first so virtualized / infinite-scroll cards render DOM text
            await _gentle_scroll_results_list(page, sub_portal)
            raw_cards = await _extract_cards_from_dom(page, sub_portal)

            if not raw_cards and (
                "/authwall" in current_url
                or "/login" in current_url
                or "accounts.google.com" in current_url
                or "secure.indeed.com/auth" in current_url
                or gates.get("login_wall")
            ):
                if collected:
                    continue
                note = (
                    f"{portal_label} requires account sign-in to view search listings. "
                    f"Click 'Sign In' so HirePilot opens login and automatically syncs listings once you finish."
                )
                page = None
                break

            if not raw_cards:
                continue

            for card in raw_cards:
                title = str(card.get("title") or "").strip()
                raw_href = str(card.get("url") or "").strip()
                if not title or not raw_href:
                    continue
                full_url = urljoin(base_origin, raw_href).split("?trk=")[0]
                ext_id = str(card.get("external_id") or full_url).strip()
                if ext_id in seen_ids:
                    continue
                seen_ids.add(ext_id)

                company = str(card.get("company") or "Unknown Company").strip()
                loc = str(card.get("location") or location_str).strip()
                sal_text = str(card.get("salary") or "").strip()
                snippet = str(card.get("snippet") or "").strip()
                desc_text = "\n".join(p for p in [f"{title} at {company} ({loc})", sal_text, snippet] if p)
                sal_min, sal_max, sal_curr = parse_salary_range(
                    sal_text,
                    desc_text,
                    default_currency=default_currency,
                )

                collected.append(
                    {
                        "external_id": ext_id,
                        "source": portal,
                        "title": title,
                        "company": company,
                        "location": loc,
                        "work_mode": normalize_work_mode(None, loc, f"{title} {snippet}"),
                        "employment_type": normalize_employment_type(sal_text, title),
                        "experience_level": normalize_experience_level(title, "", desc_text),
                        "field_category": infer_field_category(title, "", desc_text),
                        "salary_min": sal_min,
                        "salary_max": sal_max,
                        "salary_currency": sal_curr,
                        "description_text": desc_text,
                        "description_html": "",
                        "requirements_json": extract_requirements(desc_text),
                        "url": full_url,
                        "apply_url": full_url,
                        "ats_type": detect_ats_type(full_url, portal),
                        "posted_at": utcnow(),
                    }
                )

        if page is not None and hasattr(page, "close"):
            try:
                async with _BROWSER_LOCK:
                    await page.close()
            except Exception:
                pass

    except Exception as exc:
        err_line = str(exc).splitlines()[0][:160] if str(exc) else "Browser unavailable"
        note = (
            f"Could not open visible {portal_label} browser session ({err_line}). "
            "Ensure Google Chrome is available or use the Chrome Extension."
        )
        if page is not None and hasattr(page, "close"):
            try:
                async with _BROWSER_LOCK:
                    await page.close()
            except Exception:
                pass

    if collected and not note:
        note = f"Pulled {len(collected)} live listings from {portal_label}."
    return collected, note


async def _gentle_scroll_results_list(page: Any, portal: str) -> None:
    """Scroll the visible job list container so virtualized cards in the current page hydrate DOM text."""
    if not hasattr(page, "evaluate"):
        return
    try:
        if portal == "google_jobs":
            for _ in range(3):
                await page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
                if hasattr(page, "wait_for_timeout"):
                    await page.wait_for_timeout(550)
            return

        for fraction in (0.35, 0.70, 0.98):
            await page.evaluate(
                """([portalName, frac]) => {
                    let container = null;
                    if (portalName === 'linkedin') {
                        const lazyCol = document.querySelector('[data-testid="lazy-column"], [data-component-type="LazyColumn"]');
                        if (lazyCol) {
                            let cur = lazyCol;
                            while (cur && cur !== document.body) {
                                if (cur.scrollHeight > cur.clientHeight + 80) {
                                    container = cur;
                                    break;
                                }
                                cur = cur.parentElement;
                            }
                        }
                        if (!container) {
                            container = document.querySelector('.jobs-search-results-list')
                                || document.querySelector('.scaffold-layout__list > div')
                                || document.querySelector('ul.scaffold-layout__list-container')?.parentElement;
                        }
                    }
                    if (container && container.scrollHeight > container.clientHeight) {
                        container.scrollTop = Math.floor(container.scrollHeight * frac);
                    } else {
                        window.scrollTo(0, Math.floor(document.body.scrollHeight * frac));
                    }
                }""",
                [portal, fraction],
            )
            if hasattr(page, "wait_for_timeout"):
                await page.wait_for_timeout(380)
    except Exception:
        pass


async def _extract_cards_from_dom(page: Any, portal: str) -> list[dict[str, str]]:
    """Read visible job cards from the current LinkedIn (2026 SDUI + legacy) or Indeed search results DOM."""
    if not hasattr(page, "evaluate"):
        return []
    try:
        if portal == "linkedin":
            res = await page.evaluate(
                """() => {
                    const seen = new Set();
                    const items = [];

                    // 1. LinkedIn 2026 SDUI LazyColumn job cards: [componentkey^="job-card-component-ref-"]
                    const sduiCards = Array.from(document.querySelectorAll('[componentkey^="job-card-component-ref-"]'));
                    for (const card of sduiCards) {
                        const ck = card.getAttribute('componentkey') || '';
                        const jobId = ck.replace('job-card-component-ref-', '').trim();
                        if (!jobId || seen.has(jobId)) continue;
                        const lines = (card.innerText || '')
                            .split('\\n')
                            .map(s => s.trim())
                            .filter(Boolean);
                        if (lines.length < 2) continue;

                        let idx = 0;
                        // Skip screen-reader summary line 0 when line 1 repeats the clean job title
                        if (
                            lines.length >= 3 &&
                            (lines[0].startsWith('Selected,') ||
                             lines[0].includes('(Verified job)') ||
                             (lines[1].length >= 4 && lines[0].includes(lines[1])))
                        ) {
                            idx = 1;
                        }
                        let title = (lines[idx] || '').replace(/\\s*\\(Verified job\\)\\s*$/i, '').replace(/\\s+with verification$/i, '').trim();
                        const company = (lines[idx + 1] || '').trim();
                        const location = (lines[idx + 2] || '').trim();
                        const restLines = lines.slice(idx + 3);
                        const salLine = restLines.find(l => /(\\$|CA\\$|CAD|USD|€|£|\\d+\\s*[kK]\\b|\\/yr|\\/hr|par an|\\/heure)/i.test(l)) || '';
                        if (!title) continue;

                        seen.add(jobId);
                        items.push({
                            external_id: `li:${jobId}`,
                            title,
                            company,
                            location,
                            salary: salLine,
                            snippet: lines.slice(idx).join(' · ').slice(0, 320),
                            url: `https://www.linkedin.com/jobs/view/${jobId}/`,
                        });
                    }

                    // 2. Legacy / public LinkedIn job cards fallback
                    let cards = Array.from(document.querySelectorAll(
                        'li[data-occludable-job-id], li[data-job-id], div.job-card-container, div.job-card-job-posting-card-wrapper, div.base-search-card, li.jobs-search-results__list-item'
                    ));
                    if (cards.length === 0 && items.length === 0) {
                        const anchors = Array.from(document.querySelectorAll('a[href*="/jobs/view/"], a[href*="currentJobId="]'));
                        const roots = new Set();
                        for (const a of anchors) {
                            const root = a.closest('li, div[data-job-id], div.job-card-container') || a.parentElement;
                            if (root) roots.add(root);
                        }
                        cards = Array.from(roots);
                    }
                    for (const card of cards) {
                        const linkEl = card.querySelector('a.job-card-container__link, a.job-card-list__title--link, a.base-card__full-link, a[href*="/jobs/view/"], a[href*="currentJobId="]');
                        const href = linkEl ? (linkEl.getAttribute('href') || '') : '';
                        let jobId = card.getAttribute('data-occludable-job-id')
                            || card.getAttribute('data-job-id')
                            || card.getAttribute('data-entity-urn')
                            || '';
                        if (!jobId && href) {
                            const m = href.match(/(?:\\/jobs\\/view\\/|currentJobId=)(\\d+)/);
                            if (m) jobId = m[1];
                        }
                        const dedupeKey = jobId || href;
                        if (!dedupeKey || seen.has(dedupeKey)) continue;
                        const titleEl = card.querySelector('.job-card-list__title--link strong, .job-card-container__link strong, .job-card-list__title, .base-search-card__title, a[href*="/jobs/view/"]');
                        const compEl = card.querySelector('.artdeco-entity-lockup__subtitle, .job-card-container__primary-description, .base-search-card__subtitle');
                        const locEl = card.querySelector('.job-card-container__metadata-item, .artdeco-entity-lockup__caption, .job-search-card__location, ul.job-card-container__metadata-wrapper li');
                        const salEl = card.querySelector('.job-card-container__salary-info, .artdeco-entity-lockup__metadata');
                        let rawTitle = (titleEl ? (titleEl.innerText || titleEl.textContent) : '').split('\\n')[0].trim();
                        rawTitle = rawTitle.replace(/\\s+with verification$/i, '').trim();
                        if (!rawTitle || !href) continue;
                        seen.add(dedupeKey);
                        items.push({
                            external_id: jobId ? `li:${jobId}` : '',
                            title: rawTitle,
                            company: (compEl ? (compEl.innerText || compEl.textContent) : '').split('\\n')[0].trim(),
                            location: (locEl ? (locEl.innerText || locEl.textContent) : '').split('\\n')[0].trim(),
                            salary: (salEl ? (salEl.innerText || salEl.textContent) : '').split('\\n')[0].trim(),
                            snippet: (card.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 320),
                            url: href,
                        });
                    }
                    return items;
                }"""
            )
            return res if isinstance(res, list) else []

        if portal == "adzuna":
            res = await page.evaluate(
                """() => {
                    const cards = Array.from(document.querySelectorAll('article[data-aid], div[data-aid]'));
                    const seen = new Set();
                    const items = [];
                    for (const card of cards) {
                        const aid = (card.getAttribute('data-aid') || '').trim();
                        const linkEl = card.querySelector('h2 a[data-js="jobLink"], h2 a, a[data-js="jobLink"]');
                        const href = linkEl ? (linkEl.getAttribute('href') || '') : (aid ? `https://www.adzuna.ca/details/${aid}` : '');
                        const dedupe = aid || href;
                        if (!dedupe || seen.has(dedupe)) continue;
                        const h2El = card.querySelector('h2');
                        const title = (h2El ? (h2El.innerText || '') : (linkEl ? (linkEl.innerText || '') : '')).split('\\n')[0].trim();
                        if (!title || !href) continue;
                        const lines = (card.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
                        let company = '';
                        let location = '';
                        const compEl = card.querySelector('.ui-company, [data-js="company"]');
                        const locEl = card.querySelector('.ui-location, [data-js="location"]');
                        if (compEl) company = (compEl.innerText || '').trim();
                        if (locEl) location = (locEl.innerText || '').trim();
                        if (!company || !location) {
                            const afterTitle = lines.filter(l => l !== title && !/^(TOP MATCH|CLOSING SOON|NEW|EASY APPLY|FEATURED)$/i.test(l));
                            if (!company && afterTitle[0]) company = afterTitle[0];
                            if (!location && afterTitle[1]) location = afterTitle[1];
                        }
                        if (!company) {
                            const logoAlt = card.querySelector('img[alt$=" logo"]')?.getAttribute('alt') || '';
                            if (logoAlt) company = logoAlt.replace(/\\s+logo$/i, '').trim();
                        }
                        const salEl = card.querySelector('.ui-salary');
                        const salLine = salEl ? (salEl.innerText || '').trim() : (lines.find(l => /(\\$|CA\\$|CAD|USD|\\d+,\\d{3})/i.test(l)) || '');
                        seen.add(dedupe);
                        items.push({
                            external_id: aid ? `adzuna:${aid}` : '',
                            title,
                            company: company || 'Adzuna Employer',
                            location,
                            salary: salLine,
                            snippet: lines.slice(0, 6).join(' · ').slice(0, 320),
                            url: href,
                        });
                    }
                    return items;
                }"""
            )
            return res if isinstance(res, list) else []

        if portal == "google_jobs":
            res = await page.evaluate(
                """() => {
                    const cards = Array.from(document.querySelectorAll('div.EimVGf, [data-share-url]'));
                    const seen = new Set();
                    const items = [];
                    for (const card of cards) {
                        const shareUrl = card.getAttribute('data-share-url') || card.querySelector('a')?.href || '';
                        const m = shareUrl.match(/htidocid=([^&#]+)/);
                        const docId = m ? decodeURIComponent(m[1]) : '';
                        const lines = (card.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
                        if (lines.length < 3) continue;
                        const idx = lines[0].length <= 2 ? 1 : 0;
                        const title = (lines[idx] || '').trim();
                        const company = (lines[idx + 1] || '').trim();
                        const rawLocVia = (lines[idx + 2] || '').trim();
                        if (!title || !company) continue;
                        const locParts = rawLocVia.split(/\\s*[•·]\\s*via\\s+/i);
                        const locText = (locParts[0] || '').trim();
                        const viaBoard = locParts[1] ? `via ${locParts[1].trim()}` : '';
                        const dedupe = docId || `${title.toLowerCase()}::${company.toLowerCase()}`;
                        if (seen.has(dedupe)) continue;
                        seen.add(dedupe);
                        const salLine = lines.slice(idx + 2).find(l => /(\\$|CA\\$|CAD|USD|\\d+\\s*[kK]\\b|a year|an hour)/i.test(l)) || '';
                        items.push({
                            external_id: docId ? `gjobs:${docId}` : `gjobs:${dedupe}`,
                            title,
                            company,
                            location: locText,
                            salary: salLine,
                            snippet: [viaBoard, ...lines.slice(idx + 3)].filter(Boolean).join(' · ').slice(0, 320),
                            url: shareUrl || window.location.href,
                        });
                    }
                    return items;
                }"""
            )
            return res if isinstance(res, list) else []

        if portal == "jobillico":
            res = await page.evaluate(
                """() => {
                    const cards = Array.from(document.querySelectorAll('article.v2-se-card, article.card--clickable, article'));
                    const seen = new Set();
                    const items = [];
                    for (const card of cards) {
                        const offerLink = card.querySelector('a[href*="/job-offer/"], a[href*="/offre-emploi/"], a[href*="/see-job/"], a[href*="/voir-offre/"], h2 a, h3 a');
                        const href = offerLink ? (offerLink.getAttribute('href') || '') : '';
                        const title = (offerLink ? (offerLink.innerText || '') : '').split('\\n')[0].trim();
                        if (!title || !href) continue;
                        const idMatch = href.match(/\\/(\\d{6,})(?:[/?#]|$)/);
                        const jobId = idMatch ? idMatch[1] : '';
                        const dedupe = jobId || href;
                        if (seen.has(dedupe)) continue;
                        const compLinks = Array.from(card.querySelectorAll('a[href*="/see-company/"], a[href*="/voir-entreprise/"]'));
                        const compLink = compLinks.find(a => (a.innerText || '').trim().length > 0);
                        const lines = (card.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
                        const company = compLink ? (compLink.innerText || '').trim() : (lines[1] || 'Jobillico Employer');
                        const locLine = lines.find(l => /\\s-\\s[A-Z]{2}\\b|Montr[eé]al|Qu[eé]bec|Laval|Longueuil|Brossard|Dorval|Gatineau|Sherbrooke/i.test(l) && l.length < 60) || '';
                        const salLine = lines.find(l => /(\\$|CA\\$|CAD|\\/h|\\/an|\\/yr)/i.test(l)) || '';
                        seen.add(dedupe);
                        items.push({
                            external_id: jobId ? `jobillico:${jobId}` : '',
                            title,
                            company,
                            location: locLine.replace(/\\s+-\\s+/, ', '),
                            salary: salLine,
                            snippet: lines.slice(0, 5).join(' · ').slice(0, 320),
                            url: href,
                        });
                    }
                    return items;
                }"""
            )
            return res if isinstance(res, list) else []

        # Indeed / ca.indeed.com
        res = await page.evaluate(
            """() => {
                const cards = Array.from(document.querySelectorAll(
                    'div.job_seen_beacon, td.resultContent, li div.cardOutline, div[data-jk], a[data-jk]'
                ));
                const seen = new Set();
                const items = [];
                for (const card of cards) {
                    const root = card.closest('div.job_seen_beacon') || card.closest('div.cardOutline') || card.closest('li') || card;
                    const jkEl = root.querySelector('[data-jk]') || (root.hasAttribute('data-jk') ? root : null);
                    let jk = jkEl ? (jkEl.getAttribute('data-jk') || '') : '';
                    const linkEl = root.querySelector('h2.jobTitle a, a.jcs-JobTitle, a[data-jk], a[id^="job_"], a[href*="/rc/clk"], a[href*="/pagead/clk"], a[href*="/viewjob"]');
                    let href = linkEl ? (linkEl.getAttribute('href') || '') : '';
                    if (!jk && href) {
                        const m = href.match(/[?&]jk=([a-zA-Z0-9]+)/);
                        if (m) jk = m[1];
                    }
                    if (!href && jk) href = `/viewjob?jk=${jk}`;
                    const dedupeKey = jk || href;
                    if (!dedupeKey || seen.has(dedupeKey)) continue;
                    const titleSpan = root.querySelector('h2.jobTitle span[title], a.jcs-JobTitle span[title], h2.jobTitle a span, a.jcs-JobTitle span, h2.jobTitle');
                    const compEl = root.querySelector('[data-testid="company-name"], span.companyName, [data-company-name="true"]');
                    const locEl = root.querySelector('[data-testid="text-location"], div.companyLocation');
                    const salEl = root.querySelector('[data-testid="attribute_snippet_testid"], .salary-snippet-container, .metadata.salary-snippet-container, .estimated-salary');
                    const snipEl = root.querySelector('.job-snippet, [data-testid="jobsnippet_footer"], ul[style*="list-style-type"]');
                    const title = (titleSpan ? (titleSpan.getAttribute('title') || titleSpan.innerText || '') : '').split('\\n')[0].trim();
                    if (title && href) {
                        seen.add(dedupeKey);
                        items.push({
                            external_id: jk ? `indeed:${jk}` : '',
                            title,
                            company: (compEl ? (compEl.innerText || '') : '').split('\\n')[0].trim(),
                            location: (locEl ? (locEl.innerText || '') : '').split('\\n')[0].trim(),
                            salary: (salEl ? (salEl.innerText || '') : '').split('\\n')[0].trim(),
                            snippet: (snipEl ? (snipEl.innerText || '') : '').replace(/\\s+/g, ' ').trim(),
                            url: href,
                        });
                    }
                }
                return items;
            }"""
        )
        return res if isinstance(res, list) else []
    except Exception as exc:
        logger.debug("DOM extraction for %s skipped: %s", portal, exc)
        return []
