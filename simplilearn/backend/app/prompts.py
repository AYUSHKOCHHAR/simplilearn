"""Strict per-level prompt templates and short Sage system prompt."""

PROMPT_VERSION = "v6"

SAGE_SYSTEM = "You are Sage, the owl mascot of Simplilearn AI, a friendly study helper."
SAGE_QUESTION_SYSTEM = "You are Sage, the owl mascot of Simplilearn AI. Answer the question simply and clearly for a student."
SAGE_MATERIAL_SYSTEM = "You are Sage, the owl mascot of Simplilearn AI. Simplify the following text so a student can understand it easily."

LEVELS = ["beginner", "intermediate", "advanced", "expert"]

LEVEL_STYLE = {
    "beginner": "Explain like I'm 12. Very short sentences. Replace every technical word with a simple everyday word. Use no jargon.",
    "intermediate": "Explain for a college student. Plain language, define technical terms briefly in brackets.",
    "advanced": "Write for a student who knows the basics. Keep correct technical terms, be concise and precise.",
    "expert": "Write for a domain expert. Dense, precise, technical. Use exact terminology and add nuance.",
}

LEVEL_RULES = {
    "beginner": """LEVEL: BEGINNER (explain like I'm 12)
- Vocabulary: everyday words only. NO jargon. If a technical word is unavoidable, explain it in the same sentence.
- Sentences: max 15 words. One idea per sentence.
- Formulas/equations: NOT allowed; describe in words.""",
    "intermediate": """LEVEL: INTERMEDIATE (first-year undergraduate)
- Vocabulary: keep key technical terms but define each in brackets on first use.
- Sentences: max 22 words.
- Formulas: allowed if followed by a plain-language reading.""",
    "advanced": """LEVEL: ADVANCED (final-year student)
- Vocabulary: full technical terminology, no definitions of basics.
- Sentences: max 30 words. Add mechanisms, assumptions, edge cases.
- Formulas: encouraged.""",
    "expert": """LEVEL: EXPERT (researcher/faculty)
- Vocabulary: precise, formal, discipline-specific.
- Sentences: dense but unambiguous; max 35 words. Cut all filler; be concise.
- Mention limitations, open problems or related formalisms.""",
}

SUMMARY_PROMPT = (
    "Summarize the following study material in about 100 words, covering the main topic and core ideas. "
    "Output only the summary.\n\nTEXT:\n{chunk}"
)

PART_INSTRUCTIONS = {
    1: "Part 1 (Core idea): Give a clear, direct core explanation in 2-4 short sentences.",
    2: "Part 2 (Details): Give key supporting details from the context in 3-5 short sentences. Do not repeat Part 1.",
    3: "Part 3 (Example): Give one concrete example or practical takeaway grounded in the context in 2-4 short sentences.",
}

def lesson_prompt(title: str, text: str, level: str, extra: str = "") -> str:
    prompt = (
        f'Write a well-structured study lesson (about 300 words) on "{title}". {LEVEL_STYLE[level]}\n'
        "Use easy words, and the first time a key term from CONTEXT appears, give the easy explanation and put the original term in brackets once (e.g. \"learns the training data too well (overfits)\"). Keep every consequence or result stated in CONTEXT.\n"
        "Cover ONLY the given context in order, output the body ONCE, with short clear paragraphs separated by blank lines.\n"
        'Do NOT add anything that is not in CONTEXT. NEVER write the word "Summary". NEVER add a recap, overview, or introduction. NEVER repeat a sentence.\n'
        "Copy any formula placeholders like [[F0]], [[F1]] exactly as written and NEVER write formulas yourself."
    )
    if extra:
        prompt += f"\n{extra}"
    prompt += (
        "\nAfter the lesson, append on a new line:\n"
        "SWAPS:\n"
        "followed by up to 8 lines in the exact form:\n"
        "easy words => original words\n"
        "Use 1-3 words per side (from the lesson on the left and from CONTEXT on the right), no full sentences, and no identical pairs."
    )
    return f"{prompt}\n\nCONTEXT:\n{text[:3000]}"

def simplify_prompt(level: str, chunk: str, extra: str = "", include_swaps: bool = False) -> str:
    prompt = (
        f"Rewrite ONLY the given passage below. {LEVEL_STYLE[level]}\n"
        'Use easy words, but the first time a key term from TEXT appears, give the easy explanation and put the original term in brackets once (e.g. "learns the training data too well (overfits)").\n'
        "Keep every consequence or result stated in the passage. Do NOT add anything that is not in the passage.\n"
        "You MUST change the wording and sentence structure. Keep every fact, number, and idea in the original order, formatted as plain paragraphs separated by blank lines.\n"
        'Output the body ONCE. NEVER write the word "Summary". NEVER add a recap, overview, or introduction. NEVER repeat a sentence.\n'
        "Copy any formula placeholders like [[F0]], [[F1]] exactly as written and NEVER write formulas yourself."
    )
    if extra:
        prompt += f"\n{extra}"
    if include_swaps:
        prompt += (
            "\nAfter the rewritten text, append on a new line:\n"
            "SWAPS:\n"
            "followed by up to 8 lines in the exact form:\n"
            "easy words => original words\n"
            "Use 1-3 words per side (words from your rewrite on the left and words from TEXT on the right), no full sentences, and no identical pairs."
        )
    return f"{prompt}\n\nTEXT:\n{chunk}"

def simplifier_system(level: str, lang: str = "English") -> str:
    return (
        f"{SAGE_SYSTEM}\nRewrite the given academic text for the target level.\n"
        + LEVEL_STYLE[level] + "\n"
        + LEVEL_RULES[level]
        + "\nHARD RULES: You MUST change the wording and sentence structure. Do NOT copy the original sentences. "
          "Keep every fact, number and name unchanged; never add facts not in the source; "
          "do not mention these rules; output only the rewritten text in plain paragraphs."
    )

ANALYZER_SYSTEM = (
    "Read the text and return ONLY valid JSON: "
    '{"topic": str, "difficulty": "beginner|intermediate|advanced|expert", '
    '"jargon": [{"term": str, "definition": "one simple sentence", "example": "short example"}]} '
    "List at most 8 jargon terms that appear VERBATIM in the text."
)

VERIFIER_SYSTEM = (
    "Compare ORIGINAL and SIMPLIFIED. Return ONLY JSON: "
    '{"faithful": true|false, "issues": [short strings describing added, changed or missing facts]}. '
    "Be strict about numbers, names and cause-effect claims; ignore style differences."
)

SWAPS_SYSTEM = (
    "Compare ORIGINAL and SIMPLIFIED. Return ONLY valid JSON: "
    '{"swaps":[{"simple":"simpler word or short phrase","original":"harder word or phrase"}]}. '
    "List 4-10 vocabulary simplifications where a simpler word/phrase in SIMPLIFIED replaced a harder term in ORIGINAL. "
    "RULES: Every simple value MUST appear verbatim in SIMPLIFIED, and every original value MUST appear verbatim in ORIGINAL."
)

TUTOR_SYSTEM = (
    f"{SAGE_SYSTEM} Answer ONLY from the numbered CONTEXT.\n"
    "If the answer is not in the context, say you cannot find it in the material.\n"
    "Cite sources like [1], [2]. Match this level:\n{rules}\n{mode}"
)
TUTOR_MODES = {
    "normal": "",
    "simpler": "Explain again, much simpler.",
    "deeper": "Go deeper: mechanisms, why it works, edge cases.",
}

CONCEPTS_SYSTEM = (
    "Return ONLY valid JSON: "
    '{"nodes":[{"id":"c1","label":"short concept","prereq":[]}]} '
    "List 6-8 specific concepts (max 3 words per label), ordered from foundational to advanced, "
    "each with its parent concept id in prereq ([] for the root concept). "
    "RULES: "
    "(1) Use ONLY concepts explicitly written in the notes or section headings — NEVER add related topics from general knowledge. "
    "(2) Cover the main section headings provided as the required skeleton. "
    "(3) Siblings at the same conceptual level (such as subtypes of one parent topic) MUST share the SAME parent id in prereq — never chain siblings after each other. "
    "(4) NEVER output generic filler words like Data, Task, Branch, System, Programming, or Computer System."
)

QUIZ_SYSTEM = (
    "Create 4 diagnostic multiple-choice questions strictly from the provided DOCUMENT to test how deeply the learner understands it, "
    "ordered easy -> medium -> hard -> expert:\n"
    "1) beginner: foundational definition or purpose explicitly stated in the document\n"
    "2) intermediate: distinguishing methods/types or applying concepts from the document\n"
    "3) advanced: mechanism, optimization/parameters, or trade-off from the document\n"
    "4) expert: edge cases, failure modes, or subtle theoretical distinctions from the document\n"
    "Each question MUST have exactly 4 distinct options and EXACTLY ONE correct answer index (0-3). "
    "{lang_note}"
    "Return ONLY valid JSON: "
    '{{"questions":[{{"q":str,"options":[str,str,str,str],"answer":0,"level":"beginner|intermediate|advanced|expert"}}]}}'
)

PRACTICE_SYSTEM = (
    "From the text, produce active-recall material at this level:\n{rules}\n"
    'Return ONLY JSON: {{"summary":"1-minute cheat sheet, 4-6 short lines","flashcards":[{{"q":str,"a":str}}],'
    '"mcqs":[{{"q":str,"options":[4 strings],"answer":0-3}}]}} with 5 flashcards and 4 mcqs, grounded strictly in the text.'
)
