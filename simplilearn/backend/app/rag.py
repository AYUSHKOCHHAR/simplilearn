"""In-memory document chunk store using ~550-word chunks and keyword scoring (no embedding tokens)."""
import re, uuid

DOCS: dict[str, dict] = {}
_STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with",
    "by", "from", "is", "are", "was", "were", "be", "been", "being", "it", "this",
    "that", "these", "those", "as", "what", "which", "who", "how", "why", "when",
    "where", "can", "could", "would", "should", "do", "does", "did", "have", "has",
    "had", "about", "into", "more", "some", "any", "all", "not", "no", "so", "if",
}

def chunk_words(text: str, target_words: int = 550) -> list[str]:
    """Split text into chunks of ~500-600 words along paragraph/sentence boundaries."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    units: list[str] = []
    for p in paragraphs:
        if len(p.split()) <= target_words:
            units.append(p)
        else:
            sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", p) if s.strip()]
            for s in sents:
                if len(s.split()) <= target_words:
                    units.append(s)
                else:
                    words = s.split()
                    for i in range(0, len(words), target_words):
                        units.append(" ".join(words[i:i + target_words]))
    chunks: list[str] = []
    cur: list[str] = []
    cur_words = 0
    for u in units:
        w = len(u.split())
        if cur and cur_words + w > target_words:
            chunks.append("\n\n".join(cur))
            cur = [u]
            cur_words = w
        else:
            cur.append(u)
            cur_words += w
    if cur:
        chunks.append("\n\n".join(cur))
    return chunks

def _keywords(q: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", q.lower())
    return [t for t in tokens if len(t) > 1 and t not in _STOPWORDS]

def keyword_score_chunks(chunks: list[str], q: str, k: int = 2) -> list[tuple[str, float, int]]:
    """Return top k (chunk_text, score, index) using pure keyword scoring."""
    if not chunks:
        return []
    kws = _keywords(q)
    q_low = q.lower().strip()
    scored: list[tuple[float, int, str]] = []
    for idx, ch in enumerate(chunks):
        low = ch.lower()
        if not kws:
            score = 1.0 if idx < k else 0.0
        else:
            words = re.findall(r"[a-z0-9]+", low)
            freq: dict[str, int] = {}
            for w in words:
                freq[w] = freq.get(w, 0) + 1
            unique_hits = sum(1 for kw in set(kws) if kw in freq)
            total_hits = sum(freq.get(kw, 0) for kw in kws)
            phrase_bonus = 2.0 if len(q_low) >= 6 and q_low in low else 0.0
            score = unique_hits * 3.0 + min(total_hits, 10) * 0.5 + phrase_bonus
        scored.append((score, idx, ch))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [(ch, round(score, 3), idx) for score, idx, ch in scored[:k]]

def add(text: str, meta: dict) -> str:
    chunks = meta.get("chunks") or chunk_words(text)
    doc_id = uuid.uuid4().hex[:10]
    DOCS[doc_id] = {"id": doc_id, "text": text, "chunks": chunks, **meta}
    return doc_id

def search(doc: dict, q: str, k: int = 2) -> list[tuple[str, float]]:
    hits = keyword_score_chunks(doc.get("chunks", []), q, k=k)
    return [(ch, sc) for ch, sc, _ in hits]
