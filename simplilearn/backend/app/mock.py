"""Rule-based stand-in for Granite so the demo never breaks when quota runs out."""
import json, re

GLOSSARY = {
    "algorithm": "a set of step-by-step instructions", "entropy": "a measure of how messy or spread-out energy is",
    "thermodynamic": "heat-and-energy", "microscopic": "too small to see", "macroscopic": "big enough to see", "spontaneous": "happening on its own", "constitution": "the country's main rulebook",
    "fundamental rights": "basic rights every citizen has", "supervised learning": "learning from examples that already have answers",
    "gradient descent": "taking small steps downhill to find the best answer", "overfitting": "memorising instead of understanding",
    "judicial review": "courts checking whether a law follows the constitution", "equilibrium": "a calm balanced state",
}

def _sentences(t): return [s.strip() for s in re.split(r"(?<=[.!?])\s+", t) if s.strip()]

def reply(task, ctx):
    text = ctx.get("text", "")
    if task == "simplify":
        level = ctx.get("level", "beginner")
        if level in ("advanced", "expert"):
            return text
        out_paras = []
        for para in re.split(r"\n\s*\n", text.strip()):
            p = para.strip()
            if not p:
                continue
            if re.fullmatch(r"\[\[F\d+\]\]", p):
                out_paras.append(p)
                continue
            p_out = p
            for k in sorted(GLOSSARY, key=len, reverse=True):
                phrase = GLOSSARY[k]
                def swap(m, phrase=phrase):
                    art = m.group(1)
                    before = m.string[:m.start()].rstrip()
                    start = not before or before[-1] in ".!?"
                    if art and not phrase.startswith(("the ", "a ", "an ")):
                        phrase = art + phrase
                    return phrase[0].upper() + phrase[1:] if start else phrase
                p_out = re.sub(r"\b(the\s+)?" + k + r"s?\b", swap, p_out, count=1, flags=re.I)
            out_paras.append(p_out)
        return "\n\n".join(out_paras)
    if task == "analyze":
        low = text.lower()
        known = [{"term": k, "definition": v[0].upper() + v[1:] + ".", "example": f"Everyday example: think of how '{k}' shows up around you."}
                 for k, v in GLOSSARY.items() if k in low]
        have = {k["term"] for k in known}
        words = sorted({w.strip(",.()") for w in text.split() if len(w.strip(",.()")) >= 11 and w.strip(",.()").isalpha()}, key=len, reverse=True)
        extra = [{"term": w, "definition": f"A technical term ('{w}') used in this material.", "example": "See how the passage uses it."}
                 for w in words if w.lower() not in have][: max(0, 6 - len(known))]
        return json.dumps({"topic": " ".join(text.split()[:7]), "difficulty": "advanced", "jargon": known + extra})
    if task == "practice":
        jg = ctx.get("jargon", []) or [{"term": "Key idea", "definition": "The main concept of this passage."}]
        defs = list(dict.fromkeys(j["definition"] for j in jg))
        cards = [{"q": f"What is {j['term']}?", "a": j["definition"]} for j in jg[:5]]
        mcqs = []
        for i, j in enumerate(jg[:4]):
            wrong = [d for d in defs if d != j["definition"]][:3]
            wrong += ["It is unrelated to this topic.", "It only applies to computers.", "None of the above."][: 3 - len(wrong)]
            opts = wrong[:i % 4] + [j["definition"]] + wrong[i % 4:3]
            mcqs.append({"q": f"Which best describes {j['term']}?", "options": opts, "answer": opts.index(j["definition"])})
        return json.dumps({"summary": " ".join(_sentences(text)[:3]), "flashcards": cards, "mcqs": mcqs})
    if task == "verify":
        return json.dumps({"faithful": True, "issues": []})
    if task == "chat":
        chunks = ctx.get("chunks", [])
        return (chunks[0][:350] + " [1]") if chunks else "I cannot find this in the material."
    if task == "concepts":
        caps = list(dict.fromkeys(re.findall(r"\b[A-Z][a-z]{3,}(?: [a-z]{3,})?", text)))[:7] or ["Basics", "Core idea", "Application"]
        nodes = [{"id": f"c{i+1}", "label": c, "prereq": [f"c{i}"] if i else []} for i, c in enumerate(caps)]
        return json.dumps({"nodes": nodes})
    if task == "quiz":
        lv = ["beginner", "beginner", "intermediate", "advanced", "expert"]
        qs = [{"q": f"Demo question {i+1}: which statement best describes the topic?", "options": ["A", "B", "C", "D"],
               "answer": i % 4, "level": lv[i]} for i in range(5)]
        return json.dumps({"questions": qs})
    return "OK"
