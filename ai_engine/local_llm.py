"""Local LLM client (Ollama + OpenAI-compatible LM Studio / llama.cpp / MLX) and CV profile extractor."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import httpx

import backend.app.database as _db_module
from ai_engine.hardware_advisor import detect_host_hardware, get_recommended_models

# Module-level DATA_DIR alias (supports test monkeypatching on either module)
DATA_DIR: Path | None = None

DEFAULT_AI_CONFIG: dict[str, Any] = {
    "provider": "ollama",
    "base_url": "http://127.0.0.1:11434",
    "active_model": "qwen2.5:14b-instruct-q4_K_M",
    "temperature": 0.2,
    "num_ctx": 8192,
}

# Serialize inference calls so 16GB GPU VRAM / 18GB Unified RAM never runs concurrent contexts
_INFERENCE_LOCK = asyncio.Lock()


def _get_data_dir() -> Path:
    """Resolve current DATA_DIR respecting runtime monkeypatches in tests."""
    target = DATA_DIR if DATA_DIR is not None else getattr(_db_module, "DATA_DIR")
    path = Path(target)
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_config_path() -> Path:
    """Return path to persisted Local AI configuration JSON."""
    return _get_data_dir() / "ai_config.json"


def _normalize_provider(raw: Any) -> str:
    val = str(raw or "ollama").strip().lower()
    if val in {"ollama", ""}:
        return "ollama"
    if val in {
        "openai",
        "openai_compatible",
        "openai-compatible",
        "lm_studio",
        "lmstudio",
        "llamacpp",
        "llama.cpp",
        "mlx",
        "mlx_lm",
    }:
        return val
    return val


def is_ollama_provider(provider: str) -> bool:
    return _normalize_provider(provider) == "ollama"


def _resolve_openai_v1_url(base_url: str) -> str:
    cleaned = (base_url or "http://127.0.0.1:1234/v1").strip().rstrip("/")
    if cleaned.endswith("/v1"):
        return cleaned
    return f"{cleaned}/v1"


def load_ai_config() -> dict[str, Any]:
    """Load persisted Local AI configuration from DATA_DIR / 'ai_config.json' with safe defaults."""
    cfg = dict(DEFAULT_AI_CONFIG)
    cfg_path = get_config_path()
    if cfg_path.exists():
        try:
            stored = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                if stored.get("provider"):
                    cfg["provider"] = _normalize_provider(stored["provider"])
                if stored.get("base_url"):
                    cfg["base_url"] = str(stored["base_url"]).strip().rstrip("/")
                if stored.get("active_model"):
                    cfg["active_model"] = str(stored["active_model"]).strip()
                if stored.get("temperature") is not None:
                    cfg["temperature"] = max(0.0, min(2.0, float(stored["temperature"])))
                if stored.get("num_ctx") is not None:
                    cfg["num_ctx"] = max(1024, min(65536, int(stored["num_ctx"])))
        except Exception:
            pass
    return cfg


def save_ai_config(updates: dict[str, Any]) -> dict[str, Any]:
    """Update and persist Local AI configuration to DATA_DIR / 'ai_config.json'."""
    cfg = load_ai_config()

    if "provider" in updates and updates["provider"] is not None:
        new_provider = _normalize_provider(updates["provider"])
        old_provider = cfg["provider"]
        cfg["provider"] = new_provider
        # Auto-adjust default base_url if user switched provider without explicitly changing old default URL
        if "base_url" not in updates or not updates.get("base_url"):
            if is_ollama_provider(new_provider) and not is_ollama_provider(old_provider):
                if "1234" in cfg["base_url"] or "8080" in cfg["base_url"]:
                    cfg["base_url"] = "http://127.0.0.1:11434"
            elif not is_ollama_provider(new_provider) and is_ollama_provider(old_provider):
                if "11434" in cfg["base_url"]:
                    cfg["base_url"] = "http://127.0.0.1:1234/v1"

    if "base_url" in updates and updates["base_url"]:
        cfg["base_url"] = str(updates["base_url"]).strip().rstrip("/")

    if "active_model" in updates and updates["active_model"]:
        cfg["active_model"] = str(updates["active_model"]).strip()

    if "temperature" in updates and updates["temperature"] is not None:
        try:
            cfg["temperature"] = round(max(0.0, min(2.0, float(updates["temperature"]))), 2)
        except (TypeError, ValueError):
            pass

    if "num_ctx" in updates and updates["num_ctx"] is not None:
        try:
            cfg["num_ctx"] = max(1024, min(65536, int(updates["num_ctx"])))
        except (TypeError, ValueError):
            pass

    cfg_path = get_config_path()
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def parse_llm_json(raw_text: str) -> dict[str, Any] | None:
    """Safely extract and parse a JSON object from raw Local LLM output."""
    if not raw_text:
        return None
    cleaned = str(raw_text).strip()
    # Strip optional <think>...</think> blocks produced by reasoning models
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL | re.IGNORECASE).strip()
    # Strip markdown code fences if present
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    # Fallback: locate outermost {...} block
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        snippet = cleaned[start : end + 1]
        try:
            parsed = json.loads(snippet)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return None
    return None


async def probe_local_server(config: dict[str, Any] | None = None) -> tuple[bool, list[str]]:
    """Check if the configured Local AI server is reachable and list installed models."""
    cfg = config or load_ai_config()
    provider = cfg["provider"]
    base_url = cfg["base_url"].rstrip("/")

    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            if is_ollama_provider(provider):
                resp = await client.get(f"{base_url}/api/tags")
                if resp.status_code == 200:
                    data = resp.json()
                    models_raw = data.get("models", []) if isinstance(data, dict) else []
                    models = [
                        str(item.get("name") or item.get("model"))
                        for item in models_raw
                        if isinstance(item, dict) and (item.get("name") or item.get("model"))
                    ]
                    return True, models
            else:
                v1_url = _resolve_openai_v1_url(base_url)
                resp = await client.get(f"{v1_url}/models")
                if resp.status_code == 200:
                    data = resp.json()
                    items = data.get("data", []) if isinstance(data, dict) else []
                    models = [
                        str(item.get("id"))
                        for item in items
                        if isinstance(item, dict) and item.get("id")
                    ]
                    return True, models
    except Exception:
        pass
    return False, []


async def get_ai_status() -> dict[str, Any]:
    """Build complete status & Hardware Advisor payload for GET /api/ai/status."""
    cfg = load_ai_config()
    connected, available_models = await probe_local_server(cfg)
    host_hardware = detect_host_hardware()
    recommended_models = get_recommended_models(host_hardware)

    return {
        "connected": connected,
        "provider": cfg["provider"],
        "base_url": cfg["base_url"],
        "active_model": cfg["active_model"],
        "available_models": available_models,
        "temperature": float(cfg["temperature"]),
        "num_ctx": int(cfg["num_ctx"]),
        "host_hardware": host_hardware,
        "recommended_models": recommended_models,
    }


async def pull_ollama_model(model: str) -> dict[str, Any]:
    """Trigger non-blocking check/pull via Ollama /api/pull or return exact CLI command if offline."""
    target_model = (model or "").strip() or DEFAULT_AI_CONFIG["active_model"]
    cfg = load_ai_config()
    base_url = cfg["base_url"].rstrip("/")
    cli_command = f"ollama pull {target_model}"

    if not is_ollama_provider(cfg["provider"]):
        return {
            "status": "manual_required",
            "ok": False,
            "success": False,
            "connected": False,
            "model": target_model,
            "command": cli_command,
            "terminal_command": cli_command,
            "message": (
                f"Active provider is '{cfg['provider']}' ({base_url}). "
                f"Load '{target_model}' in your server UI or switch provider to Ollama and run: {cli_command}"
            ),
        }

    connected, available = await probe_local_server(cfg)
    if connected and target_model in available:
        return {
            "status": "already_installed",
            "ok": True,
            "success": True,
            "connected": True,
            "model": target_model,
            "command": cli_command,
            "terminal_command": cli_command,
            "message": f"Model '{target_model}' is already installed and ready in Ollama.",
        }

    # Try Ollama /api/pull directly (fast response in cached/test cases; non-blocking fallback on slow download)
    try:
        timeout = httpx.Timeout(connect=2.5, read=4.0, write=2.5, pool=2.5)
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{base_url}/api/pull",
                json={"name": target_model, "model": target_model, "stream": False},
            )
            if resp.status_code == 200:
                body = resp.json() if resp.content else {}
                pull_status = str(body.get("status", "success")) if isinstance(body, dict) else "success"
                return {
                    "status": pull_status,
                    "ok": True,
                    "success": True,
                    "connected": True,
                    "model": target_model,
                    "command": cli_command,
                    "terminal_command": cli_command,
                    "message": f"Ollama pull completed with status '{pull_status}' for '{target_model}'.",
                }
            return {
                "status": "error",
                "ok": False,
                "success": False,
                "connected": connected,
                "model": target_model,
                "command": cli_command,
                "terminal_command": cli_command,
                "message": f"Ollama returned HTTP {resp.status_code}. You can pull manually via: {cli_command}",
            }
    except httpx.ReadTimeout:
        # Multi-GB download is actively streaming in Ollama daemon; return non-blocking confirmation
        return {
            "status": "pulling_in_background",
            "ok": True,
            "success": True,
            "connected": True,
            "model": target_model,
            "command": cli_command,
            "terminal_command": cli_command,
            "message": (
                f"Ollama started downloading '{target_model}' in the background. "
                f"Run `{cli_command}` in a terminal anytime to watch live download progress."
            ),
        }
    except Exception:
        return {
            "status": "offline",
            "ok": False,
            "success": False,
            "connected": False,
            "model": target_model,
            "command": cli_command,
            "terminal_command": cli_command,
            "message": (
                f"Ollama is offline at {base_url}. Start Ollama (`ollama serve`) and run: {cli_command}"
            ),
        }


async def generate_local_json(
    system_prompt: str,
    user_prompt: str,
    timeout_seconds: float = 75.0,
) -> tuple[dict[str, Any] | None, bool, str]:
    """Run a serialized JSON-mode chat completion against Ollama or OpenAI-compatible server.

    Returns (parsed_json_or_none, ai_used, model_used). Never raises on offline/malformed output.
    """
    cfg = load_ai_config()
    provider = cfg["provider"]
    base_url = cfg["base_url"].rstrip("/")
    requested_model = cfg["active_model"]

    async with _INFERENCE_LOCK:
        try:
            # Quick check for installed model resolution if /api/tags or /v1/models responds
            connected, available = await probe_local_server(cfg)
            model_to_use = requested_model
            if connected and available and requested_model not in available:
                # Prefer a prefix match if user wrote e.g. qwen2.5:14b, else first available local model
                prefix_matches = [m for m in available if m.startswith(requested_model.split(":")[0])]
                model_to_use = prefix_matches[0] if prefix_matches else available[0]

            timeout = httpx.Timeout(connect=2.5, read=timeout_seconds, write=10.0, pool=5.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                if is_ollama_provider(provider):
                    payload = {
                        "model": model_to_use,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "stream": False,
                        "format": "json",
                        "options": {
                            "temperature": float(cfg["temperature"]),
                            "num_ctx": int(cfg["num_ctx"]),
                        },
                    }
                    resp = await client.post(f"{base_url}/api/chat", json=payload)
                    if resp.status_code != 200:
                        return None, False, "deterministic-ats-fallback"
                    data = resp.json()
                    content = ""
                    if isinstance(data, dict):
                        msg = data.get("message")
                        if isinstance(msg, dict):
                            content = str(msg.get("content") or "")
                        elif data.get("response"):
                            content = str(data.get("response") or "")
                        actual_model = str(data.get("model") or model_to_use)
                    else:
                        actual_model = model_to_use
                    parsed = parse_llm_json(content)
                    if parsed is not None:
                        return parsed, True, actual_model
                else:
                    v1_url = _resolve_openai_v1_url(base_url)
                    payload = {
                        "model": model_to_use,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": float(cfg["temperature"]),
                        "max_tokens": 3500,
                        "response_format": {"type": "json_object"},
                    }
                    resp = await client.post(f"{v1_url}/chat/completions", json=payload)
                    if resp.status_code != 200:
                        return None, False, "deterministic-ats-fallback"
                    data = resp.json()
                    content = ""
                    actual_model = model_to_use
                    if isinstance(data, dict):
                        actual_model = str(data.get("model") or model_to_use)
                        choices = data.get("choices", [])
                        if isinstance(choices, list) and choices:
                            first_msg = choices[0].get("message", {})
                            if isinstance(first_msg, dict):
                                content = str(first_msg.get("content") or "")
                    parsed = parse_llm_json(content)
                    if parsed is not None:
                        return parsed, True, actual_model
        except Exception:
            pass

    return None, False, "deterministic-ats-fallback"


# ---------------------------------------------------------------------------
# Deterministic Regex / Section CV Profile Parser Fallback
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{2,4}[\s.-])\d{3}[\s.-]?\d{3,4}")
_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:linkedin\.com/in/[^\s|,;)]+|github\.com/[^\s|,;)]+|[a-zA-Z0-9.-]+\.(?:dev|io|ai|me|com|org|net)(?:/[^\s|,;)]*)?)",
    re.IGNORECASE,
)

_KNOWN_SKILLS: list[str] = [
    "Python", "TypeScript", "JavaScript", "Java", "Go", "Rust", "C++", "C#", "SQL", "Bash",
    "React", "Next.js", "Vue.js", "Angular", "Node.js", "FastAPI", "Django", "Flask", "Spring Boot",
    "Tailwind CSS", "HTML", "CSS", "GraphQL", "REST API", "gRPC", "Microservices",
    "PostgreSQL", "MySQL", "SQLite", "MongoDB", "Redis", "Elasticsearch", "Kafka", "Spark",
    "AWS", "GCP", "Azure", "Docker", "Kubernetes", "Terraform", "CI/CD", "GitHub Actions", "Linux", "Git",
    "PyTorch", "TensorFlow", "Scikit-learn", "Machine Learning", "Deep Learning", "NLP", "LLM",
    "RAG", "LangChain", "Ollama", "OpenAI API", "Computer Vision", "Data Science", "Pandas", "NumPy",
    "Airflow", "dbt", "Snowflake", "Databricks", "Tableau", "Power BI", "Looker",
    "Product Management", "Agile", "Scrum", "System Design", "Distributed Systems", "Cybersecurity",
    "Playwright", "Pytest", "Jest", "Cypress", "Figma", "UI/UX",
]

_SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "summary": (
        "summary", "professional summary", "executive summary", "profile", "about", "about me", "objective",
    ),
    "skills": (
        "skills", "technical skills", "core competencies", "core skills", "technologies", "tech stack",
    ),
    "experience": (
        "experience", "work experience", "professional experience", "employment", "employment history", "career history",
    ),
    "education": (
        "education", "academic background", "academics", "qualifications",
    ),
    "projects": (
        "projects", "key projects", "selected projects", "personal projects",
    ),
    "certifications": (
        "certifications", "certificates", "licenses", "licenses & certifications", "credentials",
    ),
    "languages": (
        "languages", "spoken languages",
    ),
}

_DATE_RANGE_RE = re.compile(
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{4})\s*(?:-|–|—|to)\s*"
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{4}|Present|Current|Now)",
    re.IGNORECASE,
)


def _match_section_heading(line: str) -> str | None:
    cleaned = re.sub(r"^[#*\-\s]+|[#*:\-\s]+$", "", line).strip().lower()
    if not cleaned or len(cleaned) > 45:
        return None
    for key, names in _SECTION_ALIASES.items():
        if cleaned in names:
            return key
    return None


def extract_profile_deterministic(raw_text: str) -> dict[str, Any]:
    """Deterministically parse raw CV text into structured UserProfile fields without needing an LLM."""
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return {
            "full_name": "",
            "email": "",
            "phone": "",
            "location": "",
            "headline": "",
            "summary": "",
            "linkedin_url": "",
            "github_url": "",
            "portfolio_url": "",
            "website_url": "",
            "target_titles": [],
            "target_fields": [],
            "skills_json": [],
            "experience_json": [],
            "education_json": [],
            "projects_json": [],
            "certifications_json": [],
            "languages_json": [],
        }

    email_m = _EMAIL_RE.search(text)
    email = email_m.group(0) if email_m else ""

    phone = ""
    for pm in _PHONE_RE.finditer(text[:1200]):
        cand = pm.group(0).strip()
        if re.fullmatch(r"(?:19|20)\d{2}[\s.-]+(?:19|20)\d{2}", cand):
            continue
        digits = re.sub(r"\D", "", cand)
        if 7 <= len(digits) <= 15:
            phone = cand
            break

    linkedin_url = ""
    github_url = ""
    portfolio_url = ""
    website_url = ""
    for raw_u in _URL_RE.findall(text):
        u = raw_u.rstrip(".,;)")
        if "@" in u:
            continue
        if not u.lower().startswith(("http://", "https://")):
            u = f"https://{u}"
        lu = u.lower()
        if "linkedin.com" in lu and not linkedin_url:
            linkedin_url = u
        elif "github.com" in lu and not github_url:
            github_url = u
        elif not portfolio_url:
            portfolio_url = u
        elif not website_url:
            website_url = u

    lines = text.split("\n")
    header_lines: list[str] = []
    sections: dict[str, list[str]] = {k: [] for k in _SECTION_ALIASES}
    current_section: str | None = None

    for line in lines:
        sec = _match_section_heading(line)
        if sec is not None:
            current_section = sec
            continue
        if current_section is None:
            header_lines.append(line)
        else:
            sections[current_section].append(line)

    full_name = ""
    headline = ""
    location = ""
    loc_re = re.compile(r"\b([A-Z][a-zA-Z .'-]+,\s*(?:[A-Z]{2}|[A-Z][a-zA-Z]+)|Remote)\b")

    for raw_hl in header_lines[:10]:
        hl = raw_hl.strip().strip("#*_").strip()
        if not hl:
            continue
        if hl.lower() in {"resume", "curriculum vitae", "cv"}:
            continue
        if not location:
            lm = loc_re.search(hl)
            if lm:
                location = lm.group(1).strip()
        if not full_name and "@" not in hl and "http" not in hl.lower():
            first_part = re.split(r"[|•·]", hl)[0].strip()
            if 1 <= len(first_part.split()) <= 5 and not any(c.isdigit() for c in first_part):
                full_name = first_part
                continue
        if full_name and not headline and "@" not in hl and "http" not in hl.lower():
            first_part = re.split(r"[|•·]", hl)[0].strip()
            if first_part and first_part != location and len(first_part) <= 90:
                headline = first_part

    summary = " ".join(ln.strip() for ln in sections["summary"] if ln.strip()).strip()

    # Skills: extract from skills section + known vocabulary match across full CV
    skills: list[str] = []
    seen_skills: set[str] = set()
    for ln in sections["skills"]:
        cleaned_ln = re.sub(r"^[A-Za-z &/]+:\s*", "", ln.strip().lstrip("-•*· "))
        for tok in re.split(r"[,|•·;/]", cleaned_ln):
            s = tok.strip().strip("*_")
            if 1 < len(s) <= 40 and s.lower() not in seen_skills:
                seen_skills.add(s.lower())
                skills.append(s)

    for kw in _KNOWN_SKILLS:
        pattern = r"(?<![A-Za-z0-9])" + re.escape(kw) + r"(?![A-Za-z0-9])"
        if re.search(pattern, text, flags=re.IGNORECASE) and kw.lower() not in seen_skills:
            seen_skills.add(kw.lower())
            skills.append(kw)

    # Experience blocks
    experience: list[dict[str, Any]] = []
    current_exp: dict[str, Any] | None = None
    for raw_ln in sections["experience"]:
        ln = raw_ln.strip()
        if not ln:
            continue
        is_bullet = bool(re.match(r"^[-•*·▪▸]\s+", ln))
        date_m = _DATE_RANGE_RE.search(ln)
        if not is_bullet and (date_m or "|" in ln or " at " in ln.lower() or " - " in ln or " — " in ln):
            if current_exp:
                experience.append(current_exp)
            start_date = date_m.group(1) if date_m else ""
            end_date = date_m.group(2) if date_m else ""
            header_wo_date = ln
            if date_m:
                header_wo_date = (ln[: date_m.start()] + " " + ln[date_m.end() :]).strip(" |,-–—()")
            header_wo_date = header_wo_date.strip("#*_ ")
            parts = [p.strip() for p in re.split(r"\s*(?:\||—|–|\bat\b|,)\s*", header_wo_date) if p.strip()]
            role_val = parts[0] if parts else "Professional Role"
            company_val = parts[1] if len(parts) >= 2 else "Organization"
            loc_val = parts[2] if len(parts) >= 3 else ""
            is_curr = end_date.lower() in {"present", "current", "now"}
            current_exp = {
                "role": role_val,
                "title": role_val,
                "company": company_val,
                "location": loc_val,
                "start_date": start_date,
                "end_date": end_date,
                "current": is_curr,
                "bullets": [],
            }
        elif is_bullet:
            bullet_clean = re.sub(r"^[-•*·▪▸]\s+", "", ln).strip()
            if current_exp is None:
                current_exp = {
                    "role": headline or "Experience",
                    "title": headline or "Experience",
                    "company": "",
                    "location": "",
                    "start_date": "",
                    "end_date": "",
                    "current": False,
                    "bullets": [],
                }
            if bullet_clean:
                current_exp["bullets"].append(bullet_clean)
        elif current_exp is not None:
            current_exp["bullets"].append(ln)

    if current_exp:
        experience.append(current_exp)

    # Education blocks
    education: list[dict[str, Any]] = []
    degree_re = re.compile(
        r"\b(B\.?S\.?|M\.?S\.?|B\.?A\.?|M\.?A\.?|Ph\.?D\.?|MBA|Bachelor|Master|Doctor|Associate|Diploma)\b",
        re.IGNORECASE,
    )
    for raw_ln in sections["education"]:
        ln = raw_ln.strip().lstrip("-•*· ").strip("#*_ ")
        if not ln:
            continue
        if degree_re.search(ln) or not education:
            year_m = re.findall(r"(?:19|20)\d{2}", ln)
            parts = [p.strip() for p in re.split(r"\s*(?:\||—|–|,)\s*", ln) if p.strip()]
            degree_part = next((p for p in parts if degree_re.search(p)), parts[0] if parts else ln)
            inst_part = next((p for p in parts if p != degree_part and not p.isdigit()), "")
            education.append(
                {
                    "institution": inst_part or "University",
                    "degree": degree_part,
                    "field_of_study": "",
                    "start_date": year_m[0] if len(year_m) >= 2 else "",
                    "end_date": year_m[-1] if year_m else "",
                    "gpa": "",
                    "highlights": "",
                }
            )

    # Projects blocks
    projects: list[dict[str, Any]] = []
    curr_proj: dict[str, Any] | None = None
    for raw_ln in sections["projects"]:
        ln = raw_ln.strip()
        if not ln:
            continue
        is_bullet = bool(re.match(r"^[-•*·▪▸]\s+", ln))
        if not is_bullet and len(ln) <= 95:
            if curr_proj:
                projects.append(curr_proj)
            clean_title = ln.strip("#*_ ")
            curr_proj = {
                "name": clean_title,
                "description": "",
                "tech_stack": "",
                "url": "",
                "highlights": [],
            }
        else:
            btxt = re.sub(r"^[-•*·▪▸]\s+", "", ln).strip()
            if curr_proj is None:
                curr_proj = {
                    "name": "Selected Project",
                    "description": btxt,
                    "tech_stack": "",
                    "url": "",
                    "highlights": [btxt] if btxt else [],
                }
            else:
                curr_proj["highlights"].append(btxt)
                curr_proj["description"] = " ".join(curr_proj["highlights"])
    if curr_proj:
        projects.append(curr_proj)

    certifications: list[dict[str, Any]] = []
    for raw_ln in sections["certifications"]:
        ln = raw_ln.strip().lstrip("-•*· ").strip()
        if ln:
            parts = [p.strip() for p in re.split(r"\s*(?:\||—|–|-|,)\s*", ln) if p.strip()]
            certifications.append(
                {
                    "name": parts[0],
                    "issuer": parts[1] if len(parts) >= 2 else "",
                    "date": parts[2] if len(parts) >= 3 else "",
                }
            )

    languages: list[dict[str, str]] = []
    for raw_ln in sections["languages"]:
        for tok in re.split(r"[,|•·;/]", raw_ln):
            cleaned_tok = tok.strip().lstrip("-•*· ").strip()
            if not cleaned_tok:
                continue
            m = re.match(r"^([A-Za-z]+)\s*(?:\(([^)]+)\)|[-:]\s*(.+))?$", cleaned_tok)
            if m:
                languages.append(
                    {
                        "language": m.group(1).strip(),
                        "proficiency": (m.group(2) or m.group(3) or "Proficient").strip(),
                    }
                )
            else:
                languages.append({"language": cleaned_tok, "proficiency": "Proficient"})

    if not headline and experience:
        headline = str(experience[0].get("role") or experience[0].get("title") or "")

    if not summary and (headline or skills):
        top_sk = ", ".join(skills[:6])
        summary = (
            f"{headline or 'Experienced professional'}"
            + (f" skilled in {top_sk}." if top_sk else ".")
        )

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
        "target_titles": [headline] if headline else [],
        "target_fields": ["Engineering"] if skills else [],
        "skills_json": skills[:35],
        "experience_json": experience[:12],
        "education_json": education[:6],
        "projects_json": projects[:8],
        "certifications_json": certifications[:10],
        "languages_json": languages[:8],
    }


def _normalize_extracted_profile(ai_data: dict[str, Any], fallback: dict[str, Any]) -> dict[str, Any]:
    """Merge Local AI JSON output onto deterministic baseline so fields always conform to schema."""
    merged = dict(fallback)
    str_keys = (
        "full_name", "email", "phone", "location", "headline", "summary",
        "linkedin_url", "github_url", "portfolio_url", "website_url",
    )
    for k in str_keys:
        val = ai_data.get(k)
        if isinstance(val, str) and val.strip():
            merged[k] = val.strip()

    raw_skills = ai_data.get("skills_json") or ai_data.get("skills")
    if isinstance(raw_skills, list) and raw_skills:
        merged["skills_json"] = [str(s).strip() for s in raw_skills if str(s).strip()]

    raw_titles = ai_data.get("target_titles")
    if isinstance(raw_titles, list) and raw_titles:
        merged["target_titles"] = [str(t).strip() for t in raw_titles if str(t).strip()]
    elif merged.get("headline") and not merged.get("target_titles"):
        merged["target_titles"] = [merged["headline"]]

    raw_fields = ai_data.get("target_fields")
    if isinstance(raw_fields, list) and raw_fields:
        merged["target_fields"] = [str(f).strip() for f in raw_fields if str(f).strip()]

    raw_exp = ai_data.get("experience_json") or ai_data.get("experience")
    if isinstance(raw_exp, list) and raw_exp:
        norm_exp: list[dict[str, Any]] = []
        for item in raw_exp:
            if not isinstance(item, dict):
                continue
            role_val = str(item.get("role") or item.get("title") or "").strip()
            comp_val = str(item.get("company") or "").strip()
            raw_bullets = item.get("bullets") or item.get("highlights") or item.get("description") or []
            if isinstance(raw_bullets, str):
                bullets = [ln.strip(" -•*") for ln in raw_bullets.split("\n") if ln.strip(" -•*")]
            elif isinstance(raw_bullets, list):
                bullets = [str(b).strip() for b in raw_bullets if str(b).strip()]
            else:
                bullets = []
            norm_exp.append(
                {
                    "role": role_val,
                    "title": role_val,
                    "company": comp_val,
                    "location": str(item.get("location") or "").strip(),
                    "start_date": str(item.get("start_date") or "").strip(),
                    "end_date": str(item.get("end_date") or "").strip(),
                    "current": bool(item.get("current", False)),
                    "bullets": bullets,
                }
            )
        if norm_exp:
            merged["experience_json"] = norm_exp

    raw_edu = ai_data.get("education_json") or ai_data.get("education")
    if isinstance(raw_edu, list) and raw_edu:
        norm_edu: list[dict[str, Any]] = []
        for item in raw_edu:
            if not isinstance(item, dict):
                continue
            norm_edu.append(
                {
                    "institution": str(item.get("institution") or item.get("school") or "").strip(),
                    "degree": str(item.get("degree") or "").strip(),
                    "field_of_study": str(item.get("field_of_study") or item.get("field") or "").strip(),
                    "start_date": str(item.get("start_date") or "").strip(),
                    "end_date": str(item.get("end_date") or item.get("graduation_date") or "").strip(),
                    "gpa": str(item.get("gpa") or "").strip(),
                    "highlights": str(item.get("highlights") or "").strip(),
                }
            )
        if norm_edu:
            merged["education_json"] = norm_edu

    raw_proj = ai_data.get("projects_json") or ai_data.get("projects")
    if isinstance(raw_proj, list) and raw_proj:
        norm_proj: list[dict[str, Any]] = []
        for item in raw_proj:
            if not isinstance(item, dict):
                continue
            tech = item.get("tech_stack") or item.get("technologies") or ""
            if isinstance(tech, list):
                tech = ", ".join(str(t) for t in tech if t)
            hl = item.get("highlights") or []
            if isinstance(hl, str):
                hl = [hl]
            norm_proj.append(
                {
                    "name": str(item.get("name") or "Project").strip(),
                    "description": str(item.get("description") or "").strip(),
                    "tech_stack": str(tech).strip(),
                    "url": str(item.get("url") or "").strip(),
                    "highlights": [str(h).strip() for h in hl if str(h).strip()],
                }
            )
        if norm_proj:
            merged["projects_json"] = norm_proj

    raw_certs = ai_data.get("certifications_json") or ai_data.get("certifications")
    if isinstance(raw_certs, list) and raw_certs:
        norm_certs: list[dict[str, Any]] = []
        for item in raw_certs:
            if isinstance(item, dict):
                norm_certs.append(
                    {
                        "name": str(item.get("name") or "").strip(),
                        "issuer": str(item.get("issuer") or "").strip(),
                        "date": str(item.get("date") or "").strip(),
                    }
                )
            elif isinstance(item, str) and item.strip():
                norm_certs.append({"name": item.strip(), "issuer": "", "date": ""})
        if norm_certs:
            merged["certifications_json"] = norm_certs

    raw_langs = ai_data.get("languages_json") or ai_data.get("languages")
    if isinstance(raw_langs, list) and raw_langs:
        norm_langs: list[dict[str, str]] = []
        for item in raw_langs:
            if isinstance(item, dict) and item.get("language"):
                norm_langs.append(
                    {
                        "language": str(item.get("language")).strip(),
                        "proficiency": str(item.get("proficiency") or "Proficient").strip(),
                    }
                )
            elif isinstance(item, str) and item.strip():
                norm_langs.append({"language": item.strip(), "proficiency": "Proficient"})
        if norm_langs:
            merged["languages_json"] = norm_langs

    return merged


async def extract_profile_from_text(raw_text: str) -> dict[str, Any]:
    """Parse raw CV text into structured UserProfile fields via Local AI JSON mode with deterministic fallback."""
    deterministic = extract_profile_deterministic(raw_text)
    if not raw_text or not raw_text.strip():
        return {
            **deterministic,
            "parsed_profile": deterministic,
            "ai_used": False,
            "model_used": "deterministic-ats-fallback",
        }

    system_prompt = (
        "You are an expert technical recruiter and ATS resume parser. "
        "Extract ONLY factual candidate details present in the CV text. NEVER invent employers, dates, or degrees. "
        "Respond strictly with a valid JSON object containing these keys: "
        "full_name, email, phone, location, headline, summary, linkedin_url, github_url, portfolio_url, website_url, "
        "target_titles (array of strings), target_fields (array of strings), skills_json (array of strings), "
        "experience_json (array of {role, company, location, start_date, end_date, current, bullets}), "
        "education_json (array of {institution, degree, field_of_study, start_date, end_date, gpa, highlights}), "
        "projects_json (array of {name, description, tech_stack, url, highlights}), "
        "certifications_json (array of {name, issuer, date}), "
        "languages_json (array of {language, proficiency})."
    )
    user_prompt = f"Parse the following candidate CV text into structured JSON:\n\n{raw_text[:18000]}"

    ai_json, ai_used, model_used = await generate_local_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        timeout_seconds=45.0,
    )

    if ai_used and isinstance(ai_json, dict):
        profile_data = _normalize_extracted_profile(ai_json, deterministic)
    else:
        profile_data = deterministic
        ai_used = False
        model_used = "deterministic-ats-fallback"

    return {
        **profile_data,
        "parsed_profile": profile_data,
        "ai_used": ai_used,
        "model_used": model_used,
    }


extract_profile = extract_profile_from_text
