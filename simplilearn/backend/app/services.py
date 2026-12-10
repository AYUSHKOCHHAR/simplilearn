"""Optional IBM services (Cloudant, COS, Translator, TTS). Each degrades gracefully."""
import logging, time
from . import config as C
log = logging.getLogger("services")
_events: list[dict] = []   # in-memory fallback for Cloudant
LANGS = {"en": None, "hi": "en-hi", "bn": "en-bn", "ta": "en-ta", "te": "en-te", "mr": "en-mr", "gu": "en-gu"}

def save_event(user: str, kind: str, payload: dict):
    doc = {"user": user, "kind": kind, "ts": time.time(), **payload}
    _events.append(doc)
    if C.env("CLOUDANT_URL") and C.env("CLOUDANT_APIKEY"):
        try:
            from ibmcloudant.cloudant_v1 import CloudantV1, Document
            from ibm_cloud_sdk_core.authenticators import IAMAuthenticator
            c = CloudantV1(authenticator=IAMAuthenticator(C.env("CLOUDANT_APIKEY")))
            c.set_service_url(C.env("CLOUDANT_URL"))
            c.post_document(db="simplilearn", document=Document(**doc))
        except Exception as e:
            log.warning("Cloudant write failed: %s", e)

def history(user: str):
    return [e for e in _events if e["user"] == user]

def upload_cos(name: str, data: bytes):
    if not C.env("COS_APIKEY"): return None
    try:
        import ibm_boto3
        from ibm_botocore.client import Config
        cos = ibm_boto3.client("s3", ibm_api_key_id=C.env("COS_APIKEY"),
                               ibm_service_instance_id=C.env("COS_INSTANCE_CRN"),
                               config=Config(signature_version="oauth"), endpoint_url=C.env("COS_ENDPOINT"))
        cos.put_object(Bucket=C.env("COS_BUCKET"), Key=name, Body=data)
        return name
    except Exception as e:
        log.warning("COS upload failed: %s", e); return None

def translate(text: str, lang: str) -> str:
    """Hinglish is produced by Granite directly (see main.py); other languages use Watson Language Translator."""
    model = LANGS.get(lang)
    if not model or not C.env("TRANSLATOR_APIKEY"): return text
    try:
        from ibm_watson import LanguageTranslatorV3
        from ibm_cloud_sdk_core.authenticators import IAMAuthenticator
        t = LanguageTranslatorV3(version="2018-05-01", authenticator=IAMAuthenticator(C.env("TRANSLATOR_APIKEY")))
        t.set_service_url(C.env("TRANSLATOR_URL"))
        return t.translate(text=text, model_id=model).get_result()["translations"][0]["translation"]
    except Exception as e:
        log.warning("Translator failed: %s", e); return text

def tts(text: str, voice: str = "en-US_AllisonV3Voice") -> bytes | None:
    if not C.env("TTS_APIKEY"): return None
    try:
        from ibm_watson import TextToSpeechV1
        from ibm_cloud_sdk_core.authenticators import IAMAuthenticator
        s = TextToSpeechV1(authenticator=IAMAuthenticator(C.env("TTS_APIKEY")))
        s.set_service_url(C.env("TTS_URL"))
        return s.synthesize(text[:2000], accept="audio/mp3", voice=voice).get_result().content
    except Exception as e:
        log.warning("TTS failed: %s", e); return None

def stt(audio: bytes, content_type: str = "audio/webm") -> str:
    if not C.env("STT_APIKEY"): return ""
    try:
        from ibm_watson import SpeechToTextV1
        from ibm_cloud_sdk_core.authenticators import IAMAuthenticator
        s = SpeechToTextV1(authenticator=IAMAuthenticator(C.env("STT_APIKEY")))
        s.set_service_url(C.env("STT_URL"))
        r = s.recognize(audio=audio, content_type=content_type).get_result()
        return " ".join(x["alternatives"][0]["transcript"] for x in r["results"])
    except Exception as e:
        log.warning("STT failed: %s", e); return ""
