"""Normalization, salary/requirement extraction, ATS detection, and profile match scoring."""

import html
import re
from typing import Any, Optional

from backend.app.models import UserProfile
from backend.app.services.document_parser import KNOWN_SKILLS_VOCAB

TAG_STRIP_RE = re.compile(r"<[^>]+>")
BLOCK_TAG_RE = re.compile(r"</?(?:p|div|br|li|ul|ol|h[1-6]|tr|section|article)\b[^>]*>", re.IGNORECASE)
WHITESPACE_RE = re.compile(r"[ \t]+")
MULTI_NEWLINE_RE = re.compile(r"\n{3,}")

SALARY_RANGE_RE = re.compile(
    r"(?P<currency>[$€£]|USD|EUR|GBP|CAD|AUD)?\s*"
    r"(?P<min>\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s*[kK])"
    r"(?:\s*(?:[-–—]|to)\s*"
    r"(?P<currency2>[$€£]|USD|EUR|GBP|CAD|AUD)?\s*"
    r"(?P<max>\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s*[kK]))?",
    re.IGNORECASE,
)

STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "into",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "with",
    "role",
    "job",
    "position",
}


def html_to_clean_text(raw_html: Optional[str]) -> str:
    """Fast, safe conversion of HTML job descriptions (including double-escaped Greenhouse HTML) to text."""
    if not raw_html:
        return ""
    unescaped = html.unescape(raw_html)
    if "&lt;" in unescaped or "&amp;" in unescaped:
        unescaped = html.unescape(unescaped)
    # Remove script/style blocks if any
    unescaped = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", unescaped, flags=re.IGNORECASE | re.DOTALL)
    with_breaks = BLOCK_TAG_RE.sub("\n", unescaped)
    stripped = TAG_STRIP_RE.sub(" ", with_breaks)
    stripped = html.unescape(stripped)
    lines = [WHITESPACE_RE.sub(" ", ln).strip() for ln in stripped.splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return MULTI_NEWLINE_RE.sub("\n\n", text).strip()


def normalize_work_mode(
    raw_value: Optional[str] = None,
    location: Optional[str] = None,
    title: Optional[str] = None,
    is_remote_flag: Optional[bool] = None,
) -> str:
    """Normalize work mode to 'remote', 'hybrid', or 'onsite'."""
    combined = " ".join(filter(None, [raw_value, location, title])).lower()
    if raw_value:
        rv = raw_value.strip().lower()
        if rv in {"remote", "anywhere", "worldwide", "wfh", "work from home"}:
            return "remote"
        if rv in {"hybrid", "flexible"}:
            return "hybrid"
        if rv in {"onsite", "on-site", "on_site", "in-office", "in_office", "office", "in person"}:
            return "onsite"

    if "hybrid" in combined:
        return "hybrid"
    if is_remote_flag is True:
        return "remote"
    if any(tok in combined for tok in ("remote", "anywhere", "worldwide", "distributed", "work from home")):
        return "remote"
    if any(tok in combined for tok in ("on-site", "onsite", "in-office", "in office")):
        return "onsite"
    if is_remote_flag is False and location and location.strip().lower() not in {"", "remote", "anywhere"}:
        return "onsite"
    if location and location.strip().lower() not in {"", "remote", "anywhere", "worldwide", "global"}:
        return "onsite"
    return "remote"


def normalize_employment_type(raw_value: Optional[str] = None, title: Optional[str] = None) -> str:
    """Normalize employment type to 'full-time', 'part-time', 'contract', or 'internship'."""
    combined = f"{raw_value or ''} {title or ''}".strip().lower().replace("_", "-")
    if "intern" in combined or "co-op" in combined:
        return "internship"
    if "part-time" in combined or "part time" in combined or combined == "parttime":
        return "part-time"
    if any(k in combined for k in ("contract", "freelance", "consultant", "temporary", "temp", "1099")):
        return "contract"
    return "full-time"


def normalize_experience_level(
    title: Optional[str] = None,
    raw_level: Optional[str] = None,
    description: Optional[str] = None,
) -> str:
    """Normalize experience level to 'entry', 'mid', 'senior', or 'lead'."""
    if raw_level:
        rl = raw_level.strip().lower()
        if rl in {"entry", "junior", "intern", "internship", "new grad", "graduate", "associate"}:
            return "entry"
        if rl in {"lead", "principal", "staff", "director", "vp", "head", "executive", "manager"}:
            return "lead"
        if rl in {"senior", "sr", "sr."}:
            return "senior"
        if rl in {"mid", "mid-level", "mid level", "intermediate"}:
            return "mid"

    title_l = (title or "").lower()
    if any(
        k in title_l
        for k in (
            "principal",
            "staff",
            "lead",
            "architect",
            "director",
            "head of",
            "vp ",
            "vice president",
            "engineering manager",
            "distinguished",
            "founding",
        )
    ):
        return "lead"
    if any(k in title_l for k in ("senior", "sr.", "sr ", "iii", "iv")):
        return "senior"
    if any(
        k in title_l
        for k in ("junior", "jr.", "jr ", "entry", "intern", "graduate", "new grad", "associate", " i ")
    ) or title_l.endswith(" i"):
        return "entry"

    desc_snippet = (description or "")[:1500].lower()
    if re.search(r"\b(?:8|9|10|12)\+\s*years", desc_snippet):
        return "lead"
    if re.search(r"\b(?:5|6|7)\+\s*years", desc_snippet):
        return "senior"
    if re.search(r"\b(?:0|1)\s*[-–to]+\s*(?:2|3)\s*years", desc_snippet):
        return "entry"
    return "mid"


def infer_field_category(
    title: Optional[str] = None,
    raw_category: Optional[str] = None,
    description: Optional[str] = None,
) -> str:
    """Classify job into a clean domain/field category."""
    hay = f"{title or ''} {raw_category or ''}".lower()
    if any(
        k in hay
        for k in (
            "machine learning",
            "ai ",
            " ai",
            "artificial intelligence",
            "llm",
            "nlp",
            "deep learning",
            "computer vision",
            "ml ",
            "research scientist",
            "applied scientist",
        )
    ):
        return "AI & Machine Learning"
    if any(k in hay for k in ("data ", "analytics", "business intelligence", "bi ", "etl", "statistician")):
        return "Data & Analytics"
    if any(
        k in hay
        for k in ("devops", "sre", "site reliability", "platform", "infrastructure", "cloud", "kubernetes")
    ):
        return "DevOps & Cloud"
    if any(k in hay for k in ("security", "cyber", "infosec", "appsec", "soc ", "penetration")):
        return "Cybersecurity"
    if any(k in hay for k in ("product manager", "product owner", "ux", "ui", "designer", "design")):
        return "Product & Design"
    if any(
        k in hay
        for k in (
            "software",
            "frontend",
            "front-end",
            "backend",
            "back-end",
            "full stack",
            "fullstack",
            "full-stack",
            "developer",
            "engineer",
            "mobile",
            "ios",
            "android",
            "qa",
            "test",
        )
    ):
        return "Software Engineering"
    if any(k in hay for k in ("marketing", "growth", "seo", "content", "brand", "communications")):
        return "Marketing & Growth"
    if any(k in hay for k in ("sales", "account executive", "customer success", "solutions", "partnership")):
        return "Sales & Customer Success"
    if any(k in hay for k in ("finance", "accounting", "legal", "hr", "recruiter", "people", "operations")):
        return "Business & Operations"
    if raw_category and raw_category.strip():
        return raw_category.strip()[:60]
    if description and any(k in description[:600].lower() for k in ("python", "javascript", "api", "cloud")):
        return "Software Engineering"
    return "General"


def detect_ats_type(url: Optional[str], source: Optional[str] = None) -> str:
    """Identify ATS platform from job URL or discovery source."""
    src = (source or "").lower()
    if src in {"greenhouse", "lever", "ashby"}:
        return src
    u = (url or "").lower()
    ats_patterns = [
        ("greenhouse", ("greenhouse.io", "grnh.se")),
        ("lever", ("lever.co",)),
        ("ashby", ("ashbyhq.com",)),
        ("workday", ("myworkdayjobs.com", "workday.com")),
        ("smartrecruiters", ("smartrecruiters.com",)),
        ("icims", ("icims.com",)),
        ("bamboohr", ("bamboohr.com",)),
        ("workable", ("workable.com",)),
        ("jobvite", ("jobvite.com",)),
        ("recruitee", ("recruitee.com",)),
        ("linkedin", ("linkedin.com",)),
        ("indeed", ("indeed.com",)),
    ]
    for ats_name, domains in ats_patterns:
        if any(dom in u for dom in domains):
            return ats_name
    return "generic"


def _parse_money_token(token: str) -> Optional[int]:
    t = token.strip().lower().replace(",", "")
    if t.endswith("k"):
        try:
            val = int(float(t[:-1]) * 1000)
        except ValueError:
            return None
    else:
        try:
            val = int(float(t))
        except ValueError:
            return None
    if 12_000 <= val <= 2_000_000:
        return val
    return None


def parse_salary_range(
    raw_salary: Any = None,
    fallback_text: str = "",
    default_currency: str = "USD",
) -> tuple[Optional[int], Optional[int], str]:
    """Parse annual salary min/max and currency from structured values or salary strings."""
    dollar_curr = default_currency if default_currency in {"CAD", "AUD"} else "USD"
    currency_map = {"$": dollar_curr, "€": "EUR", "£": "GBP"}

    if isinstance(raw_salary, (int, float)):
        val = int(raw_salary)
        if 12_000 <= val <= 2_000_000:
            return val, val, default_currency

    search_text = ""
    if isinstance(raw_salary, str) and raw_salary.strip():
        search_text = raw_salary.strip()
    elif fallback_text:
        # Look near compensation/salary mentions in description
        comp_match = re.search(
            r"(?:salary|compensation|pay\s+range|base\s+pay)[^\n]{0,140}",
            fallback_text,
            re.IGNORECASE,
        )
        if comp_match:
            search_text = comp_match.group(0)

    if not search_text:
        return None, None, default_currency

    match = SALARY_RANGE_RE.search(search_text)
    if not match:
        return None, None, default_currency

    raw_curr = (match.group("currency") or match.group("currency2") or "").upper()
    currency = currency_map.get(raw_curr, raw_curr if raw_curr in {"USD", "EUR", "GBP", "CAD", "AUD"} else default_currency)

    s_min = _parse_money_token(match.group("min") or "")
    s_max = _parse_money_token(match.group("max") or "") if match.group("max") else s_min

    if s_min and s_max and s_max < s_min:
        s_min, s_max = s_max, s_min

    return s_min, s_max, currency


def extract_requirements(
    description_text: str,
    tags: Optional[list[str]] = None,
) -> list[str]:
    """Extract concise technical skills and requirement bullets from a job description."""
    reqs: list[str] = []
    seen: set[str] = set()

    def _push(val: str) -> None:
        cleaned = val.strip(" -•*·\t\r\n,;")
        if not cleaned or len(cleaned) < 2 or len(cleaned) > 140:
            return
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            reqs.append(cleaned)

    if tags:
        for tag in tags:
            if isinstance(tag, str) and tag.strip():
                canonical = KNOWN_SKILLS_VOCAB.get(tag.strip().lower(), tag.strip())
                _push(canonical)

    desc_lower = (description_text or "").lower()
    for vocab_key, canonical_label in KNOWN_SKILLS_VOCAB.items():
        if canonical_label.lower() in seen:
            continue
        pattern = r"(?<![A-Za-z0-9])" + re.escape(vocab_key) + r"(?![A-Za-z0-9])"
        if re.search(pattern, desc_lower):
            _push(canonical_label)
        if len(reqs) >= 14:
            break

    # If few skill keywords matched, capture concise requirement lines
    if len(reqs) < 6 and description_text:
        in_req_block = False
        for line in description_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            low = stripped.lower()
            if any(
                h in low
                for h in ("requirements", "qualifications", "what you bring", "what we look for", "must have")
            ) and len(stripped) < 60:
                in_req_block = True
                continue
            if in_req_block and (
                stripped.startswith(("-", "•", "*"))
                or any(k in low for k in ("experience", "proficient", "knowledge", "degree", "years"))
            ):
                _push(stripped[:130])
                if len(reqs) >= 12:
                    break

    return reqs[:14]


def _tokenize(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9+#.]{2,}", (text or "").lower())
        if tok not in STOPWORDS
    }


def compute_match_score(
    job_data: dict[str, Any] | Any,
    profile: Optional[UserProfile] = None,
    query_titles: Optional[list[str]] = None,
    query_keywords: Optional[list[str]] = None,
) -> float:
    """Compute a calibrated 0-100 relevance score against UserProfile and discovery query."""
    get_val = (
        (lambda k, d=None: job_data.get(k, d))
        if isinstance(job_data, dict)
        else (lambda k, d=None: getattr(job_data, k, d))
    )

    title = str(get_val("title", "") or "")
    description = str(get_val("description_text", "") or "")
    work_mode = str(get_val("work_mode", "") or "").lower()
    location = str(get_val("location", "") or "")
    field_cat = str(get_val("field_category", "") or "")
    reqs = list(get_val("requirements_json", []) or [])
    salary_max = get_val("salary_max") or get_val("salary_min")

    target_titles: list[str] = []
    candidate_skills: list[str] = []
    preferred_modes: list[str] = []
    preferred_locs: list[str] = []
    preferred_fields: list[str] = []
    min_salary: Optional[int] = None

    if profile is not None:
        target_titles.extend(str(t) for t in (profile.target_titles or []) if t)
        if profile.headline:
            target_titles.append(profile.headline)
        for s in profile.skills_json or []:
            if isinstance(s, str):
                candidate_skills.append(s)
            elif isinstance(s, dict) and s.get("name"):
                candidate_skills.append(str(s["name"]))
        preferred_modes = [normalize_work_mode(str(m)) for m in (profile.work_modes or []) if m]
        preferred_locs = [str(loc).lower() for loc in (profile.target_locations or []) if loc]
        preferred_fields = [str(f).lower() for f in (profile.target_fields or []) if f]
        min_salary = profile.min_salary

    if query_titles:
        target_titles.extend(t for t in query_titles if t)
    if query_keywords:
        candidate_skills.extend(k for k in query_keywords if k)

    # If neither profile nor query criteria exist yet, assign a neutral baseline score
    if not target_titles and not candidate_skills and not preferred_modes and not preferred_locs:
        base = 62.0
        if reqs:
            base += min(10.0, len(reqs) * 1.2)
        if salary_max:
            base += 4.0
        return round(min(85.0, base), 1)

    score = 0.0
    max_possible = 0.0

    # 1. Title alignment (weight 40)
    if target_titles:
        max_possible += 40.0
        title_lower = title.lower()
        title_tokens = _tokenize(title)
        best_title_ratio = 0.0
        for target in target_titles:
            t_low = target.strip().lower()
            if not t_low:
                continue
            if t_low in title_lower or title_lower in t_low:
                best_title_ratio = 1.0
                break
            t_tokens = _tokenize(t_low)
            if t_tokens:
                overlap = len(t_tokens & title_tokens) / len(t_tokens)
                best_title_ratio = max(best_title_ratio, overlap)
        score += 40.0 * best_title_ratio

    # 2. Skills & keyword overlap (weight 35)
    if candidate_skills:
        max_possible += 35.0
        job_hay = f"{title} {' '.join(str(r) for r in reqs)} {description[:4000]}".lower()
        matched_skills = 0
        unique_skills = list(dict.fromkeys(s.strip().lower() for s in candidate_skills if s.strip()))
        for sk in unique_skills:
            if sk in job_hay:
                matched_skills += 1
        # Matching 5+ candidate skills or >=60% of job requirements earns full skill points
        denom = max(1, min(len(unique_skills), max(4, len(reqs) or 5)))
        skill_ratio = min(1.0, matched_skills / denom)
        score += 35.0 * skill_ratio

    # 3. Work mode & location preference (weight 15)
    if preferred_modes or preferred_locs:
        max_possible += 15.0
        mode_ok = (not preferred_modes) or (work_mode in preferred_modes)
        loc_low = location.lower()
        loc_ok = (
            (not preferred_locs)
            or work_mode == "remote"
            or any(pl in loc_low or (pl == "remote" and work_mode == "remote") for pl in preferred_locs)
        )
        if mode_ok and loc_ok:
            score += 15.0
        elif mode_ok or loc_ok:
            score += 8.5

    # 4. Field & salary alignment (weight 10)
    if preferred_fields or min_salary:
        max_possible += 10.0
        field_ok = (not preferred_fields) or any(
            pf in field_cat.lower() or pf in title.lower() for pf in preferred_fields
        )
        sal_ok = (not min_salary) or (salary_max is None) or (int(salary_max) >= int(min_salary))
        if field_ok and sal_ok:
            score += 10.0
        elif field_ok or sal_ok:
            score += 5.5

    if max_possible <= 0:
        return 60.0

    normalized = (score / max_possible) * 100.0
    return round(max(5.0, min(99.0, normalized)), 1)
