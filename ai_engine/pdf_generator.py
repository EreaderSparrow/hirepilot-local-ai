"""Unicode-safe, ATS-parseable PDF renderer for tailored CVs and Letters of Introduction.

Uses fpdf2 with standard selectable core fonts (Helvetica) for 100% ATS text-layer
extractability while normalizing typographic Unicode characters so accents, smart quotes,
em-dashes, bullets, arrows, or unexpected non-Latin glyphs never crash Latin-1 encoding.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path


_UNICODE_REPLACEMENTS: dict[str, str] = {
    "\u2018": "'",   # left single smart quote
    "\u2019": "'",   # right single smart quote
    "\u201a": "'",   # single low-9 quote
    "\u201b": "'",   # single high-reversed-9 quote
    "\u2032": "'",   # prime
    "\u201c": '"',   # left double smart quote
    "\u201d": '"',   # right double smart quote
    "\u201e": '"',   # double low-9 quote
    "\u00ab": '"',   # left guillemet
    "\u00bb": '"',   # right guillemet
    "\u2033": '"',   # double prime
    "\u2013": "-",   # en dash
    "\u2014": "--",  # em dash
    "\u2015": "--",  # horizontal bar
    "\u2212": "-",   # minus sign
    "\u2010": "-",   # hyphen
    "\u2011": "-",   # non-breaking hyphen
    "\u2022": "-",   # bullet
    "\u25cf": "-",   # black circle
    "\u25aa": "-",   # black small square
    "\u25e6": "-",   # white bullet
    "\u2023": "-",   # triangular bullet
    "\u25b8": "-",   # small right triangle
    "\u25ba": "-",   # right pointer
    "\u2026": "...", # horizontal ellipsis
    "\u2192": "->",  # rightwards arrow
    "\u21d2": "=>",  # rightwards double arrow
    "\u2190": "<-",  # leftwards arrow
    "\u2265": ">=",  # greater-than or equal
    "\u2264": "<=",  # less-than or equal
    "\u2260": "!=",  # not equal
    "\u00d7": "x",   # multiplication sign
    "\u20ac": "EUR ",# Euro sign
    "\u2122": "(TM)",# Trademark
    "\u00a0": " ",   # non-breaking space
    "\u202f": " ",   # narrow no-break space
    "\u2009": " ",   # thin space
    "\u2007": " ",   # figure space
    "\u200b": "",    # zero-width space
    "\u200c": "",    # zero-width non-joiner
    "\u200d": "",    # zero-width joiner
    "\ufeff": "",    # BOM
}


def _break_overlong_tokens(text: str, max_token_len: int = 72) -> str:
    """Insert spaces inside extreme unbroken tokens (e.g. 150-char URLs) so multi_cell never overflows."""
    if not text:
        return ""
    parts: list[str] = []
    for token in text.split(" "):
        if len(token) <= max_token_len:
            parts.append(token)
        else:
            chunks = [token[i : i + max_token_len] for i in range(0, len(token), max_token_len)]
            parts.append(" ".join(chunks))
    return " ".join(parts)


def sanitize_for_pdf(text: str) -> str:
    """Normalize arbitrary Unicode text into safe ISO-8859-1 (Latin-1) printable characters.

    Preserves accented Western European letters (e.g. é, ü, ñ, ç, ö, å) supported by
    Helvetica in Latin-1 while transliterating extended Latin/non-Latin characters via NFKD
    and stripping C0/C1 control ranges (0x00-0x1F except newline/tab, and 0x7F-0x9F).
    """
    if not text:
        return ""

    working = str(text).replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    for src, dst in _UNICODE_REPLACEMENTS.items():
        if src in working:
            working = working.replace(src, dst)

    out_chars: list[str] = []
    for ch in working:
        code = ord(ch)
        if ch == "\n":
            out_chars.append(ch)
        elif 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF:
            out_chars.append(ch)
        elif code < 0x20 or (0x7F <= code <= 0x9F):
            # Skip unprintable C0/C1 control codes that crash or corrupt Latin-1 fonts
            continue
        else:
            # Decompose extended characters (e.g. č -> c, ł -> l, ş -> s) and keep Latin-1 base
            decomposed = unicodedata.normalize("NFKD", ch)
            ascii_approx = "".join(
                c for c in decomposed if (0x20 <= ord(c) <= 0x7E) or (0xA0 <= ord(c) <= 0xFF)
            )
            if ascii_approx:
                out_chars.append(ascii_approx)

    cleaned = "".join(out_chars)
    cleaned_lines = [_break_overlong_tokens(line) for line in cleaned.split("\n")]
    return "\n".join(cleaned_lines)


def _strip_inline_markdown(line: str) -> str:
    """Strip inline Markdown markers (**bold**, *italic*, `code`, [label](url)) cleanly."""
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", line)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    # Only strip single *italic* when bounded by non-space characters
    s = re.sub(r"(?<!\*)\*([^\s*][^*]*?)\*(?!\*)", r"\1", s)
    return s.strip()


def render_cv_pdf(
    cv_markdown: str,
    output_path: Path | str,
    candidate_name: str = "",
) -> Path:
    """Render tailored CV Markdown into a clean, single/multi-page ATS-parseable PDF."""
    from fpdf import FPDF

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    pdf = FPDF(orientation="P", unit="mm", format="Letter")
    pdf.set_margins(left=15.0, top=14.0, right=15.0)
    pdf.set_auto_page_break(auto=True, margin=14.0)
    pdf.add_page()

    usable_width = pdf.w - pdf.l_margin - pdf.r_margin
    safe_text = sanitize_for_pdf(cv_markdown or "")
    lines = safe_text.split("\n")

    has_top_h1 = any(line.strip().startswith("# ") for line in lines[:5])
    if not has_top_h1 and candidate_name.strip():
        pdf.set_font("Helvetica", "B", 17)
        pdf.set_text_color(15, 23, 42)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(usable_width, 7.5, sanitize_for_pdf(candidate_name.strip()))
        pdf.ln(1.0)

    rendered_h1 = not has_top_h1

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            pdf.ln(1.8)
            continue

        # Horizontal rule
        if re.match(r"^[-*_]{3,}$", stripped):
            y = pdf.get_y() + 1.0
            pdf.set_draw_color(203, 213, 225)
            pdf.set_line_width(0.25)
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.ln(2.5)
            continue

        # H1: Candidate Name
        if stripped.startswith("# "):
            heading = _strip_inline_markdown(stripped[2:])
            pdf.set_font("Helvetica", "B", 17)
            pdf.set_text_color(15, 23, 42)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(usable_width, 7.5, heading)
            rendered_h1 = True
            pdf.ln(0.8)
            continue

        # H2: Major CV Section
        if stripped.startswith("## "):
            section_title = _strip_inline_markdown(stripped[3:]).upper()
            if pdf.get_y() > (pdf.h - 28.0):
                pdf.add_page()
            else:
                pdf.ln(2.2)
            pdf.set_font("Helvetica", "B", 10.5)
            pdf.set_text_color(30, 58, 138)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(usable_width, 5.5, section_title)
            y = pdf.get_y() + 0.4
            pdf.set_draw_color(148, 163, 184)
            pdf.set_line_width(0.3)
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.ln(2.0)
            continue

        # H3 / H4: Role, Company, Project, or Degree Header
        if stripped.startswith("### ") or stripped.startswith("#### "):
            prefix_len = 4 if stripped.startswith("### ") else 5
            sub_heading = _strip_inline_markdown(stripped[prefix_len:])
            if pdf.get_y() > (pdf.h - 22.0):
                pdf.add_page()
            else:
                pdf.ln(1.0)
            pdf.set_font("Helvetica", "B", 10.0)
            pdf.set_text_color(15, 23, 42)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(usable_width, 5.0, sub_heading)
            pdf.ln(0.4)
            continue

        # Bullet list item
        bullet_match = re.match(r"^[-*+]\s+(.*)$", stripped)
        if bullet_match:
            bullet_body = bullet_match.group(1).strip()
            indent = 4.0
            bullet_width = usable_width - indent

            # Bold lead-in pattern: **Category:** items...
            lead_match = re.match(r"^\*\*([^*:]{1,45}:?)\*\*\s*(.*)$", bullet_body)
            pdf.set_text_color(30, 41, 59)
            pdf.set_font("Helvetica", "", 9.5)
            pdf.set_x(pdf.l_margin)
            pdf.cell(indent, 4.7, "-")

            if lead_match and lead_match.group(2):
                lead_label = sanitize_for_pdf(lead_match.group(1).strip())
                if not lead_label.endswith(":"):
                    lead_label += ":"
                rest_text = _strip_inline_markdown(lead_match.group(2))
                combined = f"{lead_label} {rest_text}"
                pdf.set_x(pdf.l_margin + indent)
                pdf.multi_cell(bullet_width, 4.7, combined)
            else:
                clean_bullet = _strip_inline_markdown(bullet_body)
                pdf.set_x(pdf.l_margin + indent)
                pdf.multi_cell(bullet_width, 4.7, clean_bullet)
            pdf.ln(0.4)
            continue

        # Bold standalone line (e.g. **Senior Engineer | Acme Corp | 2021 - Present**)
        if stripped.startswith("**") and stripped.endswith("**") and len(stripped) > 4:
            bold_line = _strip_inline_markdown(stripped)
            pdf.set_font("Helvetica", "B", 9.8)
            pdf.set_text_color(15, 23, 42)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(usable_width, 4.9, bold_line)
            continue

        # Contact bar right below H1
        clean_para = _strip_inline_markdown(stripped)
        if rendered_h1 and ("@" in clean_para or "|" in clean_para) and pdf.get_y() < 36.0:
            pdf.set_font("Helvetica", "", 9.0)
            pdf.set_text_color(71, 85, 105)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(usable_width, 4.5, clean_para)
            pdf.ln(0.8)
            continue

        # Standard paragraph (with optional **Lead:** handling)
        pdf.set_font("Helvetica", "", 9.5)
        pdf.set_text_color(30, 41, 59)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(usable_width, 4.8, clean_para)
        pdf.ln(0.5)

    pdf.output(str(target))
    return target


def render_intro_letter_pdf(
    letter_text: str,
    output_path: Path | str,
    candidate_name: str = "",
    contact_line: str = "",
    company: str = "",
    job_title: str = "",
) -> Path:
    """Render a tailored Letter of Introduction / Cover Letter into an executive ATS PDF."""
    from fpdf import FPDF

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    pdf = FPDF(orientation="P", unit="mm", format="Letter")
    pdf.set_margins(left=18.0, top=18.0, right=18.0)
    pdf.set_auto_page_break(auto=True, margin=18.0)
    pdf.add_page()

    usable_width = pdf.w - pdf.l_margin - pdf.r_margin
    safe_body = sanitize_for_pdf(letter_text or "").strip()

    safe_name = sanitize_for_pdf(candidate_name).strip()
    safe_contact = sanitize_for_pdf(contact_line).strip()
    safe_company = sanitize_for_pdf(company).strip()
    safe_title = sanitize_for_pdf(job_title).strip()

    # Letterhead block
    if safe_name:
        pdf.set_font("Helvetica", "B", 16)
        pdf.set_text_color(15, 23, 42)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(usable_width, 7.0, safe_name)

    if safe_contact:
        pdf.set_font("Helvetica", "", 9.0)
        pdf.set_text_color(71, 85, 105)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(usable_width, 4.5, safe_contact)

    if safe_name or safe_contact:
        y = pdf.get_y() + 2.0
        pdf.set_draw_color(148, 163, 184)
        pdf.set_line_width(0.35)
        pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
        pdf.ln(5.5)

    # Date & subject line if not already embedded at top of letter_text
    lower_head = safe_body[:220].lower()
    today_str = datetime.now(timezone.utc).strftime("%B %d, %Y")
    if not any(month.lower() in lower_head for month in (
        "january", "february", "march", "april", "may", "june",
        "july", "august", "september", "october", "november", "december",
    )):
        pdf.set_font("Helvetica", "", 9.5)
        pdf.set_text_color(71, 85, 105)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(usable_width, 5.0, today_str)
        pdf.ln(2.5)

    if (safe_title or safe_company) and "re:" not in lower_head and "subject:" not in lower_head:
        subject_parts = ["Re: Letter of Introduction"]
        if safe_title:
            subject_parts.append(f"-- {safe_title}")
        if safe_company:
            subject_parts.append(f"at {safe_company}")
        pdf.set_font("Helvetica", "B", 10.0)
        pdf.set_text_color(30, 58, 138)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(usable_width, 5.2, " ".join(subject_parts))
        pdf.ln(3.0)

    # Body paragraphs
    paragraphs = re.split(r"\n\s*\n", safe_body)
    for para in paragraphs:
        lines = [line.strip() for line in para.split("\n") if line.strip()]
        if not lines:
            continue

        # Bullet block inside letter
        if all(re.match(r"^[-*+]\s+", ln) for ln in lines):
            pdf.set_font("Helvetica", "", 10.0)
            pdf.set_text_color(30, 41, 59)
            for ln in lines:
                body = _strip_inline_markdown(re.sub(r"^[-*+]\s+", "", ln))
                pdf.set_x(pdf.l_margin)
                pdf.cell(4.5, 5.2, "-")
                pdf.set_x(pdf.l_margin + 4.5)
                pdf.multi_cell(usable_width - 4.5, 5.2, body)
                pdf.ln(0.8)
            pdf.ln(2.0)
            continue

        # Preserve short multi-line blocks (salutation, sign-off) vs prose paragraphs
        if len(lines) <= 3 and all(len(ln) < 68 for ln in lines):
            pdf.set_font("Helvetica", "", 10.0)
            pdf.set_text_color(30, 41, 59)
            for ln in lines:
                pdf.set_x(pdf.l_margin)
                pdf.multi_cell(usable_width, 5.2, _strip_inline_markdown(ln))
            pdf.ln(2.5)
        else:
            merged = " ".join(_strip_inline_markdown(ln) for ln in lines)
            pdf.set_font("Helvetica", "", 10.0)
            pdf.set_text_color(30, 41, 59)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(usable_width, 5.3, merged)
            pdf.ln(3.2)

    pdf.output(str(target))
    return target
