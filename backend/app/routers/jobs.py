"""Job discovery, rich multi-filter querying, manual/extension clipping, and deletion endpoints."""

import logging
import re
from datetime import timedelta
from typing import Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.models import JobPosting, utcnow
from backend.app.routers.locations import fold_accents
from backend.app.routers.profile import get_or_create_singleton_profile
from backend.app.schemas import (
    JobBatchClipRequest,
    JobBatchClipResponse,
    JobClipRequest,
    JobDiscoverRequest,
    JobDiscoverResponse,
    JobListResponse,
    JobOut,
    parse_optional_int,
    parse_posted_within_days,
    serialize_job,
)
from backend.app.services.job_discovery import (
    HTTP_HEADERS,
    METRO_CLUSTERS,
    TITLE_TOKEN_STOPWORDS,
    _expand_bilingual_titles,
    discover_and_persist_jobs_with_notes,
    normalize_source_key,
)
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

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.post("/discover", response_model=JobDiscoverResponse)
async def discover_jobs(
    payload: Optional[JobDiscoverRequest] = Body(default=None),
    db: Session = Depends(get_db),
) -> JobDiscoverResponse:
    """Concurrently discover, normalize, score, filter, and persist live jobs."""
    req = payload or JobDiscoverRequest()
    profile = get_or_create_singleton_profile(db)
    fetched_count, new_count, source_breakdown, jobs, source_notes = (
        await discover_and_persist_jobs_with_notes(
            db=db,
            req=req,
            profile=profile,
        )
    )
    return JobDiscoverResponse(
        fetched_count=fetched_count,
        new_count=new_count,
        total_matching=len(jobs),
        source_breakdown=source_breakdown,
        source_notes=source_notes,
        jobs=[serialize_job(j) for j in jobs],
    )


@router.get("", response_model=JobListResponse)
def list_jobs(
    search: Optional[str] = Query(default=None),
    titles: Optional[str] = Query(default=None),
    work_mode: Optional[str] = Query(default=None),
    employment_type: Optional[str] = Query(default=None),
    experience_level: Optional[str] = Query(default=None),
    location: Optional[str] = Query(default=None),
    field_category: Optional[str] = Query(default=None),
    min_salary: Optional[str] = Query(default=None),
    source: Optional[str] = Query(default=None),
    ats_type: Optional[str] = Query(default=None),
    min_match_score: Optional[str] = Query(default=None),
    posted_within_days: Optional[str] = Query(default=None),
    limit: int = Query(default=500, ge=1, le=2500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> JobListResponse:
    """Query stored jobs with rich multi-attribute filtering and pagination."""
    query = db.query(JobPosting)

    def _valid(val: Optional[str]) -> Optional[str]:
        if val is None:
            return None
        cleaned = val.strip()
        if not cleaned or cleaned.lower() in {"all", "any", "none", "null"}:
            return None
        return cleaned

    if q_search := _valid(search):
        like_pat = f"%{q_search}%"
        query = query.filter(
            or_(
                JobPosting.title.ilike(like_pat),
                JobPosting.company.ilike(like_pat),
                JobPosting.description_text.ilike(like_pat),
                JobPosting.field_category.ilike(like_pat),
                JobPosting.location.ilike(like_pat),
            )
        )

    if q_mode := _valid(work_mode):
        modes = [normalize_work_mode(m) for m in q_mode.split(",") if m.strip()]
        if modes:
            query = query.filter(JobPosting.work_mode.in_(modes))

    if q_emp := _valid(employment_type):
        emp_types = [normalize_employment_type(e) for e in q_emp.split(",") if e.strip()]
        if emp_types:
            query = query.filter(JobPosting.employment_type.in_(emp_types))

    if q_exp := _valid(experience_level):
        levels = [normalize_experience_level(raw_level=lv) for lv in q_exp.split(",") if lv.strip()]
        if levels:
            query = query.filter(JobPosting.experience_level.in_(levels))

    if q_loc := _valid(location):
        q_loc_fold = fold_accents(q_loc)
        if q_loc_fold == "remote":
            query = query.filter(
                or_(
                    JobPosting.work_mode == "remote",
                    JobPosting.location.ilike("%remote%"),
                )
            )
        else:
            loc_clauses = [JobPosting.location.ilike(f"%{q_loc}%")]
            if q_loc_fold != q_loc.lower():
                loc_clauses.append(JobPosting.location.ilike(f"%{q_loc_fold}%"))
            if "montreal" in q_loc_fold:
                for variant in (
                    "Montréal",
                    "Montreal",
                    *sorted(METRO_CLUSTERS.get("montreal", set())),
                    "Remote (Canada)",
                    "Remote - Canada",
                    "Remote in Canada",
                    "Quebec, Canada",
                    "Québec, Canada",
                ):
                    loc_clauses.append(JobPosting.location.ilike(f"%{variant}%"))
            elif "quebec" in q_loc_fold or q_loc_fold == "qc":
                for variant in ("Québec", "Quebec", ", QC", "(QC)"):
                    loc_clauses.append(JobPosting.location.ilike(f"%{variant}%"))
            elif "canada" in q_loc_fold:
                for variant in ("Canada", "Montréal", "Montreal", "Toronto", "Vancouver", "Ottawa", "Québec", ", QC", ", ON", ", BC"):
                    loc_clauses.append(JobPosting.location.ilike(f"%{variant}%"))
            query = query.filter(or_(*loc_clauses))

    if q_field := _valid(field_category):
        query = query.filter(JobPosting.field_category.ilike(f"%{q_field}%"))

    parsed_min_sal = parse_optional_int(min_salary)
    if parsed_min_sal and parsed_min_sal > 0:
        query = query.filter(
            or_(
                JobPosting.salary_max >= parsed_min_sal,
                JobPosting.salary_min >= parsed_min_sal,
            )
        )

    if q_src := _valid(source):
        src_candidates = set()
        for raw_s in q_src.split(","):
            raw_clean = raw_s.strip()
            if raw_clean:
                src_candidates.add(raw_clean.lower())
                norm_s = normalize_source_key(raw_clean)
                if norm_s:
                    src_candidates.add(norm_s)
        if src_candidates:
            query = query.filter(func.lower(JobPosting.source).in_(list(src_candidates)))

    if q_ats := _valid(ats_type):
        ats_list = [a.strip().lower() for a in q_ats.split(",") if a.strip()]
        if ats_list:
            query = query.filter(func.lower(JobPosting.ats_type).in_(ats_list))

    if q_min_score := _valid(min_match_score):
        try:
            score_val = float(q_min_score)
            if score_val > 0:
                query = query.filter(JobPosting.match_score >= score_val)
        except ValueError:
            pass

    parsed_days = parse_posted_within_days(posted_within_days)
    if parsed_days and parsed_days > 0:
        cutoff = utcnow() - timedelta(days=parsed_days)
        query = query.filter(func.coalesce(JobPosting.posted_at, JobPosting.fetched_at) >= cutoff)

    ordered_query = query.order_by(
        JobPosting.match_score.desc().nullslast(),
        JobPosting.posted_at.desc().nullslast(),
        JobPosting.id.desc(),
    )

    if q_titles := _valid(titles):
        raw_title_list = [t.strip() for t in q_titles.split(",") if t.strip()]
        expanded = _expand_bilingual_titles(raw_title_list)
        if expanded:
            raw_folded = [fold_accents(rt) for rt in raw_title_list]
            fulltext_phrases = list(raw_folded)
            if any("analytic" in rf or "data analyst" in rf for rf in raw_folded):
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

            all_rows = ordered_query.all()
            matched_rows: list[JobPosting] = []
            for row in all_rows:
                t_low = fold_accents(row.title or "")
                f_low = fold_accents(row.field_category or "")
                hay = f"{t_low} {f_low}"
                hit = False
                for eq in expanded:
                    if eq in t_low:
                        hit = True
                        break
                    toks = [
                        tok
                        for tok in re.findall(r"[a-z0-9+#.]+", eq)
                        if len(tok) > 1 and tok not in TITLE_TOKEN_STOPWORDS
                    ]
                    if toks and all(tok in hay for tok in toks):
                        hit = True
                        break
                if not hit:
                    reqs_low = fold_accents(" ".join(str(r) for r in (row.requirements_json or [])))
                    d_low = fold_accents(row.description_text or "")
                    full_hay = f"{hay} {reqs_low} {d_low}"
                    for phrase in fulltext_phrases:
                        if len(phrase) >= 5 and phrase in full_hay:
                            hit = True
                            break
                if hit:
                    matched_rows.append(row)
            total = len(matched_rows)
            sliced = matched_rows[offset : offset + limit]
            return JobListResponse(total=total, jobs=[serialize_job(j) for j in sliced])

    total = query.count()
    jobs = ordered_query.offset(offset).limit(limit).all()
    return JobListResponse(total=total, jobs=[serialize_job(j) for j in jobs])


async def _fetch_public_job_page_metadata(url: str) -> tuple[str, str, str]:
    """Gently read public HTML title & text ONLY if URL is publicly accessible (no login/bot bypass)."""
    parsed = urlparse(url)
    host = (parsed.netloc or "").lower()
    # Never auto-scrape gated social/search platforms; rely strictly on user/extension clip text
    if not parsed.scheme.startswith("http") or any(
        blocked in host for blocked in ("linkedin.com", "indeed.com", "glassdoor.com")
    ):
        return "", "", ""

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(6.0, connect=3.0),
            headers={"User-Agent": HTTP_HEADERS["User-Agent"]},
            follow_redirects=True,
        ) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return "", "", ""
            raw_html = resp.text[:250_000]
            low = raw_html[:6000].lower()
            if any(
                gate in low
                for gate in ("cf-turnstile", "g-recaptcha", "hcaptcha", "verify you are human")
            ):
                # Respect anti-bot challenges immediately and do not parse
                return "", "", ""
            soup = BeautifulSoup(raw_html, "html.parser")
            page_title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
            for tag in soup(["script", "style", "noscript", "nav", "footer"]):
                tag.decompose()
            body_text = html_to_clean_text(str(soup.body or soup))
            return page_title[:200], body_text[:15_000], raw_html[:60_000]
    except Exception as exc:
        logger.debug("Public URL metadata fetch skipped for %s: %s", url, exc)
        return "", "", ""


@router.post("/clip", response_model=JobOut)
async def clip_job(payload: JobClipRequest, db: Session = Depends(get_db)) -> JobOut:
    """Import or update a single job posting from Browser Extension Copilot or manual paste."""
    url = (payload.url or payload.apply_url or "").strip()
    apply_url = (payload.apply_url or url).strip()
    title = (payload.title or "").strip()
    company = (payload.company or "").strip()
    desc_html = payload.description_html or ""
    desc_text = (payload.description_text or "").strip()

    if not desc_text and desc_html:
        desc_text = html_to_clean_text(desc_html)

    # Optional gentle public page read if user pasted only a public ATS URL without description
    if url and (not title or not desc_text):
        fetched_title, fetched_text, fetched_html = await _fetch_public_job_page_metadata(url)
        if not title and fetched_title:
            if " at " in fetched_title and not company:
                parts = fetched_title.split(" at ", 1)
                title = parts[0].strip()
                company = parts[1].split("|")[0].split("-")[0].strip()
            else:
                title = fetched_title.split("|")[0].strip()
        if not desc_text and fetched_text:
            desc_text = fetched_text
        if not desc_html and fetched_html:
            desc_html = fetched_html

    if not company and url:
        parsed = urlparse(url)
        path_parts = [p for p in parsed.path.split("/") if p]
        host = (parsed.netloc or "").lower()
        if any(ats in host for ats in ("greenhouse.io", "lever.co", "ashbyhq.com")) and path_parts:
            company = path_parts[0].replace("-", " ").title()
        elif host:
            host_core = host.replace("www.", "").replace("jobs.", "").replace("careers.", "").split(".")[0]
            if host_core:
                company = host_core.replace("-", " ").title()

    if not title:
        title = "Clipped Job Opportunity"
    if not company:
        company = "Unknown Company"

    location = (payload.location or "Remote").strip() or "Remote"
    source = (payload.source or "manual_clip").strip() or "manual_clip"
    ats_type = (payload.ats_type or "").strip() or detect_ats_type(apply_url or url, source)
    work_mode = normalize_work_mode(payload.work_mode, location, title)
    employment_type = normalize_employment_type(payload.employment_type, title)
    experience_level = normalize_experience_level(title, payload.experience_level or "", desc_text)
    field_category = (payload.field_category or "").strip() or infer_field_category(
        title, "", desc_text
    )

    sal_min, sal_max, sal_curr = payload.salary_min, payload.salary_max, payload.salary_currency or "USD"
    if sal_min is None and sal_max is None:
        sal_min, sal_max, sal_curr = parse_salary_range(
            payload.salary_text,
            desc_text,
            default_currency=sal_curr,
        )

    requirements = extract_requirements(desc_text)
    profile = get_or_create_singleton_profile(db)

    job_Preview = {
        "title": title,
        "description_text": desc_text,
        "work_mode": work_mode,
        "location": location,
        "field_category": field_category,
        "requirements_json": requirements,
        "salary_min": sal_min,
        "salary_max": sal_max,
    }
    match_score = compute_match_score(job_Preview, profile=profile)
    now = utcnow()

    existing: Optional[JobPosting] = None
    if url:
        existing = db.query(JobPosting).filter(JobPosting.url == url).first()

    if existing is not None:
        existing.title = title
        existing.company = company
        existing.location = location
        existing.work_mode = work_mode
        existing.employment_type = employment_type
        existing.experience_level = experience_level
        existing.field_category = field_category
        existing.salary_min = sal_min if sal_min is not None else existing.salary_min
        existing.salary_max = sal_max if sal_max is not None else existing.salary_max
        existing.salary_currency = sal_curr
        if desc_text:
            existing.description_text = desc_text
        if desc_html:
            existing.description_html = desc_html
        if requirements:
            existing.requirements_json = requirements
        existing.apply_url = apply_url or existing.apply_url
        existing.ats_type = ats_type
        existing.fetched_at = now
        existing.match_score = match_score
        db.commit()
        db.refresh(existing)
        return serialize_job(existing)

    record = JobPosting(
        external_id=payload.external_id or (url if url else None),
        source=source,
        title=title,
        company=company,
        location=location,
        work_mode=work_mode,
        employment_type=employment_type,
        experience_level=experience_level,
        field_category=field_category,
        salary_min=sal_min,
        salary_max=sal_max,
        salary_currency=sal_curr,
        description_text=desc_text,
        description_html=desc_html,
        requirements_json=requirements,
        url=url,
        apply_url=apply_url,
        ats_type=ats_type,
        posted_at=now,
        fetched_at=now,
        match_score=match_score,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return serialize_job(record)


@router.post("/clip-batch", response_model=JobBatchClipResponse)
def clip_batch_jobs(payload: JobBatchClipRequest, db: Session = Depends(get_db)) -> JobBatchClipResponse:
    """Bulk-import job cards clipped by the user from a visible LinkedIn, Indeed, Jobillico, or Job Bank search page."""
    profile = get_or_create_singleton_profile(db)
    now = utcnow()
    new_count = 0
    updated_count = 0
    saved: list[JobPosting] = []
    seen_urls: set[str] = set()

    for item in (payload.jobs or [])[:250]:
        url = (item.url or item.apply_url or "").strip()
        title = (item.title or "").strip()
        if not title or not url:
            continue
        canon_url = url.rstrip("/").lower()
        if canon_url in seen_urls:
            continue
        seen_urls.add(canon_url)

        apply_url = (item.apply_url or url).strip()
        company = (item.company or "Unknown Company").strip() or "Unknown Company"
        location = (item.location or "Montréal, QC, Canada").strip() or "Montréal, QC, Canada"
        source = (item.source or "browser_clip").strip() or "browser_clip"
        desc_html = item.description_html or ""
        desc_text = (item.description_text or "").strip() or html_to_clean_text(desc_html) or f"{title} at {company} ({location})"
        ats_type = (item.ats_type or "").strip() or detect_ats_type(apply_url or url, source)
        work_mode = normalize_work_mode(item.work_mode, location, title)
        employment_type = normalize_employment_type(item.employment_type, title)
        experience_level = normalize_experience_level(title, item.experience_level or "", desc_text)
        field_category = (item.field_category or "").strip() or infer_field_category(title, "", desc_text)

        default_curr = item.salary_currency or ("CAD" if any(k in fold_accents(location) for k in ("canada", "montreal", "quebec", "qc", "ontario", "bc", "alberta")) else "USD")
        sal_min, sal_max, sal_curr = item.salary_min, item.salary_max, default_curr
        if sal_min is None and sal_max is None:
            sal_min, sal_max, sal_curr = parse_salary_range(item.salary_text, desc_text, default_currency=default_curr)

        requirements = extract_requirements(desc_text)
        match_score = compute_match_score(
            {
                "title": title,
                "description_text": desc_text,
                "work_mode": work_mode,
                "location": location,
                "field_category": field_category,
                "requirements_json": requirements,
                "salary_min": sal_min,
                "salary_max": sal_max,
            },
            profile=profile,
        )

        existing = db.query(JobPosting).filter(JobPosting.url == url).first()
        if existing is not None:
            existing.title = title
            existing.company = company
            existing.location = location
            existing.work_mode = work_mode
            existing.fetched_at = now
            existing.match_score = match_score
            if sal_min is not None:
                existing.salary_min = sal_min
            if sal_max is not None:
                existing.salary_max = sal_max
            updated_count += 1
            saved.append(existing)
        else:
            rec = JobPosting(
                external_id=item.external_id or url,
                source=source,
                title=title,
                company=company,
                location=location,
                work_mode=work_mode,
                employment_type=employment_type,
                experience_level=experience_level,
                field_category=field_category,
                salary_min=sal_min,
                salary_max=sal_max,
                salary_currency=sal_curr,
                description_text=desc_text,
                description_html=desc_html,
                requirements_json=requirements,
                url=url,
                apply_url=apply_url,
                ats_type=ats_type,
                posted_at=now,
                fetched_at=now,
                match_score=match_score,
            )
            db.add(rec)
            new_count += 1
            saved.append(rec)

    db.commit()
    for r in saved:
        db.refresh(r)

    return JobBatchClipResponse(
        imported_count=len(saved),
        new_count=new_count,
        updated_count=updated_count,
        jobs=[serialize_job(r) for r in saved],
    )


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: int, db: Session = Depends(get_db)) -> JobOut:
    """Return a single job posting by ID."""
    job = db.query(JobPosting).filter(JobPosting.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    return serialize_job(job)


@router.delete("/{job_id}")
def delete_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, object]:
    """Delete a job posting (and cascading application records) by ID."""
    job = db.query(JobPosting).filter(JobPosting.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    db.delete(job)
    db.commit()
    return {"status": "deleted", "id": job_id}
