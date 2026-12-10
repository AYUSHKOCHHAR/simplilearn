import io, re
from collections import Counter

_URL_RE = re.compile(r"https?://\S+")
_PAGE_COUNTER_RE = re.compile(r"^\s*\d+\s*/\s*\d+\s*$", re.M)
_PAGE_NUM_RE = re.compile(
    r"^(?:[-–—\[\(]\s*)?(?:page\s*)?\d{1,4}(?:\s*(?:/|of)\s*\d{1,4})?(?:\s*[-–—\]\)])?$",
    re.I,
)
_BROWSER_NOISE_RE = re.compile(
    r"(?:could not connect to the recaptcha service|"
    r"please check your internet connection and reload|"
    r"to get a recaptcha challenge|"
    r"^\s*about:blank\s*$)",
    re.I,
)
_CODE_LINE_RE = re.compile(
    r"(?:^\s*(?:import|from\s+\S+\s+import|def|class|return|for|while|if|elif|else:|try:|except|with|!pip|%matplotlib)\b"
    r"|(?:cv2|plt|np|pd|tf|torch)\.\w+"
    r"|[{}\[\]]"
    r"|[A-Za-z_]\w*\s*=\s*[^=]"
    r"|[A-Za-z_]\w*\([^)]*\))"
)
_CODE_SYMBOLS = set("{}[]()=+-*/<>!|&:;.,_#@%\\")


def is_code_block(text: str) -> bool:
    """Return True when a part looks predominantly like source code rather than prose."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return False
    code_lines = sum(1 for ln in lines if _CODE_LINE_RE.search(ln))
    letters = sum(1 for ch in text if ch.isalpha())
    symbols = sum(1 for ch in text if ch in _CODE_SYMBOLS)
    sym_ratio = symbols / max(letters, 1)

    if len(lines) >= 2 and (code_lines / len(lines)) >= 0.4:
        return True
    if code_lines >= 2 and sym_ratio >= 0.35:
        return True
    if sym_ratio >= 0.45 and letters >= 20:
        return True
    return False


def _strip_repeated_headers_footers(pages: list[str]) -> list[str]:
    if len(pages) < 2:
        return pages
    page_line_counts: Counter[str] = Counter()
    for page in pages:
        non_empty = [re.sub(r"\s+", " ", ln).strip() for ln in page.splitlines() if ln.strip()]
        edge_lines = set(non_empty[:2] + non_empty[-2:])
        for ln in edge_lines:
            if len(ln) <= 120:
                page_line_counts[ln] += 1
    threshold = 2 if len(pages) <= 3 else max(3, len(pages) // 2)
    repeated = {ln for ln, count in page_line_counts.items() if count >= threshold}
    if not repeated:
        return pages
    cleaned_pages = []
    for page in pages:
        kept = [
            ln for ln in page.splitlines()
            if re.sub(r"\s+", " ", ln).strip() not in repeated
        ]
        cleaned_pages.append("\n".join(kept))
    return cleaned_pages


_STRUCT_HEADING_RE = re.compile(r"^(?:\d+(?:\.\d+)*[.):\-]\s+\S.+|#{1,4}\s+\S.+)$")
_SENT_END_RE = re.compile(r"[.!?:।][\"'\)\]]*$")
_FORMULA_MATH_RE = re.compile(r"(?:[+\-*/^_∑Σ∏√∫≤≥≠≈×÷±]|_[A-Za-z0-9]|\^\d|\([^)]*[/+\-*^][^)]*\))")


def _paren_balance(s: str) -> int:
    return s.count("(") - s.count(")")


def _is_formula_candidate(ln: str) -> bool:
    return len(ln) <= 260 and " = " in ln and (bool(_FORMULA_MATH_RE.search(ln)) or _paren_balance(ln) > 0)


def _rejoin_formula_lines(lines: list[str]) -> list[str]:
    """Join broken formula lines (with ' = ' and math symbols) with up to 3 following lines until parens balance."""
    normed = [re.sub(r"[ \t]+", " ", raw).strip() for raw in lines]
    out: list[str] = []
    i = 0
    while i < len(normed):
        ln = normed[i]
        if not ln:
            out.append("")
            i += 1
            continue
        if _is_formula_candidate(ln) and _paren_balance(ln) > 0:
            steps = 0
            j = i + 1
            while _paren_balance(ln) > 0 and steps < 3 and j < len(normed):
                if not normed[j]:
                    j += 1
                    continue
                nxt = normed[j]
                if (_STRUCT_HEADING_RE.match(nxt) and " = " not in nxt) or re.match(r"^Summary\s*:", nxt, re.I):
                    break
                ln = f"{ln} {nxt}"
                steps += 1
                i = j
                j += 1
        out.append(ln)
        i += 1
    return out


def _join_pages(pages: list[str]) -> str:
    """Join pages with a space if the previous page didn't finish a sentence, else paragraph break."""
    out = ""
    for raw in pages:
        p = str(raw or "").strip()
        if not p:
            continue
        if not out:
            out = p
            continue
        first_ln = p.splitlines()[0].strip()
        next_starts_block = (
            (_STRUCT_HEADING_RE.match(first_ln) and " = " not in first_ln)
            or bool(re.match(r"^Summary\s*:", first_ln, re.I))
        )
        sep = "\n\n" if (_SENT_END_RE.search(out) or next_starts_block) else " "
        out = f"{out}{sep}{p}"
    return out


def _rejoin_superscript_lines(lines: list[str]) -> list[str]:
    """Rejoin lone digit line (2-9) following a line ending with ')' as superscript ^digit."""
    merged: list[str] = []
    for raw_ln in lines:
        ln = re.sub(r"[ \t]+", " ", raw_ln).strip()
        if not ln:
            merged.append("")
            continue
        if re.match(r"^[2-9]$", ln):
            prev_idx = len(merged) - 1
            blanks = 0
            while prev_idx >= 0 and merged[prev_idx] == "":
                blanks += 1
                prev_idx -= 1
            if (
                prev_idx >= 0
                and re.search(r"\)\s*$", merged[prev_idx])
                and (blanks == 0 or (blanks <= 1 and re.search(r"[=+\-*/^_∑Σ∏]", merged[prev_idx])))
            ):
                while len(merged) - 1 > prev_idx:
                    merged.pop()
                merged[prev_idx] = f"{merged[prev_idx].rstrip()}^{ln}"
                continue
        merged.append(ln)
    return merged


def clean_text(text: str, *, pages: list[str] | None = None) -> str:
    """Remove URLs, page numbers/counters, repeated headers/footers, browser noise, and duplicates."""
    if pages is not None:
        pages = _strip_repeated_headers_footers(pages)
        text = _join_pages(pages)

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _URL_RE.sub("", text)
    text = _PAGE_COUNTER_RE.sub("", text)

    pre_lines = _rejoin_superscript_lines(_rejoin_formula_lines(text.split("\n")))
    seen_lines: set[str] = set()
    out_lines: list[str] = []

    for line in pre_lines:
        if not line:
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            continue
        if _PAGE_NUM_RE.match(line) or _BROWSER_NOISE_RE.search(line):
            continue
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line:
            continue
        is_formula = _is_formula_candidate(line)
        is_heading = bool(not is_formula and _STRUCT_HEADING_RE.match(line) and len(line) <= 120)
        is_summary = bool(re.match(r"^Summary\s*:", line, re.I))
        if len(line) > 35 and not is_heading and not is_summary and not is_formula:
            if line in seen_lines:
                continue
            seen_lines.add(line)
        if (is_heading or is_summary or is_formula) and out_lines and out_lines[-1] != "":
            out_lines.append("")
        out_lines.append(line)
        if is_heading or is_formula:
            out_lines.append("")

    joined = "\n".join(out_lines).strip()
    seen_paras: set[str] = set()
    paras: list[str] = []
    for p in re.split(r"\n\s*\n", joined):
        p = p.strip()
        if not p or (len(p) > 40 and p in seen_paras):
            continue
        seen_paras.add(p)
        paras.append(p)
    return "\n\n".join(paras)


def _split_long_sentence(sentence: str, max_chars: int) -> list[str]:
    """Fallback split at whitespace only when a single unpunctuated block exceeds max_chars."""
    words = sentence.split()
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for w in words:
        add_len = len(w) + (1 if cur else 0)
        if cur and cur_len + add_len > max_chars:
            chunks.append(" ".join(cur))
            cur = [w]
            cur_len = len(w)
        else:
            cur.append(w)
            cur_len += add_len
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def split_text(text: str, max_chars: int = 3000, overlap: int = 0) -> list[str]:
    """Split text on paragraph boundaries first, then sentence boundaries, never mid-sentence."""
    text = text.strip()
    if not text:
        return []

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    units: list[tuple[str, str]] = []
    for p in paragraphs:
        if len(p) <= max_chars:
            units.append((p, "\n\n"))
        else:
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", p) if s.strip()]
            first_in_para = True
            for s in sentences:
                if len(s) <= max_chars:
                    units.append((s, "\n\n" if first_in_para else " "))
                    first_in_para = False
                else:
                    for piece in _split_long_sentence(s, max_chars):
                        units.append((piece, "\n\n" if first_in_para else " "))
                        first_in_para = False

    parts: list[str] = []
    cur = ""
    for unit, sep in units:
        if not cur:
            cur = unit
        elif len(cur) + len(sep) + len(unit) <= max_chars:
            cur = f"{cur}{sep}{unit}"
        else:
            parts.append(cur)
            if overlap > 0:
                tail = cur[-overlap:].lstrip()
                cur = f"{tail}{sep}{unit}" if len(tail) + len(sep) + len(unit) <= max_chars else unit
            else:
                cur = unit
    if cur:
        parts.append(cur)
    return parts


def _raw_pages(filename: str, data: bytes) -> list[str]:
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "pdf":
        from pypdf import PdfReader
        return [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages]
    if ext == "docx":
        import docx
        return ["\n\n".join(p.text.strip() for p in docx.Document(io.BytesIO(data)).paragraphs if p.text.strip())]
    if ext == "pptx":
        from pptx import Presentation
        slides = []
        for s in Presentation(io.BytesIO(data)).slides:
            slide_text = "\n\n".join(sh.text_frame.text.strip() for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip())
            if slide_text.strip():
                slides.append(slide_text)
        return slides
    return [data.decode("utf-8", errors="ignore")]


def pdf_to_parts(data: bytes, max_chars: int = 3000) -> list[str]:
    """Extract PDF page by page, clean noise, and split into parts."""
    return extract_parts("document.pdf", data, max_chars=max_chars)


def extract_parts(filename: str, data: bytes, max_chars: int = 3000) -> list[str]:
    """Extract PDF/DOCX/PPTX/TXT, clean text, and split into ~max_chars parts."""
    pages = _raw_pages(filename, data)
    cleaned = clean_text("", pages=pages)
    if not cleaned.strip():
        ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else "file"
        if ext == "pdf":
            raise ValueError("No text could be extracted from this PDF (it may be a scanned/image-only PDF).")
        raise ValueError("No readable text could be extracted from this file.")
    return split_text(cleaned, max_chars=max_chars, overlap=0)


def extract(filename: str, data: bytes) -> str:
    pages = _raw_pages(filename, data)
    return clean_text("", pages=pages)


def chunk(text: str, size: int = 700, overlap: int = 100) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    out, i = [], 0
    while i < len(text):
        out.append(text[i:i + size]); i += size - overlap
    return out
