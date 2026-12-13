"""Compliant live public job discovery aggregator across legitimate public JSON & ATS APIs.

Compliance note:
- Uses ONLY official/public JSON job board feeds and public ATS posting APIs
  (Remotive, Arbeitnow, The Muse, Greenhouse, Lever, Ashby, and optional Adzuna API).
- NEVER scrapes behind login walls, NEVER solves or bypasses CAPTCHAs or anti-bot checks,
  and NEVER crawls LinkedIn or Indeed.
"""

import asyncio
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.models import JobPosting, UserProfile, utcnow
from backend.app.schemas import JobDiscoverRequest
from backend.app.services.job_scoring import (
    compute_match_score,
    detect_ats_type,
    extract_requirements,
    html_to_clean_text,
    infer_field_category,
    normalize_employment_type,
    normalize_experience_level,
    normalize_work_mode,
    parse_salary_range,
)

logger = logging.getLogger(__name__)

DEFAULT_GREENHOUSE_BOARDS: list[str] = [
    "anthropic",
    "stripe",
    "cloudflare",
    "figma",
    "vercel",
    "scaleai",
    "databricks",
    "discord",
]

DEFAULT_LEVER_BOARDS: list[str] = [
    "palantir",
    "mistral",
    "zoox",
    "plaid",
    "shieldai",
]

DEFAULT_ASHBY_BOARDS: list[str] = [
    "linear",
    "notion",
    "perplexity",
    "ramp",
    "cursor",
]

COMPANY_DISPLAY_NAMES: dict[str, str] = {
    "anthropic": "Anthropic",
    "stripe": "Stripe",
    "cloudflare": "Cloudflare",
    "figma": "Figma",
    "vercel": "Vercel",
    "scaleai": "Scale AI",
    "databricks": "Databricks",
    "discord": "Discord",
    "palantir": "Palantir",
    "mistral": "Mistral AI",
    "zoox": "Zoox",
    "plaid": "Plaid",
    "shieldai": "Shield AI",
    "linear": "Linear",
    "notion": "Notion",
    "perplexity": "Perplexity",
    "ramp": "Ramp",
    "cursor": "Cursor (Anysphere)",
}

ALL_PUBLIC_SOURCES = {"remotive", "arbeitnow", "themuse", "greenhouse", "lever", "ashby", "adzuna"}

HTTP_HEADERS = {
    "User-Agent": "HirePilot-Local-AI/1.0 (Compliant-Public-Job-Board-Client)",
    "Accept": "application/json",
}


def normalize_source_key(raw_source: str) -> Optional[str]:
    """Normalize UI or API source labels (e.g. 'Greenhouse Boards', 'The Muse') to canonical keys."""
    s = (raw_source or "").strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    if not s:
        return None
    if "remotive" in s:
        return "remotive"
    if "arbeitnow" in s:
        return "arbeitnow"
    if "muse" in s:
        return "themuse"
    if "greenhouse" in s:
        return "greenhouse"
    if "lever" in s:
        return "lever"
    if "ashby" in s:
        return "ashby"
    if "adzuna" in s:
        return "adzuna"
    return s


def parse_datetime_any(raw_val: Any) -> Optional[datetime]:
    """Parse ISO-8601 strings or Unix second/millisecond timestamps into naive UTC datetimes."""
    if raw_val is None or raw_val == "":
        return None
    try:
        if isinstance(raw_val, datetime):
            if raw_val.tzinfo is not None:
                return raw_val.astimezone(timezone.utc).replace(tzinfo=None)
            return raw_val
        if isinstance(raw_val, (int, float)):
            ts = float(raw_val)
            if ts > 1e11:  # Milliseconds (e.g. Lever createdAt)
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)
        if isinstance(raw_val, str):
            val = raw_val.strip()
            if val.isdigit():
                ts = float(val)
                if ts > 1e11:
                    ts /= 1000.0
                return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)
            if val.endswith("Z"):
                val = val[:-1] + "+00:00"
            dt = datetime.fromisoformat(val)
            if dt.tzinfo is not None:
                return dt.astimezone(timezone.utc).replace(tzinfo=None)
            return dt
    except Exception:
        return None
    return None


def _resolve_company_boards(raw_boards: Any) -> dict[str, list[str]]:
    """Merge user-supplied company ATS slugs with curated default tech boards."""
    gh = list(DEFAULT_GREENHOUSE_BOARDS)
    lv = list(DEFAULT_LEVER_BOARDS)
    ab = list(DEFAULT_ASHBY_BOARDS)

    def _clean_slugs(items: Any) -> list[str]:
        if isinstance(items, str):
            items = [x.strip() for x in items.split(",")]
        if not isinstance(items, list):
            return []
        cleaned: list[str] = []
        for item in items:
            slug = re.sub(r"[^a-zA-Z0-9_-]", "", str(item).strip().lower())
            if slug:
                cleaned.append(slug)
        return cleaned

    if isinstance(raw_boards, dict):
        if "greenhouse" in raw_boards and raw_boards["greenhouse"]:
            user_gh = _clean_slugs(raw_boards["greenhouse"])
            gh = list(dict.fromkeys(user_gh + gh))
        if "lever" in raw_boards and raw_boards["lever"]:
            user_lv = _clean_slugs(raw_boards["lever"])
            lv = list(dict.fromkeys(user_lv + lv))
        if "ashby" in raw_boards and raw_boards["ashby"]:
            user_ab = _clean_slugs(raw_boards["ashby"])
            ab = list(dict.fromkeys(user_ab + ab))
    elif hasattr(raw_boards, "model_dump"):
        return _resolve_company_boards(raw_boards.model_dump())
    elif isinstance(raw_boards, list) and raw_boards:
        extra = _clean_slugs(raw_boards)
        gh = list(dict.fromkeys(extra + gh))
        lv = list(dict.fromkeys(extra + lv))
        ab = list(dict.fromkeys(extra + ab))

    return {"greenhouse": gh, "lever": lv, "ashby": ab}


def _prioritize_board_items(
    items: list[dict[str, Any]],
    title_key: str,
    query_terms: list[str],
    per_board_cap: int = 40,
) -> list[dict[str, Any]]:
    """Prioritize board postings matching query terms before capping per-board volume."""
    if len(items) <= per_board_cap:
        return items
    if not query_terms:
        return items[:per_board_cap]

    lowered_terms = [t.lower() for t in query_terms if t.strip()]
    prioritized: list[dict[str, Any]] = []
    rest: list[dict[str, Any]] = []
    for item in items:
        title_val = str(item.get(title_key) or "").lower()
        if any(
            term in title_val or all(tok in title_val for tok in term.split() if len(tok) > 1)
            for term in lowered_terms
        ):
            prioritized.append(item)
        else:
            rest.append(item)

    combined = prioritized + rest
    return combined[: max(per_board_cap, min(len(prioritized), 80))]


def parse_remotive_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize Remotive Public API JSON payload into job dicts."""
    jobs_raw = payload.get("jobs") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    results: list[dict[str, Any]] = []
    for item in jobs_raw[:120]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or "").strip()
        if not title or not url:
            continue
        company = str(item.get("company_name") or "Unknown Company").strip()
        location = str(item.get("candidate_required_location") or "Remote").strip()
        desc_html = str(item.get("description") or "")
        desc_text = html_to_clean_text(desc_html)
        sal_min, sal_max, sal_curr = parse_salary_range(item.get("salary"), desc_text)
        tags = [str(t) for t in (item.get("tags") or []) if t]
        category = str(item.get("category") or "")

        results.append(
            {
                "external_id": str(item.get("id") or url),
                "source": "remotive",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode("remote", location, title, is_remote_flag=True),
                "employment_type": normalize_employment_type(str(item.get("job_type") or ""), title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, category, desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": desc_html,
                "requirements_json": extract_requirements(desc_text, tags=tags),
                "url": url,
                "apply_url": url,
                "ats_type": detect_ats_type(url, "remotive"),
                "posted_at": parse_datetime_any(item.get("publication_date")),
            }
        )
    return results


def parse_arbeitnow_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize Arbeitnow Public API JSON payload into job dicts."""
    jobs_raw = payload.get("data") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    results: list[dict[str, Any]] = []
    for item in jobs_raw[:120]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or "").strip()
        if not title or not url:
            continue
        company = str(item.get("company_name") or "Unknown Company").strip()
        is_remote = bool(item.get("remote"))
        location = str(item.get("location") or ("Remote" if is_remote else "Europe")).strip()
        desc_html = str(item.get("description") or "")
        desc_text = html_to_clean_text(desc_html)
        tags = [str(t) for t in (item.get("tags") or []) if t]
        job_types = " ".join(str(jt) for jt in (item.get("job_types") or []) if jt)
        sal_min, sal_max, sal_curr = parse_salary_range(None, desc_text, default_currency="EUR")

        results.append(
            {
                "external_id": str(item.get("slug") or url),
                "source": "arbeitnow",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(
                    "remote" if is_remote else None,
                    location,
                    title,
                    is_remote_flag=is_remote,
                ),
                "employment_type": normalize_employment_type(job_types, title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, " ".join(tags), desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": desc_html,
                "requirements_json": extract_requirements(desc_text, tags=tags),
                "url": url,
                "apply_url": url,
                "ats_type": detect_ats_type(url, "arbeitnow"),
                "posted_at": parse_datetime_any(item.get("created_at")),
            }
        )
    return results


def parse_themuse_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize The Muse Public API JSON payload into job dicts."""
    jobs_raw = payload.get("results") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    results: list[dict[str, Any]] = []
    for item in jobs_raw[:100]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("name") or "").strip()
        refs = item.get("refs") if isinstance(item.get("refs"), dict) else {}
        url = str(refs.get("landing_page") or "").strip()
        if not title or not url:
            continue
        comp_obj = item.get("company") if isinstance(item.get("company"), dict) else {}
        company = str(comp_obj.get("name") or "Unknown Company").strip()
        locs = [
            str(loc.get("name")).strip()
            for loc in (item.get("locations") or [])
            if isinstance(loc, dict) and loc.get("name")
        ]
        location = "; ".join(locs[:2]) if locs else "Remote"
        cats = [
            str(c.get("name")).strip()
            for c in (item.get("categories") or [])
            if isinstance(c, dict) and c.get("name")
        ]
        levels = [
            str(lv.get("short_name") or lv.get("name")).strip()
            for lv in (item.get("levels") or [])
            if isinstance(lv, dict) and (lv.get("short_name") or lv.get("name"))
        ]
        desc_html = str(item.get("contents") or "")
        desc_text = html_to_clean_text(desc_html)
        sal_min, sal_max, sal_curr = parse_salary_range(None, desc_text)

        results.append(
            {
                "external_id": str(item.get("id") or url),
                "source": "themuse",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(None, location, title),
                "employment_type": normalize_employment_type(
                    "internship" if any("intern" in lv.lower() for lv in levels) else "full-time",
                    title,
                ),
                "experience_level": normalize_experience_level(
                    title,
                    levels[0] if levels else "",
                    desc_text,
                ),
                "field_category": infer_field_category(title, " ".join(cats), desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": desc_html,
                "requirements_json": extract_requirements(desc_text, tags=cats),
                "url": url,
                "apply_url": url,
                "ats_type": detect_ats_type(url, "themuse"),
                "posted_at": parse_datetime_any(item.get("publication_date")),
            }
        )
    return results


def parse_greenhouse_payload(
    payload: dict[str, Any],
    slug: str,
    query_terms: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """Normalize Greenhouse public board postings into job dicts."""
    jobs_raw = payload.get("jobs") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    company = COMPANY_DISPLAY_NAMES.get(
        slug.lower(),
        slug.replace("-", " ").replace("_", " ").title(),
    )
    selected = _prioritize_board_items(jobs_raw, "title", query_terms or [], per_board_cap=40)

    results: list[dict[str, Any]] = []
    for item in selected:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url = str(item.get("absolute_url") or "").strip()
        if not title or not url:
            continue
        loc_obj = item.get("location") if isinstance(item.get("location"), dict) else {}
        location = str(loc_obj.get("name") or "Remote").strip()
        depts = [
            str(d.get("name")).strip()
            for d in (item.get("departments") or [])
            if isinstance(d, dict) and d.get("name")
        ]
        desc_html = str(item.get("content") or "")
        desc_text = html_to_clean_text(desc_html)
        sal_min, sal_max, sal_curr = parse_salary_range(None, desc_text)

        results.append(
            {
                "external_id": f"{slug}:{item.get('id') or url}",
                "source": "greenhouse",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(None, location, title),
                "employment_type": normalize_employment_type("", title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, " ".join(depts), desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": desc_html,
                "requirements_json": extract_requirements(desc_text, tags=depts),
                "url": url,
                "apply_url": url,
                "ats_type": "greenhouse",
                "posted_at": parse_datetime_any(item.get("updated_at") or item.get("first_published")),
            }
        )
    return results


def parse_lever_payload(
    payload: Any,
    slug: str,
    query_terms: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """Normalize Lever public postings array into job dicts."""
    if not isinstance(payload, list):
        return []

    company = COMPANY_DISPLAY_NAMES.get(
        slug.lower(),
        slug.replace("-", " ").replace("_", " ").title(),
    )
    selected = _prioritize_board_items(payload, "text", query_terms or [], per_board_cap=40)

    results: list[dict[str, Any]] = []
    for item in selected:
        if not isinstance(item, dict):
            continue
        title = str(item.get("text") or item.get("title") or "").strip()
        url = str(item.get("hostedUrl") or "").strip()
        apply_url = str(item.get("applyUrl") or url).strip()
        if not title or not url:
            continue

        cats = item.get("categories") if isinstance(item.get("categories"), dict) else {}
        location = str(cats.get("location") or "Remote").strip()
        commitment = str(cats.get("commitment") or "")
        dept = str(cats.get("department") or cats.get("team") or "")
        workplace = str(item.get("workplaceType") or "")

        lists_html = "\n".join(
            f"<h4>{lst.get('text', '')}</h4>{lst.get('content', '')}"
            for lst in (item.get("lists") or [])
            if isinstance(lst, dict)
        )
        desc_html = f"{item.get('description') or ''}\n{lists_html}".strip()
        plain = str(item.get("descriptionPlain") or "").strip()
        lists_plain = html_to_clean_text(lists_html)
        desc_text = f"{plain}\n\n{lists_plain}".strip() if plain else html_to_clean_text(desc_html)

        sal_min: Optional[int] = None
        sal_max: Optional[int] = None
        sal_curr = "USD"
        sal_obj = item.get("salaryRange")
        if isinstance(sal_obj, dict) and (sal_obj.get("min") or sal_obj.get("max")):
            try:
                sal_min = int(sal_obj["min"]) if sal_obj.get("min") else None
                sal_max = int(sal_obj["max"]) if sal_obj.get("max") else sal_min
                sal_curr = str(sal_obj.get("currency") or "USD").upper()
            except (TypeError, ValueError):
                sal_min, sal_max, sal_curr = parse_salary_range(None, desc_text)
        else:
            sal_min, sal_max, sal_curr = parse_salary_range(None, desc_text)

        results.append(
            {
                "external_id": f"{slug}:{item.get('id') or url}",
                "source": "lever",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(workplace, location, title),
                "employment_type": normalize_employment_type(commitment, title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, dept, desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": desc_html,
                "requirements_json": extract_requirements(desc_text, tags=[dept] if dept else None),
                "url": url,
                "apply_url": apply_url,
                "ats_type": "lever",
                "posted_at": parse_datetime_any(item.get("createdAt")),
            }
        )
    return results


def parse_ashby_payload(
    payload: dict[str, Any],
    slug: str,
    query_terms: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """Normalize Ashby public job board JSON payload into job dicts."""
    jobs_raw = payload.get("jobs") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    company = COMPANY_DISPLAY_NAMES.get(
        slug.lower(),
        slug.replace("-", " ").replace("_", " ").title(),
    )
    listed_jobs = [j for j in jobs_raw if isinstance(j, dict) and j.get("isListed", True) is not False]
    selected = _prioritize_board_items(listed_jobs, "title", query_terms or [], per_board_cap=40)

    results: list[dict[str, Any]] = []
    for item in selected:
        title = str(item.get("title") or "").strip()
        url = str(item.get("jobUrl") or f"https://jobs.ashbyhq.com/{slug}/{item.get('id', '')}").strip()
        apply_url = str(item.get("applyUrl") or url).strip()
        if not title or not url:
            continue

        location = str(item.get("location") or "Remote").strip()
        is_remote = item.get("isRemote") if isinstance(item.get("isRemote"), bool) else None
        workplace = str(item.get("workplaceType") or "")
        emp_type = str(item.get("employmentType") or "")
        dept = str(item.get("department") or item.get("team") or "")
        desc_html = str(item.get("descriptionHtml") or "")
        desc_text = str(item.get("descriptionPlain") or "").strip() or html_to_clean_text(desc_html)

        comp = item.get("compensation") if isinstance(item.get("compensation"), dict) else {}
        comp_summary = str(comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary") or "")
        sal_min, sal_max, sal_curr = parse_salary_range(comp_summary, desc_text)

        results.append(
            {
                "external_id": f"{slug}:{item.get('id') or url}",
                "source": "ashby",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(workplace, location, title, is_remote_flag=is_remote),
                "employment_type": normalize_employment_type(emp_type, title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, dept, desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": desc_html,
                "requirements_json": extract_requirements(desc_text, tags=[dept] if dept else None),
                "url": url,
                "apply_url": apply_url,
                "ats_type": "ashby",
                "posted_at": parse_datetime_any(item.get("publishedAt")),
            }
        )
    return results


def parse_adzuna_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize optional Adzuna public API JSON payload into job dicts."""
    jobs_raw = payload.get("results") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    results: list[dict[str, Any]] = []
    for item in jobs_raw[:60]:
        if not isinstance(item, dict):
            continue
        title = html_to_clean_text(str(item.get("title") or "")).strip()
        url = str(item.get("redirect_url") or "").strip()
        if not title or not url:
            continue
        comp_obj = item.get("company") if isinstance(item.get("company"), dict) else {}
        company = str(comp_obj.get("display_name") or "Unknown Company").strip()
        loc_obj = item.get("location") if isinstance(item.get("location"), dict) else {}
        location = str(loc_obj.get("display_name") or "United States").strip()
        cat_obj = item.get("category") if isinstance(item.get("category"), dict) else {}
        cat_label = str(cat_obj.get("label") or "")
        desc_text = html_to_clean_text(str(item.get("description") or ""))

        sal_min = int(item["salary_min"]) if isinstance(item.get("salary_min"), (int, float)) else None
        sal_max = int(item["salary_max"]) if isinstance(item.get("salary_max"), (int, float)) else sal_min

        results.append(
            {
                "external_id": str(item.get("id") or url),
                "source": "adzuna",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(None, location, title),
                "employment_type": normalize_employment_type(str(item.get("contract_time") or ""), title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, cat_label, desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": "USD",
                "description_text": desc_text,
                "description_html": "",
                "requirements_json": extract_requirements(desc_text),
                "url": url,
                "apply_url": url,
                "ats_type": detect_ats_type(url, "adzuna"),
                "posted_at": parse_datetime_any(item.get("created")),
            }
        )
    return results


def matches_discovery_filters(job: dict[str, Any], req: JobDiscoverRequest) -> bool:
    """Return True if a normalized job dict satisfies all user-supplied discovery filters."""
    title_low = str(job.get("title") or "").lower()
    field_low = str(job.get("field_category") or "").lower()
    loc_low = str(job.get("location") or "").lower()
    desc_low = str(job.get("description_text") or "").lower()
    work_mode = str(job.get("work_mode") or "").lower()
    emp_type = str(job.get("employment_type") or "").lower()
    exp_level = str(job.get("experience_level") or "").lower()

    # 1. Titles filter
    if req.titles:
        title_hay = f"{title_low} {field_low}"
        matched_title = False
        for raw_t in req.titles:
            q = raw_t.strip().lower()
            if not q:
                continue
            if q in title_low:
                matched_title = True
                break
            tokens = [tok for tok in re.findall(r"[a-z0-9+#.]+", q) if len(tok) > 1]
            if tokens and all(tok in title_hay for tok in tokens):
                matched_title = True
                break
        if not matched_title:
            return False

    # 2. Fields / industries filter
    if req.fields:
        field_hay = f"{field_low} {title_low} {desc_low[:600]}"
        if not any(f.strip().lower() in field_hay for f in req.fields if f.strip()):
            return False

    # 3. Locations filter
    if req.locations:
        us_aliases = {"us", "usa", "united states", "u.s.", "u.s.a."}
        loc_matched = False
        for raw_loc in req.locations:
            ql = raw_loc.strip().lower()
            if not ql or ql in {"any", "anywhere", "worldwide", "global"}:
                loc_matched = True
                break
            if ql == "remote" and (work_mode == "remote" or "remote" in loc_low):
                loc_matched = True
                break
            if ql in loc_low:
                loc_matched = True
                break
            if ql in us_aliases and any(
                alias in loc_low for alias in ("usa", "united states", "us", "anywhere", "worldwide", "north america")
            ):
                loc_matched = True
                break
        if not loc_matched:
            return False

    # 4. Work modes filter
    if req.work_modes:
        allowed_modes = {normalize_work_mode(m) for m in req.work_modes if m.strip()}
        if allowed_modes and work_mode not in allowed_modes:
            return False

    # 5. Employment types filter
    if req.employment_types:
        allowed_emp = {normalize_employment_type(e) for e in req.employment_types if e.strip()}
        if allowed_emp and emp_type not in allowed_emp:
            return False

    # 6. Experience levels filter
    if req.experience_levels:
        allowed_exp = {
            normalize_experience_level(raw_level=lv) for lv in req.experience_levels if lv.strip()
        }
        if allowed_exp and exp_level not in allowed_exp:
            return False

    # 7. Minimum salary filter
    if req.min_salary and req.min_salary > 0:
        sal_max = job.get("salary_max")
        sal_min = job.get("salary_min")
        effective_sal = sal_max if sal_max is not None else sal_min
        if effective_sal is None or int(effective_sal) < int(req.min_salary):
            return False

    # 8. Keywords filter
    if req.keywords:
        reqs_str = " ".join(str(r) for r in (job.get("requirements_json") or [])).lower()
        kw_hay = f"{title_low} {reqs_str} {desc_low}"
        if not any(kw.strip().lower() in kw_hay for kw in req.keywords if kw.strip()):
            return False

    # 9. Posted within days filter
    if req.posted_within_days and req.posted_within_days > 0:
        cutoff = utcnow() - timedelta(days=int(req.posted_within_days))
        posted_dt = job.get("posted_at")
        if isinstance(posted_dt, datetime) and posted_dt < cutoff:
            return False

    return True


async def _fetch_json_safe(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    url: str,
    params: Optional[dict[str, Any]] = None,
    source_label: str = "",
) -> Any:
    """Fetch JSON from a public API endpoint with semaphore concurrency and graceful error handling."""
    async with semaphore:
        try:
            resp = await client.get(url, params=params)
            if resp.status_code == 404:
                return None
            if resp.status_code >= 400:
                logger.warning("Source %s (%s) returned HTTP %d", source_label, url, resp.status_code)
                return None
            return resp.json()
        except Exception as exc:
            logger.warning("Source %s (%s) failed gracefully: %s", source_label, url, exc)
            return None


async def fetch_all_public_sources(
    req: JobDiscoverRequest,
    http_client: Optional[httpx.AsyncClient] = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Concurrently fetch and normalize live jobs across enabled public APIs."""
    enabled_sources: set[str] = set()
    if req.sources:
        for s in req.sources:
            norm_s = normalize_source_key(s)
            if norm_s in ALL_PUBLIC_SOURCES:
                enabled_sources.add(norm_s)
    if not enabled_sources:
        enabled_sources = {"remotive", "arbeitnow", "themuse", "greenhouse", "lever", "ashby"}
        if os.getenv("ADZUNA_APP_ID") and os.getenv("ADZUNA_APP_KEY"):
            enabled_sources.add("adzuna")

    boards = _resolve_company_boards(req.company_boards)
    query_terms = list(dict.fromkeys([*req.titles, *req.keywords]))
    semaphore = asyncio.Semaphore(8)

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(
        timeout=httpx.Timeout(10.0, connect=5.0),
        headers=HTTP_HEADERS,
        follow_redirects=True,
    )

    source_breakdown: dict[str, int] = {src: 0 for src in sorted(enabled_sources)}
    tasks: list[tuple[str, Optional[str], asyncio.Task[Any]]] = []

    try:
        if "remotive" in enabled_sources:
            remotive_params: dict[str, Any] = {"limit": 100}
            if len(req.titles) == 1 and len(req.titles[0].split()) == 1:
                remotive_params["search"] = req.titles[0]
            tasks.append(
                (
                    "remotive",
                    None,
                    asyncio.create_task(
                        _fetch_json_safe(
                            client,
                            semaphore,
                            "https://remotive.com/api/remote-jobs",
                            params=remotive_params,
                            source_label="remotive",
                        )
                    ),
                )
            )

        if "arbeitnow" in enabled_sources:
            tasks.append(
                (
                    "arbeitnow",
                    None,
                    asyncio.create_task(
                        _fetch_json_safe(
                            client,
                            semaphore,
                            "https://www.arbeitnow.com/api/job-board-api",
                            source_label="arbeitnow",
                        )
                    ),
                )
            )

        if "themuse" in enabled_sources:
            tasks.append(
                (
                    "themuse",
                    None,
                    asyncio.create_task(
                        _fetch_json_safe(
                            client,
                            semaphore,
                            "https://www.themuse.com/api/public/jobs",
                            params={"page": 1},
                            source_label="themuse",
                        )
                    ),
                )
            )

        if "greenhouse" in enabled_sources:
            for slug in boards["greenhouse"]:
                tasks.append(
                    (
                        "greenhouse",
                        slug,
                        asyncio.create_task(
                            _fetch_json_safe(
                                client,
                                semaphore,
                                f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
                                params={"content": "true"},
                                source_label=f"greenhouse:{slug}",
                            )
                        ),
                    )
                )

        if "lever" in enabled_sources:
            for slug in boards["lever"]:
                tasks.append(
                    (
                        "lever",
                        slug,
                        asyncio.create_task(
                            _fetch_json_safe(
                                client,
                                semaphore,
                                f"https://api.lever.co/v0/postings/{slug}",
                                params={"mode": "json"},
                                source_label=f"lever:{slug}",
                            )
                        ),
                    )
                )

        if "ashby" in enabled_sources:
            for slug in boards["ashby"]:
                tasks.append(
                    (
                        "ashby",
                        slug,
                        asyncio.create_task(
                            _fetch_json_safe(
                                client,
                                semaphore,
                                f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
                                params={"includeCompensation": "true"},
                                source_label=f"ashby:{slug}",
                            )
                        ),
                    )
                )

        adzuna_id = os.getenv("ADZUNA_APP_ID", "").strip()
        adzuna_key = os.getenv("ADZUNA_APP_KEY", "").strip()
        if "adzuna" in enabled_sources and adzuna_id and adzuna_key:
            adzuna_params: dict[str, Any] = {
                "app_id": adzuna_id,
                "app_key": adzuna_key,
                "results_per_page": 50,
                "content-type": "application/json",
            }
            if req.titles:
                adzuna_params["what_or"] = " ".join(req.titles[:3])
            tasks.append(
                (
                    "adzuna",
                    None,
                    asyncio.create_task(
                        _fetch_json_safe(
                            client,
                            semaphore,
                            "https://api.adzuna.com/v1/api/jobs/us/search/1",
                            params=adzuna_params,
                            source_label="adzuna",
                        )
                    ),
                )
            )
        elif "adzuna" in source_breakdown and not (adzuna_id and adzuna_key):
            source_breakdown.pop("adzuna", None)

        if tasks:
            await asyncio.gather(*(t[2] for t in tasks), return_exceptions=True)

        all_jobs: list[dict[str, Any]] = []
        for src, slug, task in tasks:
            if task.cancelled() or task.exception() is not None:
                continue
            payload = task.result()
            if payload is None:
                continue

            parsed: list[dict[str, Any]] = []
            try:
                if src == "remotive":
                    parsed = parse_remotive_payload(payload)
                elif src == "arbeitnow":
                    parsed = parse_arbeitnow_payload(payload)
                elif src == "themuse":
                    parsed = parse_themuse_payload(payload)
                elif src == "greenhouse" and slug:
                    parsed = parse_greenhouse_payload(payload, slug, query_terms=query_terms)
                elif src == "lever" and slug:
                    parsed = parse_lever_payload(payload, slug, query_terms=query_terms)
                elif src == "ashby" and slug:
                    parsed = parse_ashby_payload(payload, slug, query_terms=query_terms)
                elif src == "adzuna":
                    parsed = parse_adzuna_payload(payload)
            except Exception as exc:
                logger.warning("Failed parsing payload for %s (%s): %s", src, slug, exc)
                parsed = []

            source_breakdown[src] = source_breakdown.get(src, 0) + len(parsed)
            all_jobs.extend(parsed)

        return all_jobs, source_breakdown
    finally:
        if owns_client:
            await client.aclose()


def _canonical_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


async def discover_and_persist_jobs(
    db: Session,
    req: JobDiscoverRequest,
    profile: Optional[UserProfile] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> tuple[int, int, dict[str, int], list[JobPosting]]:
    """Fetch, deduplicate, score, filter, and upsert discovered jobs into SQLite."""
    raw_jobs, source_breakdown = await fetch_all_public_sources(req, http_client=http_client)
    fetched_count = len(raw_jobs)

    # Deduplicate fetched batch by (source, external_id) and canonical URL
    deduped_jobs: list[dict[str, Any]] = []
    seen_source_ext: set[tuple[str, str]] = set()
    seen_urls: set[str] = set()

    for job in raw_jobs:
        src = str(job.get("source") or "manual")
        ext_id = str(job.get("external_id") or "")
        canon_u = _canonical_url(str(job.get("url") or ""))
        if ext_id and (src, ext_id) in seen_source_ext:
            continue
        if canon_u and canon_u in seen_urls:
            continue
        if ext_id:
            seen_source_ext.add((src, ext_id))
        if canon_u:
            seen_urls.add(canon_u)
        deduped_jobs.append(job)

    # Score against UserProfile and filter according to request
    matching_dicts: list[dict[str, Any]] = []
    for job in deduped_jobs:
        job["match_score"] = compute_match_score(
            job,
            profile=profile,
            query_titles=req.titles,
            query_keywords=req.keywords,
        )
        if matches_discovery_filters(job, req):
            matching_dicts.append(job)

    # Sort best matches first (then newest posted_at)
    epoch_floor = datetime(1970, 1, 1)
    matching_dicts.sort(
        key=lambda j: (
            float(j.get("match_score") or 0.0),
            j.get("posted_at") if isinstance(j.get("posted_at"), datetime) else epoch_floor,
        ),
        reverse=True,
    )

    # Upsert matching jobs into SQLite
    new_count = 0
    now = utcnow()
    saved_models: list[JobPosting] = []

    for job_data in matching_dicts:
        src = str(job_data.get("source") or "manual")
        ext_id = job_data.get("external_id")
        url = str(job_data.get("url") or "").strip()

        conditions = []
        if ext_id:
            conditions.append((JobPosting.source == src) & (JobPosting.external_id == str(ext_id)))
        if url:
            conditions.append(JobPosting.url == url)

        existing: Optional[JobPosting] = None
        if conditions:
            existing = db.query(JobPosting).filter(or_(*conditions)).first()

        if existing is None:
            record = JobPosting(
                external_id=str(ext_id) if ext_id else None,
                source=src,
                title=job_data.get("title") or "",
                company=job_data.get("company") or "Unknown Company",
                location=job_data.get("location") or "Remote",
                work_mode=job_data.get("work_mode") or "remote",
                employment_type=job_data.get("employment_type") or "full-time",
                experience_level=job_data.get("experience_level") or "mid",
                field_category=job_data.get("field_category") or "Engineering",
                salary_min=job_data.get("salary_min"),
                salary_max=job_data.get("salary_max"),
                salary_currency=job_data.get("salary_currency") or "USD",
                description_text=job_data.get("description_text") or "",
                description_html=job_data.get("description_html") or "",
                requirements_json=job_data.get("requirements_json") or [],
                url=url,
                apply_url=job_data.get("apply_url") or url,
                ats_type=job_data.get("ats_type") or "generic",
                posted_at=job_data.get("posted_at"),
                fetched_at=now,
                match_score=job_data.get("match_score"),
            )
            db.add(record)
            new_count += 1
            saved_models.append(record)
        else:
            existing.match_score = job_data.get("match_score")
            existing.fetched_at = now
            if job_data.get("salary_min") and not existing.salary_min:
                existing.salary_min = job_data["salary_min"]
            if job_data.get("salary_max") and not existing.salary_max:
                existing.salary_max = job_data["salary_max"]
            if job_data.get("description_text") and not existing.description_text:
                existing.description_text = job_data["description_text"]
            if job_data.get("requirements_json") and not existing.requirements_json:
                existing.requirements_json = job_data["requirements_json"]
            saved_models.append(existing)

    db.commit()
    for model in saved_models:
        db.refresh(model)

    return fetched_count, new_count, source_breakdown, saved_models
