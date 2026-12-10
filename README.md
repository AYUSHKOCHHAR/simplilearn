# 🎓 SimpliLearn AI

An AI-powered study assistant built with **IBM Granite on watsonx.ai**, **FastAPI**, and **React + Vite**. Upload lecture notes (`PDF`, `DOCX`, `PPTX`, `TXT`), paste study material, or ask any question — and learn at **4 adaptive levels** (**Beginner → Intermediate → Advanced → Expert**) with **Sage**, the owl study mascot.

🔗 **Live Demo:** https://simplilearn-g8sr.onrender.com

---

## ✨ Key Features

- **4-Level Adaptive Simplification (`Learn` tab):**
  - Rewrites notes section by section in their original order at **Beginner**, **Intermediate**, **Advanced**, or **Expert** levels.
  - Preserves technical terms in brackets on first mention and supports **English** and **हिन्दी (Hindi)**.
- **Formula & Number Integrity:**
  - Automatically rejoins broken multi-line formulas, superscripts (`^2`), and subscripts (`y_i`, `y_pred,i`) during extraction.
  - Protects formulas with `[[F0]]` placeholders before calling Granite, renders them in horizontally scrollable `<code class="formula">` blocks, and verifies `"Numbers and formulas match"` (or flags `"Check formulas"`).
- **Hover-Only Vocabulary Swaps:**
  - Replaced difficult terms remain clean inline text and highlight in yellow with an `"Original: ..."` tooltip on hover, keyboard focus, or tap.
- **3-Part Sage Q&A (`Ask` tab):**
  - Token-budgeted RAG (`MAX_INPUT_TOKENS = 2000`, top-2 keyword-scored chunks, cached ~100-word summary) answering in 3 concise parts with **Continue**, **Explain again, simpler**, and **Go deeper**.
- **Interactive Concept Map (`Map` tab):**
  - Extracts section-grounded prerequisite trees (with wrapped node labels and dark/light themed horizontal scrolling).
- **Active Recall & Level Finder (`Practice` tab):**
  - Generates a 1-minute cheat sheet, flip flashcards, and MCQs, plus a 4-question adaptive diagnostic quiz (**Not sure of your level?**).
- **Browser History & Accessibility:**
  - Saves workspaces and full chat history locally in `localStorage` (`History` & `Progress` tabs), with **Light/Dark mode**, **`A− / A+` text scaling (80%–150%)**, **Dyslexia-friendly font**, and **Text-to-Speech (Listen / Stop)**.
- **Demo / Mock Fallback (`MOCK_MODE`):**
  - Works out of the box even without live IBM credentials (`MOCK_MODE=true` or `auto` when keys are missing).

---

## 🛠 Tech Stack

- **Frontend:** React 18, Vite, Tailwind CSS, Framer Motion, `pdf.js`, `mammoth.js`, `JSZip`
- **Backend:** FastAPI, Uvicorn, Python 3.11, `ibm-watsonx-ai`, `pypdf`, `python-docx`, `python-pptx`
- **AI Models:** IBM Granite (`ibm/granite-4-h-small` / configurable via `GRANITE_MODEL_ID`) on **watsonx.ai**

---

## 📁 Project Structure

```text
simplilearn-ai/
├── .gitignore
├── README.md
└── simplilearn/
    ├── .env.example
    ├── docker-compose.yml
    ├── start.bat
    ├── data/samples/             # Built-in sample topics
    ├── frontend/                 # Vite + React source (builds to backend/static)
    └── backend/
        ├── app/
        │   ├── main.py           # FastAPI routes & static UI serving
        │   ├── agents.py         # Section simplifier, formula masking, RAG, verifier
        │   ├── prompts.py        # Per-level prompt templates
        │   ├── ingest.py         # Text cleaning & multi-line formula restoration
        │   ├── granite.py        # IBM watsonx.ai wrapper & rate-limit handling
        │   ├── mock.py           # Offline demo fallback
        │   ├── rag.py            # Word chunking & keyword retrieval
        │   ├── readability.py    # Flesch-Kincaid grade scoring
        │   └── config.py         # Environment config
        ├── static/               # Pre-built production React bundle
        ├── Dockerfile
        └── requirements.txt
```

---

## 🚀 Run Locally

### 1. Configure Environment
```bash
cd simplilearn
cp .env.example .env
```
Add your IBM watsonx.ai credentials in `simplilearn/.env` (or leave empty / set `MOCK_MODE=true` for offline demo mode):
```env
WATSONX_URL=https://eu-de.ml.cloud.ibm.com
WATSONX_APIKEY=your_api_key
WATSONX_PROJECT_ID=your_project_id
GRANITE_MODEL_ID=ibm/granite-4-h-small
GRANITE_EMBED_MODEL_ID=ibm/granite-embedding-278m-multilingual
MOCK_MODE=auto
```

### 2. Start Backend (serves both API & built UI on port 8000)
```bash
cd simplilearn/backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000
```
Open **http://127.0.0.1:8000** in your browser.

### Optional: Frontend Dev Server
```bash
cd simplilearn/frontend
npm install
npm run dev      # runs on http://localhost:5173
npm run build    # outputs production bundle to ../backend/static
```

---

## ☁️ Deploy on Render

1. Connect this GitHub repository on [Render](https://render.com) as a **Web Service**.
2. **Root Directory:** `simplilearn/backend`
3. **Build Command:** `pip install -r requirements.txt`
4. **Start Command:** `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`
5. Add `PYTHON_VERSION=3.11.9` and your `.env` keys under **Environment Variables**.
