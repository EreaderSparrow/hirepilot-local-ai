"""Document text extraction and CV parsing service (PDF, DOCX, TXT/MD + optional Local AI)."""

import inspect
import io
import logging
import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from pypdf import PdfReader

logger = logging.getLogger(__name__)

KNOWN_SKILLS_VOCAB: dict[str, str] = {
    "python": "Python",
    "typescript": "TypeScript",
    "javascript": "JavaScript",
    "react": "React",
    "next.js": "Next.js",
    "nextjs": "Next.js",
    "node.js": "Node.js",
    "nodejs": "Node.js",
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "sqlalchemy": "SQLAlchemy",
    "pydantic": "Pydantic",
    "java": "Java",
    "spring boot": "Spring Boot",
    "kotlin": "Kotlin",
    "swift": "Swift",
    "go": "Go",
    "golang": "Go",
    "rust": "Rust",
    "c++": "C++",
    "c#": "C#",
    ".net": ".NET",
    "ruby": "Ruby",
    "ruby on rails": "Ruby on Rails",
    "php": "PHP",
    "sql": "SQL",
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "elasticsearch": "Elasticsearch",
    "kafka": "Kafka",
    "graphql": "GraphQL",
    "rest api": "REST APIs",
    "grpc": "gRPC",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "terraform": "Terraform",
    "ansible": "Ansible",
    "aws": "AWS",
    "gcp": "GCP",
    "google cloud": "GCP",
    "azure": "Azure",
    "ci/cd": "CI/CD",
    "github actions": "GitHub Actions",
    "linux": "Linux",
    "git": "Git",
    "tailwind": "Tailwind CSS",
    "tailwindcss": "Tailwind CSS",
    "html": "HTML",
    "css": "CSS",
    "vue": "Vue.js",
    "angular": "Angular",
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "scikit-learn": "scikit-learn",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "spark": "Apache Spark",
    "airflow": "Apache Airflow",
    "dbt": "dbt",
    "snowflake": "Snowflake",
    "databricks": "Databricks",
    "machine learning": "Machine Learning",
    "deep learning": "Deep Learning",
    "nlp": "NLP",
    "llm": "LLMs",
    "llms": "LLMs",
    "rag": "RAG",
    "langchain": "LangChain",
    "openai": "OpenAI API",
    "ollama": "Ollama",
    "computer vision": "Computer Vision",
    "mlops": "MLOps",
    "playwright": "Playwright",
    "pytest": "Pytest",
    "jest": "Jest",
    "cypress": "Cypress",
    "agile": "Agile",
    "scrum": "Scrum",
    "figma": "Figma",
    "product management": "Product Management",
    "system design": "System Design",
    "microservices": "Microservices",
}

SECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "summary",
        re.compile(
            r"^\s*(?:professional\s+summary|executive\s+summary|summary|profile|about\s+me|objective)\s*:?\s*$",
            re.IGNORECASE,
        ),
    ),
    (
        "experience",
        re.compile(
            r"^\s*(?:work\s+experience|professional\s+experience|experience|employment\s+history|career\s+history|work\s+history)\s*:?\s*$",
            re.IGNORECASE,
        ),
    ),
    (
        "education",
        re.compile(
            r"^\s*(?:education|academic\s+background|qualifications|academics)\s*:?\s*$",
            re.IGNORECASE,
        ),
    ),
    (
        "skills",
        re.compile(
            r"^\s*(?:technical\s+skills|core\s+skills|skills\s*&\s*technologies|skills|technologies|competencies|tech\s+stack)\s*:?\s*$",
            re.IGNORECASE,
        ),
    ),
    (
        "projects",
        re.compile(
            r"^\s*(?:selected\s+projects|key\s+projects|personal\s+projects|projects|portfolio)\s*:?\s*$",
            re.IGNORECASE,
        ),
    ),
    (
        "certifications",
        re.compile(
            r"^\s*(?:certifications?\s*(?:&\s*licenses?)?|licenses?\s*(?:&\s*certifications?)?|awards?\s*(?:&\s*certifications?)?)\s*:?\s*$",
            re.IGNORECASE,
        ),
    ),
    (
        "languages",
        re.compile(r"^\s*(?:languages|spoken\s+languages)\s*:?\s*$", re.IGNORECASE),
    ),
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(
    r"(?:(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{2,4}[\s.-])\d{3,4}[\s.-]\d{3,4})"
)
URL_RE = re.compile(
    r"(?:https?://|(?:www\.)?(?:linkedin\.com|github\.com)/)[^\s,;)>\]\"']+",
    re.IGNORECASE,
)
DATE_RANGE_RE = re.compile(
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{1,2}/\d{4}|\b(?:19|20)\d{2}\b)"
    r"\s*(?:[-–—]|to)\s*"
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{1,2}/\d{4}|\b(?:19|20)\d{2}\b|Present|Current|Now)",
    re.IGNORECASE,
)


def _clean_extracted_text(text: str) -> str:
    """Remove NUL bytes and normalize excessive blank lines."""
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def extract_text_from_bytes(content: bytes, filename: str, mime_type: str = "") -> str:
    """Extract clean UTF-8 text from PDF, DOCX, HTML, or plain-text/Markdown files."""
    if not content:
        return ""

    suffix = Path(filename or "").suffix.lower()
    mime_lower = (mime_type or "").lower()

    try:
        if suffix == ".pdf" or "application/pdf" in mime_lower or content.startswith(b"%PDF"):
            reader = PdfReader(io.BytesIO(content))
            page_texts: list[str] = []
            for page in reader.pages:
                extracted = page.extract_text() or ""
                if extracted.strip():
                    page_texts.append(extracted)
            return _clean_extracted_text("\n\n".join(page_texts))

        if (
            suffix == ".docx"
            or "wordprocessingml" in mime_lower
            or "application/vnd.openxmlformats-officedocument" in mime_lower
        ):
            doc = DocxDocument(io.BytesIO(content))
            chunks: list[str] = []
            for para in doc.paragraphs:
                if para.text and para.text.strip():
                    chunks.append(para.text.strip())
            for table in doc.tables:
                for row in table.rows:
                    seen_cells: list[str] = []
                    for cell in row.cells:
                        cell_txt = (cell.text or "").strip()
                        if cell_txt and cell_txt not in seen_cells:
                            seen_cells.append(cell_txt)
                    if seen_cells:
                        chunks.append(" | ".join(seen_cells))
            return _clean_extracted_text("\n".join(chunks))

        if suffix in {".html", ".htm"} or "text/html" in mime_lower:
            decoded = content.decode("utf-8", errors="ignore")
            soup = BeautifulSoup(decoded, "html.parser")
            for tag in soup(["script", "style", "noscript"]):
                tag.decompose()
            return _clean_extracted_text(soup.get_text(separator="\n"))

        text_extensions = {
            ".txt",
            ".md",
            ".markdown",
            ".csv",
            ".json",
            ".rtf",
            ".tex",
            ".yaml",
            ".yml",
        }
        if suffix in text_extensions or mime_lower.startswith("text/"):
            return _clean_extracted_text(content.decode("utf-8", errors="replace"))

        # Binary images/archives shouldn't be decoded into garbage text
        binary_extensions = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".zip", ".gz", ".ico"}
        if suffix in binary_extensions or mime_lower.startswith("image/"):
            return ""

        # Fallback: attempt UTF-8 decode if mostly printable
        decoded = content.decode("utf-8", errors="ignore")
        printable_ratio = (
            sum(ch.isprintable() or ch in "\n\r\t" for ch in decoded) / len(decoded)
            if decoded
            else 0.0
        )
        if printable_ratio > 0.85:
            return _clean_extracted_text(decoded)
    except Exception as exc:
        logger.warning("Failed to extract text from %s: %s", filename, exc)

    return ""


def extract_skills_from_text(raw_text: str, skills_section: str = "") -> list[str]:
    """Extract normalized skills from both an explicit skills section and known vocabulary."""
    found: list[str] = []
    seen_lower: set[str] = set()

    def _add_skill(item: str) -> None:
        cleaned = item.strip(" •-*·\t\n\r,;|()[]")
        if not cleaned or len(cleaned) > 45 or len(cleaned) < 2:
            return
        lower = cleaned.lower()
        canonical = KNOWN_SKILLS_VOCAB.get(lower, cleaned)
        if canonical.lower() not in seen_lower:
            seen_lower.add(canonical.lower())
            found.append(canonical)

    if skills_section:
        for line in skills_section.splitlines():
            # Strip category prefixes like "Languages: Python, Go, TypeScript"
            if ":" in line and len(line.split(":", 1)[0]) < 28:
                line = line.split(":", 1)[1]
            for token in re.split(r"[,|•·;/]|\s{2,}", line):
                token = token.strip()
                if token and not token.lower().startswith(("experience", "proficient")):
                    _add_skill(token)

    lower_full = raw_text.lower()
    for vocab_key, canonical_label in KNOWN_SKILLS_VOCAB.items():
        if canonical_label.lower() in seen_lower:
            continue
        pattern = r"(?<![A-Za-z0-9])" + re.escape(vocab_key) + r"(?![A-Za-z0-9])"
        if re.search(pattern, lower_full):
            seen_lower.add(canonical_label.lower())
            found.append(canonical_label)

    return found[:45]


def _split_cv_sections(lines: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    """Split CV lines into header lines and named sections."""
    header_lines: list[str] = []
    sections: dict[str, list[str]] = {name: [] for name, _ in SECTION_PATTERNS}
    current_section: str | None = None

    for raw_line in lines:
        stripped = raw_line.strip().strip("#*_").strip()
        matched_section: str | None = None
        if len(stripped) <= 48:
            for sec_name, pattern in SECTION_PATTERNS:
                if pattern.match(stripped):
                    matched_section = sec_name
                    break
        if matched_section:
            current_section = matched_section
            continue

        if current_section is None:
            header_lines.append(raw_line)
        else:
            sections[current_section].append(raw_line)

    return header_lines, sections


def _parse_experience_blocks(lines: list[str]) -> list[dict[str, Any]]:
    """Parse work experience section lines into structured experience dicts."""
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        is_bullet = line.startswith(("-", "•", "*", "·", "▪", "–"))
        date_match = DATE_RANGE_RE.search(line)

        if not is_bullet and (date_match or " | " in line or " at " in line or " — " in line):
            if date_match:
                if current:
                    entries.append(current)
                start_date, end_date = date_match.group(1), date_match.group(2)
                header_part = (line[: date_match.start()] + " " + line[date_match.end() :]).strip(
                    " |,-–—()"
                )
                title = header_part
                company = ""
                if " at " in header_part:
                    title, company = [p.strip() for p in header_part.split(" at ", 1)]
                elif " | " in header_part:
                    parts = [p.strip() for p in header_part.split(" | ") if p.strip()]
                    title = parts[0] if parts else ""
                    company = parts[1] if len(parts) > 1 else ""
                elif " - " in header_part:
                    parts = [p.strip() for p in header_part.split(" - ", 1)]
                    title, company = parts[0], parts[1]
                elif " — " in header_part:
                    parts = [p.strip() for p in header_part.split(" — ", 1)]
                    title, company = parts[0], parts[1]

                current = {
                    "role": title or "Role",
                    "title": title or "Role",
                    "company": company,
                    "location": "",
                    "start_date": start_date,
                    "end_date": end_date,
                    "current": end_date.lower() in {"present", "current", "now"},
                    "bullets": [],
                    "description": "",
                }
                continue

        if is_bullet:
            bullet_text = line.lstrip("-•*·▪– ").strip()
            if current is None:
                current = {
                    "role": "Experience",
                    "title": "Experience",
                    "company": "",
                    "location": "",
                    "start_date": "",
                    "end_date": "",
                    "current": False,
                    "bullets": [],
                    "description": "",
                }
            if bullet_text:
                current["bullets"].append(bullet_text)
        else:
            if current is not None and not current["company"] and len(line) < 70:
                current["company"] = line
            elif current is not None:
                current["bullets"].append(line)

    if current:
        entries.append(current)

    for entry in entries:
        entry["description"] = "\n".join(f"- {b}" for b in entry.get("bullets", []))

    return entries[:12]


def _parse_education_blocks(lines: list[str]) -> list[dict[str, Any]]:
    """Parse education section lines into structured degree/institution records."""
    degree_keywords = (
        "b.s",
        "b.a",
        "m.s",
        "m.a",
        "ph.d",
        "phd",
        "bachelor",
        "master",
        "mba",
        "associate",
        "diploma",
        "bsc",
        "msc",
        "meng",
        "beng",
    )
    inst_keywords = ("university", "college", "institute", "school", "academy", "polytechnic")

    entries: list[dict[str, Any]] = []
    non_empty = [ln.strip(" -•*·") for ln in lines if ln.strip()]

    idx = 0
    while idx < len(non_empty):
        line = non_empty[idx]
        lower = line.lower()
        year_match = re.search(r"\b(?:19|20)\d{2}\b", line)
        has_deg = any(k in lower for k in degree_keywords)
        has_inst = any(k in lower for k in inst_keywords)

        if has_deg or has_inst:
            degree = line if has_deg else ""
            institution = line if (has_inst and not has_deg) else ""
            if " | " in line:
                parts = [p.strip() for p in line.split(" | ")]
                degree = parts[0]
                institution = parts[1] if len(parts) > 1 else institution
            elif " - " in line and has_deg and has_inst:
                parts = [p.strip() for p in line.split(" - ", 1)]
                degree, institution = parts[0], parts[1]
            elif idx + 1 < len(non_empty):
                next_line = non_empty[idx + 1]
                next_lower = next_line.lower()
                if not institution and any(k in next_lower for k in inst_keywords):
                    institution = next_line
                    idx += 1
                elif not degree and any(k in next_lower for k in degree_keywords):
                    degree = next_line
                    idx += 1

            grad_year = year_match.group(0) if year_match else ""
            entries.append(
                {
                    "degree": degree or line,
                    "institution": institution,
                    "field_of_study": "",
                    "start_date": "",
                    "end_date": grad_year,
                    "graduation_date": grad_year,
                    "gpa": "",
                    "highlights": "",
                    "details": "",
                }
            )
        idx += 1

    if not entries and non_empty:
        entries.append(
            {
                "degree": non_empty[0],
                "institution": non_empty[1] if len(non_empty) > 1 else "",
                "field_of_study": "",
                "start_date": "",
                "end_date": "",
                "graduation_date": "",
                "gpa": "",
                "highlights": "",
                "details": "",
            }
        )

    return entries[:8]


def _parse_projects_blocks(lines: list[str]) -> list[dict[str, Any]]:
    """Parse project lines into structured project entries."""
    projects: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        is_bullet = line.startswith(("-", "•", "*", "·", "–"))
        if not is_bullet and len(line) <= 90:
            if current:
                projects.append(current)
            url_match = URL_RE.search(line)
            url = url_match.group(0) if url_match else ""
            name = line.replace(url, "").strip(" |:-–—")
            current = {
                "name": name or "Project",
                "description": "",
                "url": url,
                "tech_stack": "",
                "highlights": [],
                "technologies": [],
            }
        else:
            bullet_txt = line.lstrip("-•*·– ").strip()
            if current is None:
                current = {
                    "name": "Project",
                    "description": bullet_txt,
                    "url": "",
                    "tech_stack": "",
                    "highlights": [bullet_txt] if bullet_txt else [],
                    "technologies": [],
                }
            else:
                sep = " " if current["description"] else ""
                current["description"] = f"{current['description']}{sep}{bullet_txt}"
                if bullet_txt:
                    current["highlights"].append(bullet_txt)

    if current:
        projects.append(current)
    return projects[:10]


def parse_cv_heuristically(raw_text: str) -> dict[str, Any]:
    """Deterministically parse raw CV text into UserProfile-compatible fields."""
    cleaned = _clean_extracted_text(raw_text or "")
    lines = cleaned.splitlines()
    header_lines, sections = _split_cv_sections(lines)

    email_match = EMAIL_RE.search(cleaned)
    email = email_match.group(0) if email_match else ""

    phone = ""
    for candidate_match in PHONE_RE.finditer(cleaned[:1200]):
        candidate = candidate_match.group(0).strip()
        # Avoid matching year ranges like 2020 - 2024
        if re.fullmatch(r"(?:19|20)\d{2}[\s.-]+(?:19|20)\d{2}", candidate):
            continue
        digits = re.sub(r"\D", "", candidate)
        if 7 <= len(digits) <= 15:
            phone = candidate
            break

    linkedin_url = ""
    github_url = ""
    portfolio_url = ""
    website_url = ""

    for raw_url in URL_RE.findall(cleaned):
        normalized_url = raw_url.rstrip(".,;)")
        if not normalized_url.lower().startswith(("http://", "https://")):
            normalized_url = f"https://{normalized_url}"
        lower_u = normalized_url.lower()
        if "linkedin.com" in lower_u and not linkedin_url:
            linkedin_url = normalized_url
        elif "github.com" in lower_u and not github_url:
            github_url = normalized_url
        elif not portfolio_url:
            portfolio_url = normalized_url
        elif not website_url:
            website_url = normalized_url

    # Detect candidate full_name & headline from top header lines
    full_name = ""
    headline = ""
    location = ""
    location_pattern = re.compile(
        r"\b([A-Z][a-zA-Z .'-]+,\s*(?:[A-Z]{2}|[A-Z][a-zA-Z]+)|Remote)\b"
    )

    non_empty_header = [ln.strip().strip("#*_").strip() for ln in header_lines if ln.strip()]
    for idx, hline in enumerate(non_empty_header[:8]):
        lower_h = hline.lower()
        if lower_h in {"resume", "curriculum vitae", "cv"}:
            continue
        if not full_name and "@" not in hline and "http" not in lower_h and len(hline) <= 60:
            # Take name portion before any pipe/separator
            candidate_name = re.split(r"[|•·]", hline)[0].strip()
            if 1 <= len(candidate_name.split()) <= 5 and not any(ch.isdigit() for ch in candidate_name):
                full_name = candidate_name
                continue
        if full_name and not headline and "@" not in hline and "http" not in lower_h:
            role_hints = (
                "engineer",
                "developer",
                "scientist",
                "architect",
                "designer",
                "manager",
                "analyst",
                "lead",
                "director",
                "specialist",
                "consultant",
                "researcher",
            )
            first_seg = re.split(r"[|•·]", hline)[0].strip()
            if any(r in first_seg.lower() for r in role_hints) and len(first_seg) <= 80:
                headline = first_seg
        if not location:
            loc_m = location_pattern.search(hline)
            if loc_m:
                location = loc_m.group(1).strip()

    summary_text = "\n".join(ln.strip() for ln in sections["summary"] if ln.strip()).strip()
    skills_section_text = "\n".join(sections["skills"])
    skills = extract_skills_from_text(cleaned, skills_section_text)
    experience = _parse_experience_blocks(sections["experience"])
    education = _parse_education_blocks(sections["education"])
    projects = _parse_projects_blocks(sections["projects"])
    certifications = [
        {"name": ln.strip(" -•*·"), "issuer": "", "date": ""}
        for ln in sections["certifications"]
        if ln.strip(" -•*·")
    ][:15]
    languages = [
        {"language": tok.strip(" -•*·"), "proficiency": "Fluent"}
        for ln in sections["languages"]
        for tok in re.split(r"[,|•·;/]", ln)
        if tok.strip(" -•*·")
    ][:10]

    if not headline and experience:
        headline = experience[0].get("role") or experience[0].get("title", "")

    target_titles = [headline] if headline else []
    target_fields = ["Software Engineering"] if skills else []

    return {
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "location": location,
        "headline": headline,
        "summary": summary_text,
        "linkedin_url": linkedin_url,
        "github_url": github_url,
        "portfolio_url": portfolio_url,
        "website_url": website_url,
        "target_titles": target_titles,
        "target_fields": target_fields,
        "skills_json": skills,
        "experience_json": experience,
        "education_json": education,
        "projects_json": projects,
        "certifications_json": certifications,
        "languages_json": languages,
    }


async def parse_cv_with_optional_ai(raw_text: str) -> dict[str, Any]:
    """Parse CV heuristically and enrich with ai_engine profile extractor if available."""
    baseline = parse_cv_heuristically(raw_text)
    if not raw_text or not raw_text.strip():
        return baseline

    # Attempt optional Local AI profile extractor from ai_engine if mounted/present
    candidate_targets = [
        ("ai_engine.tailor_service", "extract_profile_from_text"),
        ("ai_engine.tailor_service", "extract_profile"),
        ("ai_engine.local_llm", "extract_profile_from_text"),
        ("ai_engine.local_llm", "extract_profile"),
        ("ai_engine.router", "extract_profile_from_text"),
    ]
    for module_name, func_name in candidate_targets:
        try:
            module = __import__(module_name, fromlist=[func_name])
            extractor = getattr(module, func_name, None)
            if callable(extractor):
                result = extractor(raw_text)
                if inspect.isawaitable(result):
                    result = await result
                if isinstance(result, dict):
                    payload = result.get("parsed_profile", result)
                    if isinstance(payload, dict):
                        for key, val in payload.items():
                            if key in baseline and val not in (None, "", [], {}):
                                baseline[key] = val
                        break
        except Exception:
            continue

    return baseline
