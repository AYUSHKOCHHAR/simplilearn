# 🎓 SimpliLearn AI — Course Content Simplification Agent

Upload academic notes → slide between **Beginner → Intermediate → Advanced → Expert** and the *same* content is re-explained, fact-checked, and made interactive. Built on **IBM watsonx.ai (Granite)** + IBM Cloud Lite services.

## Architecture
```mermaid
flowchart LR
  U[Learner / Faculty] --> UI[React + Tailwind + Framer Motion]
  UI --> API[FastAPI on IBM Code Engine]
  API --> A[Analyzer Agent] & S[Simplifier Agent] & V[Verifier Agent] & T[Tutor Agent] & L[Level Profiler]
  A & S & V & T & L --> G[watsonx.ai: Granite Instruct]
  T --> E[Granite Embeddings + vector store]
  API --> COS[(IBM COS: uploads)]
  API --> CL[(IBM Cloudant: profiles, history)]
  API --> TR[Watson Language Translator] & TTS[Watson TTS] & STT[Watson STT]
```
Pipeline per request: **Analyzer** (topic, difficulty, jargon) → **Simplifier** (strict level prompt, see `backend/app/prompts.py`) → **Verifier** (flags fact drift) → optional **Translator**. Doubts go through **Tutor** (RAG, cites chunks `[1]`, answers only from retrieved context). **Level Profiler** generates a 5-question rising-difficulty quiz and grades it.

## Run locally (works with ZERO credentials — Demo Mode)
```bash
cp .env.example .env            # leave keys empty => MOCK_MODE auto
cd backend && pip install -r requirements.txt && uvicorn app.main:app --reload   # :8000
cd frontend && npm install && npm run dev                                         # :5173
# or: docker compose up --build   -> http://localhost:3000
```

## IBM Cloud Lite setup
1. **watsonx.ai**: create account → new project → copy *Project ID*; create an API key (IBM Cloud → Manage → Access → API keys). Set `WATSONX_URL` to your region, and pick a Granite instruct model ID available there into `GRANITE_MODEL_ID` (and an embedding model into `GRANITE_EMBED_MODEL_ID`). Associate a watsonx.ai Runtime (Lite) instance with the project.
2. **Cloudant (Lite)**: create instance → service credentials → `CLOUDANT_URL`, `CLOUDANT_APIKEY`; create DB named `simplilearn`.
3. **Cloud Object Storage (Lite)**: create instance + bucket → `COS_APIKEY`, `COS_INSTANCE_CRN`, `COS_ENDPOINT`, `COS_BUCKET`.
4. **Language Translator / Text to Speech / Speech to Text (Lite)**: create each → copy URL + API key into `.env`.
5. **Code Engine**: `ibmcloud ce project create -n simplilearn`, then `ibmcloud ce app create -n backend --build-source . --build-dockerfile backend/Dockerfile --env-from-secret simplilearn-env --port 8000` (create the secret from `.env`), same for `frontend` (point nginx `proxy_pass` at the backend URL).

**Fallbacks:** any failed Granite/embedding call drops to rule-based mock; missing Cloudant → in-memory; missing Translator → English; missing TTS → browser speech. The UI shows "DEMO MODE" when mock is active.

## Level rules (summary)
| Level | Vocabulary | Sentence cap | Analogy | Formulas |
|---|---|---|---|---|
| Beginner | everyday, no jargon | 15 words | yes (interest-based) | no |
| Intermediate | terms + inline definitions | 22 | if helpful | with plain reading |
| Advanced | full terminology | 30 | no | encouraged |
| Expert | precise, formal, concise | 35 | no | limitations/open problems |

## 3-minute demo script
1. **0:00** Problem: same textbook, wildly different learners. 
2. **0:20** Click *Thermodynamics* sample; hover yellow jargon (Jargon Buster).
3. **0:50** Drag the slider Beginner → Expert; show Complexity Meter and FK grade drop; point at Verifier ✅.
4. **1:30** Switch to Hinglish; pick *cricket* analogy; press 🔊 Listen.
5. **1:50** Ask "What is entropy?" → cited answer → *Explain again, simpler*.
6. **2:20** Generate Concept Map ("learn blue boxes first"); run the 5-question diagnostic → level auto-set, XP rises.
7. **2:45** Close: IBM stack, impact, roadmap.

## Pitch deck outline
Problem · Solution · Live demo · Agent architecture · IBM tech used (Granite, embeddings, Cloudant, COS, STT/TTS, Translator, Code Engine) · Responsible AI (grounding, Verifier, report button) · Impact & scalability · Future scope · Team.

## Evaluation
- **Readability:** mean Flesch-Kincaid grade drop (original vs Beginner/Intermediate) — shown live in the UI.
- **Learning:** pre/post quiz score difference on a simplified-vs-original control group.
- **Faithfulness:** % of outputs passing the Verifier; manual audit of 50 samples.
- **Satisfaction:** 5-point survey + "report incorrect" rate.

## Status & roadmap
Implemented: ingestion (PDF/DOCX/PPTX/TXT/paste/YouTube), 4-level simplifier, verifier, jargon tooltips, readability + complexity meter, RAG chatbot with citations + simpler/deeper, diagnostic quiz, concept map, multilingual + TTS, accessibility toggles, XP, mock mode, Docker.
Roadmap: flashcards/MCQ/PDF export, badges & leaderboard, learner dashboard charts, faculty confusion heatmap, STT mic button in UI (backend `/api/stt` is ready), persistent vector store (FAISS/Chroma).

Screenshots: `docs/` (add yours).
