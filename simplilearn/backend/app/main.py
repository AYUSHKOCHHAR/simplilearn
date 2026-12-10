import hashlib, importlib, importlib.metadata, logging, os, pathlib, re, sys, uuid
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import agents, config as C, granite, ingest, prompts as P, rag, readability, samples_cache, services

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("main")
app = FastAPI(title="SimpliLearn AI")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
SAMPLES = pathlib.Path(__file__).resolve().parents[2] / "data" / "samples"
JOBS: dict[str, dict] = {}
PART_CACHE: dict[str, dict] = {}

def _is_debug() -> bool:
    return os.getenv("DEBUG", "").lower() in ("1", "true", "yes")

def _raise_model_error(prefix: str, exc: Exception):
    if isinstance(exc, granite.RateLimitError):
        raise HTTPException(429, str(exc))
    raise HTTPException(500, f"{prefix}: {exc}")

@app.on_event("startup")
def startup_checks():
    log.info("Backend Python executable: %s", sys.executable)
    deps = [
        ("fastapi", "fastapi"),
        ("uvicorn", "uvicorn"),
        ("pydantic", "pydantic"),
        ("dotenv", "python-dotenv"),
        ("python_multipart", "python-multipart"),
        ("ibm_watsonx_ai", "ibm-watsonx-ai"),
        ("pypdf", "pypdf"),
        ("docx", "python-docx"),
        ("pptx", "python-pptx"),
    ]
    for mod_name, dist_name in deps:
        try:
            mod = importlib.import_module(mod_name)
            try:
                ver = importlib.metadata.version(dist_name)
            except Exception:
                ver = getattr(mod, "__version__", "installed")
            log.info("Dependency OK: %s (%s)", dist_name, ver)
        except Exception as e:
            log.warning("Dependency MISSING: %s (%s)", dist_name, e)
    missing_creds = [k for k in ("WATSONX_APIKEY", "WATSONX_PROJECT_ID", "WATSONX_URL") if not C.env(k)]
    if missing_creds:
        log.warning("IBM credentials missing in environment: %s", ", ".join(missing_creds))

def save_job(job_id: str, job: dict) -> None:
    """Persist prepared job data (swap this helper for Redis/SQLite when deploying)."""
    JOBS[job_id] = job

def get_job(job_id: str) -> dict | None:
    """Load a prepared job by ID (swap this helper for Redis/SQLite when deploying)."""
    return JOBS.get(job_id)

def part_cache_key(level: str, part_text: str) -> str:
    return hashlib.sha256(f"{level}|{P.PROMPT_VERSION}|{part_text}".encode("utf-8")).hexdigest()

def get_cached_part(key: str) -> dict | None:
    return PART_CACHE.get(key)

def save_cached_part(key: str, val: dict) -> None:
    PART_CACHE[key] = val

samples_cache.seed_caches(
    agents._SUMMARY_CACHE,
    PART_CACHE,
    part_cache_key,
    agents._CONCEPT_CACHE,
    agents._PRACTICE_CACHE,
)

def doc_or_404(doc_id):
    d = rag.DOCS.get(doc_id)
    if not d: raise HTTPException(404, "Document not found. Upload it again.")
    return d

@app.get("/api/health")
def health():
    return {
        "ok": True,
        "mock_mode": C.mock(),
        "model": C.LLM_ID,
        "embedding_model": C.EMB_ID,
        "python": sys.executable,
        "watsonx_sdk": granite.watsonx_version(),
    }

@app.get("/api/samples")
def samples():
    return [{"name": p.stem.replace("_", " ").title(), "file": p.name} for p in sorted(SAMPLES.glob("*.txt"))]

class ClientDocIn(BaseModel):
    filename: str
    text: str

@app.post("/api/client-doc")
def client_doc(b: ClientDocIn):
    """Accept browser-extracted text, chunk into ~550-word parts, and generate ONE cached ~100-word summary."""
    cleaned = ingest.clean_text(b.text)
    if len(cleaned.strip()) < 20:
        raise HTTPException(400, "No readable text found in file.")
    chunks = rag.chunk_words(cleaned, target_words=550)
    doc_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    source_title = agents.first_non_empty_line(cleaned, b.filename) or b.filename
    try:
        summary, tokens_used = agents.summarize_once(cleaned, chunks)
    except Exception as e:
        _raise_model_error("Summary failed", e)
    doc_id = rag.add(cleaned, {
        "name": b.filename,
        "title": source_title,
        "doc_hash": doc_hash,
        "chunks": chunks,
        "summary": summary,
        "analysis": {"topic": source_title, "difficulty": "intermediate", "jargon": []},
    })
    return {
        "doc_id": doc_id,
        "name": b.filename,
        "title": source_title,
        "text": cleaned,
        "summary": summary,
        "total_chunks": len(chunks),
        "big_doc": len(chunks) > 60,
        "tokens_used": tokens_used,
    }

class AskIn(BaseModel):
    doc_id: str
    question: str
    level: str = "beginner"
    lang: str = "en"
    mode: str = "normal"
    part: int = 1
    history: list[dict] = []
    previous_parts: list[str] = []

@app.post("/api/ask")
def ask_sage(b: AskIn):
    """Token-budgeted 3-part Sage Q&A using keyword-scored top-2 chunks or cached summary."""
    d = doc_or_404(b.doc_id)
    if b.level not in P.LEVELS:
        raise HTTPException(400, "Invalid level.")
    try:
        return agents.sage_ask(
            d, b.question, level=b.level, lang=b.lang, mode=b.mode,
            part=b.part, history=b.history, previous_parts=b.previous_parts,
        )
    except Exception as e:
        _raise_model_error("Ask failed", e)

@app.post("/api/prepare")
async def prepare(file: UploadFile | None = File(None), text: str = Form(""),
                  sample: str = Form("")):
    """Extract, clean, and split content into parts without calling the LLM."""
    name = "pasted-text"
    try:
        if file:
            data = await file.read()
            name = file.filename or "upload.txt"
            parts = ingest.extract_parts(name, data)
            services.upload_cos(name, data)
        elif sample:
            name = sample
            raw = (SAMPLES / pathlib.Path(sample).name).read_text(encoding="utf-8")
            parts = ingest.split_text(ingest.clean_text(raw))
        else:
            parts = ingest.split_text(ingest.clean_text(text))
    except Exception as e:
        raise HTTPException(400, f"Could not read content: {e}")
    if not parts:
        raise HTTPException(400, "No readable text found.")
    job_id = str(uuid.uuid4())
    save_job(job_id, {"name": name, "parts": parts})
    return {"job_id": job_id, "total": len(parts), "name": name}

@app.get("/api/part/{job_id}/{index}")
def simplify_part(job_id: str, index: int, level: str = "beginner", lang: str = "en", force: bool = False):
    """Simplify a single part at only the requested level."""
    if level not in P.LEVELS:
        raise HTTPException(400, "Invalid level. Use beginner, intermediate, advanced, or expert.")
    if lang not in ("en", "hi", "hinglish"):
        raise HTTPException(400, "Invalid language. Use en or hi.")
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    parts = job["parts"]
    if index < 0 or index >= len(parts):
        raise HTTPException(404, "Part index not found.")

    part_text = parts[index]
    if ingest.is_code_block(part_text):
        return {"index": index, "total": len(parts), "type": "code", "text": part_text, "original": part_text, "cached": False}

    ckey = part_cache_key(f"{level}:{lang}", part_text)
    cached = None if force else get_cached_part(ckey)
    hit = cached is not None
    if cached is not None:
        out = cached["text"]
        warning = cached.get("warning")
    else:
        try:
            out, warning = agents.simplifier_with_guard(part_text, level, lang=lang)
        except Exception as e:
            _raise_model_error("Simplification failed", e)
        save_cached_part(ckey, {"text": out, "warning": warning})

    if _is_debug():
        print("LEVEL RECEIVED:", level)
        print("SAME AS INPUT:", out.strip() == part_text.strip())
        print("CACHE HIT:", hit)

    resp = {"index": index, "total": len(parts), "type": "text", "text": out, "original": part_text, "cached": hit}
    if warning:
        resp["warning"] = warning
    return resp

class ExplainCodeIn(BaseModel):
    code: str
    level: str = "beginner"

@app.post("/api/explain-code")
def explain_code(b: ExplainCodeIn):
    if b.level not in P.LEVELS:
        raise HTTPException(400, "Invalid level. Use beginner, intermediate, advanced, or expert.")
    ckey = part_cache_key(f"code:{b.level}", b.code)
    cached = get_cached_part(ckey)
    if cached is not None:
        return {"text": cached["text"], "cached": True}
    try:
        out = agents.explain_code(b.code, b.level)
    except Exception as e:
        _raise_model_error("Code explanation failed", e)
    save_cached_part(ckey, {"text": out, "warning": None})
    return {"text": out, "cached": False}

class SmartIn(BaseModel):
    text: str
    doc_id: str | None = None
    level: str = "beginner"
    lang: str = "en"
    mode: str = "normal"
    part: int = 1
    history: list[dict] = []
    previous_parts: list[str] = []

@app.post("/api/smart")
def smart_simplify(b: SmartIn):
    """Smart handler: detects QUESTION vs DOC_QUESTION vs MATERIAL and answers in 3 short parts (max 300 tokens)."""
    doc = rag.DOCS.get(b.doc_id) if b.doc_id else None
    if b.doc_id and not doc:
        raise HTTPException(404, "Document not found. Upload it again.")
    if not b.text.strip():
        raise HTTPException(400, "Please type a question or upload a file.")
    if b.level not in P.LEVELS:
        raise HTTPException(400, "Invalid level.")
    try:
        return agents.smart_respond(
            b.text, doc=doc, level=b.level, lang=b.lang, mode=b.mode,
            part=b.part, history=b.history, previous_parts=b.previous_parts,
        )
    except Exception as e:
        _raise_model_error("Request failed", e)

class LessonIn(BaseModel):
    title: str
    text: str = ""
    level: str = "beginner"
    lang: str = "en"

@app.post("/api/lesson")
def generate_lesson(b: LessonIn):
    """Generate a short topic lesson from search-based content for the Learn & Practice tabs."""
    if b.level not in P.LEVELS:
        raise HTTPException(400, "Invalid level. Use beginner, intermediate, advanced, or expert.")
    try:
        r = agents.generate_lesson(b.title, b.text, level=b.level, lang=b.lang)
    except Exception as e:
        _raise_model_error("Lesson generation failed", e)
    if b.lang not in ("en", "hinglish", "hi"):
        r["simplified"] = services.translate(r["simplified"], b.lang)
        r["lesson"] = r["simplified"]
    r["readability"] = {
        "before": readability.scores(r["original"]),
        "after": readability.scores(r["simplified"]),
    }
    return r

@app.post("/api/ingest")
async def ingest_doc(file: UploadFile | None = File(None), text: str = Form(""),
                     sample: str = Form("")):
    """Analyzer Agent runs here: topic, difficulty, jargon list."""
    name = "pasted-text"
    try:
        if file:
            data = await file.read(); name = file.filename
            body = ingest.extract(name, data); services.upload_cos(name, data)
        elif sample: body = ingest.clean_text((SAMPLES / pathlib.Path(sample).name).read_text(encoding="utf-8")); name = sample
        else: body = ingest.clean_text(text)
    except Exception as e:
        raise HTTPException(400, f"Could not read content: {e}")
    if not body.strip(): raise HTTPException(400, "Please type a question or upload a file.")
    chunks = rag.chunk_words(body, target_words=550)
    doc_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
    try:
        analysis = agents.analyzer(body)
        analysis["topic"] = agents.first_non_empty_line(body, name) or name
        summary, _ = agents.summarize_once(body, chunks)
    except Exception as e:
        _raise_model_error("Analysis failed", e)
    doc_id = rag.add(body, {"name": name, "doc_hash": doc_hash, "chunks": chunks, "summary": summary, "analysis": analysis})
    return {"doc_id": doc_id, "name": name, "text": body, "summary": summary, "total_chunks": len(chunks),
            "big_doc": len(chunks) > 60, "analysis": analysis, "chunks": len(chunks)}

class SimplifyIn(BaseModel):
    doc_id: str
    level: str = "beginner"
    lang: str = "en"   # en | hi
    max_chars: int | None = None

@app.post("/api/simplify")
def simplify(b: SimplifyIn):
    """Section-based Simplifier -> Verifier, plus readability before/after and swaps."""
    d = doc_or_404(b.doc_id)
    if b.level not in P.LEVELS: raise HTTPException(400, "Invalid level. Use beginner, intermediate, advanced, or expert.")
    src = d["text"][:b.max_chars] if b.max_chars else d["text"]
    ckey = part_cache_key(f"full:{P.PROMPT_VERSION}:{b.level}:{b.lang}", src)
    cached = get_cached_part(ckey)
    hit = cached is not None
    if cached is not None:
        out = cached["text"]
        warning = cached.get("warning")
        sections = cached.get("sections") or agents._text_to_sections(out)
        formulas = cached.get("formulas") or []
        swaps = cached.get("swaps")
        if swaps is None:
            swaps = agents.extract_swaps(d["text"], out)
            cached["swaps"] = swaps
        raw_swaps_count = cached.get("raw_swaps_count", len(swaps))
        tokens_used = 0
        verdict = cached.get("verifier") or agents.verifier(src, out, formulas=formulas)
    else:
        try:
            sec_res = agents.simplify_sections(src, b.level, b.lang)
            out = sec_res["simplified"]
            sections = sec_res["sections"]
            formulas = sec_res.get("formulas", [])
            swaps = sec_res["swaps"]
            raw_swaps_count = sec_res.get("raw_swaps_count", len(swaps))
            warning = sec_res["warning"]
            verdict = agents.verifier(src, out, formulas=formulas)
        except Exception as e:
            _raise_model_error("Simplification failed", e)
        save_cached_part(ckey, {
            "text": out,
            "sections": sections,
            "formulas": formulas,
            "swaps": swaps,
            "raw_swaps_count": raw_swaps_count,
            "warning": warning,
            "verifier": verdict,
        })
        tokens_used = 0 if C.mock() else (granite.est_tokens(src) + granite.est_tokens(out))
    if _is_debug():
        print("LEVEL RECEIVED:", b.level)
        print("SAME AS INPUT:", out.strip() == src.strip())
        print("CACHE HIT:", hit)
    resp = {
        "title": d.get("title") or agents.first_non_empty_line(d["text"], d.get("name", "")),
        "original": d["text"],
        "simplified": out,
        "sections": sections,
        "formulas": formulas,
        "swaps": swaps,
        "raw_swaps_count": raw_swaps_count,
        "level": b.level,
        "verifier": verdict,
        "cached": hit,
        "tokens_used": tokens_used,
        "readability": {"before": readability.scores(d["text"]), "after": readability.scores(out)},
    }
    if warning:
        resp["warning"] = warning
    return resp

class ChatIn(BaseModel):
    doc_id: str
    question: str
    level: str = "beginner"
    mode: str = "normal"
    user: str = "demo"

@app.post("/api/chat")
def chat(b: ChatIn):
    d = doc_or_404(b.doc_id)
    try:
        r = agents.tutor(d, b.question, b.level, b.mode)
    except Exception as e:
        _raise_model_error("Chat failed", e)
    services.save_event(b.user, "question", {"doc": b.doc_id, "q": b.question})
    return r

class ConceptMapIn(BaseModel):
    doc_id: str | None = None
    title: str = ""
    text: str = ""
    source: str = "upload"
    has_lesson: bool = False
    level: str = "beginner"
    lang: str = "en"

@app.post("/api/concept-map")
def concept_map_from_content(b: ConceptMapIn):
    if b.level not in P.LEVELS:
        raise HTTPException(400, "Invalid level. Use beginner, intermediate, advanced, or expert.")
    try:
        if b.doc_id:
            return agents.concept_map(doc_or_404(b.doc_id)["text"], level=b.level)
        lesson_res = None
        src = b.text
        if b.source == "search" and not b.has_lesson:
            lesson_res = agents.generate_lesson(b.title or b.text, b.text, level=b.level, lang=b.lang)
            src = lesson_res["lesson"]
            if b.lang not in ("en", "hinglish", "hi"):
                src = services.translate(src, b.lang)
        if not src.strip():
            raise HTTPException(400, "No content available for concept map.")
        res = agents.concept_map(src, level=b.level)
        if lesson_res is not None:
            res = {
                **res,
                "lesson": src,
                "lesson_readability": {
                    "before": readability.scores(lesson_res["original"]),
                    "after": readability.scores(src),
                },
                "tokens_used": lesson_res.get("tokens_used", 0),
            }
        return res
    except Exception as e:
        _raise_model_error("Concept map failed", e)

@app.get("/api/concept-map/{doc_id}")
def concept_map(doc_id: str, level: str = "beginner"):
    try:
        return agents.concept_map(doc_or_404(doc_id)["text"], level=level)
    except Exception as e:
        _raise_model_error("Concept map failed", e)

@app.get("/api/diagnose/{doc_id}")
def diagnose_q(doc_id: str, lang: str = "en"):
    d = doc_or_404(doc_id)
    try:
        return agents.level_profiler_questions(d, lang=lang)
    except Exception as e:
        _raise_model_error("Diagnostic failed", e)

class TranslateIn(BaseModel):
    texts: list[str]
    lang: str = "en"

@app.post("/api/translate")
def translate_ui(b: TranslateIn):
    return {"translations": agents.translate_texts(b.texts, b.lang)}

class GradeIn(BaseModel):
    questions: list
    answers: list
    user: str = "demo"

@app.post("/api/diagnose/grade")
def diagnose_grade(b: GradeIn):
    r = agents.level_profiler_grade(b.questions, b.answers)
    services.save_event(b.user, "diagnostic", r)
    return r

class PracticeIn(BaseModel):
    doc_id: str | None = None
    title: str = ""
    text: str = ""
    lesson: str = ""
    source: str = "upload"
    level: str = "beginner"
    lang: str = "en"

@app.post("/api/practice")
def practice_from_content(b: PracticeIn):
    """Build Practice toolkit from an uploaded doc or a search-generated lesson."""
    if b.level not in P.LEVELS:
        raise HTTPException(400, "Invalid level. Use beginner, intermediate, advanced, or expert.")
    try:
        if b.doc_id:
            return agents.practice(doc_or_404(b.doc_id), b.level)
        lesson_text = b.lesson.strip()
        lesson_res = None
        if b.source == "search" and not lesson_text:
            lesson_res = agents.generate_lesson(b.title or b.text, b.text, level=b.level, lang=b.lang)
            lesson_text = lesson_res["lesson"]
            if b.lang not in ("en", "hinglish", "hi"):
                lesson_text = services.translate(lesson_text, b.lang)
        src_text = lesson_text or b.text or b.title
        if not src_text.strip():
            raise HTTPException(400, "No content available for practice.")
        res = agents.practice_from_text(src_text, b.level)
        if lesson_res is not None:
            res["lesson"] = lesson_text
            res["lesson_readability"] = {
                "before": readability.scores(lesson_res["original"]),
                "after": readability.scores(lesson_text),
            }
            res["tokens_used"] = lesson_res.get("tokens_used", 0)
        return res
    except Exception as e:
        _raise_model_error("Practice generation failed", e)

@app.get("/api/practice/{doc_id}")
def practice(doc_id: str, level: str = "beginner"):
    """Active Recall Toolkit: cheat sheet + flashcards + MCQs at the chosen level."""
    try:
        return agents.practice(doc_or_404(doc_id), level)
    except Exception as e:
        _raise_model_error("Practice generation failed", e)

class TtsIn(BaseModel):
    text: str

@app.post("/api/tts")
def tts(b: TtsIn):
    audio = services.tts(b.text)
    if not audio: raise HTTPException(503, "TTS unavailable (use browser speech fallback)")
    return Response(audio, media_type="audio/mpeg")

@app.post("/api/stt")
async def stt(audio: UploadFile = File(...)):
    return {"text": services.stt(await audio.read(), audio.content_type or "audio/webm")}

@app.get("/api/history/{user}")
def hist(user: str):
    return services.history(user)

# Serve the pre-built React UI so only ONE server (port 8000) is needed.
_static = pathlib.Path(__file__).resolve().parents[1] / "static"
if _static.exists():
    app.mount("/", StaticFiles(directory=_static, html=True), name="ui")
