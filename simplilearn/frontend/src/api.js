const j = async (r) => {
  if (!r.ok) {
    const body = await r.json().catch(() => ({}));
    const err = new Error(body.detail || r.statusText);
    err.status = r.status;
    throw err;
  }
  return r.json();
};
const post = (u, b) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then(j);

export const api = {
  health: () => fetch("/api/health").then(j),
  samples: () => fetch("/api/samples").then(j),
  clientDoc: (b) => post("/api/client-doc", b),
  smart: (b) => post("/api/smart", b),
  ask: (b) => post("/api/ask", b),
  ingest: (fd) => fetch("/api/ingest", { method: "POST", body: fd }).then(j),
  simplify: (b) => post("/api/simplify", b),
  lesson: (b) => post("/api/lesson", b),
  chat: (b) => post("/api/chat", b),
  concepts: (id, level = "beginner") => fetch(`/api/concept-map/${id}?level=${level}`).then(j),
  conceptsFromContent: (b) => post("/api/concept-map", b),
  practiceFromContent: (b) => post("/api/practice", b),
  quiz: (id, lang = "en") => fetch(`/api/diagnose/${id}?lang=${encodeURIComponent(lang)}`).then(j),
  grade: (b) => post("/api/diagnose/grade", b),
  translate: (texts, lang) => post("/api/translate", { texts, lang }),
  tts: (text) => fetch("/api/tts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) }).then((r) => { if (!r.ok) throw 0; return r.blob(); }),
};
