"""Thin wrapper over watsonx.ai (Granite chat). Raises clear errors including 429 rate-limit detection."""
import importlib.metadata
import json, logging, re, sys
from . import config as C, mock

log = logging.getLogger("granite")
_llm = None

class RateLimitError(RuntimeError):
    """Raised when IBM watsonx.ai returns HTTP 429 or token/quota exhaustion."""

def est_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)

def watsonx_version() -> str | None:
    try:
        import ibm_watsonx_ai  # noqa: F401
        return getattr(ibm_watsonx_ai, "__version__", None) or importlib.metadata.version("ibm-watsonx-ai")
    except Exception:
        return None

def _missing_sdk_error() -> RuntimeError:
    return RuntimeError(
        f"ibm-watsonx-ai is not installed in this Python environment (python path: {sys.executable}). "
        "Run: python -m pip install -r requirements.txt"
    )

def _creds():
    try:
        from ibm_watsonx_ai import Credentials
    except ImportError as e:
        raise _missing_sdk_error() from e
    return Credentials(url=C.WX_URL, api_key=C.WX_KEY)

def _get_llm():
    global _llm
    if _llm is None:
        try:
            from ibm_watsonx_ai.foundation_models import ModelInference
        except ImportError as e:
            raise _missing_sdk_error() from e
        _llm = ModelInference(model_id=C.LLM_ID, credentials=_creds(), project_id=C.WX_PROJECT)
    return _llm

def _is_rate_or_quota_error(err: Exception) -> bool:
    msg = str(err).lower()
    return any(k in msg for k in ("429", "rate limit", "too many requests", "quota", "token limit", "tokens_exceeded"))

def chat(system: str, user: str, task: str = "generic", ctx: dict | None = None,
         max_tokens: int | None = None, temperature: float = 0.3,
         stop_sequences: list[str] | None = None,
         history: list[dict] | None = None) -> str:
    ctx = ctx or {}
    if C.mock():
        return mock.reply(task, ctx)
    if max_tokens is None:
        max_tokens = 300
    params: dict = {"max_tokens": max_tokens, "temperature": temperature}
    if stop_sequences:
        params["stop_sequences"] = stop_sequences
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": user})
    try:
        res = _get_llm().chat(messages=messages, params=params)
        out = res["choices"][0]["message"]["content"].strip()
        if not out:
            raise RuntimeError("Model returned an empty response.")
        return out
    except RateLimitError:
        raise
    except Exception as e:
        log.error("Granite call failed: %s", e)
        if _is_rate_or_quota_error(e):
            raise RateLimitError("I need a short rest, please try again in a moment") from e
        raise RuntimeError(f"Granite call failed: {e}") from e

def chat_json(system, user, task, ctx=None, **kw):
    raw = chat(system, user, task, ctx, **kw)
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError as e:
        if C.mock() and task in ("analyze", "concepts", "quiz", "verify", "practice"):
            return json.loads(mock.reply(task, ctx or {}))
        raise RuntimeError(f"Model returned invalid JSON for {task}: {e}") from e
