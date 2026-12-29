"""Compliant high-volume job discovery aggregator optimized for Canada, Québec & Global markets.

Sources supported:
1. Canada & Québec Priority Public Feeds:
   - `jobbank`: Official Government of Canada National Job Bank / Guichet-Emplois
     (syndicating Emploi-Québec, Jobillico, CareerBeacon, Monster Canada & direct employers)
     with Solr city/postal-code resolution and concurrent multi-page ingestion.
   - `smartrecruiters`: Official SmartRecruiters Public Postings API (`country=ca` & pagination).
   - `workday`: Public Workday Career Portals (`myworkdayjobs.com` CXS JSON) for major
     Montréal, Québec & Canadian employers (Desjardins, CAE, McGill, TD, BMO, CIBC, CDPQ,
     PSP, TELUS Health/LifeWorks, Saputo, PwC, Accenture, Deloitte, Suncor, Salesforce).
   - `workable`: Workable Public v3 Career Boards (Montréal/Canada employers e.g. Tecsys).
   - `jobicy`: Jobicy Canada & North America Remote Public JSON API.
2. Expanded Canadian, Québécois & Global ATS & Tech Feeds:
   - `greenhouse`, `lever`, `ashby` (50+ verified Montréal, Québec & Canadian boards,
     with location-aware prioritization so Canadian roles on large boards are never truncated).
   - `themuse` (multi-page with regional location queries e.g. `Montreal, Canada`),
     `himalayas`, `remotive`, `arbeitnow`.
3. User-Keyed Aggregators & User-Authenticated Visible Browser Sessions:
   - `adzuna`: Official Adzuna API with automatic regional country routing (`/ca/`, `/us/`, `/gb/`, `/fr/`).
   - `jsearch`: RapidAPI Google-for-Jobs aggregator (indexing LinkedIn, Indeed Canada, Jobillico, Glassdoor).
   - `linkedin` & `indeed`: Compliant user-authenticated discovery via HirePilot's visible
     persistent browser session (`headless=False`), immediately pausing without touching
     any gate if a login wall, CAPTCHA, Turnstile, or 2FA prompt appears.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import os
import re
from typing import Any, Optional
import unicodedata

from bs4 import BeautifulSoup
import httpx
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.models import JobPosting, UserProfile, utcnow
from backend.app.routers.locations import (
    CANADIAN_PROVINCES,
    PROVINCE_NAME_TO_CODE,
    fold_accents,
    load_external_keys,
)
from backend.app.schemas import JobDiscoverRequest, StructuredLocationFilter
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
from backend.app.services.portal_job_sync import fetch_portal_jobs_via_visible_session

logger = logging.getLogger(__name__)

# Curated Greenhouse boards prioritizing Montréal, Québec & Canada hubs + North America Remote
DEFAULT_GREENHOUSE_BOARDS: list[str] = [
    # Montréal / Québec / Canada HQ & major Montréal engineering hubs
    "appdirect",
    "lawzero",
    "alayacare",
    "vooban",
    "alveole",
    "workleap",
    "sharegate",
    "poka",
    "shakepay",
    "coveo",
    "dialogue",
    "lightspeedhq",
    "behaviourinteractive",
    "stackadapt",
    "geotab",
    "d2l",
    "tenstorrent",
    "tailscale",
    "hootsuite",
    "clio",
    "pointclickcare",
    "faire",
    # Global tech with Montréal / Canada hubs & Canada-Remote roles
    "lyft",
    "epicgames",
    "airbnb",
    "mongodb",
    "databricks",
    "stripe",
    "affirm",
    "okta",
    "brex",
    "gitlab",
    "instacart",
    "mozilla",
    "asana",
    "elastic",
    "dropbox",
    "toast",
    "braze",
    "robinhood",
    "wikimedia",
    "zscaler",
    "cloudflare",
    "anthropic",
    "figma",
    "vercel",
    "scaleai",
    "discord",
]

DEFAULT_LEVER_BOARDS: list[str] = [
    # Montréal & Canada hubs
    "cirquedusoleil",
    "kabam",
    "dulcedo",
    "gomaterials",
    "cologix",
    "veeva",
    "wattpad",
    # Global tech boards
    "palantir",
    "mistral",
    "zoox",
    "plaid",
    "shieldai",
]

DEFAULT_ASHBY_BOARDS: list[str] = [
    # Montréal & Canada hubs
    "cohere",
    "hopper",
    "wealthsimple",
    "1password",
    "mayahtt",
    "tetrix",
    "vasco",
    "h55",
    "mistral",
    # Global tech boards
    "linear",
    "notion",
    "perplexity",
    "ramp",
    "cursor",
    "vanta",
]

DEFAULT_SMARTRECRUITERS_COMPANIES: list[str] = [
    "Ubisoft2",
    "SGS",
    "AbbVie",
    "Eurofins",
    "Lemay",
    "Astucemedia",
    "AveryDennison",
    "Equinox",
    "BoschGroup",
    "NielsenIQ",
    "Visa",
    "PublicisGroupe",
    "AECOM",
]

DEFAULT_WORKABLE_ACCOUNTS: list[str] = [
    "tecsys",
    "xtm-international",
]

DEFAULT_WORKDAY_PORTALS: list[dict[str, str]] = [
    {"tenant": "desjardins", "wd": "wd10", "site": "Desjardins", "company": "Mouvement Desjardins"},
    {"tenant": "cae", "wd": "wd3", "site": "career", "company": "CAE"},
    {"tenant": "td", "wd": "wd3", "site": "TD_Bank_Careers", "company": "TD Bank Group"},
    {"tenant": "cdpq", "wd": "wd10", "site": "CDPQ", "company": "CDPQ"},
    {"tenant": "cibc", "wd": "wd3", "site": "search", "company": "CIBC"},
    {"tenant": "lifeworks", "wd": "wd3", "site": "External", "company": "TELUS Health"},
    {"tenant": "mcgill", "wd": "wd3", "site": "McGill_Careers", "company": "McGill University"},
    {"tenant": "bmo", "wd": "wd3", "site": "External", "company": "BMO Financial Group"},
    {"tenant": "investpsp", "wd": "wd3", "site": "psp_careers", "company": "PSP Investments"},
    {"tenant": "saputo", "wd": "wd5", "site": "Saputo_External_Careers", "company": "Saputo"},
    {"tenant": "accenture", "wd": "wd103", "site": "AccentureCareers", "company": "Accenture"},
    {"tenant": "fina", "wd": "wd103", "site": "DeloitteRecrute", "company": "Deloitte Canada"},
    {"tenant": "suncor", "wd": "wd1", "site": "Suncor_External", "company": "Suncor"},
    {"tenant": "salesforce", "wd": "wd12", "site": "External_Career_Site", "company": "Salesforce"},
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
    "appdirect": "AppDirect",
    "lawzero": "LawZero",
    "alayacare": "AlayaCare",
    "vooban": "Vooban",
    "alveole": "Alvéole",
    "workleap": "Workleap",
    "sharegate": "ShareGate",
    "poka": "Poka",
    "shakepay": "Shakepay",
    "coveo": "Coveo",
    "dialogue": "Dialogue Health",
    "lightspeedhq": "Lightspeed Commerce",
    "behaviourinteractive": "Behaviour Interactive",
    "stackadapt": "StackAdapt",
    "geotab": "Geotab",
    "d2l": "D2L",
    "tenstorrent": "Tenstorrent",
    "tailscale": "Tailscale",
    "hootsuite": "Hootsuite",
    "clio": "Clio",
    "pointclickcare": "PointClickCare",
    "cohere": "Cohere",
    "hopper": "Hopper",
    "wealthsimple": "Wealthsimple",
    "1password": "1Password",
    "mayahtt": "Maya HTT",
    "cirquedusoleil": "Cirque du Soleil",
    "kabam": "Kabam",
    "dulcedo": "Dulcedo",
    "gomaterials": "GoMaterials",
    "ubisoft2": "Ubisoft Montréal / Canada",
    "tecsys": "Tecsys",
}

ALL_PUBLIC_SOURCES = {
    "jobbank",
    "smartrecruiters",
    "workday",
    "workable",
    "jobicy",
    "himalayas",
    "remotive",
    "arbeitnow",
    "themuse",
    "greenhouse",
    "lever",
    "ashby",
    "adzuna",
    "jsearch",
    "linkedin",
    "indeed",
}

HTTP_HEADERS = {
    "User-Agent": "HirePilot-Local-AI/1.0 (Compliant-Public-Job-Board-Client)",
    "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
}

# Greater Metro Area municipality clusters (folded lowercase)
METRO_CLUSTERS: dict[str, set[str]] = {
    "montreal": {
        "montreal",
        "montreal-nord",
        "montreal-est",
        "montreal-ouest",
        "laval",
        "longueuil",
        "brossard",
        "saint-laurent",
        "st-laurent",
        "st. laurent",
        "st laurent",
        "dorval",
        "pointe-claire",
        "pointe claire",
        "kirkland",
        "beaconsfield",
        "dollard-des-ormeaux",
        "dollard-des ormeaux",
        "dollard des ormeaux",
        "ddo",
        "cote-saint-luc",
        "cote-st-luc",
        "cote st-luc",
        "hampstead",
        "westmount",
        "outremont",
        "verdun",
        "lasalle",
        "lachine",
        "anjou",
        "saint-leonard",
        "st-leonard",
        "st. leonard",
        "mont-royal",
        "mont royal",
        "mount royal",
        "town of mount royal",
        "boucherville",
        "saint-bruno",
        "st-bruno",
        "st. bruno",
        "saint-hubert",
        "st-hubert",
        "st. hubert",
        "st hubert",
        "saint-lambert",
        "st-lambert",
        "greenfield park",
        "terrebonne",
        "mascouche",
        "repentigny",
        "boisbriand",
        "blainville",
        "sainte-therese",
        "ste-therese",
        "rosemere",
        "deux-montagnes",
        "saint-jerome",
        "st-jerome",
        "mirabel",
        "saint-eustache",
        "st-eustache",
        "vaudreuil",
        "vaudreuil-dorion",
        "chateauguay",
        "candiac",
        "la prairie",
        "saint-constant",
        "st-constant",
        "sainte-julie",
        "varennes",
        "beloeil",
        "chambly",
        "rive-sud",
        "rive-nord",
        "south shore",
        "north shore",
        "monteregie",
        "greater montreal",
        "grand montreal",
    },
    "quebec": {
        "quebec city",
        "ville de quebec",
        "levis",
        "sainte-foy",
        "ste-foy",
        "beauport",
        "charlesbourg",
        "ancienne-lorette",
    },
    "toronto": {
        "toronto",
        "mississauga",
        "markham",
        "vaughan",
        "brampton",
        "oakville",
        "richmond hill",
        "north york",
        "scarborough",
        "etobicoke",
        "gta",
    },
    "vancouver": {
        "vancouver",
        "burnaby",
        "richmond",
        "surrey",
        "coquitlam",
        "north vancouver",
        "new westminster",
    },
    "ottawa": {"ottawa", "gatineau", "kanata", "nepean", "orleans"},
}

# Fast cached Job Bank Canada city IDs so common Canadian searches save a Solr lookup
JOBBANK_CITY_ID_CACHE: dict[str, tuple[str, str]] = {
    "montreal": ("22446", "QC"),
    "laval": ("22452", "QC"),
    "longueuil": ("22445", "QC"),
    "brossard": ("22411", "QC"),
    "quebec": ("22437", "QC"),
    "gatineau": ("22418", "QC"),
    "sherbrooke": ("22460", "QC"),
    "trois-rivieres": ("22467", "QC"),
    "levis": ("22426", "QC"),
    "dorval": ("22416", "QC"),
    "pointe-claire": ("22435", "QC"),
    "boucherville": ("22410", "QC"),
    "terrebonne": ("22465", "QC"),
}

# Bilingual English <-> French & role-family title keyword equivalents for Québec/Canada searches
BILINGUAL_TITLE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "software engineer": ("developpeur logiciel", "ingenieur logiciel", "programmeur", "developpeur", "software developer"),
    "software developer": ("developpeur logiciel", "programmeur", "ingenieur logiciel", "developpeur", "software engineer"),
    "developer": ("developpeur", "programmeur"),
    "engineer": ("ingenieur", "concepteur"),
    "full stack": ("fullstack", "full-stack", "developpeur full stack"),
    "backend": ("back-end", "developpeur back-end"),
    "frontend": ("front-end", "developpeur front-end"),
    "data analyst": (
        "analyste de donnees",
        "analyste donnees",
        "bi analyst",
        "analyste bi",
        "business intelligence",
        "intelligence d'affaires",
        "data analytics",
        "analytics",
        "analytique",
        "reporting analyst",
        "analytics engineer",
        "data scientist",
        "scientifique des donnees",
        "data engineer",
        "ingenieur de donnees",
        "business analyst",
        "analyste d'affaires",
        "financial analyst",
        "analyste financier",
        "risk analyst",
        "product analyst",
        "insights",
        "power bi",
        "tableau",
        "data governance",
        "gouvernance des donnees",
    ),
    "data analytics": (
        "analytics",
        "analytique",
        "analyste de donnees",
        "data analyst",
        "bi analyst",
        "analyste bi",
        "analytique de donnees",
        "analyste donnees",
        "business intelligence",
        "intelligence d'affaires",
        "data scientist",
        "scientifique des donnees",
        "data engineer",
        "ingenieur de donnees",
        "analytics engineer",
        "business analyst",
        "analyste d'affaires",
        "financial analyst",
        "analyste financier",
        "risk analyst",
        "reporting",
        "insights",
        "power bi",
        "tableau",
        "data governance",
        "gouvernance des donnees",
        "quantitative",
        "actuarial",
        "actuaire",
    ),
    "analytics": (
        "analytique",
        "data analytics",
        "data analyst",
        "analyste de donnees",
        "analyste bi",
        "bi analyst",
        "business intelligence",
        "intelligence d'affaires",
        "data scientist",
        "data engineer",
        "power bi",
        "tableau",
        "insights",
        "reporting",
    ),
    "bi analyst": ("analyste bi", "business intelligence", "intelligence d'affaires", "data analyst", "analyste de donnees"),
    "data engineer": ("ingenieur de donnees", "ingenieur donnees", "developpeur etl", "analytics engineer"),
    "business analyst": ("analyste d'affaires", "analyste fonctionnel", "business systems analyst", "analyste systemes"),
    "data scientist": ("scientifique des donnees", "scientifique de donnees", "science des donnees", "machine learning"),
    "ai engineer": ("intelligence artificielle", "ingenieur ia", "apprentissage automatique", "ml engineer"),
    "machine learning": ("apprentissage automatique", "intelligence artificielle", "scientifique des donnees"),
    "project manager": ("charge de projet", "chef de projet", "gestionnaire de projet"),
    "product manager": ("chef de produit", "gestionnaire de produit", "product owner"),
    "financial analyst": ("analyste financier", "analyste financiere", "finance analyst"),
    "accountant": ("comptable", "technicien comptable"),
    "marketing": ("marketing", "communications"),
    "sales": ("ventes", "representant", "conseiller aux ventes"),
    "customer service": ("service a la clientele", "soutien client"),
    "administrative": ("adjoint administratif", "commis", "coordonnateur"),
    "human resources": ("ressources humaines", "recruteur", "talent"),
}

TITLE_TOKEN_STOPWORDS: set[str] = {
    "de",
    "des",
    "du",
    "la",
    "le",
    "les",
    "en",
    "et",
    "aux",
    "au",
    "un",
    "une",
    "of",
    "in",
    "and",
    "for",
    "the",
    "to",
    "with",
}


def normalize_source_key(raw_source: str) -> Optional[str]:
    """Normalize UI or API source labels to canonical keys."""
    s = fold_accents(raw_source or "").replace("-", "").replace("_", "").replace(" ", "")
    if not s:
        return None
    if any(k in s for k in ("jobbank", "guichetemplois", "emploiquebec")):
        return "jobbank"
    if "smartrecruiters" in s:
        return "smartrecruiters"
    if "workday" in s:
        return "workday"
    if "workable" in s:
        return "workable"
    if "jobicy" in s:
        return "jobicy"
    if "himalayas" in s:
        return "himalayas"
    if "jsearch" in s or "googlejobs" in s:
        return "jsearch"
    if "linkedin" in s:
        return "linkedin"
    if "indeed" in s:
        return "indeed"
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
    """Parse ISO-8601 strings, human dates (e.g. 'December 17, 2026'), or Unix timestamps."""
    if raw_val is None or raw_val == "":
        return None
    try:
        if isinstance(raw_val, datetime):
            if raw_val.tzinfo is not None:
                return raw_val.astimezone(timezone.utc).replace(tzinfo=None)
            return raw_val
        if isinstance(raw_val, (int, float)):
            ts = float(raw_val)
            if ts > 1e11:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)
        if isinstance(raw_val, str):
            val = raw_val.strip()
            if val.isdigit():
                ts = float(val)
                if ts > 1e11:
                    ts /= 1000.0
                return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)
            for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
                try:
                    return datetime.strptime(val, fmt)
                except ValueError:
                    pass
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
    """Merge user-supplied company ATS slugs with curated Canadian/Montréal & Global boards."""
    gh = list(DEFAULT_GREENHOUSE_BOARDS)
    lv = list(DEFAULT_LEVER_BOARDS)
    ab = list(DEFAULT_ASHBY_BOARDS)
    sr = list(DEFAULT_SMARTRECRUITERS_COMPANIES)
    wk = list(DEFAULT_WORKABLE_ACCOUNTS)

    def _clean_slugs(items: Any, preserve_case: bool = False) -> list[str]:
        if isinstance(items, str):
            items = [x.strip() for x in items.split(",")]
        if not isinstance(items, list):
            return []
        cleaned: list[str] = []
        for item in items:
            raw_s = str(item).strip()
            slug = re.sub(r"[^a-zA-Z0-9_-]", "", raw_s if preserve_case else raw_s.lower())
            if slug:
                cleaned.append(slug)
        return cleaned

    if isinstance(raw_boards, dict):
        if raw_boards.get("greenhouse"):
            gh = list(dict.fromkeys(_clean_slugs(raw_boards["greenhouse"]) + gh))
        if raw_boards.get("lever"):
            lv = list(dict.fromkeys(_clean_slugs(raw_boards["lever"]) + lv))
        if raw_boards.get("ashby"):
            ab = list(dict.fromkeys(_clean_slugs(raw_boards["ashby"]) + ab))
        if raw_boards.get("smartrecruiters"):
            sr = list(dict.fromkeys(_clean_slugs(raw_boards["smartrecruiters"], preserve_case=True) + sr))
        if raw_boards.get("workable"):
            wk = list(dict.fromkeys(_clean_slugs(raw_boards["workable"]) + wk))
    elif hasattr(raw_boards, "model_dump"):
        return _resolve_company_boards(raw_boards.model_dump())
    elif isinstance(raw_boards, list) and raw_boards:
        extra = _clean_slugs(raw_boards)
        gh = list(dict.fromkeys(extra + gh))
        lv = list(dict.fromkeys(extra + lv))
        ab = list(dict.fromkeys(extra + ab))

    return {
        "greenhouse": gh,
        "lever": lv,
        "ashby": ab,
        "smartrecruiters": sr,
        "workable": wk,
    }


def _extract_board_item_location_text(item: dict[str, Any]) -> str:
    loc_val = item.get("location")
    if isinstance(loc_val, dict):
        loc_str = str(loc_val.get("name") or loc_val.get("city") or "")
    else:
        loc_str = str(loc_val or "")
    cats = item.get("categories")
    if isinstance(cats, dict):
        loc_str += f" {cats.get('location', '')} {cats.get('allLocations', '')}"
    sec = item.get("secondaryLocations")
    if sec:
        loc_str += f" {sec}"
    return fold_accents(loc_str)


def _prioritize_board_items(
    items: list[dict[str, Any]],
    title_key: str,
    query_terms: list[str],
    per_board_cap: int = 80,
    location_terms: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """Prioritize board postings matching target location and/or title terms so Canadian jobs on 700+ job boards are never truncated."""
    if len(items) <= per_board_cap and not location_terms:
        return items

    lowered_terms = [fold_accents(t) for t in (query_terms or []) if t.strip()]
    lowered_locs = [fold_accents(loc) for loc in (location_terms or []) if loc.strip()]

    both_match: list[dict[str, Any]] = []
    loc_only_match: list[dict[str, Any]] = []
    title_only_match: list[dict[str, Any]] = []
    rest: list[dict[str, Any]] = []

    for item in items:
        if not isinstance(item, dict):
            continue
        title_val = fold_accents(str(item.get(title_key) or ""))
        loc_val = _extract_board_item_location_text(item)

        t_hit = bool(lowered_terms) and any(
            term in title_val or all(tok in title_val for tok in term.split() if len(tok) > 1)
            for term in lowered_terms
        )
        l_hit = bool(lowered_locs) and any(lt in loc_val for lt in lowered_locs)

        if t_hit and l_hit:
            both_match.append(item)
        elif l_hit:
            loc_only_match.append(item)
        elif t_hit:
            title_only_match.append(item)
        else:
            rest.append(item)

    prioritized = both_match + loc_only_match + title_only_match
    combined = prioritized + rest
    # Keep ALL location/title prioritized postings (up to 250 per board) so no Montreal/Canada job is ever dropped!
    target_cap = max(per_board_cap, min(len(prioritized), 250))
    return combined[:target_cap]


# ---------------------------------------------------------------------------
# Source Payload Parsers
# ---------------------------------------------------------------------------

def parse_remotive_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize Remotive Public API JSON payload into job dicts."""
    jobs_raw = payload.get("jobs") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    results: list[dict[str, Any]] = []
    for item in jobs_raw[:200]:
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
        location = "; ".join(locs[:3]) if locs else "Remote"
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
        default_curr = "CAD" if "canada" in location.lower() else "USD"
        sal_min, sal_max, sal_curr = parse_salary_range(None, desc_text, default_currency=default_curr)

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
    location_terms: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """Normalize Greenhouse public board postings into job dicts."""
    jobs_raw = payload.get("jobs") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    company = COMPANY_DISPLAY_NAMES.get(
        slug.lower(),
        slug.replace("-", " ").replace("_", " ").title(),
    )
    selected = _prioritize_board_items(
        jobs_raw,
        "title",
        query_terms or [],
        per_board_cap=60,
        location_terms=location_terms,
    )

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
        default_curr = "CAD" if any(k in fold_accents(location) for k in ("canada", "montreal", "quebec", "toronto", "vancouver")) else "USD"
        sal_min, sal_max, sal_curr = parse_salary_range(None, desc_text, default_currency=default_curr)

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
    location_terms: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """Normalize Lever public postings array into job dicts."""
    if not isinstance(payload, list):
        return []

    company = COMPANY_DISPLAY_NAMES.get(
        slug.lower(),
        slug.replace("-", " ").replace("_", " ").title(),
    )
    selected = _prioritize_board_items(
        payload,
        "text",
        query_terms or [],
        per_board_cap=60,
        location_terms=location_terms,
    )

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
        all_locs = cats.get("allLocations")
        if isinstance(all_locs, list) and all_locs:
            extra_locs = [str(x).strip() for x in all_locs if str(x).strip() and str(x).strip() not in location]
            if extra_locs:
                location = f"{location} ({', '.join(extra_locs[:3])})"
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

        default_curr = "CAD" if any(k in fold_accents(location) for k in ("canada", "montreal", "quebec", "toronto", "vancouver")) else "USD"
        sal_min: Optional[int] = None
        sal_max: Optional[int] = None
        sal_curr = default_curr
        sal_obj = item.get("salaryRange")
        if isinstance(sal_obj, dict) and (sal_obj.get("min") or sal_obj.get("max")):
            try:
                sal_min = int(sal_obj["min"]) if sal_obj.get("min") else None
                sal_max = int(sal_obj["max"]) if sal_obj.get("max") else sal_min
                sal_curr = str(sal_obj.get("currency") or default_curr).upper()
            except (TypeError, ValueError):
                sal_min, sal_max, sal_curr = parse_salary_range(None, desc_text, default_currency=default_curr)
        else:
            sal_min, sal_max, sal_curr = parse_salary_range(None, desc_text, default_currency=default_curr)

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
    location_terms: Optional[list[str]] = None,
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
    selected = _prioritize_board_items(
        listed_jobs,
        "title",
        query_terms or [],
        per_board_cap=60,
        location_terms=location_terms,
    )

    results: list[dict[str, Any]] = []
    for item in selected:
        title = str(item.get("title") or "").strip()
        url = str(item.get("jobUrl") or f"https://jobs.ashbyhq.com/{slug}/{item.get('id', '')}").strip()
        apply_url = str(item.get("applyUrl") or url).strip()
        if not title or not url:
            continue

        location = str(item.get("location") or "Remote").strip()
        sec_locs = item.get("secondaryLocations")
        if isinstance(sec_locs, list) and sec_locs:
            sec_names = [
                str(sl.get("location") if isinstance(sl, dict) else sl).strip()
                for sl in sec_locs
                if sl
            ]
            sec_names = [sn for sn in sec_names if sn and sn not in location]
            if sec_names:
                location = f"{location}; {'; '.join(sec_names[:3])}"

        is_remote = item.get("isRemote") if isinstance(item.get("isRemote"), bool) else None
        workplace = str(item.get("workplaceType") or "")
        emp_type = str(item.get("employmentType") or "")
        dept = str(item.get("department") or item.get("team") or "")
        desc_html = str(item.get("descriptionHtml") or "")
        desc_text = str(item.get("descriptionPlain") or "").strip() or html_to_clean_text(desc_html)

        comp = item.get("compensation") if isinstance(item.get("compensation"), dict) else {}
        comp_summary = str(comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary") or "")
        default_curr = "CAD" if any(k in fold_accents(location) for k in ("canada", "montreal", "quebec", "toronto", "vancouver")) else "USD"
        sal_min, sal_max, sal_curr = parse_salary_range(comp_summary, desc_text, default_currency=default_curr)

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


def parse_smartrecruiters_payload(payload: dict[str, Any], slug: str) -> list[dict[str, Any]]:
    """Normalize SmartRecruiters official Public Postings API JSON into job dicts."""
    items = payload.get("content") if isinstance(payload, dict) else []
    if not isinstance(items, list):
        return []

    results: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("name") or "").strip()
        post_id = str(item.get("id") or "").strip()
        if not title or not post_id:
            continue
        comp_obj = item.get("company") if isinstance(item.get("company"), dict) else {}
        comp_id = str(comp_obj.get("identifier") or slug).strip()
        company = str(
            comp_obj.get("name")
            or COMPANY_DISPLAY_NAMES.get(slug.lower())
            or slug
        ).strip()
        url = f"https://jobs.smartrecruiters.com/{comp_id}/{post_id}"

        loc_obj = item.get("location") if isinstance(item.get("location"), dict) else {}
        city = str(loc_obj.get("city") or "").strip()
        region = str(loc_obj.get("region") or "").strip()
        country_cd = str(loc_obj.get("country") or "").strip().upper()
        country_label = "Canada" if country_cd == "CA" else ("United States" if country_cd == "US" else country_cd)
        is_remote = bool(loc_obj.get("remote"))
        is_hybrid = bool(loc_obj.get("hybrid"))
        loc_parts = [p for p in (city, region, country_label) if p]
        location = ", ".join(loc_parts) if loc_parts else ("Remote" if is_remote else "Canada")

        dept_obj = item.get("department") if isinstance(item.get("department"), dict) else {}
        dept = str(dept_obj.get("label") or "").strip()
        emp_obj = item.get("typeOfEmployment") if isinstance(item.get("typeOfEmployment"), dict) else {}
        emp_label = str(emp_obj.get("label") or emp_obj.get("id") or "")
        exp_obj = item.get("experienceLevel") if isinstance(item.get("experienceLevel"), dict) else {}
        exp_label = str(exp_obj.get("label") or exp_obj.get("id") or "")

        work_raw = "hybrid" if is_hybrid else ("remote" if is_remote else "onsite")
        desc_text = f"{title} at {company} — {location}." + (f" Department: {dept}." if dept else "")
        curr = "CAD" if country_cd == "CA" else "USD"

        results.append(
            {
                "external_id": f"{comp_id}:{post_id}",
                "source": "smartrecruiters",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(work_raw, location, title, is_remote_flag=is_remote),
                "employment_type": normalize_employment_type(emp_label, title),
                "experience_level": normalize_experience_level(title, exp_label, desc_text),
                "field_category": infer_field_category(title, dept, desc_text),
                "salary_min": None,
                "salary_max": None,
                "salary_currency": curr,
                "description_text": desc_text,
                "description_html": "",
                "requirements_json": extract_requirements(desc_text, tags=[dept] if dept else None),
                "url": url,
                "apply_url": url,
                "ats_type": "smartrecruiters",
                "posted_at": parse_datetime_any(item.get("releasedDate")),
            }
        )
    return results


def parse_workday_payload(payload: dict[str, Any], portal: dict[str, str]) -> list[dict[str, Any]]:
    """Normalize Workday public CXS JSON jobPostings into job dicts."""
    postings = payload.get("jobPostings") if isinstance(payload, dict) else []
    if not isinstance(postings, list):
        return []

    tenant = portal["tenant"]
    wd = portal["wd"]
    site = portal["site"]
    company = portal.get("company") or tenant.title()
    base_url = f"https://{tenant}.{wd}.myworkdayjobs.com/{site}"

    results: list[dict[str, Any]] = []
    for item in postings:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        ext_path = str(item.get("externalPath") or "").strip()
        if not title or not ext_path:
            continue
        url = f"{base_url}{ext_path}" if ext_path.startswith("/") else f"{base_url}/{ext_path}"
        location = str(item.get("locationsText") or "Montréal, QC, Canada").strip()
        bullets = [str(b).strip() for b in (item.get("bulletFields") or []) if str(b).strip()]
        remote_type = str(item.get("remoteType") or "").strip()
        desc_text = f"{title} at {company} ({location}). " + " · ".join(bullets)
        curr = "CAD" if any(k in fold_accents(location) for k in ("canada", "montreal", "quebec", "qc", "ontario", "laval", "brossard")) else "USD"

        results.append(
            {
                "external_id": f"wd:{tenant}:{ext_path}",
                "source": "workday",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(remote_type or None, location, title),
                "employment_type": normalize_employment_type(" ".join(bullets), title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, "", desc_text),
                "salary_min": None,
                "salary_max": None,
                "salary_currency": curr,
                "description_text": desc_text,
                "description_html": "",
                "requirements_json": extract_requirements(desc_text),
                "url": url,
                "apply_url": url,
                "ats_type": "workday",
                "posted_at": utcnow(),
            }
        )
    return results


def parse_workable_payload(payload: dict[str, Any], slug: str) -> list[dict[str, Any]]:
    """Normalize Workable public v3 jobs payload into job dicts."""
    items = payload.get("results") if isinstance(payload, dict) else []
    if not isinstance(items, list):
        return []

    company = COMPANY_DISPLAY_NAMES.get(slug.lower(), slug.replace("-", " ").title())
    results: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        shortcode = str(item.get("shortcode") or item.get("id") or "").strip()
        if not title or not shortcode:
            continue
        url = f"https://apply.workable.com/{slug}/j/{shortcode}/"
        apply_url = f"https://apply.workable.com/{slug}/j/{shortcode}/apply/"
        loc_obj = item.get("location") if isinstance(item.get("location"), dict) else {}
        city = str(loc_obj.get("city") or "").strip()
        region = str(loc_obj.get("region") or "").strip()
        country = str(loc_obj.get("country") or "").strip()
        cc = str(loc_obj.get("countryCode") or "").upper()
        location = ", ".join(p for p in (city, region, country) if p) or "Remote"
        workplace = str(item.get("workplace") or "")
        is_remote = bool(item.get("remote")) or workplace.lower() == "remote"
        dept_list = item.get("department") if isinstance(item.get("department"), list) else []
        dept = ", ".join(str(d) for d in dept_list if d)
        desc_text = f"{title} at {company} ({location})." + (f" Department: {dept}." if dept else "")

        results.append(
            {
                "external_id": f"{slug}:{shortcode}",
                "source": "workable",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(workplace or None, location, title, is_remote_flag=is_remote),
                "employment_type": normalize_employment_type(str(item.get("type") or ""), title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, dept, desc_text),
                "salary_min": None,
                "salary_max": None,
                "salary_currency": "CAD" if cc == "CA" else "USD",
                "description_text": desc_text,
                "description_html": "",
                "requirements_json": extract_requirements(desc_text, tags=[dept] if dept else None),
                "url": url,
                "apply_url": apply_url,
                "ats_type": "workable",
                "posted_at": parse_datetime_any(item.get("published")),
            }
        )
    return results


def parse_jobicy_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize Jobicy Public Remote API (including geo=canada) into job dicts."""
    jobs_raw = payload.get("jobs") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    results: list[dict[str, Any]] = []
    for item in jobs_raw[:80]:
        if not isinstance(item, dict):
            continue
        title = html_to_clean_text(str(item.get("jobTitle") or "")).strip()
        url = str(item.get("url") or "").strip()
        if not title or not url:
            continue
        company = html_to_clean_text(str(item.get("companyName") or "Unknown Company")).strip()
        geo = str(item.get("jobGeo") or "Canada (Remote)").strip()
        desc_html = str(item.get("jobDescription") or item.get("jobExcerpt") or "")
        desc_text = html_to_clean_text(desc_html)
        industries = item.get("jobIndustry")
        ind_str = " ".join(str(x) for x in industries) if isinstance(industries, list) else str(industries or "")
        jtype = item.get("jobType")
        jtype_str = " ".join(str(x) for x in jtype) if isinstance(jtype, list) else str(jtype or "")

        sal_min = int(item["annualSalaryMin"]) if str(item.get("annualSalaryMin") or "").isdigit() else None
        sal_max = int(item["annualSalaryMax"]) if str(item.get("annualSalaryMax") or "").isdigit() else sal_min
        sal_curr = str(item.get("salaryCurrency") or ("CAD" if "canada" in geo.lower() else "USD")).upper()

        results.append(
            {
                "external_id": str(item.get("id") or url),
                "source": "jobicy",
                "title": title,
                "company": company,
                "location": f"Remote ({geo})" if "remote" not in geo.lower() else geo,
                "work_mode": "remote",
                "employment_type": normalize_employment_type(jtype_str, title),
                "experience_level": normalize_experience_level(title, str(item.get("jobLevel") or ""), desc_text),
                "field_category": infer_field_category(title, ind_str, desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": desc_html,
                "requirements_json": extract_requirements(desc_text),
                "url": url,
                "apply_url": url,
                "ats_type": detect_ats_type(url, "jobicy"),
                "posted_at": parse_datetime_any(item.get("pubDate")),
            }
        )
    return results


def parse_himalayas_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize Himalayas public remote jobs API payload into job dicts."""
    jobs_raw = payload.get("jobs") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    results: list[dict[str, Any]] = []
    for item in jobs_raw[:60]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url = str(item.get("applicationLink") or item.get("guid") or "").strip()
        if not title or not url:
            continue
        company = str(item.get("companyName") or "Unknown Company").strip()
        locs = item.get("locationRestrictions") if isinstance(item.get("locationRestrictions"), list) else []
        location = f"Remote ({', '.join(str(x) for x in locs[:3])})" if locs else "Remote"
        desc_html = str(item.get("description") or item.get("excerpt") or "")
        desc_text = html_to_clean_text(desc_html)
        cats = [str(c) for c in (item.get("categories") or []) if c]
        sal_min = int(item["minSalary"]) if isinstance(item.get("minSalary"), (int, float)) else None
        sal_max = int(item["maxSalary"]) if isinstance(item.get("maxSalary"), (int, float)) else sal_min
        sal_curr = str(item.get("currency") or "USD").upper()

        results.append(
            {
                "external_id": str(item.get("guid") or url),
                "source": "himalayas",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": "remote",
                "employment_type": normalize_employment_type(str(item.get("employmentType") or ""), title),
                "experience_level": normalize_experience_level(title, str(item.get("seniority") or ""), desc_text),
                "field_category": infer_field_category(title, " ".join(cats), desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": desc_html,
                "requirements_json": extract_requirements(desc_text, tags=cats),
                "url": url,
                "apply_url": url,
                "ats_type": detect_ats_type(url, "himalayas"),
                "posted_at": parse_datetime_any(item.get("pubDate")),
            }
        )
    return results


def parse_adzuna_payload(payload: dict[str, Any], default_currency: str = "USD") -> list[dict[str, Any]]:
    """Normalize Adzuna public API JSON payload (supporting Canada /ca/, /us/, etc.) into job dicts."""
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
        location = str(loc_obj.get("display_name") or ("Canada" if default_currency == "CAD" else "United States")).strip()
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
                "salary_currency": default_currency,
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


def parse_jsearch_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize JSearch (RapidAPI Google-for-Jobs: LinkedIn, Indeed Canada, Jobillico, Glassdoor) payload."""
    jobs_raw = payload.get("data") if isinstance(payload, dict) else []
    if not isinstance(jobs_raw, list):
        return []

    results: list[dict[str, Any]] = []
    for item in jobs_raw:
        if not isinstance(item, dict):
            continue
        title = str(item.get("job_title") or "").strip()
        url = str(item.get("job_apply_link") or item.get("job_google_link") or "").strip()
        if not title or not url:
            continue
        company = str(item.get("employer_name") or "Unknown Company").strip()
        publisher = str(item.get("job_publisher") or "").lower()
        src = "jsearch"
        if "linkedin" in publisher:
            src = "linkedin"
        elif "indeed" in publisher:
            src = "indeed"
        elif "jobillico" in publisher:
            src = "jobillico"
        elif "glassdoor" in publisher:
            src = "glassdoor"

        city = str(item.get("job_city") or "").strip()
        state = str(item.get("job_state") or "").strip()
        country = str(item.get("job_country") or "").strip()
        is_remote = bool(item.get("job_is_remote"))
        loc_parts = [p for p in (city, state, "Canada" if country.upper() == "CA" else country) if p]
        location = ", ".join(loc_parts) if loc_parts else ("Remote" if is_remote else "Canada")
        desc_text = str(item.get("job_description") or "").strip()

        sal_min = int(item["job_min_salary"]) if isinstance(item.get("job_min_salary"), (int, float)) else None
        sal_max = int(item["job_max_salary"]) if isinstance(item.get("job_max_salary"), (int, float)) else sal_min
        period = str(item.get("job_salary_period") or "").upper()
        if period == "HOUR":
            if sal_min and sal_min < 500:
                sal_min = int(sal_min * 2000)
            if sal_max and sal_max < 500:
                sal_max = int(sal_max * 2000)
        curr = str(item.get("job_salary_currency") or ("CAD" if country.upper() == "CA" else "USD")).upper()

        results.append(
            {
                "external_id": str(item.get("job_id") or url),
                "source": src,
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode("remote" if is_remote else None, location, title, is_remote_flag=is_remote),
                "employment_type": normalize_employment_type(str(item.get("job_employment_type") or ""), title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, "", desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": curr,
                "description_text": desc_text,
                "description_html": "",
                "requirements_json": extract_requirements(desc_text),
                "url": url,
                "apply_url": url,
                "ats_type": detect_ats_type(url, src),
                "posted_at": parse_datetime_any(item.get("job_posted_at_datetime_utc") or item.get("job_posted_at_timestamp")),
            }
        )
    return results


def _parse_jobbank_salary(raw_sal: str) -> tuple[Optional[int], Optional[int], str]:
    """Parse Job Bank Canada CAD salaries (hourly, annually, weekly, biweekly, monthly)."""
    if not raw_sal:
        return None, None, "CAD"
    low = raw_sal.lower().replace(",", "")
    nums = [float(m) for m in re.findall(r"\d+(?:\.\d+)?", low)]
    if not nums:
        return None, None, "CAD"
    s_min_f = nums[0]
    s_max_f = nums[1] if len(nums) >= 2 else s_min_f

    if "hour" in low or "/hr" in low or "de l'heure" in low:
        s_min = int(round(s_min_f * 2000))
        s_max = int(round(s_max_f * 2000))
    elif "biweekly" in low or "aux deux semaines" in low:
        s_min = int(round(s_min_f * 26))
        s_max = int(round(s_max_f * 26))
    elif "week" in low or "semaine" in low:
        s_min = int(round(s_min_f * 52))
        s_max = int(round(s_max_f * 52))
    elif "month" in low or "mois" in low:
        s_min = int(round(s_min_f * 12))
        s_max = int(round(s_max_f * 12))
    else:
        s_min = int(round(s_min_f))
        s_max = int(round(s_max_f))

    if s_max < s_min:
        s_min, s_max = s_max, s_min
    if s_min < 12_000 or s_max > 2_000_000:
        return None, None, "CAD"
    return s_min, s_max, "CAD"


def parse_adzuna_html(raw_html: str, default_location: str = "Montréal, QC", default_currency: str = "CAD") -> list[dict[str, Any]]:
    """Parse Adzuna Canada / Adzuna public search HTML (`article[data-aid]`) into normalized job dicts."""
    if not raw_html or "data-aid=" not in raw_html:
        return []

    soup = BeautifulSoup(raw_html, "html.parser")
    results: list[dict[str, Any]] = []
    seen_aids: set[str] = set()

    for card in soup.select("article[data-aid], div[data-aid]"):
        aid = str(card.get("data-aid") or "").strip()
        if not aid or aid in seen_aids:
            continue
        link_el = card.select_one('h2 a[data-js="jobLink"], h2 a, a[data-js="jobLink"]')
        h2_el = card.select_one("h2")
        title = (h2_el.get_text(" ", strip=True) if h2_el else (link_el.get_text(" ", strip=True) if link_el else "")).strip()
        href = str(link_el.get("href") or "").strip() if link_el else f"https://www.adzuna.ca/details/{aid}"
        if not title or not href:
            continue
        seen_aids.add(aid)

        comp_el = card.select_one(".ui-company, [data-js='company']")
        loc_el = card.select_one(".ui-location, [data-js='location']")
        sal_el = card.select_one(".ui-salary")
        lines = [ln.strip() for ln in card.get_text("\n").splitlines() if ln.strip()]

        company = comp_el.get_text(" ", strip=True) if comp_el else ""
        location = loc_el.get_text(" ", strip=True) if loc_el else ""
        if not company or not location:
            after_title = [
                ln
                for ln in lines
                if ln != title and not re.match(r"^(TOP MATCH|CLOSING SOON|NEW|EASY APPLY|FEATURED|SAVE)$", ln, re.I)
            ]
            if not company and after_title:
                company = after_title[0]
            if not location and len(after_title) >= 2:
                location = after_title[1]
        if not company:
            img_el = card.select_one('img[alt$=" logo"]')
            if img_el and img_el.get("alt"):
                company = re.sub(r"\s+logo$", "", str(img_el.get("alt")), flags=re.I).strip()

        company = company or "Adzuna Employer"
        location = location or default_location
        sal_raw = sal_el.get_text(" ", strip=True) if sal_el else ""
        desc_text = " ".join(lines[:7])[:500]
        sal_min, sal_max, sal_curr = parse_salary_range(sal_raw, desc_text, default_currency=default_currency)

        results.append(
            {
                "external_id": f"adzuna:{aid}",
                "source": "adzuna",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(None, location, f"{title} {desc_text}"),
                "employment_type": normalize_employment_type(sal_raw, title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, "", desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": "",
                "requirements_json": extract_requirements(desc_text),
                "url": href,
                "apply_url": href,
                "ats_type": detect_ats_type(href, "adzuna"),
                "posted_at": utcnow(),
            }
        )
    return results


def parse_jobillico_html(raw_html: str, default_location: str = "Montréal, QC") -> list[dict[str, Any]]:
    """Parse Jobillico Québec / Canada search HTML (`article.v2-se-card`) into normalized job dicts."""
    if not raw_html or ("/job-offer/" not in raw_html and "/offre-emploi/" not in raw_html):
        return []

    soup = BeautifulSoup(raw_html, "html.parser")
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for card in soup.select("article.v2-se-card, article.card--clickable, article"):
        offer_el = card.select_one('a[href*="/job-offer/"], a[href*="/offre-emploi/"], a[href*="/see-job/"], a[href*="/voir-offre/"]')
        if not offer_el:
            continue
        raw_href = str(offer_el.get("href") or "").strip()
        title = offer_el.get_text(" ", strip=True)
        if not title or not raw_href:
            continue
        id_m = re.search(r"/(\d{6,})(?:[/?#]|$)", raw_href)
        job_id = id_m.group(1) if id_m else raw_href
        if job_id in seen_ids:
            continue
        seen_ids.add(job_id)

        url = f"https://www.jobillico.com{raw_href}" if raw_href.startswith("/") else raw_href
        url = url.split("?lshs=")[0]

        comp_links = card.select('a[href*="/see-company/"], a[href*="/voir-entreprise/"]')
        company = next((a.get_text(" ", strip=True) for a in comp_links if a.get_text(" ", strip=True)), "")
        lines = [ln.strip() for ln in card.get_text("\n").splitlines() if ln.strip()]
        if not company and len(lines) >= 2:
            company = lines[1]
        company = company or "Jobillico Employer"

        loc_line = next(
            (
                ln
                for ln in lines
                if len(ln) < 65
                and re.search(r"\s-\s[A-Z]{2}\b|Montr[eé]al|Qu[eé]bec|Laval|Longueuil|Brossard|Dorval|Gatineau|Sherbrooke|Saint-Laurent|Boucherville|Terrebonne", ln, re.I)
            ),
            default_location,
        )
        location = re.sub(r"\s+-\s+", ", ", loc_line)
        desc_text = " ".join(lines[:6])[:500]
        sal_min, sal_max, sal_curr = parse_salary_range("", desc_text, default_currency="CAD")

        results.append(
            {
                "external_id": f"jobillico:{job_id}",
                "source": "jsearch",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": normalize_work_mode(None, location, f"{title} {desc_text}"),
                "employment_type": normalize_employment_type("", title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, "", desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": "",
                "requirements_json": extract_requirements(desc_text),
                "url": url,
                "apply_url": url,
                "ats_type": "jobillico",
                "posted_at": utcnow(),
            }
        )
    return results


def parse_jobbank_html(raw_html: str) -> list[dict[str, Any]]:
    """Parse Government of Canada Job Bank (Guichet-Emplois / Emploi-Québec / Jobillico) search HTML."""
    if not raw_html or "article-" not in raw_html:
        return []

    soup = BeautifulSoup(raw_html, "html.parser")
    results: list[dict[str, Any]] = []

    for article in soup.select("article[id^='article-']"):
        art_id = str(article.get("id") or "").replace("article-", "").strip()
        link_el = article.select_one("a.resultJobItem")
        title_el = article.select_one(".noctitle")
        if not title_el or not art_id:
            continue

        raw_title = title_el.get_text(" ", strip=True)
        if not raw_title:
            continue
        title = raw_title[0].upper() + raw_title[1:] if raw_title.islower() else raw_title
        # Capitalize clean words when all lowercase NOC title
        if raw_title.islower():
            title = " ".join(w.capitalize() if len(w) > 2 else w for w in raw_title.split())
            title = title[0].upper() + title[1:] if title else raw_title

        raw_href = str(link_el.get("href") or "") if link_el else f"/jobsearch/jobposting/{art_id}"
        clean_path = raw_href.split(";jsessionid=")[0].split("?")[0].strip()
        if not clean_path.startswith("/"):
            clean_path = f"/jobsearch/jobposting/{art_id}"
        url = f"https://www.jobbank.gc.ca{clean_path}"

        biz_el = article.select_one("li.business")
        company = biz_el.get_text(" ", strip=True) if biz_el else "Canadian Employer"

        loc_el = article.select_one("li.location")
        raw_loc = loc_el.get_text(" ", strip=True) if loc_el else "Canada"
        raw_loc = re.sub(r"^(?:Location|Lieu)\s*", "", raw_loc, flags=re.IGNORECASE).strip()
        # Normalize 'Montréal (QC)' -> 'Montréal, QC, Canada'
        m_prov = re.match(r"^(.+?)\s*\(([A-Z]{2})\)$", raw_loc)
        if m_prov:
            location = f"{m_prov.group(1).strip()}, {m_prov.group(2)}, Canada"
        elif "canada" not in raw_loc.lower():
            location = f"{raw_loc}, Canada"
        else:
            location = raw_loc

        tele_el = article.select_one("span.telework")
        tele_raw = tele_el.get_text(" ", strip=True).lower() if tele_el else ""
        if "hybrid" in tele_raw or "hybride" in tele_raw:
            work_mode = "hybrid"
        elif any(k in tele_raw for k in ("telework", "remote", "télétravail", "virtual")):
            work_mode = "remote"
        else:
            work_mode = "onsite"

        sal_el = article.select_one("li.salary")
        sal_raw = sal_el.get_text(" ", strip=True) if sal_el else ""
        sal_clean = re.sub(r"^(?:Salary|Salaire)\s*", "", sal_raw, flags=re.IGNORECASE).strip()
        sal_min, sal_max, sal_curr = _parse_jobbank_salary(sal_clean)

        date_el = article.select_one("li.date")
        posted_dt = parse_datetime_any(date_el.get_text(" ", strip=True) if date_el else None)

        partner_els = article.select(".job-source .wb-inv")
        partner = partner_els[0].get_text(" ", strip=True) if partner_els else "Job Bank Canada"
        if "québec" in partner.lower() or "quebec" in partner.lower():
            partner_display = "Emploi-Québec (Placement en ligne)"
        else:
            partner_display = partner

        desc_parts = [
            f"{title} — {company} ({location}).",
            f"Work arrangement: {work_mode.title()}.",
        ]
        if sal_clean:
            desc_parts.append(f"Compensation: {sal_clean} (CAD).")
        desc_parts.append(f"Verified Canadian listing syndicated via {partner_display} / Government of Canada Job Bank.")
        desc_text = " ".join(desc_parts)

        results.append(
            {
                "external_id": f"jb:{art_id}",
                "source": "jobbank",
                "title": title,
                "company": company,
                "location": location,
                "work_mode": work_mode,
                "employment_type": normalize_employment_type("", title),
                "experience_level": normalize_experience_level(title, "", desc_text),
                "field_category": infer_field_category(title, "", desc_text),
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_currency": sal_curr,
                "description_text": desc_text,
                "description_html": "",
                "requirements_json": extract_requirements(f"{title} {desc_text}", tags=[partner_display] if partner_display else None),
                "url": url,
                "apply_url": url,
                "ats_type": "jobbank",
                "posted_at": posted_dt or utcnow(),
            }
        )
    return results


# ---------------------------------------------------------------------------
# Bilingual & Structured Location + Title Filter Engine
# ---------------------------------------------------------------------------

def _parse_location_targets(req: JobDiscoverRequest) -> list[dict[str, Any]]:
    """Normalize both `req.structured_locations` and legacy `req.locations` into structured match targets."""
    targets: list[dict[str, Any]] = []

    for sl in req.structured_locations or []:
        city_f = fold_accents(sl.city.strip())
        prov_cd = (sl.province_code or "").strip().upper()
        prov_f = fold_accents(sl.province_state.strip())
        if not prov_cd and prov_f in PROVINCE_NAME_TO_CODE:
            prov_cd = PROVINCE_NAME_TO_CODE[prov_f]
        if prov_cd in CANADIAN_PROVINCES and not prov_f:
            prov_f = fold_accents(CANADIAN_PROVINCES[prov_cd])

        cc = (sl.country_code or "").strip().upper()
        country_f = fold_accents(sl.country.strip())
        if not cc:
            if country_f in {"canada", "ca"} or prov_cd in CANADIAN_PROVINCES:
                cc = "CA"
            elif country_f in {"united states", "usa", "us", "u.s.", "u.s.a."}:
                cc = "US"
        if cc == "CA" and not country_f:
            country_f = "canada"
        elif cc == "US" and not country_f:
            country_f = "united states"

        pc = re.sub(r"[^A-Za-z0-9]", "", (sl.postal_code or "")).upper()
        if not any([city_f, prov_cd, prov_f, cc, country_f, pc]):
            continue

        targets.append(
            {
                "raw": sl.label or f"{sl.city}, {prov_cd}, {cc}",
                "city_fold": city_f,
                "province_code": prov_cd,
                "province_fold": prov_f,
                "country_code": cc,
                "country_fold": country_f,
                "postal_prefix": pc[:3] if pc else "",
                "radius_km": sl.radius_km if sl.radius_km is not None else 25,
                "is_remote": False,
                "is_global": False,
            }
        )

    us_aliases = {"us", "usa", "united states", "u.s.", "u.s.a."}
    for raw_loc in req.locations or []:
        ql = fold_accents(raw_loc.strip())
        if not ql:
            continue
        if ql in {"any", "anywhere", "worldwide", "global"}:
            targets.append({"raw": raw_loc, "is_global": True, "is_remote": False})
            continue
        if ql == "remote":
            targets.append({"raw": raw_loc, "is_global": False, "is_remote": True})
            continue
        if ql in us_aliases:
            targets.append(
                {
                    "raw": raw_loc,
                    "city_fold": "",
                    "province_code": "",
                    "province_fold": "",
                    "country_code": "US",
                    "country_fold": "united states",
                    "postal_prefix": "",
                    "radius_km": 50,
                    "is_remote": False,
                    "is_global": False,
                }
            )
            continue

        # Parse free-text location like "Montreal Canada", "Montréal, QC", "Toronto, Ontario, Canada"
        tokens = [t.strip() for t in re.split(r"[,;/]+|\s{2,}", ql) if t.strip()]
        words = [w for w in re.split(r"[\s,;/()]+", ql) if w]
        cc = ""
        country_f = ""
        prov_cd = ""
        prov_f = ""
        city_candidates: list[str] = []

        if "canada" in words or (len(tokens) >= 2 and tokens[-1] == "ca" and any(p in words for p in ("qc", "on", "bc", "ab", "montreal", "toronto", "vancouver", "ottawa", "quebec", "laval"))):
            cc = "CA"
            country_f = "canada"
        elif any(w in us_aliases for w in tokens) or any(w in {"usa", "u.s."} for w in words):
            cc = "US"
            country_f = "united states"

        # Detect Canadian province name/code in tokens
        for part in tokens if len(tokens) > 1 else words:
            if part in PROVINCE_NAME_TO_CODE:
                # Beware: "quebec" alone could mean Quebec City or Province of Quebec
                if part == "quebec" and len(words) == 1:
                    prov_cd = "QC"
                    prov_f = "quebec"
                elif part != "canada":
                    prov_cd = PROVINCE_NAME_TO_CODE[part]
                    prov_f = fold_accents(CANADIAN_PROVINCES.get(prov_cd, part))
                    if not cc:
                        cc = "CA"
                        country_f = "canada"

        # Strip country and province tokens to isolate city name (e.g. "montreal canada" -> "montreal")
        strip_words = {"canada", "usa", "united states", "qc", "on", "bc", "ab", "mb", "sk", "ns", "nb", "nl", "pe"}
        if prov_f and ql != prov_f:
            strip_words.add(prov_f)
        rem = ql
        for sw in sorted(strip_words, key=len, reverse=True):
            rem = re.sub(rf"(?<![a-z]){re.escape(sw)}(?![a-z])", " ", rem)
        rem_city = re.sub(r"[,;/()]+", " ", rem).strip()
        rem_city = re.sub(r"\s+", " ", rem_city)
        if rem_city:
            city_candidates.append(rem_city)

        city_f = city_candidates[0] if city_candidates else ""
        if city_f in {"montreal", "laval", "longueuil", "brossard", "gatineau", "sherbrooke", "trois-rivieres", "levis", "dorval", "pointe-claire"}:
            cc = cc or "CA"
            country_f = country_f or "canada"
            prov_cd = prov_cd or "QC"
            prov_f = prov_f or "quebec"
        elif city_f in {"toronto", "ottawa", "waterloo", "mississauga"}:
            cc = cc or "CA"
            country_f = country_f or "canada"
            prov_cd = prov_cd or "ON"
            prov_f = prov_f or "ontario"
        elif city_f == "vancouver":
            cc = cc or "CA"
            country_f = country_f or "canada"
            prov_cd = prov_cd or "BC"
            prov_f = prov_f or "british columbia"

        targets.append(
            {
                "raw": raw_loc,
                "raw_fold": ql,
                "city_fold": city_f,
                "province_code": prov_cd,
                "province_fold": prov_f,
                "country_code": cc,
                "country_fold": country_f,
                "postal_prefix": "",
                "radius_km": 25,
                "is_remote": False,
                "is_global": False,
            }
        )

    # Deduplicate targets
    deduped: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for t in targets:
        k = f"{t.get('is_global')}|{t.get('is_remote')}|{t.get('city_fold')}|{t.get('province_code')}|{t.get('country_code')}|{t.get('postal_prefix')}|{t.get('raw_fold', '')}"
        if k not in seen_keys:
            seen_keys.add(k)
            deduped.append(t)
    return deduped


def job_location_tier(job: dict[str, Any], targets: list[dict[str, Any]], include_country_remote: bool = True) -> int:
    """Return location match tier:
    3 = Exact city / Greater Metro / postal match
    2 = Same province/state match
    1 = Same country or Country-eligible Remote match
    0 = Does not match
    """
    if not targets:
        return 3

    loc_raw = str(job.get("location") or "")
    loc_fold = fold_accents(loc_raw)
    work_mode = str(job.get("work_mode") or "").lower()

    best_tier = 0
    for t in targets:
        if t.get("is_global"):
            return 3
        if t.get("is_remote"):
            if work_mode == "remote" or "remote" in loc_fold:
                best_tier = max(best_tier, 3)
            continue

        raw_fold = t.get("raw_fold") or ""
        if raw_fold and raw_fold in loc_fold:
            return 3

        city_f = t.get("city_fold") or ""
        prov_cd = (t.get("province_code") or "").lower()
        prov_f = t.get("province_fold") or ""
        cc = (t.get("country_code") or "").upper()
        radius_km = int(t.get("radius_km") or 25)

        # 1. City / Greater Metro match
        if city_f:
            metro_terms = {city_f}
            if radius_km >= 15 and city_f in METRO_CLUSTERS:
                metro_terms = METRO_CLUSTERS[city_f]
            if any(
                re.search(rf"(?<![a-z]){re.escape(mt)}(?![a-z])", loc_fold)
                for mt in metro_terms
            ):
                return 3
            # If user explicitly asked for a specific city, check Province-wide Hybrid/Remote or Country-Eligible Remote
            if prov_f and prov_f in loc_fold and not any(other_c in loc_fold for other_c in ("quebec city", "ville de quebec", "gatineau", "sherbrooke")):
                if work_mode in {"remote", "hybrid"} or any(rm in loc_fold for rm in ("remote", "teletravail", "hybride", "hybrid")):
                    best_tier = max(best_tier, 2)
                    continue
            if include_country_remote and (work_mode == "remote" or "remote" in loc_fold or "teletravail" in loc_fold):
                if cc == "CA" and _is_canada_eligible_remote(loc_fold):
                    best_tier = max(best_tier, 1)
                elif cc == "US" and _is_us_eligible_remote(loc_fold):
                    best_tier = max(best_tier, 1)
            continue

        # 2. Province-level filter (no specific city requested)
        if prov_cd or prov_f:
            prov_hit = False
            if prov_f and re.search(rf"(?<![a-z]){re.escape(prov_f)}(?![a-z])", loc_fold):
                prov_hit = True
            elif prov_cd and re.search(rf"(?<![a-z]){re.escape(prov_cd)}(?![a-z])", loc_fold):
                # Guard against "CA" meaning California vs Canada when checking province_code
                if prov_cd != "ca" or cc == "US":
                    prov_hit = True
            if prov_hit:
                best_tier = max(best_tier, 2)
                continue
            if include_country_remote and work_mode == "remote" and cc == "CA" and _is_canada_eligible_remote(loc_fold):
                best_tier = max(best_tier, 1)
            continue

        # 3. Country-level filter (no city or province requested)
        if cc == "CA":
            ca_markers = (
                "canada",
                "montreal",
                "quebec",
                "toronto",
                "vancouver",
                "ottawa",
                "calgary",
                "edmonton",
                "winnipeg",
                "halifax",
                "waterloo",
                "laval",
                "(qc)",
                ", qc",
                "(on)",
                ", on",
                "(bc)",
                ", bc",
            )
            if any(m in loc_fold for m in ca_markers):
                best_tier = max(best_tier, 2)
            elif include_country_remote and work_mode == "remote" and _is_canada_eligible_remote(loc_fold):
                best_tier = max(best_tier, 1)
        elif cc == "US":
            if any(alias in loc_fold for alias in ("usa", "united states", "us", "anywhere", "worldwide", "north america")):
                best_tier = max(best_tier, 2)
        else:
            cf = t.get("country_fold") or ""
            if cf and cf in loc_fold:
                best_tier = max(best_tier, 2)

    return best_tier


def _is_canada_eligible_remote(loc_fold: str) -> bool:
    """Return True if a remote job's location string permits working from Canada."""
    # Exclude explicit US-only, UK-only, or Europe-only restrictions unless Canada is also listed
    if "canada" in loc_fold or "quebec" in loc_fold or "montreal" in loc_fold:
        return True
    disqualifiers = (
        "us only",
        "usa only",
        "u.s. only",
        "remote - us",
        "remote (us)",
        "remote, us",
        "united states",
        "usa",
        "europe",
        "uk only",
        "united kingdom",
        "germany",
        "emea",
        "apac",
        "latam",
        "india",
    )
    if any(d in loc_fold for d in disqualifiers):
        return False
    return any(
        ok in loc_fold
        for ok in ("north america", "americas", "anywhere", "worldwide", "global")
    ) or loc_fold.strip() in {"remote", "flexible / remote"}


def _is_us_eligible_remote(loc_fold: str) -> bool:
    if any(u in loc_fold for u in ("usa", "united states", "us", "north america", "americas", "anywhere", "worldwide", "global")):
        return True
    return loc_fold.strip() in {"remote", "flexible / remote"}


def _expand_bilingual_titles(titles: list[str]) -> list[str]:
    """Expand English/French job titles with bilingual Québec/Canada equivalents."""
    expanded: list[str] = []
    for raw_t in titles:
        folded = fold_accents(raw_t.strip())
        if not folded:
            continue
        expanded.append(folded)
        for key, syns in BILINGUAL_TITLE_SYNONYMS.items():
            if key in folded or folded == key:
                expanded.extend(syns)
            elif any(s == folded for s in syns):
                expanded.append(key)
    return list(dict.fromkeys(expanded))


def matches_discovery_filters(job: dict[str, Any], req: JobDiscoverRequest) -> bool:
    """Return True if a normalized job dict satisfies all user-supplied discovery filters."""
    title_low = fold_accents(str(job.get("title") or ""))
    field_low = fold_accents(str(job.get("field_category") or ""))
    desc_low = fold_accents(str(job.get("description_text") or ""))
    work_mode = str(job.get("work_mode") or "").lower()
    emp_type = str(job.get("employment_type") or "").lower()
    exp_level = str(job.get("experience_level") or "").lower()

    # 1. Titles & Role-Domain filter (accent-folded + bilingual FR/EN expansion + full-text analytics/skill matching)
    if req.titles:
        reqs_low = fold_accents(" ".join(str(r) for r in (job.get("requirements_json") or [])))
        title_hay = f"{title_low} {field_low}"
        full_hay = f"{title_low} {field_low} {reqs_low} {desc_low}"
        matched_title = False

        # Pass A: Title / field category match across bilingual & role-family equivalents
        for q in _expand_bilingual_titles(req.titles):
            if q in title_low:
                matched_title = True
                break
            tokens = [
                tok
                for tok in re.findall(r"[a-z0-9+#.]+", q)
                if len(tok) > 1 and tok not in TITLE_TOKEN_STOPWORDS
            ]
            if tokens and all(tok in title_hay for tok in tokens):
                matched_title = True
                break

        # Pass B: Full-text description & requirements match (just like LinkedIn/Indeed/Adzuna search!)
        if not matched_title:
            raw_folded_titles = [fold_accents(rt.strip()) for rt in req.titles if rt and rt.strip()]
            fulltext_phrases = list(raw_folded_titles)
            if any("analytic" in rf or "data analyst" in rf for rf in raw_folded_titles):
                fulltext_phrases.extend(
                    [
                        "analytics",
                        "analytique",
                        "data analysis",
                        "analyse de donnees",
                        "analyste de donnees",
                        "business intelligence",
                        "intelligence d'affaires",
                        "power bi",
                        "tableau",
                    ]
                )
            for phrase in fulltext_phrases:
                if len(phrase) >= 5 and phrase in full_hay:
                    matched_title = True
                    break

        if not matched_title:
            return False

    # 2. Fields / industries filter
    if req.fields:
        field_hay = f"{field_low} {title_low} {desc_low[:600]}"
        if not any(fold_accents(f.strip()) in field_hay for f in req.fields if f.strip()):
            return False

    # 3. Work modes filter
    allowed_modes: set[str] = set()
    if req.work_modes:
        allowed_modes = {normalize_work_mode(m) for m in req.work_modes if m.strip()}
        if allowed_modes and work_mode not in allowed_modes:
            return False

    # 4. Structured & unstructured locations filter
    loc_targets = _parse_location_targets(req)
    if loc_targets:
        allow_remote_expansion = bool(req.include_country_remote) and (
            not allowed_modes or "remote" in allowed_modes
        )
        if job_location_tier(job, loc_targets, include_country_remote=allow_remote_expansion) == 0:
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
        reqs_str = fold_accents(" ".join(str(r) for r in (job.get("requirements_json") or [])))
        kw_hay = f"{title_low} {reqs_str} {desc_low}"
        if not any(fold_accents(kw.strip()) in kw_hay for kw in req.keywords if kw.strip()):
            return False

    # 9. Posted within days filter
    if req.posted_within_days and req.posted_within_days > 0:
        cutoff = utcnow() - timedelta(days=int(req.posted_within_days))
        posted_dt = job.get("posted_at")
        if isinstance(posted_dt, datetime) and posted_dt < cutoff:
            return False

    return True


# ---------------------------------------------------------------------------
# Concurrent Fetchers
# ---------------------------------------------------------------------------

async def _fetch_json_safe(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    url: str,
    params: Optional[dict[str, Any]] = None,
    headers: Optional[dict[str, str]] = None,
    source_label: str = "",
) -> Any:
    """Fetch JSON from a public API endpoint with semaphore concurrency and graceful error handling."""
    async with semaphore:
        try:
            resp = await client.get(url, params=params, headers=headers)
            if resp.status_code == 404:
                return None
            if resp.status_code >= 400:
                logger.debug("Source %s (%s) returned HTTP %d", source_label, url, resp.status_code)
                return None
            return resp.json()
        except Exception as exc:
            logger.debug("Source %s (%s) failed gracefully: %s", source_label, url, exc)
            return None


async def _post_json_safe(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    url: str,
    json_body: dict[str, Any],
    stagger_sec: float = 0.0,
    source_label: str = "",
) -> Any:
    """POST JSON to a public career endpoint (Workday CXS / Workable v3) with gentle concurrency."""
    async with semaphore:
        if stagger_sec > 0:
            await asyncio.sleep(stagger_sec)
        try:
            resp = await client.post(
                url,
                json=json_body,
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                timeout=5.5,
            )
            if resp.status_code >= 400:
                logger.debug("Source %s (%s) returned HTTP %d", source_label, url, resp.status_code)
                return None
            return resp.json()
        except Exception as exc:
            logger.debug("Source %s (%s) failed gracefully: %s", source_label, url, exc)
            return None


async def _resolve_jobbank_query_plans(
    client: httpx.AsyncClient,
    req: JobDiscoverRequest,
    loc_targets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build concurrent Government of Canada Job Bank query plans targeting up to 1,000+ Canadian listings."""
    # Determine if search targets Canada (or no specific non-Canadian country)
    non_ca_only = bool(loc_targets) and all(
        t.get("country_code") not in {"", "CA"} and not t.get("is_global") and not t.get("is_remote")
        for t in loc_targets
    )
    if non_ca_only:
        return []

    city_ids: list[tuple[str, str]] = []  # (mid, prov_cd)
    provinces: list[str] = []
    postal_codes: list[str] = []

    for sl in req.structured_locations or []:
        pc_clean = re.sub(r"[^A-Za-z0-9]", "", (sl.postal_code or "")).upper()
        if len(pc_clean) == 6 and re.match(r"^[A-Z]\d[A-Z]\d[A-Z]\d$", pc_clean):
            postal_codes.append(pc_clean)

    for t in loc_targets:
        if t.get("country_code") not in {"", "CA"}:
            continue
        cf = t.get("city_fold") or ""
        pcd = (t.get("province_code") or "").upper()
        radius = int(t.get("radius_km") or 25)

        if cf in JOBBANK_CITY_ID_CACHE:
            mid, pr = JOBBANK_CITY_ID_CACHE[cf]
            city_ids.append((mid, pr))
            # For Greater Montréal searches wanting 1,000+ listings, also pull major CMM sister hubs!
            if cf == "montreal" and radius >= 15 and int(req.target_volume or 1200) >= 800:
                for sub_city in ("laval", "longueuil", "brossard", "pointe-claire", "dorval"):
                    city_ids.append(JOBBANK_CITY_ID_CACHE[sub_city])
        elif cf:
            try:
                r = await client.get(
                    "https://www.jobbank.gc.ca/core/ta-cityprovsuggest_en/select",
                    params={"q": cf, "fq": "NOT postalcode_cnt:0", "wt": "json", "rows": 2},
                )
                if r.status_code == 200:
                    docs = (r.json().get("response") or {}).get("docs") or []
                    if docs and docs[0].get("city_id"):
                        city_ids.append((str(docs[0]["city_id"]), str(docs[0].get("province_cd") or pcd or "QC")))
            except Exception:
                pass
        elif pcd in CANADIAN_PROVINCES:
            provinces.append(pcd)

    # Default to Québec / Montréal if Canada targeted with no city or completely blank location
    if not city_ids and not provinces and not postal_codes:
        provinces.append("QC")

    city_ids = list(dict.fromkeys(city_ids))
    provinces = list(dict.fromkeys(provinces))

    # Job Bank Canada uses single-token NOC occupational stems (multi-word phrases like "data analytics" return 0)
    raw_titles = [t.strip() for t in req.titles[:3] if t.strip()]
    if raw_titles:
        jb_terms: list[str] = []
        for rt in raw_titles:
            jb_terms.append(rt)
            for tok in re.findall(r"[A-Za-zÀ-ÿ]{3,}", rt):
                low_tok = fold_accents(tok)
                if low_tok not in TITLE_TOKEN_STOPWORDS and low_tok not in {"analytics"}:
                    jb_terms.append(tok)
                elif low_tok == "analytics":
                    jb_terms.append("analyst")
                    jb_terms.append("analyste")
        search_terms = list(dict.fromkeys(jb_terms))[:4]
    else:
        search_terms = [""]
    target_vol = max(200, min(2500, int(req.target_volume or 1200)))

    plans: list[dict[str, Any]] = []
    if city_ids:
        primary_mid, _ = city_ids[0]
        # Primary city: full 31 pages when broad city search; 4 gentle pages per stem when title-filtered so WAF never throttles
        primary_pages_m = min(31, max(8, target_vol // 32)) if search_terms == [""] else 4
        for term in search_terms:
            for p in range(1, primary_pages_m + 1):
                params: dict[str, Any] = {"mid": primary_mid, "page": p, "sort": "M"}
                if term:
                    params["searchstring"] = term
                plans.append(params)
            if search_terms == [""] and target_vol >= 900:
                for p in range(1, 13):
                    plans.append({"mid": primary_mid, "page": p, "sort": "D"})

        # Greater Metro sister municipalities (e.g. Laval, Longueuil, Brossard, Pointe-Claire, Dorval)
        sub_city_slice = city_ids[1:6] if search_terms == [""] else city_ids[1:3]
        for sub_mid, _ in sub_city_slice:
            sub_pages = 7 if search_terms == [""] else 1
            for term in search_terms[:2]:
                for p in range(1, sub_pages + 1):
                    params = {"mid": sub_mid, "page": p, "sort": "M"}
                    if term:
                        params["searchstring"] = term
                    plans.append(params)
    elif postal_codes:
        for pc in postal_codes[:2]:
            for term in search_terms:
                for p in range(1, 16):
                    params = {"pst": pc, "page": p, "sort": "M"}
                    if term:
                        params["searchstring"] = term
                    plans.append(params)
    else:
        for prov in provinces[:2]:
            prov_pages = min(30, max(10, target_vol // 35)) if search_terms == [""] else 10
            for term in search_terms:
                for p in range(1, prov_pages + 1):
                    params = {"fprov": prov, "page": p, "sort": "M"}
                    if term:
                        params["searchstring"] = term
                    plans.append(params)

    return plans[:72]


BROWSER_HTML_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-CA,en;q=0.9,fr-CA;q=0.8,fr;q=0.7",
}


def _build_fast_bilingual_queries(req: JobDiscoverRequest, canada_focused: bool) -> list[str]:
    """Build up to 6 distinct English + French search queries (including broad domain stems like 'analytics' / 'analyste')."""
    raw = [t.strip() for t in req.titles if t and t.strip()]
    if not raw:
        if req.keywords:
            return [" ".join(k.strip() for k in req.keywords[:2] if k.strip())]
        return [""]

    out: list[str] = []
    seen: set[str] = set()

    def _push(val: str) -> None:
        v = " ".join(val.strip().split())
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)

    for r in raw[:3]:
        _push(r)
        rf = fold_accents(r)
        if "analytic" in rf or "data analyst" in rf:
            _push("analytics")
            if canada_focused:
                _push("analyste")
                _push("analyste de données")
                _push("business intelligence")
                _push("data")
        elif canada_focused:
            for k, syns in BILINGUAL_TITLE_SYNONYMS.items():
                if k in rf or rf == k:
                    for s in syns[:2]:
                        _push(s)
                    break

    return out[:6]


async def _fetch_adzuna_public_html_batch(
    client: httpx.AsyncClient,
    req: JobDiscoverRequest,
    primary_city: str,
    primary_cc: str,
) -> list[dict[str, Any]]:
    """Concurrently fetch multi-page Adzuna Canada / US HTML listings in ~2s without requiring paid API keys."""
    is_ca = primary_cc == "CA"
    host = "https://www.adzuna.ca" if is_ca else "https://www.adzuna.com"
    city_label = "Montréal" if primary_city in {"", "montreal"} and is_ca else (primary_city.title() or "Montréal")
    default_curr = "CAD" if is_ca else "USD"
    queries = _build_fast_bilingual_queries(req, canada_focused=is_ca)
    pages_per_q = 7 if (int(req.target_volume or 1200) >= 1000 and queries != [""]) else (12 if queries == [""] else 4)

    sem = asyncio.Semaphore(8)
    plans: list[dict[str, Any]] = []
    for q in queries:
        for pg in range(1, pages_per_q + 1):
            params: dict[str, Any] = {"w": city_label, "p": pg}
            if q:
                params["q"] = q
            plans.append(params)

    async def _one(p: dict[str, Any]) -> list[dict[str, Any]]:
        async with sem:
            try:
                r = await client.get(f"{host}/search", params=p, headers=BROWSER_HTML_HEADERS, timeout=9.0)
                if r.status_code != 200:
                    return []
                return parse_adzuna_html(r.text, default_location=f"{city_label}, QC" if is_ca else city_label, default_currency=default_curr)
            except Exception:
                return []

    batches = await asyncio.gather(*(_one(pl) for pl in plans[:38]), return_exceptions=True)
    combined: list[dict[str, Any]] = []
    for b in batches:
        if isinstance(b, list):
            combined.extend(b)
    return combined


async def _fetch_jobillico_public_html_batch(
    client: httpx.AsyncClient,
    req: JobDiscoverRequest,
    primary_city: str,
    canada_focused: bool,
) -> list[dict[str, Any]]:
    """Concurrently fetch multi-page Jobillico Québec / Canada HTML listings in ~2s."""
    if not canada_focused:
        return []
    queries = _build_fast_bilingual_queries(req, canada_focused=True)
    cities = ["Montréal", "Laval", "Longueuil"] if primary_city in {"", "montreal"} else [primary_city.title()]
    pages_primary = 5 if int(req.target_volume or 1200) >= 1000 else 3

    sem = asyncio.Semaphore(8)
    plans: list[dict[str, Any]] = []
    for q in queries[:5]:
        for pg in range(1, pages_primary + 1):
            p: dict[str, Any] = {"scty": cities[0], "ipg": pg}
            if q:
                p["skwd"] = q
            plans.append(p)
    for sub_c in cities[1:]:
        for q in queries[:2]:
            p = {"scty": sub_c, "ipg": 1}
            if q:
                p["skwd"] = q
            plans.append(p)

    async def _one(p: dict[str, Any]) -> list[dict[str, Any]]:
        async with sem:
            try:
                r = await client.get(
                    "https://www.jobillico.com/search-jobs",
                    params=p,
                    headers=BROWSER_HTML_HEADERS,
                    timeout=9.0,
                )
                if r.status_code != 200:
                    return []
                return parse_jobillico_html(r.text, default_location=f"{p['scty']}, QC")
            except Exception:
                return []

    batches = await asyncio.gather(*(_one(pl) for pl in plans[:30]), return_exceptions=True)
    combined: list[dict[str, Any]] = []
    for b in batches:
        if isinstance(b, list):
            combined.extend(b)
    return combined


async def _fetch_jobbank_batch(
    client: httpx.AsyncClient,
    req: JobDiscoverRequest,
    loc_targets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Concurrently fetch and parse Government of Canada Job Bank pages."""
    plans = await _resolve_jobbank_query_plans(client, req, loc_targets)
    if not plans:
        return []

    jb_sem = asyncio.Semaphore(5)

    async def _get_page(params: dict[str, Any]) -> list[dict[str, Any]]:
        async with jb_sem:
            try:
                resp = await client.get(
                    "https://www.jobbank.gc.ca/jobsearch/jobsearch",
                    params=params,
                )
                if resp.status_code != 200:
                    return []
                return parse_jobbank_html(resp.text)
            except Exception as exc:
                logger.debug("Job Bank page %s skipped: %s", params, exc)
                return []

    batches = await asyncio.gather(*(_get_page(pl) for pl in plans), return_exceptions=True)
    combined: list[dict[str, Any]] = []
    for b in batches:
        if isinstance(b, list):
            combined.extend(b)
    return combined


def _derive_location_priority_terms(loc_targets: list[dict[str, Any]]) -> list[str]:
    """Build location substrings used to prioritize ATS board items before per-board capping."""
    terms: list[str] = []
    for t in loc_targets:
        cf = t.get("city_fold") or ""
        if cf:
            terms.append(cf)
            if cf in METRO_CLUSTERS:
                terms.extend(list(METRO_CLUSTERS[cf])[:8])
        pf = t.get("province_fold") or ""
        if pf:
            terms.append(pf)
        pcd = (t.get("province_code") or "").lower()
        if pcd and pcd != "ca":
            terms.append(f", {pcd}")
            terms.append(f"({pcd})")
        if t.get("country_code") == "CA":
            terms.append("canada")
    return list(dict.fromkeys(terms))


def _is_canada_search(loc_targets: list[dict[str, Any]]) -> bool:
    if not loc_targets:
        return True
    return any(t.get("country_code") == "CA" or t.get("is_global") for t in loc_targets)


def _primary_city_and_country(loc_targets: list[dict[str, Any]]) -> tuple[str, str]:
    for t in loc_targets:
        city = t.get("city_fold") or ""
        cc = (t.get("country_code") or "").upper()
        if city or cc:
            return city, (cc or "CA")
    return "montreal", "CA"


async def fetch_all_public_sources(
    req: JobDiscoverRequest,
    http_client: Optional[httpx.AsyncClient] = None,
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, str]]:
    """Concurrently fetch and normalize live jobs across Canada/Québec, Global ATS, and Portal sources."""
    ext_keys = load_external_keys()
    adzuna_id = ext_keys["adzuna_app_id"]
    adzuna_key = ext_keys["adzuna_app_key"]
    jsearch_key = ext_keys["jsearch_api_key"]

    enabled_sources: set[str] = set()
    if req.sources:
        for s in req.sources:
            norm_s = normalize_source_key(s)
            if norm_s in ALL_PUBLIC_SOURCES:
                enabled_sources.add(norm_s)

    if not enabled_sources:
        enabled_sources = {
            "jobbank",
            "smartrecruiters",
            "workday",
            "workable",
            "jobicy",
            "himalayas",
            "remotive",
            "arbeitnow",
            "themuse",
            "greenhouse",
            "lever",
            "ashby",
        }
        if adzuna_id and adzuna_key:
            enabled_sources.add("adzuna")
        if jsearch_key:
            enabled_sources.add("jsearch")

    loc_targets = _parse_location_targets(req)
    loc_priority_terms = _derive_location_priority_terms(loc_targets)
    canada_focused = _is_canada_search(loc_targets)
    primary_city, primary_cc = _primary_city_and_country(loc_targets)

    boards = _resolve_company_boards(req.company_boards)
    query_terms = list(dict.fromkeys([*req.titles, *req.keywords]))
    semaphore = asyncio.Semaphore(14)
    workday_semaphore = asyncio.Semaphore(2)

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(
        timeout=httpx.Timeout(12.0, connect=5.0),
        headers=HTTP_HEADERS,
        follow_redirects=True,
    )

    source_breakdown: dict[str, int] = {src: 0 for src in sorted(enabled_sources)}
    source_notes: dict[str, str] = {}
    tasks: list[tuple[str, Any, asyncio.Task[Any]]] = []

    try:
        # 1. Government of Canada National Job Bank + Fast Public HTML Aggregators (Adzuna.ca & Jobillico)
        jobbank_task: Optional[asyncio.Task[list[dict[str, Any]]]] = None
        if "jobbank" in enabled_sources:
            jobbank_task = asyncio.create_task(_fetch_jobbank_batch(client, req, loc_targets))

        adzuna_html_task: Optional[asyncio.Task[list[dict[str, Any]]]] = None
        if "adzuna" in enabled_sources and not (adzuna_id and adzuna_key):
            adzuna_html_task = asyncio.create_task(
                _fetch_adzuna_public_html_batch(client, req, primary_city, primary_cc)
            )

        jobillico_html_task: Optional[asyncio.Task[list[dict[str, Any]]]] = None
        if "jsearch" in enabled_sources and not jsearch_key and canada_focused:
            jobillico_html_task = asyncio.create_task(
                _fetch_jobillico_public_html_batch(client, req, primary_city, canada_focused)
            )

        # 2. Remotive
        if "remotive" in enabled_sources:
            remotive_params: dict[str, Any] = {"limit": 150}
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

        # 3. Arbeitnow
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

        # 4. The Muse (regional pages for Montreal/Canada + Remote when targeting Canada, else page 1)
        if "themuse" in enabled_sources:
            if canada_focused and loc_targets:
                muse_locs = ["Montreal, Canada", "Toronto, Canada", "Flexible / Remote"]
                for m_loc in muse_locs:
                    for pg in (1, 2):
                        tasks.append(
                            (
                                "themuse",
                                m_loc,
                                asyncio.create_task(
                                    _fetch_json_safe(
                                        client,
                                        semaphore,
                                        "https://www.themuse.com/api/public/jobs",
                                        params={"page": pg, "location": m_loc},
                                        source_label=f"themuse:{m_loc}:{pg}",
                                    )
                                ),
                            )
                        )
            else:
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

        # 5. Jobicy (Canada geo feed + global remote)
        if "jobicy" in enabled_sources:
            jobicy_params: dict[str, Any] = {"count": 50}
            if canada_focused:
                jobicy_params["geo"] = "canada"
            tasks.append(
                (
                    "jobicy",
                    None,
                    asyncio.create_task(
                        _fetch_json_safe(
                            client,
                            semaphore,
                            "https://jobicy.com/api/v2/remote-jobs",
                            params=jobicy_params,
                            source_label="jobicy",
                        )
                    ),
                )
            )

        # 6. Himalayas
        if "himalayas" in enabled_sources:
            tasks.append(
                (
                    "himalayas",
                    None,
                    asyncio.create_task(
                        _fetch_json_safe(
                            client,
                            semaphore,
                            "https://himalayas.app/jobs/api",
                            params={"limit": 50},
                            source_label="himalayas",
                        )
                    ),
                )
            )

        # 7. Greenhouse Public Boards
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

        # 8. Lever Public Postings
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

        # 9. Ashby Public Job Boards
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

        # 10. SmartRecruiters Public Postings API
        if "smartrecruiters" in enabled_sources:
            for comp_slug in boards["smartrecruiters"]:
                sr_offsets = (0, 100) if comp_slug.lower() in {"ubisoft2", "sgs"} else (0,)
                for off in sr_offsets:
                    sr_params: dict[str, Any] = {"limit": 100, "offset": off}
                    if canada_focused:
                        sr_params["country"] = "ca"
                    if req.titles and len(req.titles) == 1:
                        sr_params["q"] = req.titles[0]
                    tasks.append(
                        (
                            "smartrecruiters",
                            comp_slug,
                            asyncio.create_task(
                                _fetch_json_safe(
                                    client,
                                    semaphore,
                                    f"https://api.smartrecruiters.com/v1/companies/{comp_slug}/postings",
                                    params=sr_params,
                                    source_label=f"smartrecruiters:{comp_slug}",
                                )
                            ),
                        )
                    )

        # 11. Workable Public v3 Career Boards
        if "workable" in enabled_sources:
            for wk_slug in boards["workable"]:
                tasks.append(
                    (
                        "workable",
                        wk_slug,
                        asyncio.create_task(
                            _post_json_safe(
                                client,
                                semaphore,
                                f"https://apply.workable.com/api/v3/accounts/{wk_slug}/jobs",
                                json_body={"query": req.titles[0] if len(req.titles) == 1 else "", "location": [], "department": [], "worktype": [], "remote": []},
                                source_label=f"workable:{wk_slug}",
                            )
                        ),
                    )
                )

        # 12. Workday Public Career Portals (Montréal / Québec / Canadian employers — multi-title + French fan-out)
        if "workday" in enabled_sources:
            wd_city_label = primary_city.title() if primary_city else ("Montreal" if canada_focused else "")
            wd_queries: list[str] = []
            if req.titles:
                for rt in req.titles[:2]:
                    q_txt = f"{rt.strip()} {wd_city_label}".strip()
                    if q_txt and q_txt not in wd_queries:
                        wd_queries.append(q_txt)
                if canada_focused:
                    expanded = _expand_bilingual_titles(req.titles[:2])
                    fr_wd = next(
                        (s for s in expanded if any(fm in s for fm in ("analyste", "developpeur", "ingenieur", "scientifique", "comptable", "conseiller"))),
                        None,
                    )
                    if fr_wd:
                        fr_q = f"{fr_wd} {wd_city_label}".strip()
                        if fr_q not in wd_queries:
                            wd_queries.append(fr_q)
            if not wd_queries:
                wd_queries = [wd_city_label or "Montreal"]

            req_idx = 0
            for wd_q in wd_queries[:3]:
                for portal in DEFAULT_WORKDAY_PORTALS:
                    wd_url = f"https://{portal['tenant']}.{portal['wd']}.myworkdayjobs.com/wday/cxs/{portal['tenant']}/{portal['site']}/jobs"
                    tasks.append(
                        (
                            "workday",
                            portal,
                            asyncio.create_task(
                                _post_json_safe(
                                    client,
                                    workday_semaphore,
                                    wd_url,
                                    json_body={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": wd_q},
                                    stagger_sec=0.08 * (req_idx % 4),
                                    source_label=f"workday:{portal['tenant']}:{wd_q}",
                                )
                            ),
                        )
                    )
                    req_idx += 1

        # 13. Adzuna Regional API (auto-switches to /ca/ for Canada with CAD & multi-page!)
        if "adzuna" in enabled_sources and adzuna_id and adzuna_key:
            adzuna_country = "ca" if primary_cc == "CA" else ("gb" if primary_cc == "GB" else ("fr" if primary_cc == "FR" else "us"))
            adzuna_curr = "CAD" if adzuna_country == "ca" else "USD"
            for pg in (1, 2, 3):
                adzuna_params: dict[str, Any] = {
                    "app_id": adzuna_id,
                    "app_key": adzuna_key,
                    "results_per_page": 50,
                    "content-type": "application/json",
                }
                if req.titles:
                    adzuna_params["what_or"] = " ".join(req.titles[:3])
                if primary_city:
                    adzuna_params["where"] = primary_city
                tasks.append(
                    (
                        "adzuna",
                        adzuna_curr,
                        asyncio.create_task(
                            _fetch_json_safe(
                                client,
                                semaphore,
                                f"https://api.adzuna.com/v1/api/jobs/{adzuna_country}/search/{pg}",
                                params=adzuna_params,
                                source_label=f"adzuna:{adzuna_country}:{pg}",
                            )
                        ),
                    )
                )
        elif "adzuna" in enabled_sources and not (adzuna_id and adzuna_key):
            # Will be pulled automatically via visible Chrome session in Step 15 below
            pass

        # 14. JSearch API (RapidAPI Google-for-Jobs -> LinkedIn, Indeed Canada, Jobillico, Glassdoor)
        if ("jsearch" in enabled_sources or "linkedin" in enabled_sources or "indeed" in enabled_sources) and jsearch_key:
            q_role = " ".join(req.titles[:2]).strip() or "jobs"
            q_loc = f"{primary_city.title()}, Canada" if primary_cc == "CA" else primary_city.title()
            jsearch_headers = {
                "x-rapidapi-key": jsearch_key,
                "x-rapidapi-host": "jsearch.p.rapidapi.com",
            }
            for pg in (1, 2, 3):
                tasks.append(
                    (
                        "jsearch",
                        None,
                        asyncio.create_task(
                            _fetch_json_safe(
                                client,
                                semaphore,
                                "https://jsearch.p.rapidapi.com/search",
                                params={
                                    "query": f"{q_role} in {q_loc}",
                                    "page": str(pg),
                                    "num_pages": "3",
                                    "country": primary_cc.lower(),
                                },
                                headers=jsearch_headers,
                                source_label=f"jsearch:{pg}",
                            )
                        ),
                    )
                )
        elif "jsearch" in enabled_sources and not jsearch_key:
            # Will be pulled automatically via visible Chrome session (Google-for-Jobs + Jobillico) in Step 15 below
            pass

        # Gather all HTTP tasks concurrently
        gather_coros: list[asyncio.Task[Any]] = [t[2] for t in tasks]
        for extra_t in (jobbank_task, adzuna_html_task, jobillico_html_task):
            if extra_t is not None:
                gather_coros.append(extra_t)
        if gather_coros:
            await asyncio.gather(*gather_coros, return_exceptions=True)

        all_jobs: list[dict[str, Any]] = []

        if jobbank_task is not None and not jobbank_task.cancelled() and jobbank_task.exception() is None:
            jb_parsed = jobbank_task.result() or []
            source_breakdown["jobbank"] = len(jb_parsed)
            all_jobs.extend(jb_parsed)

        adzuna_http_count = 0
        if adzuna_html_task is not None and not adzuna_html_task.cancelled() and adzuna_html_task.exception() is None:
            adz_parsed = adzuna_html_task.result() or []
            adzuna_http_count = len(adz_parsed)
            if adzuna_http_count > 0:
                source_breakdown["adzuna"] = source_breakdown.get("adzuna", 0) + adzuna_http_count
                source_notes["adzuna"] = f"Pulled {adzuna_http_count} live listings from Adzuna Canada."
                all_jobs.extend(adz_parsed)

        jobillico_http_count = 0
        if jobillico_html_task is not None and not jobillico_html_task.cancelled() and jobillico_html_task.exception() is None:
            jbl_parsed = jobillico_html_task.result() or []
            jobillico_http_count = len(jbl_parsed)
            if jobillico_http_count > 0:
                source_breakdown["jsearch"] = source_breakdown.get("jsearch", 0) + jobillico_http_count
                all_jobs.extend(jbl_parsed)

        for src, meta, task in tasks:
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
                elif src == "jobicy":
                    parsed = parse_jobicy_payload(payload)
                elif src == "himalayas":
                    parsed = parse_himalayas_payload(payload)
                elif src == "greenhouse" and isinstance(meta, str):
                    parsed = parse_greenhouse_payload(
                        payload,
                        meta,
                        query_terms=query_terms,
                        location_terms=loc_priority_terms,
                    )
                elif src == "lever" and isinstance(meta, str):
                    parsed = parse_lever_payload(
                        payload,
                        meta,
                        query_terms=query_terms,
                        location_terms=loc_priority_terms,
                    )
                elif src == "ashby" and isinstance(meta, str):
                    parsed = parse_ashby_payload(
                        payload,
                        meta,
                        query_terms=query_terms,
                        location_terms=loc_priority_terms,
                    )
                elif src == "smartrecruiters" and isinstance(meta, str):
                    parsed = parse_smartrecruiters_payload(payload, meta)
                elif src == "workable" and isinstance(meta, str):
                    parsed = parse_workable_payload(payload, meta)
                elif src == "workday" and isinstance(meta, dict):
                    parsed = parse_workday_payload(payload, meta)
                elif src == "adzuna":
                    parsed = parse_adzuna_payload(payload, default_currency=str(meta or "USD"))
                elif src == "jsearch":
                    parsed = parse_jsearch_payload(payload)
            except Exception as exc:
                logger.warning("Failed parsing payload for %s (%s): %s", src, meta, exc)
                parsed = []

            if src == "jsearch":
                for p_job in parsed:
                    p_src = str(p_job.get("source") or "jsearch")
                    source_breakdown[p_src] = source_breakdown.get(p_src, 0) + 1
            else:
                source_breakdown[src] = source_breakdown.get(src, 0) + len(parsed)
            all_jobs.extend(parsed)

        # 15. Compliant User-Signed-In / Automatic Visible Browser Sessions (run concurrently in parallel tabs!)
        browser_portals: list[str] = ["linkedin", "indeed"]
        if not (adzuna_id and adzuna_key) and adzuna_http_count == 0:
            browser_portals.append("adzuna")
        if not jsearch_key:
            browser_portals.append("jsearch")

        active_browser_portals = [p for p in browser_portals if p in enabled_sources]
        if active_browser_portals:
            max_p = 4 if int(req.target_volume or 1200) >= 1000 else 2
            portal_results = await asyncio.gather(
                *(
                    fetch_portal_jobs_via_visible_session(
                        portal=p_name,
                        req=req,
                        max_pages=max_p,
                    )
                    for p_name in active_browser_portals
                ),
                return_exceptions=True,
            )
            for p_name, p_res in zip(active_browser_portals, portal_results):
                if isinstance(p_res, tuple) and len(p_res) == 2:
                    portal_jobs, portal_note = p_res
                    source_breakdown[p_name] = source_breakdown.get(p_name, 0) + len(portal_jobs)
                    if p_name == "jsearch" and jobillico_http_count > 0:
                        total_js = source_breakdown.get("jsearch", 0)
                        source_notes["jsearch"] = f"Pulled {total_js} live listings from Google-for-Jobs & Jobillico."
                    elif portal_note:
                        source_notes[p_name] = portal_note
                    all_jobs.extend(portal_jobs)
        elif "jsearch" in enabled_sources and jobillico_http_count > 0:
            source_notes["jsearch"] = f"Pulled {jobillico_http_count} live listings from Jobillico Québec."

        return all_jobs, source_breakdown, source_notes
    finally:
        if owns_client:
            await client.aclose()


def _canonical_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


async def discover_and_persist_jobs_with_notes(
    db: Session,
    req: JobDiscoverRequest,
    profile: Optional[UserProfile] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> tuple[int, int, dict[str, int], list[JobPosting], dict[str, str]]:
    """Fetch, deduplicate, score, filter, and upsert discovered jobs into SQLite (returning source_notes)."""
    raw_jobs, source_breakdown, source_notes = await fetch_all_public_sources(req, http_client=http_client)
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

    loc_targets = _parse_location_targets(req)

    # Score against UserProfile and filter according to request
    matching_dicts: list[dict[str, Any]] = []
    for job in deduped_jobs:
        tier = job_location_tier(job, loc_targets, include_country_remote=bool(req.include_country_remote))
        job["_loc_tier"] = tier
        base_score = compute_match_score(
            job,
            profile=profile,
            query_titles=req.titles,
            query_keywords=req.keywords,
        )
        # Small boost for physical local city/metro match over generic remote when searching a specific city
        if loc_targets and tier == 3:
            base_score = round(min(99.0, base_score + 4.0), 1)
        job["match_score"] = base_score
        if matches_discovery_filters(job, req):
            matching_dicts.append(job)

    # Sort local city/metro matches & highest match scores first, then newest posted_at
    epoch_floor = datetime(1970, 1, 1)
    matching_dicts.sort(
        key=lambda j: (
            int(j.get("_loc_tier") or 0),
            float(j.get("match_score") or 0.0),
            j.get("posted_at") if isinstance(j.get("posted_at"), datetime) else epoch_floor,
        ),
        reverse=True,
    )

    # Fast batch lookup of existing jobs by URL and external_id to keep 1,500+ upserts sub-second!
    batch_urls = [str(j.get("url") or "").strip() for j in matching_dicts if str(j.get("url") or "").strip()]
    existing_by_url: dict[str, JobPosting] = {}
    existing_by_src_ext: dict[tuple[str, str], JobPosting] = {}

    chunk_size = 450
    for i in range(0, len(batch_urls), chunk_size):
        url_chunk = batch_urls[i : i + chunk_size]
        for row in db.query(JobPosting).filter(JobPosting.url.in_(url_chunk)).all():
            if row.url:
                existing_by_url[row.url] = row
            if row.source and row.external_id:
                existing_by_src_ext[(row.source, str(row.external_id))] = row

    batch_exts = [str(j.get("external_id")) for j in matching_dicts if j.get("external_id")]
    for i in range(0, len(batch_exts), chunk_size):
        ext_chunk = batch_exts[i : i + chunk_size]
        for row in db.query(JobPosting).filter(JobPosting.external_id.in_(ext_chunk)).all():
            if row.source and row.external_id:
                existing_by_src_ext[(row.source, str(row.external_id))] = row
            if row.url and row.url not in existing_by_url:
                existing_by_url[row.url] = row

    new_count = 0
    now = utcnow()
    saved_models: list[JobPosting] = []

    for job_data in matching_dicts:
        src = str(job_data.get("source") or "manual")
        ext_id = str(job_data.get("external_id")) if job_data.get("external_id") else None
        url = str(job_data.get("url") or "").strip()

        existing: Optional[JobPosting] = None
        if ext_id and (src, ext_id) in existing_by_src_ext:
            existing = existing_by_src_ext[(src, ext_id)]
        elif url and url in existing_by_url:
            existing = existing_by_url[url]

        if existing is None:
            record = JobPosting(
                external_id=ext_id,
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
            if ext_id:
                existing_by_src_ext[(src, ext_id)] = record
            if url:
                existing_by_url[url] = record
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

    return fetched_count, new_count, source_breakdown, saved_models, source_notes


async def discover_and_persist_jobs(
    db: Session,
    req: JobDiscoverRequest,
    profile: Optional[UserProfile] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> tuple[int, int, dict[str, int], list[JobPosting]]:
    """Backwards-compatible 4-tuple wrapper around discover_and_persist_jobs_with_notes."""
    fetched_count, new_count, source_breakdown, saved_models, _notes = (
        await discover_and_persist_jobs_with_notes(
            db=db,
            req=req,
            profile=profile,
            http_client=http_client,
        )
    )
    return fetched_count, new_count, source_breakdown, saved_models
