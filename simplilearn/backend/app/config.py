"""Central config. Everything comes from environment variables (.env)."""
import os, pathlib
from dotenv import load_dotenv
load_dotenv(pathlib.Path(__file__).resolve().parents[2] / ".env")
load_dotenv()

def env(k, d=""):
    return os.getenv(k, d)

WX_URL = env("WATSONX_URL", "https://us-south.ml.cloud.ibm.com")
WX_KEY = env("WATSONX_APIKEY")
WX_PROJECT = env("WATSONX_PROJECT_ID")
LLM_ID = env("GRANITE_MODEL_ID", "ibm/granite-3-3-8b-instruct")
EMB_ID = env("GRANITE_EMBED_MODEL_ID", "ibm/granite-embedding-278m-multilingual")

def mock() -> bool:
    """Mock mode = demo-safe fallback when quota/credentials are missing."""
    m = env("MOCK_MODE", "auto").lower()
    if m == "true":
        return True
    if m == "false":
        return False
    return not (WX_KEY and WX_PROJECT)
