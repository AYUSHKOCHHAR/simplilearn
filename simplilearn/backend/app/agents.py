"""Agents with strict token budgeting (MAX_INPUT_TOKENS=2000, max_tokens=300 for Sage answers)."""
import difflib, hashlib, json, re
from concurrent.futures import ThreadPoolExecutor
from . import config as C, granite, prompts as P, rag, services

SIMILARITY_THRESHOLD = 0.9
MAX_INPUT_TOKENS = 2000
_SUMMARY_CACHE: dict[str, str] = {}
_ANSWER_CACHE: dict[str, dict] = {}
_LESSON_CACHE: dict[str, dict] = {}
_CONCEPT_CACHE: dict[str, dict] = {}
_PRACTICE_CACHE: dict[str, dict] = {}
_SWAPS_CACHE: dict[str, list[dict]] = {}
_QUIZ_CACHE: dict[str, dict] = {}
_TRANSLATE_CACHE: dict[str, str] = {}
_BROAD_Q_RE = re.compile(
    r"\b(?:what is this (?:doc|document|file|notes?|passage|text)? ?about|summar(?:y|ize|ise)|overview|main (?:idea|topic)|gist|tl;?dr)\b",
    re.I,
)

def analyzer(text: str) -> dict:
    # Cap input to stay within MAX_INPUT_TOKENS for analyzer
    sample = text[:MAX_INPUT_TOKENS * 3]
    return granite.chat_json(P.ANALYZER_SYSTEM, sample, "analyze", {"text": sample}, max_tokens=500)

_HEADING_RE = re.compile(
    r"^\s*(?:(?:\d+(?:\.\d+)*)[.):\-]|#{1,4}|(?:chapter|section|unit|part)\s+\d+[:.)\-]?)\s+(.+?)\s*$",
    re.I | re.M,
)
_VAGUE_CONCEPTS = {
    "data", "task", "tasks", "branch", "branches", "system", "systems",
    "programming", "computer system", "computer systems",
    "concept", "concepts", "topic", "topics", "basics", "overview", "introduction",
}

def extract_headings(text: str) -> list[str]:
    """Extract numbered or titled section headings as a map skeleton."""
    seen: set[str] = set()
    headings: list[str] = []
    for m in _HEADING_RE.finditer(text or ""):
        raw = re.sub(r"\s+", " ", m.group(0).strip())
        title = re.sub(r"\s+", " ", m.group(1).strip()).strip(" .:-")
        if 4 <= len(title) <= 80 and len(title.split()) <= 10:
            low = title.lower()
            if low not in seen:
                seen.add(low)
                headings.append(raw)
    return headings[:16]

def _parse_json_object(raw: str) -> dict | None:
    decoder = json.JSONDecoder()
    idx = 0
    while True:
        start = raw.find("{", idx)
        if start == -1:
            return None
        try:
            obj, _ = decoder.raw_decode(raw[start:])
            if isinstance(obj, dict) and obj:
                return obj
        except json.JSONDecodeError:
            pass
        idx = start + 1

def _chat_json_retry(system: str, prompt: str, task: str, ctx: dict, max_tokens: int = 550) -> dict:
    """Parse JSON from Granite with try/except JSONDecodeError and one retry on failure."""
    last_err: Exception | None = None
    for attempt in range(2):
        user_msg = prompt if attempt == 0 else (
            prompt + "\n\nIMPORTANT: Your previous response was not valid JSON. Return ONLY valid JSON matching {\"nodes\":[{\"id\":\"c1\",\"label\":\"...\",\"prereq\":[]}]} with double quotes."
        )
        raw = granite.chat(system, user_msg, task, ctx, max_tokens=max_tokens, temperature=0.2)
        try:
            parsed = _parse_json_object(raw)
            if parsed is not None:
                return parsed
            last_err = json.JSONDecodeError("No JSON object found", raw, 0)
        except json.JSONDecodeError as e:
            last_err = e
    if last_err:
        raise RuntimeError(f"Model returned invalid JSON for {task}: {last_err}") from last_err
    return {}

_LABEL_STOP = {"and", "or", "of", "the", "in", "on", "to", "for", "a", "an", "with", "vs", "via"}

def _label_in_source(label: str, src_lower: str, src_words: set[str]) -> bool:
    """Validate that a concept label's meaningful words appear in the source text."""
    if not src_lower:
        return True
    low = label.lower().strip()
    if low in src_lower:
        return True
    tokens = [t for t in re.findall(r"[a-z0-9]+", low) if len(t) >= 2 and t not in _LABEL_STOP]
    if not tokens:
        return False
    return all(
        tok in src_words
        or (tok + "s") in src_words
        or (len(tok) > 3 and tok.rstrip("s") in src_words)
        for tok in tokens
    )

def _nodes_from_headings(headings: list[str]) -> list[dict]:
    """Fallback map builder directly from extracted section headings."""
    parts: list[str] = []
    seen: set[str] = set()
    for raw in headings:
        title = re.sub(
            r"^\s*(?:\d+(?:\.\d+)*[.):\-]|#{1,4}|(?:chapter|section|unit|part)\s+\d+[:.)\-]?)\s+",
            "",
            raw,
            flags=re.I,
        ).strip(" .:-")
        candidates = (
            [s.strip() for s in re.split(r"\s+and\s+", title, flags=re.I) if s.strip()]
            if len(title.split()) > 3 and re.search(r"\s+and\s+", title, re.I)
            else [title]
        )
        for cand in candidates:
            lbl = re.sub(r"\s+", " ", cand).strip()
            if len(lbl) >= 4 and lbl.lower() not in _VAGUE_CONCEPTS and lbl.lower() not in seen:
                seen.add(lbl.lower())
                parts.append(lbl)
    return [
        {"id": f"c{i + 1}", "label": lbl, "prereq": [] if i == 0 else [f"c{i}"]}
        for i, lbl in enumerate(parts[:8])
    ]

def _clean_concept_nodes(raw_nodes: list[dict], source_text: str = "") -> list[dict]:
    """Drop vague, <4-char, or off-source labels, normalize parent/prereq links, and preserve 6-8 ordered nodes."""
    src_lower = (source_text or "").lower()
    src_words = set(re.findall(r"[a-z0-9]+", src_lower))
    parent_map: dict[str, list[str]] = {}
    for n in raw_nodes:
        if not isinstance(n, dict) or not n.get("id"):
            continue
        raw_pre = n.get("prereq")
        if raw_pre is None and n.get("parent"):
            raw_pre = [n["parent"]] if isinstance(n["parent"], str) else n["parent"]
        parent_map[str(n["id"])] = [str(p) for p in (raw_pre or []) if p and str(p) != str(n["id"])]

    kept_ids: set[str] = set()
    candidates: list[dict] = []
    seen_labels: set[str] = set()
    for n in raw_nodes:
        if not isinstance(n, dict):
            continue
        label = re.sub(r"\s+", " ", str(n.get("label", "")).strip())
        if len(label) < 4 or label.lower() in _VAGUE_CONCEPTS:
            continue
        if source_text and not _label_in_source(label, src_lower, src_words):
            continue
        if label.lower() in seen_labels:
            continue
        seen_labels.add(label.lower())
        nid = str(n.get("id") or f"c{len(candidates) + 1}")
        kept_ids.add(nid)
        candidates.append({"id": nid, "label": label, "prereq": parent_map.get(nid, [])})

    def resolve_prereqs(pre_list: list[str], seen: set[str] | None = None) -> list[str]:
        out: list[str] = []
        visited = seen or set()
        for pid in pre_list:
            if pid in visited:
                continue
            if pid in kept_ids:
                if pid not in out:
                    out.append(pid)
            elif pid in parent_map:
                for anc in resolve_prereqs(parent_map[pid], visited | {pid}):
                    if anc not in out:
                        out.append(anc)
        return out

    cleaned: list[dict] = []
    for idx, n in enumerate(candidates[:8]):
        pre = [p for p in resolve_prereqs(n["prereq"]) if p != n["id"]]
        if idx == 0:
            pre = []
        elif not pre:
            pre = [candidates[idx - 1]["id"]]
        cleaned.append({"id": n["id"], "label": n["label"], "prereq": pre[:1]})
    return cleaned

def concept_map(text: str, level: str = "beginner") -> dict:
    h_level = hashlib.sha256(f"{level}|{text}".encode("utf-8")).hexdigest()
    if h_level in _CONCEPT_CACHE:
        return _CONCEPT_CACHE[h_level]
    if level == "beginner":
        h_legacy = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if h_legacy in _CONCEPT_CACHE:
            return _CONCEPT_CACHE[h_legacy]

    src_lower = (text or "").lower()
    src_words = set(re.findall(r"[a-z0-9]+", src_lower))
    headings = extract_headings(text)
    heading_block = ("REQUIRED SECTION SKELETON (every section must be represented):\n" + "\n".join(headings) + "\n\n") if headings else ""
    chunks = rag.chunk_words(text, target_words=700) or [text]

    if len(chunks) > 1:
        merged_concepts: list[str] = []
        seen_c: set[str] = set()
        chunk_sys = (
            "Return ONLY valid JSON: {\"concepts\":[\"...\"]}. "
            "Extract 3-5 specific terms (max 3 words each) explicitly written in this section. "
            "NEVER add outside topics or generic words like Data, Task, Branch, System, Programming, or Computer System."
        )
        for ch in chunks:
            try:
                sub = _chat_json_retry(chunk_sys, f"TEXT:\n{ch}", "concepts", {"text": ch, "level": level}, max_tokens=220)
                items = sub.get("concepts") if isinstance(sub.get("concepts"), list) else [
                    n.get("label", "") for n in (sub.get("nodes") or []) if isinstance(n, dict)
                ]
            except Exception:
                items = []
            for item in items:
                lbl = re.sub(r"\s+", " ", str(item or "").strip())
                if len(lbl) >= 4 and lbl.lower() not in _VAGUE_CONCEPTS and _label_in_source(lbl, src_lower, src_words) and lbl.lower() not in seen_c:
                    seen_c.add(lbl.lower())
                    merged_concepts.append(lbl)
        synthesis_src = (
            f"Target level: {level}.\n"
            f"{heading_block}"
            + ("CONCEPTS EXTRACTED ACROSS ALL SECTIONS:\n- " + "\n- ".join(merged_concepts) + "\n\n" if merged_concepts else "")
            + "NOTES OVERVIEW:\n" + "\n\n".join(c[:1200] for c in chunks)
        )
        res = _chat_json_retry(P.CONCEPTS_SYSTEM, synthesis_src, "concepts", {"text": text, "level": level}, max_tokens=550)
    else:
        prompt = f"Target level: {level}.\n{heading_block}NOTES:\n{chunks[0]}"
        res = _chat_json_retry(P.CONCEPTS_SYSTEM, prompt, "concepts", {"text": chunks[0], "level": level}, max_tokens=550)

    nodes = _clean_concept_nodes(res.get("nodes") or [], source_text=text)
    if len(nodes) < 5 and not C.mock():
        retry_src = (
            f"Target level: {level}.\n{heading_block}"
            + (f"NOTES:\n{chunks[0]}" if len(chunks) == 1 else "NOTES OVERVIEW:\n" + "\n\n".join(c[:1200] for c in chunks))
        )
        res2 = _chat_json_retry(P.CONCEPTS_SYSTEM, retry_src, "concepts", {"text": text, "level": level}, max_tokens=550)
        nodes2 = _clean_concept_nodes(res2.get("nodes") or [], source_text=text)
        if len(nodes2) > len(nodes):
            nodes = nodes2

    if len(nodes) < 5 and headings:
        heading_nodes = _nodes_from_headings(headings)
        if len(heading_nodes) > len(nodes):
            nodes = heading_nodes

    out = {"nodes": nodes}
    _CONCEPT_CACHE[h_level] = out
    return out

_LEARN_HEADING_RE = re.compile(
    r"^\s*(?:(?:\d+(?:\.\d+)*)[.):\-]\s+(.+?)|(#{1,4})\s+(.+?))\s*$"
)
_SWAPS_MARKER_RE = re.compile(r"(?:^|\n)\s*SWAPS(?:_JSON)?\s*:|\bSWAPS_JSON\s*:|\bSWAPS\s*:")
_SWAP_ARROW_RE = re.compile(r"\s*(?:=>|->|→)\s*")
_MATH_SYM_RE = re.compile(r"(?:[+\-*/^_∑Σ∏√∫≤≥≠≈×÷±]|_[A-Za-z0-9]|\^\d|\([^)]*[/+\-*^][^)]*\))")
_PLACEHOLDER_LINE_RE = re.compile(r"\[\[F(\d+)\]\]")
_PUNCT_STRIP_RE = re.compile(r"[.,!?;:\"'`~()\[\]{}<>/\\|@#$%^&*_+=—–\-।॥]+")
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_SUMMARY_PREFIX_RE = re.compile(r"^\s*(?:\*\*|__)?(?:Summary|Recap|Overview|सारांश)(?:\*\*|__)?\s*[:\-–—]\s*", re.I)


def _normalize_digits(text: str) -> str:
    s = (text or "").translate(_DEVANAGARI_DIGITS)
    return re.sub(r"(?<=\d),(?=\d)", "", s)


def _paren_balance(s: str) -> int:
    return s.count("(") - s.count(")")


def is_formula_line(line: str) -> bool:
    """Detect lines containing ' = ' and mathematical symbols/operators (or unbalanced paren)."""
    ln = re.sub(r"\s+", " ", (line or "").strip())
    if not ln or len(ln) > 260 or " = " not in ln:
        return False
    return bool(_MATH_SYM_RE.search(ln)) or _paren_balance(ln) > 0


def mask_formulas(text: str) -> tuple[str, list[str]]:
    """Join wrapped formula lines (up to 3 lines until parens balance) and replace with [[F0]], [[F1]]..."""
    raw_lines = [ln.strip() for ln in (text or "").replace("\r\n", "\n").split("\n")]
    joined_lines: list[str] = []
    i = 0
    while i < len(raw_lines):
        ln = raw_lines[i]
        if not ln:
            joined_lines.append("")
            i += 1
            continue
        if is_formula_line(ln) and _paren_balance(ln) > 0:
            steps = 0
            j = i + 1
            while _paren_balance(ln) > 0 and steps < 3 and j < len(raw_lines):
                if not raw_lines[j]:
                    j += 1
                    continue
                nxt = raw_lines[j]
                if (_LEARN_HEADING_RE.match(nxt) and " = " not in nxt) or re.match(r"^Summary\s*:", nxt, re.I):
                    break
                ln = f"{ln} {nxt}"
                steps += 1
                i = j
                j += 1
        joined_lines.append(ln)
        i += 1

    # Also rejoin stray lone digit 2-9 after ')' if present
    merged: list[str] = []
    for ln in joined_lines:
        if ln and re.match(r"^[2-9]$", ln):
            prev_idx = len(merged) - 1
            while prev_idx >= 0 and merged[prev_idx] == "":
                prev_idx -= 1
            if prev_idx >= 0 and merged[prev_idx].rstrip().endswith(")"):
                while len(merged) - 1 > prev_idx:
                    merged.pop()
                merged[prev_idx] = f"{merged[prev_idx].rstrip()}^{ln}"
                continue
        merged.append(ln)

    formulas: list[str] = []
    out_lines: list[str] = []
    for ln in merged:
        if not ln:
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            continue
        if is_formula_line(ln):
            idx = len(formulas)
            formulas.append(ln)
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            out_lines.append(f"[[F{idx}]]")
            out_lines.append("")
        else:
            out_lines.append(ln)
    return "\n".join(out_lines).strip(), formulas


def _expected_placeholders(text: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for m in _PLACEHOLDER_LINE_RE.finditer(text or ""):
        ph = f"[[F{m.group(1)}]]"
        if ph not in seen:
            seen.add(ph)
            out.append(ph)
    return out


def _strip_model_formulas_and_summaries(text: str) -> str:
    """Remove any formula-looking lines invented by the model (without [[Fk]]) and leading Summary: labels."""
    kept: list[str] = []
    for raw_ln in (text or "").replace("\r\n", "\n").split("\n"):
        ln = raw_ln.strip()
        if not ln:
            if kept and kept[-1] != "":
                kept.append("")
            continue
        if "[[" not in ln and "=" in ln and "=>" not in ln:
            if re.search(r"(?<![<>!=])=(?![>=])", ln) and re.search(r"[()\[\]{}+\-*/^_∑Σ∏]", ln):
                continue
        ln = _SUMMARY_PREFIX_RE.sub("", ln).strip()
        if not ln or re.fullmatch(r"(?:\*\*|__)?(?:Summary|Recap|Overview|सारांश)(?:\*\*|__)?:?", ln, re.I):
            continue
        kept.append(ln)
    return "\n".join(kept).strip()


def _enforce_section_placeholders(text: str, expected: list[str]) -> str:
    """Keep each expected [[Fk]] exactly once (keep first, append missing); drop hallucinated ones."""
    allowed = set(expected)
    seen: set[str] = set()

    def _keep_or_drop(m: re.Match) -> str:
        ph = f"[[F{m.group(1)}]]"
        if ph not in allowed or ph in seen:
            return ""
        seen.add(ph)
        return f"\n\n{ph}\n\n"

    cleaned = re.sub(r"\s*\[\[F(\d+)\]\]\.?\s*", _keep_or_drop, text or "")
    for ph in expected:
        if ph not in seen:
            cleaned = f"{cleaned.rstrip()}\n\n{ph}" if cleaned.strip() else ph
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _dedup_section_paragraphs(text: str) -> str:
    """Strip leading Summary: labels and drop paragraphs with >75% word overlap with an earlier paragraph in same section."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    out: list[str] = []
    seen_words: list[set[str]] = []
    for p in paras:
        if re.fullmatch(r"\[\[F\d+\]\]", p):
            out.append(p)
            continue
        p = _SUMMARY_PREFIX_RE.sub("", p).strip()
        if not p:
            continue
        words = set(re.findall(r"[\w\u0900-\u097f]+", p.lower()))
        if len(words) >= 4 and any(len(words & prev) / len(words) > 0.75 for prev in seen_words):
            continue
        out.append(p)
        if words:
            seen_words.append(words)
    return "\n\n".join(out)


def _postprocess_section(output: str, expected_phs: list[str]) -> str:
    cleaned = _strip_model_formulas_and_summaries(output)
    enforced = _enforce_section_placeholders(cleaned, expected_phs)
    return _dedup_section_paragraphs(enforced)


def first_non_empty_line(text: str, fallback: str = "") -> str:
    """Return first non-empty line only if it looks like a short title; otherwise fall back to name/short snippet."""
    first = ""
    for ln in (text or "").replace("\r\n", "\n").split("\n"):
        s = ln.strip()
        if s:
            first = s
            break
    if not first:
        return fallback
    looks_like_title = (
        len(first) <= 90
        and len(first.split()) <= 12
        and not first.endswith((".", "!", "?", "।"))
        and not is_formula_line(first)
    )
    if looks_like_title:
        return first
    if fallback and fallback != "pasted-text":
        return fallback
    words = first.split()
    return (" ".join(words[:7]) + "…") if len(words) > 7 else first


def ensure_formula_blank_lines(text: str, extra_formulas: list[str] | None = None) -> str:
    """Ensure every formula line is followed (and preceded) by a blank line."""
    extra_set = {re.sub(r"\s+", " ", (f or "").strip()) for f in (extra_formulas or []) if f}
    out_lines: list[str] = []
    for raw_ln in (text or "").replace("\r\n", "\n").split("\n"):
        ln = raw_ln.strip()
        if not ln:
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            continue
        is_f = is_formula_line(ln) or re.sub(r"\s+", " ", ln) in extra_set
        if is_f and out_lines and out_lines[-1] != "":
            out_lines.append("")
        out_lines.append(ln)
        if is_f:
            out_lines.append("")
    return "\n".join(out_lines).strip()


def restore_formulas(text: str, formulas: list[str]) -> str:
    """Restore [[F0]], [[F1]]... placeholders cleanly as blank-line-separated formula blocks."""
    if not text:
        return ""
    if not formulas:
        return ensure_formula_blank_lines(text)

    def _repl(m: re.Match) -> str:
        idx = int(m.group(1))
        if 0 <= idx < len(formulas):
            return f"\n\n{formulas[idx]}\n\n"
        return m.group(0)

    restored = re.sub(r"\s*\[\[F(\d+)\]\]\s*\.?\s*", _repl, text)
    return ensure_formula_blank_lines(restored, extra_formulas=formulas)


def _norm_loose(text: str) -> str:
    """Lowercase, strip punctuation (preserving Hindi/Unicode chars), collapse whitespace."""
    low = (text or "").lower()
    cleaned = _PUNCT_STRIP_RE.sub(" ", low)
    return re.sub(r"\s+", " ", cleaned).strip()


def _stem_word(w: str) -> str:
    """Simple ASCII stemmer stripping trailing ing/ed/es/s when stem stays >= 2 chars."""
    if not re.match(r"^[a-z]{4,}$", w):
        return w
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 2:
            return w[: -len(suf)]
    return w


def _stem_loose(text: str) -> str:
    norm = _norm_loose(text)
    if not norm:
        return ""
    return " ".join(_stem_word(w) for w in norm.split())


def _loose_contains(haystack: str, needle: str) -> bool:
    """Match loosely across punctuation/case differences and simple English inflection."""
    h_norm = _norm_loose(haystack)
    n_norm = _norm_loose(needle)
    if not h_norm or not n_norm:
        return False
    if f" {n_norm} " in f" {h_norm} " or n_norm in h_norm:
        return True
    h_stem = _stem_loose(haystack)
    n_stem = _stem_loose(needle)
    return bool(n_stem) and (f" {n_stem} " in f" {h_stem} " or n_stem in h_stem)


def validate_swaps(items: list, lesson_text: str, source_text: str, max_items: int = 10) -> list[dict]:
    """Loosely validate swaps: <=3 words each side, simple != original, grounded in lesson & source, no duplicates, max 10."""
    if not (lesson_text or "").strip() or not (source_text or "").strip() or not isinstance(items, list):
        return []
    swaps: list[dict] = []
    seen: set[str] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        s_w = re.sub(r"\s+", " ", str(it.get("simple", "")).strip()).strip("\"'`.,;:")
        o_w = re.sub(r"\s+", " ", str(it.get("original", "")).strip()).strip("\"'`.,;:")
        s_norm = _norm_loose(s_w)
        o_norm = _norm_loose(o_w)
        if not s_norm or not o_norm or s_norm == o_norm or _stem_loose(s_w) == _stem_loose(o_w):
            continue
        if len(s_norm.split()) > 3 or len(o_norm.split()) > 3:
            continue
        if s_norm in seen:
            continue
        if _loose_contains(lesson_text, s_w) and _loose_contains(source_text, o_w):
            seen.add(s_norm)
            swaps.append({"simple": s_w, "original": o_w})
            if len(swaps) >= max_items:
                break
    return swaps


def _parse_swaps_block(after: str) -> list[dict]:
    """Parse SWAPS: lines ('easy => orig', '->', '→') and legacy SWAPS_JSON (including partial/truncated)."""
    items: list[dict] = []
    if not after:
        return items
    if "[" in after or "{" in after:
        try:
            arr_match = re.search(r"\[.*\]", after, re.S)
            parsed = json.loads(arr_match.group(0) if arr_match else after)
            if isinstance(parsed, list):
                items.extend(it for it in parsed if isinstance(it, dict))
        except Exception:
            for obj_m in re.finditer(r"\{[^{}]*\}", after):
                try:
                    obj = json.loads(obj_m.group(0))
                    if isinstance(obj, dict):
                        items.append(obj)
                except Exception:
                    pass
    for raw_ln in after.splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith(("{", "}", "[", "]")):
            continue
        ln = re.sub(r"^(?:[-*•]+|\d+[.)])\s*", "", ln).strip()
        if not _SWAP_ARROW_RE.search(ln):
            continue
        parts = _SWAP_ARROW_RE.split(ln, maxsplit=1)
        if len(parts) == 2:
            left = parts[0].strip().strip("\"'`")
            right = parts[1].strip().strip("\"'`")
            if left and right:
                items.append({"simple": left, "original": right})
    return items


def _split_swaps_footer(raw: str, lesson_source_for_check: str) -> tuple[str, list[dict], int]:
    """Always strip from SWAPS/SWAPS_JSON onwards; parse line-by-line or JSON safely. Returns (body, valid, raw_count)."""
    text = raw or ""
    m = _SWAPS_MARKER_RE.search(text)
    if not m:
        return text.strip(), [], 0
    body = text[:m.start()].strip()
    after = text[m.end():].strip()
    raw_items = _parse_swaps_block(after)
    valid = validate_swaps(raw_items, body, lesson_source_for_check, max_items=10)
    return body, valid, len(raw_items)

def _text_to_sections(text: str, default_heading: str = "") -> list[dict]:
    """Parse numbered or markdown headings & blank-line paragraphs into [{heading, paragraphs}]."""
    raw_sections: list[dict] = []
    cur_heading = default_heading
    cur_lines: list[str] = []
    for raw_ln in (text or "").replace("\r\n", "\n").split("\n"):
        ln = raw_ln.strip()
        m = _LEARN_HEADING_RE.match(ln)
        if m and len(ln) <= 100 and len(ln.split()) <= 12:
            body = "\n".join(cur_lines).strip()
            if cur_heading or body:
                raw_sections.append({"heading": cur_heading, "body": body})
            cur_heading = (m.group(1) or m.group(3) or ln).strip(" .:-")
            if m.group(1):
                cur_heading = ln
            cur_lines = []
        else:
            cur_lines.append(raw_ln)
    tail_body = "\n".join(cur_lines).strip()
    if cur_heading or tail_body:
        raw_sections.append({"heading": cur_heading, "body": tail_body})

    sections = []
    for s in raw_sections:
        paras = [p.strip() for p in re.split(r"\n\s*\n", s["body"]) if p.strip()]
        if s["heading"] or paras:
            sections.append({"heading": s["heading"], "paragraphs": paras})
    return sections

def split_learn_sections(text: str, max_sections: int = 8) -> list[dict]:
    """Split text into heading sections if 3+ headings exist, else ~1000-char paragraph chunks (max 8)."""
    clean = (text or "").replace("\r\n", "\n").strip()
    if not clean:
        return []
    parsed: list[dict] = []
    cur_heading = ""
    cur_lines: list[str] = []
    for raw_ln in clean.split("\n"):
        ln = raw_ln.strip()
        m = _LEARN_HEADING_RE.match(ln)
        if m and len(ln) <= 100 and len(ln.split()) <= 12:
            body = "\n".join(cur_lines).strip()
            if cur_heading or body:
                parsed.append({"heading": cur_heading, "body": body})
            cur_heading = (m.group(3) or ln).strip()
            cur_lines = []
        else:
            cur_lines.append(raw_ln)
    tail = "\n".join(cur_lines).strip()
    if cur_heading or tail:
        parsed.append({"heading": cur_heading, "body": tail})

    headed = [s for s in parsed if s["heading"]]
    if len(headed) >= 2:
        non_empty = [s for s in parsed if s["body"] or s["heading"]]
        deduped: list[dict] = []
        seen_headings: dict[str, int] = {}
        for item in non_empty:
            h_key = re.sub(r"\s+", " ", item["heading"].strip().lower())
            if h_key and h_key in seen_headings:
                idx = seen_headings[h_key]
                prev_b = deduped[idx]["body"].strip()
                cur_b = item["body"].strip()
                if cur_b and cur_b != prev_b:
                    deduped[idx]["body"] = f"{prev_b}\n\n{cur_b}".strip() if prev_b else cur_b
            else:
                if h_key:
                    seen_headings[h_key] = len(deduped)
                deduped.append(dict(item))
        if len(deduped) > max_sections:
            head_part = deduped[: max_sections - 1]
            tail_items = deduped[max_sections - 1 :]
            merged_body = "\n\n".join(
                (f"{it['heading']}\n{it['body']}".strip() if it["heading"] else it["body"])
                for it in tail_items if it["body"] or it["heading"]
            )
            head_part.append({"heading": tail_items[0]["heading"], "body": merged_body})
            return head_part
        return deduped

    # Fallback: ~1000-char paragraph chunks (max 8)
    paras = [p.strip() for p in re.split(r"\n\s*\n", clean) if p.strip()]
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for p in paras:
        if len(p) > 1000 and not cur:
            for s in re.split(r"(?<=[.!?])\s+", p):
                if cur and cur_len + len(s) + 1 > 1000:
                    chunks.append(" ".join(cur))
                    cur = [s]
                    cur_len = len(s)
                else:
                    cur.append(s)
                    cur_len += len(s) + 1
            if cur:
                chunks.append(" ".join(cur))
                cur = []
                cur_len = 0
        elif cur and cur_len + len(p) + 2 > 1000:
            chunks.append("\n\n".join(cur))
            cur = [p]
            cur_len = len(p)
        else:
            cur.append(p)
            cur_len += len(p) + 2
    if cur:
        chunks.append("\n\n".join(cur))

    if len(chunks) > max_sections:
        chunks = chunks[: max_sections - 1] + ["\n\n".join(chunks[max_sections - 1 :])]
    return [{"heading": "", "body": c} for c in chunks if c.strip()]

def translate_texts(texts: list[str], lang: str) -> list[str]:
    """Translate short UI strings/headings with caching so repeated language switches cost 0 tokens."""
    if lang == "en" or not texts:
        return list(texts)
    out: list[str | None] = [None] * len(texts)
    missing_idx: list[int] = []
    missing_vals: list[str] = []
    for i, t in enumerate(texts):
        s = str(t or "")
        if not s.strip():
            out[i] = s
            continue
        ckey = f"{lang}|{s}"
        if ckey in _TRANSLATE_CACHE:
            out[i] = _TRANSLATE_CACHE[ckey]
        else:
            missing_idx.append(i)
            missing_vals.append(s)

    if missing_vals:
        translated = list(missing_vals)
        if C.env("TRANSLATOR_APIKEY"):
            translated = [services.translate(v, lang) for v in missing_vals]
        elif not C.mock():
            target_name = "Hindi (हिन्दी, Devanagari script)" if lang == "hi" else lang
            sys_p = f"Translate each item in the JSON array accurately into {target_name}. Return ONLY valid JSON: {{\"translations\":[...]}} matching input order and length."
            try:
                res = _chat_json_retry(sys_p, json.dumps(missing_vals, ensure_ascii=False), "generic", {}, max_tokens=1400)
                cand = res.get("translations")
                if isinstance(cand, list) and len(cand) == len(missing_vals):
                    translated = [str(x or orig) for x, orig in zip(cand, missing_vals)]
            except Exception:
                pass
        for idx, src_s, tr_s in zip(missing_idx, missing_vals, translated):
            _TRANSLATE_CACHE[f"{lang}|{src_s}"] = tr_s
            out[idx] = tr_s
    return [x if x is not None else "" for x in out]

def generate_lesson(title: str, text: str, level: str = "beginner", lang: str = "en") -> dict:
    """Ask Granite to write a short structured lesson on a search topic for Learn & Practice."""
    if level not in P.LEVEL_STYLE:
        raise ValueError(f"Invalid level: {level}")
    norm_title = (title or "").strip()
    norm_text = (text or "").strip()
    ckey = hashlib.sha256(f"lesson|{P.PROMPT_VERSION}|{norm_title}|{norm_text}|{level}|{lang}".encode("utf-8")).hexdigest()
    if ckey in _LESSON_CACHE:
        cached = dict(_LESSON_CACHE[ckey])
        cached["cached"] = True
        cached["tokens_used"] = 0
        return cached

    extra = ""
    if lang == "hi":
        extra = "Write the ENTIRE lesson in Hindi (हिन्दी, Devanagari script). Include headings and blank lines between paragraphs."
    elif lang == "hinglish":
        extra = "Write the lesson in Hinglish (Hindi written in Roman script mixed with English technical words)."

    masked_src, formulas = mask_formulas(norm_text)
    prompt = P.lesson_prompt(norm_title or "this topic", masked_src, level, extra=extra)
    raw = granite.chat(
        P.SAGE_SYSTEM,
        prompt,
        "simplify",
        {"text": masked_src or norm_title, "level": level},
        max_tokens=1800,
        temperature=0.35,
        stop_sequences=["\nCONTEXT:"],
    )
    lesson_body, inline_swaps, raw_swap_count = _split_swaps_footer(raw, norm_text or norm_title)
    lesson_body = _postprocess_section(lesson_body, _expected_placeholders(masked_src))
    lesson = restore_formulas(lesson_body, formulas)
    swaps = validate_swaps(inline_swaps, lesson, norm_text or norm_title, max_items=10)
    if not swaps:
        swaps = extract_swaps(norm_text or norm_title, lesson)
    sections = _text_to_sections(lesson)
    verdict = verifier(norm_text, lesson, formulas=formulas) if norm_text else {"faithful": True, "issues": [], "check_formulas": False}
    tokens_used = 0 if C.mock() else (granite.est_tokens(P.SAGE_SYSTEM + prompt) + granite.est_tokens(raw))
    res = {
        "original": norm_text or norm_title,
        "simplified": lesson,
        "lesson": lesson,
        "sections": sections,
        "formulas": formulas,
        "swaps": swaps,
        "raw_swaps_count": raw_swap_count,
        "level": level,
        "verifier": verdict,
        "cached": False,
        "tokens_used": tokens_used,
    }
    _LESSON_CACHE[ckey] = dict(res)
    return res

def _proportional_tokens(text: str) -> int:
    return max(1800, min(2200, len(text) // 2 + 500))

def simplifier_with_swaps(text: str, level: str, lang: str = "en", source_for_swaps: str | None = None) -> tuple[str, str | None, list[dict], int]:
    if level not in P.LEVEL_STYLE:
        raise ValueError(f"Invalid level: {level}")
    extra = ""
    if lang == "hi":
        extra = (
            "Write the ENTIRE rewritten output in Hindi (हिन्दी, Devanagari script). "
            "Keep every fact, number and idea accurate in natural Hindi."
        )
    elif lang == "hinglish":
        extra = "Write the output in Hinglish (Hindi written in Roman script mixed with English technical words)."
    max_tok = _proportional_tokens(text)
    swap_src = source_for_swaps if source_for_swaps is not None else text
    expected_phs = _expected_placeholders(text)

    prompt = P.simplify_prompt(level, text, extra=extra, include_swaps=True)
    raw = granite.chat(
        P.SAGE_SYSTEM,
        prompt,
        "simplify",
        {"text": text, "level": level},
        max_tokens=max_tok,
        temperature=0.3,
        stop_sequences=["\nTEXT:"],
    )
    out, swaps, raw_count = _split_swaps_footer(raw, swap_src)
    out = _postprocess_section(out, expected_phs)

    src_len = max(len(text.strip()), 1)
    out_len = len(out.strip())
    ratio = difflib.SequenceMatcher(None, text.strip(), out.strip()).ratio()
    too_long = src_len >= 40 and out_len > src_len * 1.30
    too_short = src_len >= 40 and out_len < src_len * 0.60

    if ratio > SIMILARITY_THRESHOLD or too_long or too_short:
        if too_long:
            reason = "Your last answer was too long. Rewrite concisely at roughly the same length as TEXT without repeating ideas or adding recaps."
        elif too_short:
            reason = "Your last answer was too short and missed facts. Cover all ideas from TEXT clearly at a similar length."
        else:
            reason = "Your last answer was too close to the original. Rewrite it completely differently."
        retry_extra = f"{extra} {reason}".strip()
        retry_prompt = P.simplify_prompt(level, text, extra=retry_extra, include_swaps=True)
        raw = granite.chat(
            P.SAGE_SYSTEM,
            retry_prompt,
            "simplify",
            {"text": text, "level": level},
            max_tokens=max_tok,
            temperature=0.35,
            stop_sequences=["\nTEXT:"],
        )
        out, swaps, raw_count = _split_swaps_footer(raw, swap_src)
        out = _postprocess_section(out, expected_phs)
        ratio = difflib.SequenceMatcher(None, text.strip(), out.strip()).ratio()
        if ratio > SIMILARITY_THRESHOLD:
            return out, "similar_to_original", swaps, raw_count
    return out, None, swaps, raw_count

def simplifier_with_guard(text: str, level: str, lang: str = "en") -> tuple[str, str | None]:
    out, warning, _, _ = simplifier_with_swaps(text, level, lang)
    return out, warning


def _split_final_summary(masked_text: str) -> tuple[str, str]:
    """If the source notes end with a Summary: paragraph/section, peel it off and strip its label."""
    lines = (masked_text or "").split("\n")
    last_idx = -1
    for i, ln in enumerate(lines):
        if re.match(r"^\s*(?:\*\*|__)?Summary(?:\*\*|__)?\s*:\s*", ln, re.I):
            last_idx = i
    if last_idx == -1:
        return masked_text, ""
    trailing_lines = lines[last_idx:]
    if any(_LEARN_HEADING_RE.match(ln.strip()) and " = " not in ln for ln in trailing_lines[1:]):
        return masked_text, ""
    first_rest = re.sub(r"^\s*(?:\*\*|__)?Summary(?:\*\*|__)?\s*:\s*", "", trailing_lines[0], flags=re.I).strip()
    sum_body = "\n".join([first_rest, *trailing_lines[1:]]).strip()
    main_text = "\n".join(lines[:last_idx]).strip()
    return main_text, sum_body


def _strip_leading_title(masked_text: str, source_title: str) -> str:
    """Remove standalone un-numbered title line so it is never sent to Granite to rewrite."""
    if not source_title or not masked_text:
        return masked_text
    if _LEARN_HEADING_RE.match(source_title) or is_formula_line(source_title) or "[[" in source_title:
        return masked_text
    if len(source_title) > 120 or source_title.endswith((".", "!", "?")):
        return masked_text
    lines = masked_text.splitlines()
    for idx, ln in enumerate(lines):
        s = ln.strip()
        if not s:
            continue
        if s == source_title and len(lines) > idx + 1:
            return "\n".join(lines[idx + 1 :]).strip()
        break
    return masked_text


def simplify_sections(text: str, level: str, lang: str = "en") -> dict:
    """Simplify section by section in order, enforce per-section placeholders, isolate notes' Summary:, dedup."""
    source_title = first_non_empty_line(text)
    masked_text, formulas = mask_formulas(text)
    masked_no_title = _strip_leading_title(masked_text, source_title)
    main_masked, summary_body = _split_final_summary(masked_no_title)
    parts = split_learn_sections(main_masked, max_sections=8) if main_masked.strip() else []
    if summary_body:
        parts.append({"heading": "Summary:", "body": summary_body, "is_summary": True})
    if not parts:
        return {"title": source_title, "simplified": "", "sections": [], "swaps": [], "raw_swaps_count": 0, "formulas": formulas, "warning": None}

    headings = [p["heading"] for p in parts]
    localized_headings = translate_texts(headings, lang) if lang != "en" else headings

    def _run_one(item: dict) -> tuple[str, str | None, list[dict], int]:
        body = item["body"]
        if not body.strip():
            return "", None, [], 0
        body_orig = restore_formulas(body, formulas)
        return simplifier_with_swaps(body, level, lang=lang, source_for_swaps=body_orig)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(_run_one, parts))

    out_sections: list[dict] = []
    combined_blocks: list[str] = []
    candidate_swaps: list[dict] = []
    raw_swaps_total = 0
    first_warning: str | None = None

    for part_meta, h_loc, (simp_body, warn, sec_swaps, sec_raw_cnt) in zip(parts, localized_headings, results):
        raw_swaps_total += sec_raw_cnt
        if warn and not first_warning:
            first_warning = warn
        if lang not in ("en", "hinglish", "hi") and simp_body:
            simp_body = translate_texts([simp_body], lang)[0]
        expected_phs = _expected_placeholders(part_meta["body"])
        simp_body = _postprocess_section(simp_body, expected_phs)
        restored_heading = restore_formulas(h_loc, formulas)
        restored_body = restore_formulas(simp_body, formulas)
        paras = [p.strip() for p in re.split(r"\n\s*\n", restored_body.strip()) if p.strip()]
        if not restored_heading and not paras:
            continue
        out_sections.append({"heading": restored_heading, "paragraphs": paras})
        if restored_heading:
            combined_blocks.append(f"{restored_heading}\n\n" + "\n\n".join(paras) if paras else restored_heading)
        elif paras:
            combined_blocks.append("\n\n".join(paras))
        candidate_swaps.extend(sec_swaps)

    full_simplified = ensure_formula_blank_lines("\n\n".join(combined_blocks).strip(), extra_formulas=formulas)
    valid_swaps = validate_swaps(candidate_swaps, full_simplified, text, max_items=10)
    if not valid_swaps and full_simplified:
        valid_swaps = extract_swaps(text, full_simplified)

    return {
        "title": source_title,
        "simplified": full_simplified,
        "sections": out_sections,
        "formulas": formulas,
        "swaps": valid_swaps[:10],
        "raw_swaps_count": raw_swaps_total or len(valid_swaps),
        "warning": first_warning,
    }

def simplifier(text: str, level: str, lang: str = "en") -> str:
    out, _ = simplifier_with_guard(text, level, lang)
    return out

def explain_code(code: str, level: str = "beginner") -> str:
    if level not in P.LEVEL_STYLE:
        raise ValueError(f"Invalid level: {level}")
    prompt = (
        f"Briefly explain what the code below does in plain language. {P.LEVEL_STYLE[level]}\n"
        "Output only a short clear explanation, no intro.\n\nCODE:\n" + code[:MAX_INPUT_TOKENS * 3]
    )
    return granite.chat(
        P.SAGE_SYSTEM,
        prompt,
        "chat",
        {"chunks": [code]},
        max_tokens=300,
        temperature=0.3,
        stop_sequences=["\nCODE:"],
    )

def summarize_once(text: str, chunks: list[str] | None = None) -> tuple[str, int]:
    """Create ONE ~100-word summary on upload and cache it by content hash."""
    doc_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if doc_hash in _SUMMARY_CACHE:
        return _SUMMARY_CACHE[doc_hash], 0

    src_chunks = chunks or rag.chunk_words(text)
    if len(src_chunks) <= 2:
        snippet = "\n\n".join(src_chunks)[:MAX_INPUT_TOKENS * 3]
    else:
        # Take short samples from start, middle, end to keep summary input well under budget
        mid = src_chunks[len(src_chunks) // 2]
        snippet = f"{src_chunks[0][:2200]}\n\n{mid[:1800]}\n\n{src_chunks[-1][:1800]}"
    prompt = P.SUMMARY_PROMPT.format(chunk=snippet)
    if C.mock():
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
        summary = " ".join(sents[:3])[:550] or text[:400]
        tokens = 0
    else:
        summary = granite.chat(P.SAGE_SYSTEM, prompt, "generic", max_tokens=180, temperature=0.3)
        tokens = granite.est_tokens(P.SAGE_SYSTEM + prompt) + granite.est_tokens(summary)
    _SUMMARY_CACHE[doc_hash] = summary
    return summary, tokens

def _fit_budget(system: str, chunks: list[tuple[str, float, int]], history: list[dict], question: str, part_instr: str) -> tuple[list[tuple[str, float, int]], list[dict], int]:
    """Enforce MAX_INPUT_TOKENS=2000 by dropping lowest-ranked chunks, then oldest history."""
    selected_chunks = list(chunks)
    trimmed_hist = list(history[-4:])

    def build_tokens(chs, hist) -> int:
        ctx = "\n".join(f"[{i+1}] {c[0]}" for i, c in enumerate(chs))
        hist_txt = "".join(m.get("content", "") for m in hist)
        return granite.est_tokens(system + ctx + hist_txt + question + part_instr)

    while build_tokens(selected_chunks, trimmed_hist) > MAX_INPUT_TOKENS and len(selected_chunks) > 1:
        selected_chunks.pop()  # drop lowest-ranked chunk first
    while build_tokens(selected_chunks, trimmed_hist) > MAX_INPUT_TOKENS and trimmed_hist:
        trimmed_hist.pop(0)  # drop oldest chat message
    if build_tokens(selected_chunks, trimmed_hist) > MAX_INPUT_TOKENS and selected_chunks:
        # Final clamp if a single chunk itself exceeds the remaining token budget
        avail_chars = max(400, (MAX_INPUT_TOKENS - granite.est_tokens(system + question + part_instr) - 40) * 4)
        ch, sc, idx = selected_chunks[0]
        selected_chunks[0] = (ch[:avail_chars], sc, idx)

    return selected_chunks, trimmed_hist, build_tokens(selected_chunks, trimmed_hist)

def sage_ask(
    doc: dict,
    question: str,
    level: str = "beginner",
    lang: str = "en",
    mode: str = "normal",
    part: int = 1,
    history: list[dict] | None = None,
    previous_parts: list[str] | None = None,
) -> dict:
    """Answer using cached summary (broad Qs) or top-2 keyword chunks, last 4 messages, max 300 tokens, in 3 parts."""
    if level not in P.LEVEL_RULES:
        level = "beginner"
    part = max(1, min(3, int(part)))
    norm_q = re.sub(r"\s+", " ", question.strip().lower())
    doc_key = doc.get("doc_hash") or doc.get("id", "")
    cache_key = hashlib.sha256(f"{doc_key}|{norm_q}|{level}|{lang}|{mode}|{part}".encode("utf-8")).hexdigest()
    if cache_key in _ANSWER_CACHE:
        cached = dict(_ANSWER_CACHE[cache_key])
        cached["cached"] = True
        cached["tokens_used"] = 0
        return cached

    is_broad = bool(_BROAD_Q_RE.search(question)) and bool(doc.get("summary"))
    if is_broad:
        raw_chunks = [(doc["summary"], 10.0, 0)]
    else:
        raw_chunks = rag.keyword_score_chunks(doc.get("chunks", []), question, k=2)

    lang_note = " Answer in Hindi (हिन्दी, Devanagari script)." if lang == "hi" else ""
    mode_note = f" {P.TUTOR_MODES.get(mode, '')}".strip()
    repeat_note = (
        " Do not repeat what was already said. Add only new details. If nothing new remains, say so briefly."
        if part > 1 else ""
    )
    part_instr = (
        f"{P.PART_INSTRUCTIONS[part]} Level: {level}.{lang_note}"
        + (f" {mode_note}" if mode_note else "")
        + repeat_note
    )

    hist_msgs: list[dict] = []
    for item in (history or [])[-4:]:
        if item.get("q"):
            hist_msgs.append({"role": "user", "content": str(item["q"])[:400]})
        if item.get("answer"):
            hist_msgs.append({"role": "assistant", "content": str(item["answer"])[:600]})
    hist_msgs = hist_msgs[-4:]

    fitted_chunks, fitted_hist, in_tokens = _fit_budget(P.SAGE_SYSTEM, raw_chunks, hist_msgs, question, part_instr)
    context = "\n".join(f"[{i+1}] {c}" for i, (c, _, _) in enumerate(fitted_chunks))
    prev_block = ""
    if part > 1 and previous_parts:
        prev_txt = "\n\n".join(f"Part {i+1}: {str(p).strip()}" for i, p in enumerate(previous_parts) if str(p).strip())
        if prev_txt:
            prev_block = f"\n\nALREADY SAID:\n{prev_txt[:1800]}"
    user_prompt = f"CONTEXT:\n{context}\n\nQUESTION: {question}{prev_block}\n\nINSTRUCTION: {part_instr}"

    ans = granite.chat(
        P.SAGE_SYSTEM,
        user_prompt,
        "chat",
        {"chunks": [c for c, _, _ in fitted_chunks]},
        max_tokens=300,
        temperature=0.3,
        history=fitted_hist,
    )
    out_tokens = 0 if C.mock() else granite.est_tokens(ans)
    total_tokens = 0 if C.mock() else (in_tokens + out_tokens)
    result = {
        "answer": ans,
        "part": part,
        "has_more": part < 3,
        "sources": [{"id": i + 1, "text": c, "score": s} for i, (c, s, _) in enumerate(fitted_chunks)],
        "tokens_used": total_tokens,
        "cached": False,
    }
    _ANSWER_CACHE[cache_key] = dict(result)
    return result

_QUESTION_START_RE = re.compile(
    r"^(?:what|why|how|who|when|where|which|explain|define|describe|tell me|can you)\b",
    re.I,
)

def detect_smart_mode(text: str, has_doc: bool = False) -> str:
    t = text.strip()
    words = t.split()
    is_q = t.endswith("?") or bool(_QUESTION_START_RE.match(t))
    if has_doc:
        return "doc_question" if (is_q or len(words) <= 40) else "material"
    return "question" if (is_q or len(words) <= 40) else "material"

def smart_respond(
    text: str,
    doc: dict | None = None,
    level: str = "beginner",
    lang: str = "en",
    mode: str = "normal",
    part: int = 1,
    history: list[dict] | None = None,
    previous_parts: list[str] | None = None,
) -> dict:
    """Handle QUESTION (no doc), DOC_QUESTION (top-2 chunks), or MATERIAL (>40 words) in 3 parts (max 300 tokens)."""
    if level not in P.LEVEL_RULES:
        level = "beginner"
    part = max(1, min(3, int(part)))
    clean_input = text.strip()
    mode = mode if mode in P.TUTOR_MODES else "normal"
    smart_mode = detect_smart_mode(clean_input, has_doc=doc is not None)

    if smart_mode == "doc_question" and doc is not None:
        res = sage_ask(doc, clean_input, level=level, lang=lang, mode=mode, part=part, history=history, previous_parts=previous_parts)
        res["mode"] = "doc_question"
        return res

    norm_in = re.sub(r"\s+", " ", clean_input.lower())
    cache_key = hashlib.sha256(f"smart|{smart_mode}|{norm_in}|{level}|{lang}|{mode}|{part}".encode("utf-8")).hexdigest()
    if cache_key in _ANSWER_CACHE:
        cached = dict(_ANSWER_CACHE[cache_key])
        cached["cached"] = True
        cached["tokens_used"] = 0
        return cached

    system = P.SAGE_QUESTION_SYSTEM if smart_mode == "question" else P.SAGE_MATERIAL_SYSTEM
    lang_note = " Answer in Hindi (हिन्दी, Devanagari script)." if lang == "hi" else ""
    mode_note = f" {P.TUTOR_MODES.get(mode, '')}".strip()
    repeat_note = (
        " Do not repeat what was already said. Add only new details. If nothing new remains, say so briefly."
        if part > 1 else ""
    )
    part_instr = (
        f"{P.PART_INSTRUCTIONS[part]} Target level: {level}.{lang_note}"
        + (f" {mode_note}" if mode_note else "")
        + repeat_note
    )

    hist_msgs: list[dict] = []
    for item in (history or [])[-4:]:
        if item.get("q"):
            hist_msgs.append({"role": "user", "content": str(item["q"])[:400]})
        if item.get("answer"):
            hist_msgs.append({"role": "assistant", "content": str(item["answer"])[:600]})
    hist_msgs = hist_msgs[-4:]

    prev_block = ""
    if part > 1 and previous_parts:
        prev_txt = "\n\n".join(f"Part {i+1}: {str(p).strip()}" for i, p in enumerate(previous_parts) if str(p).strip())
        if prev_txt:
            prev_block = f"\n\nALREADY SAID:\n{prev_txt[:1800]}"

    if smart_mode == "question":
        user_prompt = f"QUESTION: {clean_input}{prev_block}\n\nINSTRUCTION: {part_instr}"
    else:
        max_mat_chars = (MAX_INPUT_TOKENS - granite.est_tokens(system + part_instr + prev_block) - 40) * 4
        trimmed_material = clean_input[:max(400, max_mat_chars)]
        user_prompt = f"TEXT:\n{trimmed_material}{prev_block}\n\nINSTRUCTION: {part_instr}"

    in_tokens = granite.est_tokens(system + user_prompt + "".join(m["content"] for m in hist_msgs))
    ans = granite.chat(
        system,
        user_prompt,
        "simplify" if smart_mode == "material" else "chat",
        {"text": clean_input, "level": level, "chunks": [clean_input]},
        max_tokens=300,
        temperature=0.3,
        history=hist_msgs,
    )
    out_tokens = 0 if C.mock() else granite.est_tokens(ans)
    total_tokens = 0 if C.mock() else (in_tokens + out_tokens)
    result = {
        "answer": ans,
        "mode": smart_mode,
        "part": part,
        "has_more": part < 3,
        "sources": [],
        "tokens_used": total_tokens,
        "cached": False,
    }
    _ANSWER_CACHE[cache_key] = dict(result)
    return result

def verifier(original: str, simplified: str, formulas: list[str] | None = None) -> dict:
    """Strict verifier: every source number and formula line must appear unchanged (or via [[Fk]]) in lesson."""
    orig = original or ""
    simp = simplified or ""
    src_formulas = list(formulas) if formulas is not None else mask_formulas(orig)[1]

    simp_ws = re.sub(r"\s+", " ", simp)
    missing_formulas: list[str] = []
    for idx, f in enumerate(src_formulas):
        f_ws = re.sub(r"\s+", " ", (f or "").strip())
        if not f_ws:
            continue
        if f_ws not in simp_ws and f"[[F{idx}]]" not in simp:
            missing_formulas.append(f_ws)

    eval_simp = restore_formulas(simp, src_formulas)
    orig_clean_nums = _PLACEHOLDER_LINE_RE.sub(" ", _normalize_digits(orig))
    simp_clean_nums = _PLACEHOLDER_LINE_RE.sub(" ", _normalize_digits(eval_simp))
    src_nums = set(re.findall(r"\b\d+(?:\.\d+)?", orig_clean_nums))
    simp_nums = set(re.findall(r"\b\d+(?:\.\d+)?", simp_clean_nums))
    missing_nums = sorted(src_nums - simp_nums)

    if missing_formulas or missing_nums:
        details = ["Check formulas"]
        if missing_formulas:
            details.append(f"Missing/changed formula: {missing_formulas[0]}")
        if missing_nums:
            details.append(f"Missing numbers: {', '.join(missing_nums[:6])}")
        return {"faithful": False, "check_formulas": True, "issues": details}

    user = f"ORIGINAL:\n{orig[:MAX_INPUT_TOKENS * 2]}\n\nSIMPLIFIED:\n{simp[:MAX_INPUT_TOKENS * 2]}"
    r = granite.chat_json(P.VERIFIER_SYSTEM, user, "verify", {"text": orig}, max_tokens=300)
    faithful = bool(r.get("faithful", True))
    return {"faithful": faithful, "check_formulas": not faithful, "issues": r.get("issues", [])}

def extract_swaps(original: str, simplified: str) -> list[dict]:
    """Return validated [{simple, original}] pairs grounded in both simplified and original text (max 10, <=3 words)."""
    orig = (original or "").strip()
    simp = (simplified or "").strip()
    if not orig or not simp:
        return []
    ckey = hashlib.sha256(f"{orig[:2000]}|{simp[:2000]}".encode("utf-8")).hexdigest()
    if ckey in _SWAPS_CACHE:
        return list(_SWAPS_CACHE[ckey])

    orig_low = orig.lower()
    simp_low = simp.lower()
    candidates: list[dict] = []

    from . import mock as M
    for term, plain in M.GLOSSARY.items():
        if term in orig_low and plain in simp_low:
            candidates.append({"simple": plain, "original": term})

    if not C.mock() and orig_low != simp_low and len(candidates) < 10:
        prompt = f"ORIGINAL:\n{orig[:MAX_INPUT_TOKENS * 2]}\n\nSIMPLIFIED:\n{simp[:MAX_INPUT_TOKENS * 2]}"
        try:
            res = _chat_json_retry(P.SWAPS_SYSTEM, prompt, "verify", {"text": orig}, max_tokens=400)
            candidates.extend(res.get("swaps") or [])
        except Exception:
            pass

    swaps = validate_swaps(candidates, simp, orig, max_items=10)
    _SWAPS_CACHE[ckey] = list(swaps)
    return list(swaps)

def tutor(doc: dict, question: str, level: str, mode: str = "normal") -> dict:
    return sage_ask(doc, question, level=level, mode=mode, part=1)

def _validate_quiz(questions: list) -> list[dict]:
    """Validate 4 ordered diagnostic questions with 4 unique non-empty options and 1 valid answer index (0..3)."""
    if not isinstance(questions, list) or len(questions) < 4:
        return []
    validated: list[dict] = []
    for idx, q in enumerate(questions[:4]):
        if not isinstance(q, dict):
            return []
        q_text = re.sub(r"\s+", " ", str(q.get("q", "")).strip())
        raw_opts = q.get("options")
        raw_ans = q.get("answer")
        if isinstance(raw_ans, str) and raw_ans.strip().isdigit():
            raw_ans = int(raw_ans.strip())
        if not q_text or not isinstance(raw_opts, list) or len(raw_opts) != 4:
            return []
        opts = [re.sub(r"\s+", " ", str(o or "").strip()) for o in raw_opts]
        if any(not o for o in opts) or len({o.lower() for o in opts}) < 4:
            return []
        if not isinstance(raw_ans, int) or isinstance(raw_ans, bool) or raw_ans < 0 or raw_ans > 3:
            return []
        validated.append({
            "q": q_text,
            "options": opts,
            "answer": raw_ans,
            "level": P.LEVELS[idx],
        })
    return validated

def level_profiler_questions(doc: dict | str, lang: str = "en") -> dict:
    """Generate 4 ordered (beginner -> expert) questions strictly from the loaded document, cached by doc+lang."""
    if isinstance(doc, str):
        text = doc
        doc_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    else:
        text = doc.get("text", "")
        doc_hash = doc.get("doc_hash") or hashlib.sha256(text.encode("utf-8")).hexdigest()

    ckey = f"{doc_hash}|{lang}"
    if ckey in _QUIZ_CACHE:
        return _QUIZ_CACHE[ckey]

    en_key = f"{doc_hash}|en"
    if en_key not in _QUIZ_CACHE:
        chunks = rag.chunk_words(text, target_words=450)
        headings = extract_headings(text)
        if len(chunks) > 2:
            doc_sample = (
                ("HEADINGS:\n" + "\n".join(headings) + "\n\n" if headings else "")
                + f"{chunks[0][:2000]}\n\n{chunks[len(chunks) // 2][:2000]}\n\n{chunks[-1][:2000]}"
            )
        else:
            doc_sample = text[:MAX_INPUT_TOKENS * 2]

        sys_prompt = P.QUIZ_SYSTEM.format(lang_note="")
        validated: list[dict] = []
        for attempt in range(2):
            note = "" if attempt == 0 else "\nPrevious output failed validation: ensure exactly 4 questions (beginner, intermediate, advanced, expert), each with 4 distinct options and integer answer 0..3."
            res = _chat_json_retry(sys_prompt + note, f"DOCUMENT:\n{doc_sample}", "quiz", {"text": doc_sample}, max_tokens=800)
            validated = _validate_quiz(res.get("questions") or [])
            if len(validated) == 4:
                break

        if len(validated) != 4:
            raise RuntimeError("Could not generate a valid 4-question diagnostic quiz from the document.")
        _QUIZ_CACHE[en_key] = {"questions": validated}

    if lang == "en":
        return _QUIZ_CACHE[en_key]

    base_qs = _QUIZ_CACHE[en_key]["questions"]
    flat_in = []
    for item in base_qs:
        flat_in.append(item["q"])
        flat_in.extend(item["options"])
    flat_tr = translate_texts(flat_in, lang)
    tr_qs = []
    pos = 0
    for item in base_qs:
        q_tr = flat_tr[pos]; pos += 1
        opts_tr = flat_tr[pos:pos + 4]; pos += 4
        tr_qs.append({"q": q_tr, "options": opts_tr, "answer": item["answer"], "level": item["level"]})
    out = {"questions": tr_qs}
    _QUIZ_CACHE[ckey] = out
    return out

def level_profiler_grade(questions: list, answers: list) -> dict:
    order = P.LEVELS
    score = 0
    by = {l: [0, 0] for l in order}
    for q, a in zip(questions, answers):
        lv = q.get("level", "beginner")
        if lv not in by:
            lv = "beginner"
        by[lv][1] += 1
        correct = int(a == q.get("answer"))
        by[lv][0] += correct
        score += correct
    idx = max(0, min(len(order) - 1, score - 1)) if score > 0 else 0
    return {"level": order[idx], "score": score, "total": len(questions), "breakdown": by}

def practice_from_text(src: str, level: str, jargon: list | None = None, doc_hash: str = "") -> dict:
    h = doc_hash or hashlib.sha256(src.encode("utf-8")).hexdigest()
    pkey = f"{h}|{level}"
    if pkey in _PRACTICE_CACHE:
        return dict(_PRACTICE_CACHE[pkey])
    system = P.PRACTICE_SYSTEM.format(rules=P.LEVEL_RULES[level])
    clipped = src[:MAX_INPUT_TOKENS * 3]
    r = granite.chat_json(system, clipped, "practice",
                          {"text": clipped, "jargon": jargon or []}, max_tokens=900)
    res = {"summary": r.get("summary", ""), "flashcards": r.get("flashcards", []), "mcqs": r.get("mcqs", [])}
    _PRACTICE_CACHE[pkey] = res
    return dict(res)

def practice(doc: dict, level: str) -> dict:
    h = doc.get("doc_hash") or hashlib.sha256(doc["text"].encode("utf-8")).hexdigest()
    src = doc.get("summary") or doc["text"][:MAX_INPUT_TOKENS * 3]
    return practice_from_text(src, level, jargon=doc.get("analysis", {}).get("jargon", []), doc_hash=h)
