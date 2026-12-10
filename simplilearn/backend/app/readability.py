import re

def _syll(w):
    w = w.lower(); n = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and n > 1: n -= 1
    return max(n, 1)

def scores(text: str) -> dict:
    words = re.findall(r"[A-Za-z']+", text)
    sents = max(len(re.findall(r"[.!?]+", text)), 1)
    if not words: return {"fk_grade": 0, "reading_ease": 0, "complexity": 0}
    syl = sum(_syll(w) for w in words)
    wps, spw = len(words) / sents, syl / len(words)
    grade = 0.39 * wps + 11.8 * spw - 15.59
    ease = 206.835 - 1.015 * wps - 84.6 * spw
    return {"fk_grade": round(grade, 1), "reading_ease": round(ease, 1),
            "complexity": int(max(0, min(100, grade * 6)))}  # 0-100 meter
