"""Local AI CV & Letter of Introduction Tailoring Service + Vault Attachment Matcher."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

import backend.app.database as _db_module
from ai_engine.local_llm import (
    extract_profile_deterministic,
    extract_profile_from_text,
    generate_local_json,
)
from ai_engine.pdf_generator import render_cv_pdf, render_intro_letter_pdf
from backend.app.models import ApplicationRecord, JobPosting, ProfileDocument, UserProfile
from backend.app.schemas import serialize_application

# Optional override for isolated unit tests
GENERATED_DIR: Path | None = None

# Curated ATS keyword taxonomy for deterministic extraction & scoring
_ATS_SKILL_TAXONOMY: list[str] = [
    "Python", "TypeScript", "JavaScript", "Java", "Go", "Golang", "Rust", "C++", "C#", "Ruby", "PHP",
    "SQL", "NoSQL", "Bash", "Shell", "HTML", "CSS", "Tailwind CSS", "Sass",
    "React", "Next.js", "Vue", "Angular", "Svelte", "Node.js", "Express", "FastAPI", "Django", "Flask",
    "Spring Boot", ".NET", "GraphQL", "REST", "REST API", "gRPC", "WebSockets", "Microservices",
    "PostgreSQL", "MySQL", "SQLite", "MongoDB", "Redis", "DynamoDB", "Elasticsearch", "Kafka", "RabbitMQ",
    "AWS", "GCP", "Google Cloud", "Azure", "Docker", "Kubernetes", "Terraform", "Ansible", "Helm",
    "CI/CD", "GitHub Actions", "GitLab CI", "Jenkins", "Linux", "Nginx", "Git",
    "PyTorch", "TensorFlow", "Scikit-learn", "Machine Learning", "Deep Learning", "NLP", "LLM",
    "Generative AI", "RAG", "Vector Databases", "LangChain", "LlamaIndex", "Ollama", "OpenAI",
    "Computer Vision", "MLOps", "Data Science", "Data Engineering", "Pandas", "NumPy", "Spark",
    "Airflow", "dbt", "Snowflake", "BigQuery", "Databricks", "ETL", "Tableau", "Power BI", "Looker",
    "System Design", "Distributed Systems", "Event-Driven Architecture", "API Design", "Cloud Architecture",
    "Security", "OAuth", "JWT", "SOC2", "Observability", "Prometheus", "Grafana", "Datadog", "OpenTelemetry",
    "Playwright", "Cypress", "Selenium", "Pytest", "Jest", "Unit Testing", "TDD",
    "Agile", "Scrum", "Product Management", "Cross-functional Leadership", "Mentorship", "Figma",
]

# Document vault matching rules: (job_trigger_phrases, matching_doc_categories_or_sections, filename_hints)
_VAULT_MATCH_RULES: list[tuple[str, tuple[str, ...], set[str], tuple[str, ...]]] = [
    (
        "intro_letter",
        (
            "letter of introduction",
            "cover letter",
            "covering letter",
            "motivation letter",
            "introductory letter",
            "application letter",
            "letter of interest",
            "statement of interest",
        ),
        {"intro_letter", "cover_letter", "letter_of_introduction"},
        ("intro", "cover_letter", "cover-letter", "cover letter", "motivation"),
    ),
    (
        "transcript",
        (
            "transcript",
            "official transcript",
            "unofficial transcript",
            "academic record",
            "diploma",
            "degree certificate",
            "grade report",
            "proof of education",
            "academic history",
        ),
        {"transcript", "transcripts", "education", "diploma"},
        ("transcript", "diploma", "academic", "grades"),
    ),
    (
        "portfolio",
        (
            "portfolio",
            "work sample",
            "writing sample",
            "case study",
            "code sample",
            "design sample",
            "project sample",
        ),
        {"portfolio", "work_sample", "projects"},
        ("portfolio", "sample", "case_study", "case-study", "showcase"),
    ),
    (
        "certification",
        (
            "certification",
            "certificate",
            "certified",
            "license",
            "licensure",
            "credential",
            "aws certified",
            "pmp",
            "cissp",
            "cpa",
            "security+",
            "security clearance",
        ),
        {"certification", "certifications", "license", "credentials"},
        ("cert", "license", "credential", "aws", "pmp"),
    ),
    (
        "reference",
        (
            "reference",
            "references",
            "letter of recommendation",
            "recommendation letter",
            "referee",
            "employment verification",
            "proof of employment",
            "endorsement",
        ),
        {"reference", "references", "recommendation", "experience"},
        ("reference", "recommendation", "referee", "verification"),
    ),
    (
        "work_authorization",
        (
            "work permit",
            "work authorization",
            "visa",
            "right to work",
            "eligibility to work",
            "employment authorization",
            "ead",
        ),
        {"work_authorization", "work_permit", "visa"},
        ("permit", "visa", "authorization", "work_auth", "passport"),
    ),
]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _get_generated_dir() -> Path:
    target = GENERATED_DIR if GENERATED_DIR is not None else getattr(_db_module, "GENERATED_DIR")
    path = Path(target)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _ensure_singleton_profile(db: Session) -> UserProfile:
    profile = db.query(UserProfile).order_by(UserProfile.id.asc()).first()
    if profile is None:
        profile = UserProfile(
            full_name="Candidate",
            email="",
            phone="",
            location="",
            headline="Software & AI Engineer",
            summary="",
            target_titles=[],
            target_fields=[],
            target_locations=[],
            work_modes=[],
            experience_json=[],
            education_json=[],
            skills_json=[],
            projects_json=[],
            certifications_json=[],
            languages_json=[],
            screening_answers_json={},
            default_intro_letter_template="",
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


def _extract_keywords_from_text(text: str) -> list[str]:
    """Extract matched skills & technical keywords from text preserving canonical casing."""
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for term in _ATS_SKILL_TAXONOMY:
        pattern = r"(?<![A-Za-z0-9+#.])" + re.escape(term) + r"(?![A-Za-z0-9+#])"
        if re.search(pattern, text, flags=re.IGNORECASE):
            low = term.lower()
            if low not in seen:
                seen.add(low)
                found.append(term)
    return found


def auto_select_vault_documents(
    job: JobPosting,
    documents: list[ProfileDocument],
) -> list[int]:
    """Inspect job posting requirements and select matching ProfileDocument IDs from user's vault."""
    if not documents:
        return []

    reqs_list = job.requirements_json if isinstance(job.requirements_json, list) else []
    job_corpus = " ".join(
        [
            str(job.title or ""),
            str(job.description_text or ""),
            " ".join(str(r) for r in reqs_list if r),
        ]
    ).lower()

    selected_ids: list[int] = []
    seen_ids: set[int] = set()

    non_cv_docs = [
        doc
        for doc in documents
        if (doc.category or "").lower() not in {"cv", "resume"}
        and (doc.section_key or "").lower() not in {"cv", "resume"}
    ]

    for _rule_name, trigger_phrases, categories, filename_hints in _VAULT_MATCH_RULES:
        triggered = any(phrase in job_corpus for phrase in trigger_phrases)
        if not triggered:
            continue

        for doc in non_cv_docs:
            if doc.id in seen_ids:
                continue
            cat = (doc.category or "").strip().lower()
            sec = (doc.section_key or "").strip().lower()
            meta = f"{doc.label or ''} {doc.filename or ''}".lower()

            cat_match = cat in categories or sec in categories
            hint_match = any(h in meta for h in filename_hints)
            if cat_match or hint_match:
                seen_ids.add(doc.id)
                selected_ids.append(doc.id)

    # Helpful fallback: if the user ONLY uploaded CV + an intro_letter vault document (or marked
    # an intro_letter vault document primary) and the job didn't trigger specialized rules,
    # link the primary/first intro_letter vault attachment so user's letter asset is bundled.
    if not selected_ids and non_cv_docs:
        intro_docs = [
            d
            for d in non_cv_docs
            if (d.category or "").lower() in {"intro_letter", "cover_letter"}
            or (d.section_key or "").lower() in {"intro_letter", "cover_letter"}
        ]
        other_vault_docs = [d for d in non_cv_docs if d not in intro_docs]
        primary_intro = next((d for d in intro_docs if d.is_primary), None)
        if primary_intro is not None:
            selected_ids.append(primary_intro.id)
        elif intro_docs and not other_vault_docs:
            selected_ids.append(intro_docs[0].id)

    return selected_ids


def _gather_candidate_context(
    profile: UserProfile,
    documents: list[ProfileDocument],
) -> dict[str, Any]:
    """Combine structured UserProfile fields with uploaded Master CV and Intro Letter documents."""
    cv_docs = [
        d
        for d in documents
        if (d.category or "").lower() in {"cv", "resume"}
        or (d.section_key or "").lower() in {"cv", "resume"}
    ]
    cv_docs.sort(key=lambda d: (not bool(d.is_primary), d.id or 0))
    master_cv_text = "\n\n".join(
        (d.extracted_text or "").strip() for d in cv_docs if (d.extracted_text or "").strip()
    )

    intro_docs = [
        d
        for d in documents
        if (d.category or "").lower() in {"intro_letter", "cover_letter"}
        or (d.section_key or "").lower() in {"intro_letter", "cover_letter"}
    ]
    intro_docs.sort(key=lambda d: (not bool(d.is_primary), d.id or 0))
    vault_intro_template = next(
        ((d.extracted_text or "").strip() for d in intro_docs if (d.extracted_text or "").strip()),
        "",
    )

    parsed_from_cv = extract_profile_deterministic(master_cv_text) if master_cv_text else {}

    full_name = (profile.full_name or "").strip() or parsed_from_cv.get("full_name") or "Candidate"
    email = (profile.email or "").strip() or parsed_from_cv.get("email") or ""
    phone = (profile.phone or "").strip() or parsed_from_cv.get("phone") or ""
    location = (profile.location or "").strip() or parsed_from_cv.get("location") or ""
    headline = (profile.headline or "").strip() or parsed_from_cv.get("headline") or "Professional"
    summary = (profile.summary or "").strip() or parsed_from_cv.get("summary") or ""
    linkedin_url = (profile.linkedin_url or "").strip() or parsed_from_cv.get("linkedin_url") or ""
    github_url = (profile.github_url or "").strip() or parsed_from_cv.get("github_url") or ""
    portfolio_url = (profile.portfolio_url or "").strip() or parsed_from_cv.get("portfolio_url") or ""
    website_url = (profile.website_url or "").strip() or parsed_from_cv.get("website_url") or ""

    # Merge skills preserving user order first, then any extra skills found in uploaded CV
    skills: list[str] = []
    seen_sk: set[str] = set()
    for raw_s in list(profile.skills_json or []) + list(parsed_from_cv.get("skills_json") or []):
        s = str(raw_s).strip()
        if s and s.lower() not in seen_sk:
            seen_sk.add(s.lower())
            skills.append(s)

    experience = list(profile.experience_json or []) or list(parsed_from_cv.get("experience_json") or [])
    education = list(profile.education_json or []) or list(parsed_from_cv.get("education_json") or [])
    projects = list(profile.projects_json or []) or list(parsed_from_cv.get("projects_json") or [])
    certifications = list(profile.certifications_json or []) or list(
        parsed_from_cv.get("certifications_json") or []
    )
    languages = list(profile.languages_json or []) or list(parsed_from_cv.get("languages_json") or [])

    intro_template = (profile.default_intro_letter_template or "").strip() or vault_intro_template

    # Build full searchable candidate text corpus for accurate keyword matching
    corpus_parts = [
        full_name,
        headline,
        summary,
        " ".join(skills),
        master_cv_text,
        json_safe_text(experience),
        json_safe_text(projects),
        json_safe_text(education),
        json_safe_text(certifications),
    ]
    for doc in documents:
        if doc.extracted_text:
            corpus_parts.append(doc.extracted_text[:4000])

    return {
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "location": location,
        "headline": headline,
        "summary": summary,
        "linkedin_url": linkedin_url,
        "github_url": github_url,
        "portfolio_url": portfolio_url,
        "website_url": website_url,
        "skills": skills,
        "experience": experience,
        "education": education,
        "projects": projects,
        "certifications": certifications,
        "languages": languages,
        "target_titles": list(profile.target_titles or []),
        "screening_answers_base": dict(profile.screening_answers_json or {})
        if isinstance(profile.screening_answers_json, dict)
        else {},
        "intro_template": intro_template,
        "master_cv_text": master_cv_text,
        "full_corpus": "\n".join(p for p in corpus_parts if p),
    }


def json_safe_text(items: Any) -> str:
    if not items:
        return ""
    if isinstance(items, str):
        return items
    if isinstance(items, list):
        return " ".join(json_safe_text(x) for x in items)
    if isinstance(items, dict):
        return " ".join(json_safe_text(v) for v in items.values())
    return str(items)


def _analyze_job_alignment(ctx: dict[str, Any], job: JobPosting) -> dict[str, Any]:
    """Deterministically score candidate-job alignment and identify matched vs missing keywords."""
    reqs = [str(r).strip() for r in (job.requirements_json or []) if str(r).strip()]
    job_text = f"{job.title or ''}\n{job.description_text or ''}\n" + "\n".join(reqs)
    job_keywords = _extract_keywords_from_text(job_text)

    # Also incorporate short explicit requirement tags (<= 32 chars) if not already in taxonomy
    seen_jk = {k.lower() for k in job_keywords}
    for r in reqs:
        if 2 <= len(r) <= 32 and len(r.split()) <= 4 and r.lower() not in seen_jk:
            seen_jk.add(r.lower())
            job_keywords.append(r)

    candidate_corpus = ctx["full_corpus"]
    cand_lower = candidate_corpus.lower()

    matched_keywords: list[str] = []
    missing_keywords: list[str] = []
    for kw in job_keywords:
        pattern = r"(?<![A-Za-z0-9+#.])" + re.escape(kw) + r"(?![A-Za-z0-9+#])"
        if re.search(pattern, candidate_corpus, flags=re.IGNORECASE) or kw.lower() in cand_lower:
            matched_keywords.append(kw)
        else:
            missing_keywords.append(kw)

    # Title alignment score (0..30)
    job_title_tokens = {
        t
        for t in re.findall(r"[a-z0-9]+", (job.title or "").lower())
        if len(t) > 2 and t not in {"the", "and", "for", "with", "remote"}
    }
    cand_title_source = " ".join([ctx["headline"]] + [str(t) for t in ctx["target_titles"]]).lower()
    cand_title_tokens = set(re.findall(r"[a-z0-9]+", cand_title_source))
    if job_title_tokens:
        overlap = len(job_title_tokens & cand_title_tokens) / len(job_title_tokens)
        title_pts = min(30.0, 12.0 + overlap * 18.0)
    else:
        title_pts = 20.0

    # Keyword coverage score (0..50)
    if job_keywords:
        kw_ratio = len(matched_keywords) / len(job_keywords)
        kw_pts = min(50.0, 10.0 + kw_ratio * 40.0)
    else:
        kw_pts = 32.0 if ctx["skills"] else 22.0

    # Profile completeness / experience depth score (0..20)
    depth_pts = 0.0
    if ctx["experience"]:
        depth_pts += 10.0
    elif ctx["master_cv_text"]:
        depth_pts += 7.0
    if ctx["skills"]:
        depth_pts += 5.0
    if ctx["projects"] or ctx["education"]:
        depth_pts += 5.0

    score = round(max(15.0, min(99.0, title_pts + kw_pts + depth_pts)), 1)

    company_name = job.company or "the organization"
    role_name = job.title or "the target role"
    if matched_keywords:
        top_matched = ", ".join(matched_keywords[:6])
        reasoning = (
            f"Strong alignment ({score}%) for {role_name} at {company_name}, matching core requirements "
            f"in {top_matched}."
        )
    else:
        reasoning = (
            f"Baseline alignment ({score}%) for {role_name} at {company_name} based on transferable "
            f"background as {ctx['headline']}."
        )
    if missing_keywords:
        reasoning += f" Potential gaps or keywords to address in screening: {', '.join(missing_keywords[:5])}."

    return {
        "match_score": score,
        "match_reasoning": reasoning,
        "matched_keywords": matched_keywords,
        "missing_keywords": missing_keywords[:10],
        "job_keywords": job_keywords,
    }


def _bullet_relevance_score(text: str, priority_terms: list[str]) -> int:
    low = text.lower()
    return sum(1 for term in priority_terms if term.lower() in low)


def _build_deterministic_cv_markdown(
    ctx: dict[str, Any],
    job: JobPosting,
    alignment: dict[str, Any],
) -> str:
    """Build an ATS-optimized Tailored CV in Markdown using ONLY real candidate facts."""
    matched_kw = alignment["matched_keywords"]
    job_title_words = [
        w for w in re.findall(r"[A-Za-z0-9+#.]+", job.title or "") if len(w) > 2
    ]
    priority_terms = matched_kw + job_title_words

    # Contact header line
    contact_bits = [
        b
        for b in [
            ctx["location"],
            ctx["email"],
            ctx["phone"],
            ctx["linkedin_url"],
            ctx["github_url"],
            ctx["portfolio_url"] or ctx["website_url"],
        ]
        if b
    ]

    lines: list[str] = [f"# {ctx['full_name']}"]
    if ctx["headline"]:
        lines.append(f"**{ctx['headline']}**")
    if contact_bits:
        lines.append(" | ".join(contact_bits))
    lines.append("")

    # Tailored Professional Summary
    lines.append("## Professional Summary")
    matched_display = ", ".join(matched_kw[:6]) if matched_kw else ", ".join(ctx["skills"][:5])
    base_summary = ctx["summary"].strip()
    target_role = job.title or ctx["headline"]
    target_company = job.company or "target organization"

    if base_summary:
        tailored_summary = base_summary.rstrip(".") + "."
        if matched_display:
            tailored_summary += (
                f" Targeting the {target_role} opportunity at {target_company} with proven strengths in "
                f"{matched_display}."
            )
    else:
        tailored_summary = (
            f"Results-driven {ctx['headline']} bringing hands-on expertise in "
            f"{matched_display or 'software delivery and problem solving'}, tailored to deliver immediate "
            f"impact as {target_role} at {target_company}."
        )
    lines.append(tailored_summary)
    lines.append("")

    # Re-ordered Skills (job-matched skills placed first!)
    if ctx["skills"]:
        matched_lower = {k.lower() for k in matched_kw}
        prioritized_skills = sorted(
            ctx["skills"],
            key=lambda s: (0 if s.lower() in matched_lower else 1),
        )
        lines.append("## Core Skills & Technologies")
        if matched_kw:
            top_rel = [s for s in prioritized_skills if s.lower() in matched_lower]
            other_sk = [s for s in prioritized_skills if s.lower() not in matched_lower]
            if top_rel:
                lines.append(f"- **Role-Aligned Competencies:** {', '.join(top_rel)}")
            if other_sk:
                lines.append(f"- **Additional Technical Skills:** {', '.join(other_sk)}")
        else:
            lines.append(f"- **Skills:** {', '.join(prioritized_skills)}")
        lines.append("")

    # Work Experience (preserving real employers/dates, sorting bullets by job keyword relevance)
    if ctx["experience"]:
        lines.append("## Professional Experience")
        for exp in ctx["experience"]:
            if not isinstance(exp, dict):
                continue
            role = str(exp.get("role") or exp.get("title") or "Role").strip()
            company = str(exp.get("company") or "").strip()
            loc = str(exp.get("location") or "").strip()
            start = str(exp.get("start_date") or "").strip()
            end = "Present" if exp.get("current") and not exp.get("end_date") else str(exp.get("end_date") or "").strip()
            date_str = f"{start} - {end}".strip(" -") if (start or end) else ""

            header_parts = [p for p in [role, company, loc, date_str] if p]
            lines.append(f"### {' | '.join(header_parts)}")

            raw_bullets = exp.get("bullets") or exp.get("highlights") or exp.get("description") or []
            if isinstance(raw_bullets, str):
                bullets = [b.strip(" -•*") for b in raw_bullets.split("\n") if b.strip(" -•*")]
            elif isinstance(raw_bullets, list):
                bullets = [str(b).strip() for b in raw_bullets if str(b).strip()]
            else:
                bullets = []

            # Sort bullets stably so relevant bullets lead first
            ranked_bullets = sorted(
                enumerate(bullets),
                key=lambda pair: (-_bullet_relevance_score(pair[1], priority_terms), pair[0]),
            )
            for _, bullet in ranked_bullets:
                lines.append(f"- {bullet}")
            lines.append("")
    elif ctx["master_cv_text"]:
        # Include raw master CV body fallback if user only uploaded unstructured text
        lines.append("## Experience & Background")
        for ln in ctx["master_cv_text"].splitlines()[:35]:
            if ln.strip():
                lines.append(ln.strip())
        lines.append("")

    # Key Projects (sorted by relevance to target job)
    if ctx["projects"]:
        lines.append("## Selected Projects")
        ranked_projects = sorted(
            enumerate(ctx["projects"]),
            key=lambda pair: (
                -_bullet_relevance_score(json_safe_text(pair[1]), priority_terms),
                pair[0],
            ),
        )
        for _, proj in ranked_projects:
            if not isinstance(proj, dict):
                continue
            name = str(proj.get("name") or "Project").strip()
            tech = proj.get("tech_stack") or proj.get("technologies") or ""
            if isinstance(tech, list):
                tech = ", ".join(str(t) for t in tech if t)
            url = str(proj.get("url") or "").strip()
            sub_parts = [p for p in [name, str(tech).strip(), url] if p]
            lines.append(f"### {' | '.join(sub_parts)}")
            desc = str(proj.get("description") or "").strip()
            highlights = proj.get("highlights") or []
            if isinstance(highlights, list) and highlights:
                for h in highlights:
                    if str(h).strip():
                        lines.append(f"- {str(h).strip()}")
            elif desc:
                lines.append(f"- {desc}")
            lines.append("")

    # Education
    if ctx["education"]:
        lines.append("## Education")
        for edu in ctx["education"]:
            if not isinstance(edu, dict):
                continue
            degree = str(edu.get("degree") or "").strip()
            field = str(edu.get("field_of_study") or edu.get("field") or "").strip()
            inst = str(edu.get("institution") or edu.get("school") or "").strip()
            end_d = str(edu.get("end_date") or edu.get("graduation_date") or "").strip()
            gpa = str(edu.get("gpa") or "").strip()
            deg_label = f"{degree} in {field}" if (degree and field and field.lower() not in degree.lower()) else (degree or field)
            edu_parts = [p for p in [deg_label, inst, end_d, (f"GPA: {gpa}" if gpa else "")] if p]
            if edu_parts:
                lines.append(f"- {' | '.join(edu_parts)}")
        lines.append("")

    # Certifications & Languages
    if ctx["certifications"]:
        lines.append("## Certifications")
        for cert in ctx["certifications"]:
            if isinstance(cert, dict):
                c_parts = [
                    str(cert.get(k) or "").strip()
                    for k in ("name", "issuer", "date")
                    if str(cert.get(k) or "").strip()
                ]
                if c_parts:
                    lines.append(f"- {' | '.join(c_parts)}")
            elif str(cert).strip():
                lines.append(f"- {str(cert).strip()}")
        lines.append("")

    if ctx["languages"]:
        lang_labels: list[str] = []
        for lang in ctx["languages"]:
            if isinstance(lang, dict) and lang.get("language"):
                prof = str(lang.get("proficiency") or "").strip()
                lang_labels.append(f"{lang['language']} ({prof})" if prof else str(lang["language"]))
            elif str(lang).strip():
                lang_labels.append(str(lang).strip())
        if lang_labels:
            lines.append("## Languages")
            lines.append(f"- {', '.join(lang_labels)}")
            lines.append("")

    return "\n".join(lines).strip()


def _build_deterministic_intro_letter(
    ctx: dict[str, Any],
    job: JobPosting,
    alignment: dict[str, Any],
) -> str:
    """Generate a tailored Letter of Introduction / Cover Letter for the target role & company."""
    company = (job.company or "Hiring Team").strip()
    title = (job.title or "open position").strip()
    name = ctx["full_name"]
    matched_kw = alignment["matched_keywords"]
    skills_phrase = (
        ", ".join(matched_kw[:5])
        if matched_kw
        else (", ".join(ctx["skills"][:5]) if ctx["skills"] else "modern software & analytical workflows")
    )

    # Highlight a real recent role or project if available
    exp_highlight = ""
    if ctx["experience"] and isinstance(ctx["experience"][0], dict):
        first_exp = ctx["experience"][0]
        r_name = str(first_exp.get("role") or first_exp.get("title") or "").strip()
        c_name = str(first_exp.get("company") or "").strip()
        bullets = first_exp.get("bullets") or []
        top_b = ""
        if isinstance(bullets, list) and bullets:
            ranked = sorted(
                bullets,
                key=lambda b: -_bullet_relevance_score(str(b), matched_kw),
            )
            top_b = str(ranked[0]).strip().rstrip(".")
        if r_name and c_name:
            exp_highlight = f"In my work as {r_name} at {c_name}, I have focused on high-impact execution"
            if top_b:
                exp_highlight += f" -- including {top_b[0].lower() + top_b[1:] if len(top_b) > 1 else top_b}."
            else:
                exp_highlight += "."

    template = ctx["intro_template"]
    if template:
        # Interpolate common user placeholders safely
        rendered = template
        replacements = {
            "{{company}}": company,
            "{company}": company,
            "[Company]": company,
            "[COMPANY]": company,
            "{{title}}": title,
            "{{job_title}}": title,
            "{title}": title,
            "{job_title}": title,
            "{role}": title,
            "{{role}}": title,
            "[Role]": title,
            "[Job Title]": title,
            "{{name}}": name,
            "{name}": name,
            "{full_name}": name,
            "{{skills}}": skills_phrase,
            "{skills}": skills_phrase,
        }
        for placeholder, val in replacements.items():
            rendered = rendered.replace(placeholder, val)

        # Ensure company & role context appear even if template had no placeholders
        if company.lower() not in rendered.lower() or title.lower() not in rendered.lower():
            rendered = (
                f"Dear Hiring Team at {company},\n\n"
                f"I am writing to introduce myself and express my strong interest in the {title} opportunity "
                f"at {company}. My background in {skills_phrase} aligns directly with your team's needs.\n\n"
                f"{rendered.strip()}\n\n"
                f"Thank you for your time and consideration. I look forward to discussing how I can contribute "
                f"to {company}.\n\nSincerely,\n{name}"
            )
        return rendered.strip()

    para_1 = (
        f"Dear Hiring Team at {company},\n\n"
        f"I am pleased to submit this Letter of Introduction for the {title} role at {company}. "
        f"As a {ctx['headline']} with hands-on experience across {skills_phrase}, I was immediately "
        f"drawn to {company}'s mission and the technical scope outlined in your posting."
    )
    para_2 = (
        exp_highlight
        or (
            f"Throughout my career, I have delivered reliable, maintainable solutions combining "
            f"{skills_phrase} with clear stakeholder communication and disciplined engineering standards."
        )
    )
    if ctx["projects"] and isinstance(ctx["projects"][0], dict):
        p_name = str(ctx["projects"][0].get("name") or "").strip()
        p_desc = str(ctx["projects"][0].get("description") or "").strip().rstrip(".")
        if p_name and p_desc:
            para_2 += f" Additionally, through projects such as {p_name} ({p_desc}), I have demonstrated end-to-end ownership from design to production."

    para_3 = (
        f"What excites me most about joining {company} as {title} is the opportunity to apply my strengths "
        f"in {skills_phrase} to solve meaningful customer and platform challenges alongside your team. "
        f"I bring a collaborative mindset, rapid learning velocity, and strong attention to quality."
    )
    para_4 = (
        f"Thank you for reviewing my tailored CV and supporting application materials. I would welcome the "
        f"opportunity to discuss how my background aligns with {company}'s goals.\n\n"
        f"Sincerely,\n{name}"
    )
    return "\n\n".join([para_1, para_2, para_3, para_4])


def _build_screening_answers(
    ctx: dict[str, Any],
    job: JobPosting,
    alignment: dict[str, Any],
) -> dict[str, str]:
    """Combine user's screening Q&A bank with role-tailored screening answers as flat key->string."""
    base = ctx["screening_answers_base"]
    answers: dict[str, str] = {}

    for k, v in base.items():
        if k == "custom_qa" and isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    q = str(item.get("question") or "").strip()
                    a = str(item.get("answer") or "").strip()
                    if q and a:
                        answers[q] = a
            continue
        if v is None or isinstance(v, (dict, list)):
            continue
        val_str = ("Yes" if v else "No") if isinstance(v, bool) else str(v).strip()
        if val_str:
            answers[str(k)] = val_str

    company = job.company or "your organization"
    title = job.title or "this position"
    matched_kw = alignment["matched_keywords"]
    skills_str = ", ".join(matched_kw[:5]) if matched_kw else ", ".join(ctx["skills"][:5])

    answers[f"Why do you want to work at {company}?"] = (
        f"I admire {company}'s focus and impact, and the {title} role directly matches my experience "
        f"in {skills_str or ctx['headline']} where I can contribute immediately."
    )
    answers["Relevant experience summary"] = (
        f"{ctx['headline']} experienced in {skills_str or 'delivering production systems'}, "
        f"with a track record of shipping high-quality work aligned with {title} requirements."
    )
    answers[f"Why are you a strong fit for {title}?"] = (
        f"My hands-on background in {skills_str or ctx['headline']} covers the core competencies "
        f"for {title} at {company}, paired with strong ownership and cross-functional collaboration."
    )

    if ctx["linkedin_url"] and "LinkedIn Profile" not in answers:
        answers["LinkedIn Profile"] = ctx["linkedin_url"]
    if ctx["github_url"] and "GitHub Profile" not in answers:
        answers["GitHub Profile"] = ctx["github_url"]
    if (ctx["portfolio_url"] or ctx["website_url"]) and "Portfolio / Website" not in answers:
        answers["Portfolio / Website"] = ctx["portfolio_url"] or ctx["website_url"]

    return answers


async def tailor_job_application(db: Session, job_id: int) -> dict[str, Any]:
    """Tailor CV, Letter of Introduction, Screening Answers, Vault Attachments, and ATS PDFs for job_id."""
    job = db.query(JobPosting).filter(JobPosting.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail=f"JobPosting {job_id} not found")

    profile = _ensure_singleton_profile(db)
    documents = (
        db.query(ProfileDocument)
        .order_by(ProfileDocument.is_primary.desc(), ProfileDocument.id.asc())
        .all()
    )

    ctx = _gather_candidate_context(profile, documents)
    alignment = _analyze_job_alignment(ctx, job)
    attached_doc_ids = auto_select_vault_documents(job, documents)

    det_cv_md = _build_deterministic_cv_markdown(ctx, job, alignment)
    det_intro_text = _build_deterministic_intro_letter(ctx, job, alignment)
    det_screening = _build_screening_answers(ctx, job, alignment)

    # Attempt Local AI tailoring in JSON mode (sequentially locked in local_llm.generate_local_json)
    system_prompt = (
        "You are an elite executive career coach and ATS optimization specialist running locally. "
        "STRICT TRUTHFULNESS RULE: NEVER invent or fabricate employers, job titles, dates, degrees, "
        "or credentials that are not in the candidate's factual background. Re-order skills, tailor "
        "the summary, prioritize relevant real bullets, and write a compelling Letter of Introduction.\n"
        "Respond strictly with a JSON object containing:\n"
        '- "match_score": number from 0 to 100\n'
        '- "match_reasoning": concise 2-3 sentence assessment\n'
        '- "missing_keywords": array of missing skill/requirement strings from the job description\n'
        '- "tailored_cv_markdown": full Markdown CV (# Name, contact line, ## Professional Summary, '
        "## Core Skills & Technologies, ## Professional Experience, ## Selected Projects, ## Education)\n"
        '- "tailored_intro_letter_text": full 3-4 paragraph Letter of Introduction addressed to the company\n'
        '- "screening_answers": object mapping screening questions (strings) to concise answers (strings)'
    )

    candidate_snapshot = {
        "full_name": ctx["full_name"],
        "headline": ctx["headline"],
        "location": ctx["location"],
        "email": ctx["email"],
        "phone": ctx["phone"],
        "links": [
            u for u in (ctx["linkedin_url"], ctx["github_url"], ctx["portfolio_url"], ctx["website_url"]) if u
        ],
        "summary": ctx["summary"],
        "skills": ctx["skills"],
        "experience": ctx["experience"],
        "projects": ctx["projects"],
        "education": ctx["education"],
        "certifications": ctx["certifications"],
        "intro_letter_template": ctx["intro_template"][:2500],
        "master_cv_excerpt": ctx["master_cv_text"][:4500],
    }
    job_snapshot = {
        "title": job.title,
        "company": job.company,
        "location": job.location,
        "work_mode": job.work_mode,
        "experience_level": job.experience_level,
        "requirements": job.requirements_json or [],
        "description": (job.description_text or "")[:6500],
    }
    user_prompt = (
        f"CANDIDATE FACTUAL PROFILE:\n{candidate_snapshot}\n\n"
        f"TARGET JOB POSTING:\n{job_snapshot}\n\n"
        "Produce the tailored JSON application package now."
    )

    ai_json, ai_used, model_used = await generate_local_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        timeout_seconds=75.0,
    )

    match_score = alignment["match_score"]
    match_reasoning = alignment["match_reasoning"]
    missing_keywords = alignment["missing_keywords"]
    tailored_cv_md = det_cv_md
    tailored_intro_text = det_intro_text
    screening_answers = dict(det_screening)

    if ai_used and isinstance(ai_json, dict):
        raw_score = ai_json.get("match_score")
        if isinstance(raw_score, (int, float)):
            match_score = round(max(0.0, min(100.0, float(raw_score))), 1)

        raw_reason = ai_json.get("match_reasoning")
        if isinstance(raw_reason, str) and len(raw_reason.strip()) >= 15:
            match_reasoning = raw_reason.strip()

        raw_missing = ai_json.get("missing_keywords") or ai_json.get("missing_keywords_json")
        if isinstance(raw_missing, list):
            missing_keywords = [str(k).strip() for k in raw_missing if str(k).strip()][:12]

        raw_cv = ai_json.get("tailored_cv_markdown")
        if isinstance(raw_cv, str) and len(raw_cv.strip()) >= 80:
            tailored_cv_md = raw_cv.strip()

        raw_intro = ai_json.get("tailored_intro_letter_text")
        if isinstance(raw_intro, str) and len(raw_intro.strip()) >= 80:
            tailored_intro_text = raw_intro.strip()

        raw_screen = ai_json.get("screening_answers") or ai_json.get("screening_answers_generated_json")
        if isinstance(raw_screen, dict):
            for k, v in raw_screen.items():
                if v is not None and not isinstance(v, (dict, list)):
                    s_val = str(v).strip()
                    if s_val:
                        screening_answers[str(k).strip()] = s_val
    else:
        ai_used = False
        model_used = "deterministic-ats-fallback"

    # Render clean, Unicode-safe ATS PDFs into GENERATED_DIR
    gen_dir = _get_generated_dir()
    cv_pdf_path = gen_dir / f"tailored_cv_job_{job.id}.pdf"
    intro_pdf_path = gen_dir / f"intro_letter_job_{job.id}.pdf"

    contact_line = " | ".join(
        b for b in [ctx["email"], ctx["phone"], ctx["location"], ctx["linkedin_url"]] if b
    )

    render_cv_pdf(
        cv_markdown=tailored_cv_md,
        output_path=cv_pdf_path,
        candidate_name=ctx["full_name"],
    )
    render_intro_letter_pdf(
        letter_text=tailored_intro_text,
        output_path=intro_pdf_path,
        candidate_name=ctx["full_name"],
        contact_line=contact_line,
        company=job.company or "",
        job_title=job.title or "",
    )

    # Update JobPosting match_score and upsert ApplicationRecord
    job.match_score = match_score

    app_record = (
        db.query(ApplicationRecord)
        .filter(ApplicationRecord.job_id == job.id)
        .order_by(ApplicationRecord.id.asc())
        .first()
    )
    now = _utcnow()
    mode_label = f"Local AI ({model_used})" if ai_used else "Deterministic ATS Fallback"
    compliance_msg = (
        f"Tailored via {mode_label}. Human review required before submitting application; "
        "automated gate/verification bypass is strictly disabled."
    )

    if app_record is None:
        app_record = ApplicationRecord(
            job_id=job.id,
            status="ready_to_apply",
            match_score=match_score,
            match_reasoning=match_reasoning,
            missing_keywords_json=missing_keywords,
            tailored_cv_markdown=tailored_cv_md,
            tailored_cv_pdf_path=str(cv_pdf_path),
            tailored_intro_letter_text=tailored_intro_text,
            tailored_intro_letter_pdf_path=str(intro_pdf_path),
            screening_answers_generated_json=screening_answers,
            attached_document_ids_json=attached_doc_ids,
            compliance_note=compliance_msg,
            created_at=now,
            updated_at=now,
        )
        db.add(app_record)
    else:
        if app_record.status in {"queued", "draft", "", None}:
            app_record.status = "ready_to_apply"
        elif app_record.status not in {"applied", "interview", "offer"}:
            app_record.status = "ready_to_apply"
        app_record.match_score = match_score
        app_record.match_reasoning = match_reasoning
        app_record.missing_keywords_json = missing_keywords
        app_record.tailored_cv_markdown = tailored_cv_md
        app_record.tailored_cv_pdf_path = str(cv_pdf_path)
        app_record.tailored_intro_letter_text = tailored_intro_text
        app_record.tailored_intro_letter_pdf_path = str(intro_pdf_path)
        app_record.screening_answers_generated_json = screening_answers
        app_record.attached_document_ids_json = attached_doc_ids
        app_record.compliance_note = compliance_msg
        app_record.updated_at = now

    db.commit()
    db.refresh(app_record)
    db.refresh(job)

    # Run AI CV & Document Quality Self-Auditor automatically after PDF generation
    from ai_engine.quality_auditor import audit_application_quality

    audit_result = await audit_application_quality(db, app_record.id, use_ai_critic=False)
    serialized_app = audit_result["application"]

    return {
        "application": serialized_app,
        "ai_used": ai_used,
        "model_used": model_used,
    }


async def batch_tailor_applications(db: Session, job_ids: list[int]) -> dict[str, Any]:
    """Process multiple job_ids sequentially so 16GB Windows GPU / 18GB Unified RAM Mac never OOMs."""
    unique_ids: list[int] = []
    seen: set[int] = set()
    for raw_id in job_ids or []:
        try:
            jid = int(raw_id)
        except (TypeError, ValueError):
            continue
        if jid not in seen:
            seen.add(jid)
            unique_ids.append(jid)

    results: list[dict[str, Any]] = []
    applications: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    any_ai_used = False
    last_model_used = "deterministic-ats-fallback"

    for jid in unique_ids:
        try:
            res = await tailor_job_application(db, jid)
            results.append(res)
            applications.append(res["application"])
            if res.get("ai_used"):
                any_ai_used = True
            if res.get("model_used"):
                last_model_used = str(res["model_used"])
        except HTTPException as exc:
            errors.append({"job_id": jid, "status_code": exc.status_code, "detail": exc.detail})
        except Exception as exc:
            errors.append({"job_id": jid, "status_code": 500, "detail": str(exc)})

    return {
        "total_requested": len(unique_ids),
        "tailored_count": len(results),
        "completed_count": len(results),
        "failed_count": len(errors),
        "ai_used": any_ai_used,
        "model_used": last_model_used,
        "applications": applications,
        "results": results,
        "errors": errors,
    }


__all__ = [
    "auto_select_vault_documents",
    "batch_tailor_applications",
    "extract_profile_from_text",
    "tailor_job_application",
]
