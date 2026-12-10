import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { motion, AnimatePresence } from "framer-motion";
import { api } from "./api";
import { LEVELS, META, AHA, BUILTIN_SAMPLES, grade } from "./data";
import { extractFileText, normalizeExtractedStructure } from "./extract";
import { Card, Dial, Mascot, Toast } from "./ui";

const LANGS = { en: "English", hi: "हिन्दी" };
const TABS = [
  ["learn", "📖 Learn"],
  ["ask", "💬 Ask"],
  ["map", "🗺️ Map"],
  ["practice", "🎴 Practice"],
  ["progress", "📈 Progress"],
];
const SESSION_TOKEN_WARN = 8000;
const HISTORY_KEY = "simplilearn_history";
const SRC_KEY_PREFIX = "simplilearn_src_";
const MAX_SAVED_SRC_CHARS = 200000;
const MAP_CACHE_KEY = "simplilearn_map_cache";
const TEXT_SCALE_KEY = "simplilearn_text_scale";
const MIN_TEXT_SCALE = 0.8;
const MAX_TEXT_SCALE = 1.5;
const STEP_TEXT_SCALE = 0.1;

function loadTextScale() {
  try {
    const raw = localStorage.getItem(TEXT_SCALE_KEY);
    const val = raw ? parseFloat(raw) : 1;
    if (Number.isFinite(val)) {
      return Math.min(MAX_TEXT_SCALE, Math.max(MIN_TEXT_SCALE, Math.round(val * 10) / 10));
    }
  } catch {}
  return 1;
}

function applyTextScale(scale) {
  try {
    document.documentElement.style.setProperty("--text-scale", String(scale));
  } catch {}
}

applyTextScale(loadTextScale());
const getPlaceholder = (hasDoc) => (hasDoc ? "Ask me anything" : "Ask any question, paste text, or upload a file");
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");

function loadSavedHistory() {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed
      .map((item) => ({
        ...item,
        chats: Array.isArray(item.chats) ? item.chats : [],
        updatedAt: item.updatedAt || item.createdAt || new Date().toISOString(),
      }))
      .sort((a, b) => new Date(b.updatedAt || b.createdAt || 0) - new Date(a.updatedAt || a.createdAt || 0));
  } catch {
    return [];
  }
}

function loadMapCache() {
  try {
    const raw = localStorage.getItem(MAP_CACHE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

function persistMapCache(obj) {
  try {
    localStorage.setItem(MAP_CACHE_KEY, JSON.stringify(obj));
  } catch {
    try {
      const keys = Object.keys(obj).slice(-20);
      localStorage.setItem(MAP_CACHE_KEY, JSON.stringify(Object.fromEntries(keys.map((k) => [k, obj[k]]))));
    } catch {}
  }
}

function getMapCacheKey(content, docObj, lv, lg) {
  const src = content?.source || (docObj?.doc_id ? "upload" : "search");
  const title = (content?.title || docObj?.name || "").trim().slice(0, 80).toLowerCase();
  const text = (content?.text || docObj?.text || "").trim().slice(0, 120);
  return src === "search" ? `${src}|${title}|${lv}|${lg}` : `${src}|${title}|${text}|${lv}|${lg}`;
}

function persistSavedHistory(items) {
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(items));
    return true;
  } catch {
    // Gracefully trim oldest items if localStorage quota (~5MB) is reached
    for (const limit of [25, 10, 3]) {
      try {
        localStorage.setItem(HISTORY_KEY, JSON.stringify(items.slice(0, limit)));
        return true;
      } catch {}
    }
    return false;
  }
}

function saveFullSource(entryId, fullText) {
  if (!entryId || !fullText) return false;
  try {
    localStorage.setItem(`${SRC_KEY_PREFIX}${entryId}`, String(fullText).slice(0, MAX_SAVED_SRC_CHARS));
    return true;
  } catch {
    return false;
  }
}

function loadFullSource(entryId) {
  if (!entryId) return "";
  try {
    return localStorage.getItem(`${SRC_KEY_PREFIX}${entryId}`) || "";
  } catch {
    return "";
  }
}

function removeFullSource(entryId) {
  if (!entryId) return;
  try {
    localStorage.removeItem(`${SRC_KEY_PREFIX}${entryId}`);
  } catch {}
}

function clearAllFullSources(entries = []) {
  entries.forEach((item) => removeFullSource(item.id));
  try {
    for (let i = localStorage.length - 1; i >= 0; i -= 1) {
      const k = localStorage.key(i);
      if (k && k.startsWith(SRC_KEY_PREFIX)) localStorage.removeItem(k);
    }
  } catch {}
}

const _SWAPS_MARKER_RE = /(?:^|\n)\s*swaps(?:_json)?\s*:|\bswaps_json\s*:|\bSWAPS\s*:/;
const _SWAP_ARROW_RE = /\s*(?:=>|->|→)\s*/;
const _FORMULA_LINE_RE = /(?:[+\-*/^_∑Σ∏√∫≤≥≠≈×÷±]|_[A-Za-z0-9]|\^\d|\([^)]*[/+\-*^][^)]*\))/;
const _ORIG_HEADING_RE = /^(?:\d+(?:\.\d+)*[.):\-]\s+\S.+|#{1,4}\s+\S.+)$/;

function isFormulaLine(line = "") {
  const s = String(line || "").replace(/\s+/g, " ").trim();
  if (!s || s.length > 260 || !s.includes(" = ")) return false;
  let bal = 0;
  for (const ch of s) {
    if (ch === "(") bal += 1;
    else if (ch === ")") bal -= 1;
  }
  return _FORMULA_LINE_RE.test(s) || bal > 0;
}

function firstNonEmptyLine(text = "", fallback = "") {
  const first = (String(text || "").split(/\r?\n/).map((l) => l.trim()).find(Boolean)) || "";
  if (!first) return fallback;
  const looksLikeTitle = (
    first.length <= 90 &&
    first.split(/\s+/).length <= 12 &&
    !/[.!?।]$/.test(first) &&
    !isFormulaLine(first)
  );
  if (looksLikeTitle) return first;
  if (fallback && fallback !== "pasted-text") return fallback;
  const words = first.split(/\s+/);
  return words.length > 7 ? `${words.slice(0, 7).join(" ")}…` : first;
}

function ensureFormulaBlankLines(text = "", formulas = []) {
  const formulaSet = new Set(
    (Array.isArray(formulas) ? formulas : []).map((f) => String(f || "").replace(/\s+/g, " ").trim()).filter(Boolean)
  );
  let src = restoreFormulaText(text, formulas);
  for (const f of formulaSet) {
    const escF = f.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    src = src.replace(new RegExp(`([^\\n])\\s*(${escF})`, "g"), "$1\n\n$2");
    src = src.replace(new RegExp(`(${escF})\\s*([^\\n])`, "g"), "$1\n\n$2");
  }
  const out = [];
  for (const rawLn of src.split(/\r?\n/)) {
    const ln = rawLn.trim();
    if (!ln) {
      if (out.length && out[out.length - 1] !== "") out.push("");
      continue;
    }
    const isF = isFormulaLine(ln) || formulaSet.has(ln.replace(/\s+/g, " "));
    if (isF && out.length && out[out.length - 1] !== "") out.push("");
    out.push(ln);
    if (isF) out.push("");
  }
  return out.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

function restoreFormulaText(text = "", formulas = []) {
  const str = String(text || "");
  if (!Array.isArray(formulas) || !formulas.length) return str;
  return str
    .replace(/^(\s*)\[\[F(\d+)\]\]\s*\.?\s*$/gm, (m, sp, idx) => (formulas[Number(idx)] ? `${sp}${formulas[Number(idx)]}` : m))
    .replace(/\[\[F(\d+)\]\]/g, (m, idx) => formulas[Number(idx)] || m);
}

function normalizeDigitsClient(text = "") {
  return String(text || "")
    .replace(/[०-९]/g, (d) => String(d.charCodeAt(0) - 0x0966))
    .replace(/(?<=\d),(?=\d)/g, "");
}

function checkFormulasClient(origText = "", lessonText = "", formulas = []) {
  const src = String(origText || "").trim();
  const simp = String(lessonText || "").trim();
  if (!src || !simp) return true;
  const simpWs = simp.replace(/\s+/g, " ");
  const srcLines = src.split("\n").map((l) => l.trim()).filter(isFormulaLine);
  const allFormulas = [...new Set([...(formulas || []), ...srcLines].map((f) => String(f || "").replace(/\s+/g, " ").trim()).filter(Boolean))];
  for (let i = 0; i < allFormulas.length; i += 1) {
    const f = allFormulas[i];
    if (!simpWs.includes(f) && !simp.includes(`[[F${i}]]`)) return false;
  }
  const srcNums = new Set(normalizeDigitsClient(src).replace(/\[\[F\d+\]\]/g, " ").match(/\b\d+(?:\.\d+)?/g) || []);
  const simpNums = new Set(normalizeDigitsClient(restoreFormulaText(simp, allFormulas)).replace(/\[\[F\d+\]\]/g, " ").match(/\b\d+(?:\.\d+)?/g) || []);
  for (const n of srcNums) {
    if (!simpNums.has(n)) return false;
  }
  return true;
}

function normLoose(s = "") {
  return String(s || "")
    .toLowerCase()
    .replace(/[\p{P}\p{S}]+/gu, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function stemWord(w = "") {
  if (!/^[a-z]{4,}$/.test(w)) return w;
  for (const suf of ["ing", "ed", "es", "s"]) {
    if (w.endsWith(suf) && w.length - suf.length >= 2) {
      return w.slice(0, -suf.length);
    }
  }
  return w;
}

function stemLoose(s = "") {
  const n = normLoose(s);
  return n ? n.split(" ").map(stemWord).join(" ") : "";
}

function looseContains(haystack = "", needle = "") {
  const hNorm = normLoose(haystack);
  const nNorm = normLoose(needle);
  if (!hNorm || !nNorm) return false;
  if (` ${hNorm} `.includes(` ${nNorm} `) || hNorm.includes(nNorm)) return true;
  const hStem = stemLoose(haystack);
  const nStem = stemLoose(needle);
  return Boolean(nStem) && (` ${hStem} `.includes(` ${nStem} `) || hStem.includes(nStem));
}

function validateSwapList(items = [], lessonText = "", sourceText = "") {
  if (!Array.isArray(items) || !String(lessonText || "").trim() || !String(sourceText || "").trim()) return [];
  const valid = [];
  const seen = new Set();
  for (const s of items) {
    if (!s || typeof s !== "object") continue;
    const simple = String(s.simple || "").replace(/\s+/g, " ").trim().replace(/^["'`.,;:]+|["'`.,;:]+$/g, "");
    const original = String(s.original || "").replace(/\s+/g, " ").trim().replace(/^["'`.,;:]+|["'`.,;:]+$/g, "");
    const sNorm = normLoose(simple);
    const oNorm = normLoose(original);
    if (!sNorm || !oNorm || sNorm === oNorm || stemLoose(simple) === stemLoose(original)) continue;
    if (sNorm.split(/\s+/).length > 3 || oNorm.split(/\s+/).length > 3) continue;
    if (seen.has(sNorm)) continue;
    if (looseContains(lessonText, simple) && looseContains(sourceText, original)) {
      seen.add(sNorm);
      valid.push({ simple, original });
      if (valid.length >= 10) break;
    }
  }
  return valid;
}

function parseSwapsBlock(after = "") {
  const items = [];
  if (!after) return items;
  if (after.includes("[") || after.includes("{")) {
    try {
      const arrMatch = /\[[\s\S]*\]/.exec(after);
      const jsonVal = JSON.parse(arrMatch ? arrMatch[0] : after);
      if (Array.isArray(jsonVal)) {
        jsonVal.forEach((it) => { if (it && typeof it === "object") items.push(it); });
      }
    } catch {
      const objRe = /\{[^{}]*\}/g;
      let m;
      while ((m = objRe.exec(after)) !== null) {
        try {
          const obj = JSON.parse(m[0]);
          if (obj && typeof obj === "object") items.push(obj);
        } catch {}
      }
    }
  }
  for (const rawLn of after.split(/\r?\n/)) {
    let ln = rawLn.trim();
    if (!ln || /^[{}\[\]]/.test(ln)) continue;
    ln = ln.replace(/^(?:[-*•]+|\d+[.)])\s*/, "").trim();
    const arrowM = _SWAP_ARROW_RE.exec(ln);
    if (!arrowM) continue;
    const left = ln.slice(0, arrowM.index).trim().replace(/^["'`]+|["'`]+$/g, "");
    const right = ln.slice(arrowM.index + arrowM[0].length).trim().replace(/^["'`]+|["'`]+$/g, "");
    if (left && right) items.push({ simple: left, original: right });
  }
  return items;
}

function splitSwapsOutput(raw = "", sourceText = "") {
  const str = String(raw || "");
  const match = _SWAPS_MARKER_RE.exec(str);
  if (!match) return { text: str, swaps: [], rawCount: 0 };
  const cleanText = str.slice(0, match.index).trim();
  const after = str.slice(match.index + match[0].length).trim();
  const rawItems = parseSwapsBlock(after);
  return {
    text: cleanText,
    swaps: validateSwapList(rawItems, cleanText, sourceText),
    rawCount: rawItems.length,
  };
}

function unwrapLessonSwaps(root) {
  if (!root) return;
  const marks = root.querySelectorAll("mark.swap");
  marks.forEach((m) => {
    const parent = m.parentNode;
    if (!parent) return;
    while (m.firstChild) parent.insertBefore(m.firstChild, m);
    parent.removeChild(m);
  });
  root.normalize();
}

function buildWholeWordRegex(phrase = "", stemmed = false) {
  const words = String(phrase || "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) return null;
  const escaped = words.map((w, idx) => {
    const clean = w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    if (stemmed && idx === words.length - 1 && /^[a-zA-Z]{4,}$/.test(w)) {
      const st = stemWord(w.toLowerCase()).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      return `${st}(?:ing|ed|es|s)?`;
    }
    return clean;
  });
  const body = escaped.join("[\\s\\-]+");
  return new RegExp(`(?<![\\p{L}\\p{M}\\p{N}_])(${body})(?![\\p{L}\\p{M}\\p{N}_])`, "iu");
}

function applySwapsWithTreeWalker(root, swaps = []) {
  if (!root) return 0;
  unwrapLessonSwaps(root);
  if (!Array.isArray(swaps) || !swaps.length) return 0;

  let matchedCount = 0;
  for (const sw of swaps) {
    const patterns = [buildWholeWordRegex(sw.simple, false), buildWholeWordRegex(sw.simple, true)].filter(Boolean);
    let wrapped = false;
    for (const rx of patterns) {
      if (wrapped) break;
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
        acceptNode(node) {
          const el = node.parentElement;
          if (!el || el.closest("mark, code, pre, h1, h2, h3, h4, h5, h6")) return NodeFilter.FILTER_REJECT;
          return node.nodeValue && node.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
        },
      });
      let textNode;
      while ((textNode = walker.nextNode())) {
        const val = textNode.nodeValue || "";
        const m = rx.exec(val);
        if (!m || m[1] == null) continue;
        const idx = m.index + m[0].indexOf(m[1]);
        const range = document.createRange();
        range.setStart(textNode, idx);
        range.setEnd(textNode, idx + m[1].length);
        const mark = document.createElement("mark");
        mark.className = "swap";
        mark.tabIndex = 0;
        mark.dataset.original = sw.original;
        try {
          range.surroundContents(mark);
        } catch {
          const frag = range.extractContents();
          mark.appendChild(frag);
          range.insertNode(mark);
        }
        matchedCount += 1;
        wrapped = true;
        break;
      }
    }
  }
  return matchedCount;
}

function renderTextAndFormulas(text = "", formulas = [], renderProse = (s) => s, keyPrefix = "blk") {
  const restored = ensureFormulaBlankLines(text, formulas);
  const lines = restored.split(/\r?\n/);
  const blocks = [];
  let proseBuf = [];
  let blockIdx = 0;

  const flushProse = () => {
    const joined = proseBuf.join(" ").replace(/\s+/g, " ").trim();
    proseBuf = [];
    if (!joined) return;
    const isHeading = _ORIG_HEADING_RE.test(joined) && !joined.includes(" = ");
    if (isHeading) {
      blocks.push(<h4 key={`${keyPrefix}-h-${blockIdx++}`} className="font-semibold mt-3 mb-1">{joined}</h4>);
    } else {
      blocks.push(<p key={`${keyPrefix}-p-${blockIdx++}`} className="mb-3 last:mb-0 leading-relaxed">{renderProse(joined)}</p>);
    }
  };

  for (const rawLn of lines) {
    const ln = rawLn.trim();
    if (!ln) {
      flushProse();
      continue;
    }
    if (isFormulaLine(ln) || (Array.isArray(formulas) && formulas.some((f) => String(f || "").trim() === ln))) {
      flushProse();
      blocks.push(<code key={`${keyPrefix}-f-${blockIdx++}`} style={{ display: "block" }} className="formula block">{ln}</code>);
    } else if (_ORIG_HEADING_RE.test(ln) && ln.length <= 120 && !ln.includes(" = ")) {
      flushProse();
      blocks.push(<h4 key={`${keyPrefix}-h-${blockIdx++}`} className="font-semibold mt-3 mb-1">{ln}</h4>);
    } else {
      proseBuf.push(ln);
    }
  }
  flushProse();
  return blocks;
}

function Highlighted({ text, jargon = [], swaps = [], mode = "original" }) {
  const safeText = String(text || "");
  const [tappedIdx, setTappedIdx] = useState(null);
  const entries = useMemo(() => {
    const map = new Map();
    swaps.forEach((s) => {
      const target = String((mode === "simple" ? s?.simple : s?.original) || "").trim();
      const orig = String(s?.original || "").trim();
      if (!target || !orig) return;
      if (target.split(/\s+/).length > 3 || orig.split(/\s+/).length > 3) return;
      if (target.toLowerCase() === orig.toLowerCase() && mode === "simple") return;
      const key = target.toLowerCase();
      if (!map.has(key)) {
        map.set(key, {
          key,
          target,
          kind: "swap",
          original: orig,
          simple: String(s?.simple || "").trim(),
        });
      }
    });
    if (mode === "original") {
      jargon.forEach((j) => {
        const term = String(j?.term || "").trim();
        if (!term) return;
        const key = term.toLowerCase();
        if (!map.has(key)) {
          map.set(key, {
            key,
            target: term,
            kind: "jargon",
            term,
            definition: String(j?.definition || ""),
            example: String(j?.example || ""),
          });
        }
      });
    }
    return [...map.values()].sort((a, b) => b.target.length - a.target.length);
  }, [jargon, swaps, mode]);

  const parts = useMemo(() => {
    if (!entries.length || !safeText) return [safeText];
    const pattern = entries
      .map((e) => e.target.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
      .join("|");
    return safeText.split(new RegExp(`\\b(${pattern})\\b`, "gi"));
  }, [safeText, entries]);

  const lookup = useMemo(() => Object.fromEntries(entries.map((e) => [e.key, e])), [entries]);

  return parts.map((p, i) => {
    if (!p) return null;
    const hit = lookup[p.toLowerCase()];
    if (!hit) return p;
    if (hit.kind === "swap") {
      return (
        <mark
          key={i}
          tabIndex={0}
          className={`swap${tappedIdx === i ? " swap-open" : ""}`}
          data-original={hit.original}
          onClick={(e) => {
            e.currentTarget.focus();
            setTappedIdx((prev) => (prev === i ? null : i));
          }}
          onBlur={() => setTappedIdx((prev) => (prev === i ? null : prev))}
        >
          {p}
        </mark>
      );
    }
    return (
      <mark key={i} tabIndex={0} className="tip bg-sun/70 text-ink rounded px-1 cursor-help">
        {p}
        <span className="rounded-xl bg-ink text-white p-3 text-xs shadow-2xl">
          <b className="text-mint">{hit.term}</b><br />{hit.definition}<br />
          <i className="opacity-70">e.g. {hit.example}</i>
        </span>
      </mark>
    );
  });
}

function wrapLabel(text, maxChars = 19, maxLines = 3) {
  const words = String(text || "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) return [""];
  const limit = Math.max(maxChars, Math.ceil(words.join(" ").length / maxLines) + 2);
  const lines = [];
  let cur = "";
  for (const w of words) {
    const candidate = cur ? `${cur} ${w}` : w;
    if (candidate.length <= limit || !cur) {
      cur = candidate;
    } else if (lines.length < maxLines - 1) {
      lines.push(cur);
      cur = w;
    } else {
      cur = candidate;
    }
  }
  if (cur) lines.push(cur);
  return lines.slice(0, maxLines);
}

function ConceptMap({ nodes, textScale = 1 }) {
  if (!nodes?.length) return null;
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const depth = {};
  const visiting = new Set();
  const d = (n) => {
    if (depth[n.id] !== undefined) return depth[n.id];
    if (visiting.has(n.id)) return 0;
    visiting.add(n.id);
    const val = n.prereq?.length ? 1 + Math.max(...n.prereq.map((p) => d(byId[p] || { id: p, prereq: [] }))) : 0;
    visiting.delete(n.id);
    return (depth[n.id] = val);
  };
  nodes.forEach(d);

  const MAX_CHARS = Math.max(10, Math.round(19 / textScale));
  const wrapped = Object.fromEntries(nodes.map((n) => [n.id, wrapLabel(n.label, MAX_CHARS)]));
  const maxLineLen = Math.max(...Object.values(wrapped).flat().map((s) => s.length), 14);
  const BASE_NODE_W = Math.max(180, Math.round(maxLineLen * 7.2 + 28));
  const NODE_W = Math.round(BASE_NODE_W * textScale);
  const LINE_H = Math.round(15 * textScale);
  const COL_GAP = Math.round(76 * textScale);
  const COL_STEP = NODE_W + COL_GAP;
  const ROW_GAP = Math.round(28 * textScale);
  const PAD_X = Math.round(24 * textScale);
  const PAD_Y = Math.round(28 * textScale);

  const cols = {};
  nodes.forEach((n) => (cols[depth[n.id]] ||= []).push(n));
  const pos = {};
  let maxH = Math.round(120 * textScale);
  Object.entries(cols).forEach(([c, arr]) => {
    let yCursor = PAD_Y;
    arr.forEach((n) => {
      const h = Math.max(Math.round(44 * textScale), wrapped[n.id].length * LINE_H + Math.round(22 * textScale));
      const x = PAD_X + Number(c) * COL_STEP;
      pos[n.id] = { x, y: yCursor, h, cx: x + NODE_W / 2, cy: yCursor + h / 2, col: Number(c) };
      yCursor += h + ROW_GAP;
    });
    maxH = Math.max(maxH, yCursor - ROW_GAP + PAD_Y);
  });

  const colCount = Math.max(1, ...Object.keys(cols).map((c) => Number(c) + 1));
  const W = PAD_X * 2 + colCount * NODE_W + Math.max(0, colCount - 1) * COL_GAP;
  const H = maxH;

  const edgePath = (from, to) => {
    const x1 = from.x + NODE_W;
    const y1 = from.cy;
    const x2 = to.x;
    const y2 = to.cy;
    const midX = (x1 + x2) / 2;
    if (to.col - from.col > 1) {
      const blockers = nodes.filter((m) => {
        const p = pos[m.id];
        return p && p.col > from.col && p.col < to.col && p.y - 10 * textScale <= Math.max(y1, y2) && p.y + p.h + 10 * textScale >= Math.min(y1, y2);
      });
      if (blockers.length) {
        const minTop = Math.min(...blockers.map((m) => pos[m.id].y));
        const laneY = Math.max(12 * textScale, minTop - 16 * textScale);
        return `M ${x1} ${y1} C ${midX} ${laneY}, ${midX} ${laneY}, ${x2} ${y2}`;
      }
    }
    const dx = Math.max(36 * textScale, (x2 - x1) * 0.5);
    return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
  };

  return (
    <div className="map-scroll overflow-x-auto pb-2">
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="block shrink-0">
        <g>
          {nodes.flatMap((n) => (n.prereq || []).map((p) => pos[p] && (
            <motion.path
              key={`${p}->${n.id}`}
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              d={edgePath(pos[p], pos[n.id])}
              fill="none"
              stroke="#0F62FE"
              strokeWidth="2"
              strokeOpacity="0.85"
            />
          )))}
        </g>
        <g>
          {nodes.map((n, i) => {
            const p = pos[n.id];
            const lines = wrapped[n.id];
            const textStartY = p.cy - ((lines.length - 1) * LINE_H) / 2 + 4 * textScale;
            return (
              <motion.g key={n.id} initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: i * 0.08 }}>
                <title>{n.label}</title>
                <rect x={p.x} y={p.y} width={NODE_W} height={p.h} rx="12" fill={depth[n.id] === 0 ? "#0F62FE" : "#dbe6ff"} />
                <text x={p.cx} y={textStartY} textAnchor="middle" fontSize="0.71875rem" fontWeight="600" fill={depth[n.id] === 0 ? "#fff" : "#0A1330"}>
                  {lines.map((line, li) => (
                    <tspan key={li} x={p.cx} dy={li === 0 ? 0 : LINE_H}>{line}</tspan>
                  ))}
                </text>
              </motion.g>
            );
          })}
        </g>
      </svg>
    </div>
  );
}

const HERO_DIAL_CAPTION = {
  en: "Drag the dial and see the magic of SimpliLearn AI ✨",
  hi: "डायल को खींचिए और SimpliLearn AI का जादू देखिए ✨",
};

const UI_TEXT = {
  en: {
    loaded: (name, parts) => `Loaded "${name}" (${parts} parts). Start with Learn, or ask me anything in the Ask tab.`,
    sample: (name) => `Loaded sample: ${name}. Start with Learn, or ask me anything in the Ask tab.`,
    reloaded: (name, parts) => `Reloaded "${name}" (${parts} parts). Start with Learn, or ask me anything in the Ask tab.`,
    bigDoc: "This is a big document, I'll answer in parts to keep things fast.",
    preparingQuiz: "Sage is preparing your quick quiz…",
    drawingMap: "Drawing your concept map…",
    makingPractice: "Making flashcards and quiz questions…",
    writingLesson: "Sage is writing a short lesson…",
    rewriting: "Sage is rewriting…",
    cancel: "Cancel",
  },
  hi: {
    loaded: (name, parts) => `"${name}" (${parts} भाग) लोड हो गया। Learn से शुरू करें, या Ask टैब में कुछ भी पूछें।`,
    sample: (name) => `सैंपल लोड हो गया: ${name}। Learn से शुरू करें, या Ask टैब में कुछ भी पूछें।`,
    reloaded: (name, parts) => `"${name}" (${parts} भाग) फिर से लोड हो गया। Learn से शुरू करें, या Ask टैब में कुछ भी पूछें।`,
    bigDoc: "यह एक बड़ा दस्तावेज़ है, मैं तेज़ जवाब देने के लिए इसे भागों में समझाऊँगा।",
    preparingQuiz: "सेज आपकी त्वरित स्तर प्रश्नोत्तरी तैयार कर रहा है…",
    drawingMap: "आपका कॉन्सेप्ट मैप बनाया जा रहा है…",
    makingPractice: "फ़्लैशकार्ड और क्विज़ प्रश्न तैयार किए जा रहे हैं…",
    writingLesson: "सेज एक संक्षिप्त पाठ लिख रहा है…",
    rewriting: "सेज आसान भाषा में फिर से लिख रहा है…",
    cancel: "रद्द करें",
  },
};

function Diagnostic({ docId, lang = "en", preparingText, cancelText = "Cancel", onDone, onClose }) {
  const [qs, setQs] = useState(null);
  const [ans, setAns] = useState([]);
  const [i, setI] = useState(0);
  const [quizErr, setQuizErr] = useState("");
  useEffect(() => {
    let alive = true;
    setQs(null);
    setAns([]);
    setI(0);
    setQuizErr("");
    api.quiz(docId, lang)
      .then((r) => { if (alive) setQs(r.questions || []); })
      .catch((e) => { if (alive) setQuizErr(String(e?.message || "Could not load level quiz.")); });
    return () => { alive = false; };
  }, [docId, lang]);
  const pick = async (k) => {
    const a = [...ans, k];
    setAns(a);
    if (i + 1 < qs.length) setI(i + 1);
    else onDone((await api.grade({ questions: qs, answers: a })).level);
  };
  return (
    <div className="fixed inset-0 bg-ink/80 grid place-items-center z-50 p-4" role="dialog" aria-modal="true">
      <motion.div initial={{ scale: 0.9 }} animate={{ scale: 1 }} className="bg-white dark:bg-slate-900 rounded-3xl p-6 max-w-lg w-full">
        {quizErr ? (
          <p role="alert" className="text-rose-500 text-sm mb-3">{quizErr}</p>
        ) : !qs ? <Mascot text={preparingText} /> : (
          <>
            <div className="h-2 rounded bg-slate-200 mb-4"><div className="h-2 rounded bg-ibm transition-all" style={{ width: `${(i / qs.length) * 100}%` }} /></div>
            <h3 className="font-display text-xl mb-4">{qs[i].q}</h3>
            {qs[i].options.map((o, k) => (
              <button key={k} onClick={() => pick(k)} className="block w-full text-left p-3 mb-2 rounded-xl border hover:border-ibm hover:bg-ibm/10">{o}</button>
            ))}
          </>
        )}
        <button onClick={onClose} className="text-sm underline opacity-70">{cancelText}</button>
      </motion.div>
    </div>
  );
}

function Hero({ onStart, onUploadClick, uploading, err, lang = "en" }) {
  const [dial, setDial] = useState(0);
  const lv = LEVELS[dial];
  const sample = AHA[lv];
  const score = (t) => {
    const w = t.match(/[A-Za-z']+/g) || [];
    const s = Math.max((t.match(/[.!?]+/g) || []).length, 1);
    if (!w.length) return 0;
    const syl = (x) => { x = x.toLowerCase(); let n = (x.match(/[aeiouy]+/g) || []).length; if (x.endsWith("e") && n > 1) n -= 1; return Math.max(n, 1); };
    const fk = Math.max(0, 0.39 * (w.length / s) + 11.8 * (w.reduce((a, x) => a + syl(x), 0) / w.length) - 15.59);
    return Math.min(100, Math.round(fk * 6));
  };
  return (
    <section className="grid lg:grid-cols-2 gap-8 items-center py-8">
      <div>
        <h2 className="font-display font-extrabold text-4xl md:text-6xl leading-[1.05]">One lesson.<br />Four ways to understand it.</h2>
        <p className="mt-4 text-lg opacity-80 max-w-md">Drop in your notes. SimpliLearn rewrites them for where you are today, checks every fact, and teaches you the hard words.</p>
        <div className="mt-6 flex gap-3 flex-wrap">
          <button onClick={onStart} className="px-6 py-3 rounded-full bg-ibm text-white font-semibold shadow-lg shadow-ibm/40 hover:scale-105 transition">Try it with a sample</button>
          <button type="button" disabled={uploading} onClick={onUploadClick} className="px-6 py-3 rounded-full border border-current/30 cursor-pointer hover:bg-white/10 disabled:opacity-50">
            {uploading ? "Reading file…" : "Upload PDF, DOCX, PPTX or TXT"}
          </button>
        </div>
        {err && <p role="alert" className="text-rose-500 mt-3 text-sm">{err}</p>}
      </div>
      <Card className="shadow-2xl shadow-ibm/10">
        <p className="text-sm opacity-60 mb-3 leading-snug">{HERO_DIAL_CAPTION[lang] || HERO_DIAL_CAPTION.en}</p>
        <div className="min-h-[190px]">
          <AnimatePresence mode="wait">
            <motion.p key={lv} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className={META[lv].font} aria-live="polite">{sample}</motion.p>
          </AnimatePresence>
        </div>
        <p className="text-sm opacity-70 mt-3 mb-5">{META[lv].say} · {Math.max(0, score(AHA.original) - score(sample))} points easier than the textbook.</p>
        <Dial value={dial} onChange={setDial} />
      </Card>
    </section>
  );
}

export default function App() {
  const [dark, setDark] = useState(true);
  const [dys, setDys] = useState(false);
  const [textScale, setTextScale] = useState(() => loadTextScale());
  const [health, setHealth] = useState(null);
  const [doc, setDoc] = useState(null);
  const [currentContent, setCurrentContent] = useState(null);
  const [level, setLevel] = useState("beginner");
  const [lang, setLang] = useState("en");
  const [cache, setCache] = useState({});
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [err, setErr] = useState("");
  const [pasted, setPasted] = useState("");
  const [tab, setTab] = useState("learn");
  const [nodes, setNodes] = useState(null);
  const [chat, setChat] = useState([]);
  const [q, setQ] = useState("");
  const [sageGreeting, setSageGreeting] = useState("");
  const [sageMeta, setSageMeta] = useState(null);
  const [bigDocNotice, setBigDocNotice] = useState("");
  const [hasBigDoc, setHasBigDoc] = useState(false);
  const [translatedUi, setTranslatedUi] = useState({});
  const uiTransCacheRef = useRef({});
  const [tokensUsed, setTokensUsed] = useState(0);
  const [practice, setPractice] = useState(null);
  const [flipped, setFlipped] = useState({});
  const [picked, setPicked] = useState({});
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [panelPos, setPanelPos] = useState({ top: 64, left: 12 });
  const [quiz, setQuiz] = useState(false);
  const [history, setHistory] = useState([{ level: "beginner" }]);
  const [right, setRight] = useState(0);
  const [toast, setToast] = useState("");
  const [speaking, setSpeaking] = useState(false);
  const [showMaterial, setShowMaterial] = useState(true);
  const [highlightSamples, setHighlightSamples] = useState(false);
  const [inputPlaceholder, setInputPlaceholder] = useState(() => getPlaceholder(false));
  const [savedHistory, setSavedHistory] = useState(() => loadSavedHistory());
  const [currentEntryId, setCurrentEntryId] = useState(null);
  const currentEntryIdRef = useRef(null);
  const [savedPill, setSavedPill] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);

  const fileInputRef = useRef(null);
  const materialInputRef = useRef(null);
  const askInputRef = useRef(null);
  const settingsBtnRef = useRef(null);
  const settingsPanelRef = useRef(null);
  const materialRef = useRef(null);
  const firstSampleRef = useRef(null);
  const highlightTimerRef = useRef(null);
  const savedTimerRef = useRef(null);
  const audioRef = useRef(null);
  const speakSeq = useRef(0);
  const answerCacheRef = useRef({});
  const mapCacheRef = useRef(null);
  if (mapCacheRef.current === null) mapCacheRef.current = loadMapCache();
  const tabInFlightRef = useRef("");
  const [lessonRootEl, setLessonRootEl] = useState(null);
  const [appliedSwapCount, setAppliedSwapCount] = useState(0);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    document.documentElement.classList.toggle("dyslexia", dys);
  }, [dark, dys]);

  const positionPanel = () => {
    const btn = settingsBtnRef.current;
    const panel = settingsPanelRef.current;
    if (!btn || !panel) return;
    const pad = 12;
    const gap = 8;
    const btnRect = btn.getBoundingClientRect();
    const panelRect = panel.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const panelW = panelRect.width || 256;
    const panelH = panelRect.height || 180;

    let left = btnRect.right - panelW;
    left = Math.max(pad, Math.min(vw - panelW - pad, left));

    let top = btnRect.bottom + gap;
    if (top + panelH > vh - pad && btnRect.top - gap - panelH >= pad) {
      top = btnRect.top - panelH - gap;
    } else if (top + panelH > vh - pad && btnRect.top > vh - btnRect.bottom) {
      top = Math.max(pad, btnRect.top - panelH - gap);
    }
    top = Math.max(pad, Math.min(vh - panelH - pad, top));

    setPanelPos({ top: Math.round(top), left: Math.round(left) });
  };

  useLayoutEffect(() => {
    applyTextScale(textScale);
    try {
      localStorage.setItem(TEXT_SCALE_KEY, String(textScale));
    } catch {}
    if (settingsOpen) positionPanel();
  }, [textScale]);

  useLayoutEffect(() => {
    if (!settingsOpen) return;
    positionPanel();
    const raf = requestAnimationFrame(positionPanel);
    window.addEventListener("resize", positionPanel);
    window.addEventListener("scroll", positionPanel, true);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", positionPanel);
      window.removeEventListener("scroll", positionPanel, true);
    };
  }, [settingsOpen, textScale]);

  useEffect(() => {
    if (!settingsOpen) return;
    const onPointerDown = (e) => {
      if (
        settingsBtnRef.current?.contains(e.target) ||
        settingsPanelRef.current?.contains(e.target)
      ) {
        return;
      }
      setSettingsOpen(false);
    };
    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        setSettingsOpen(false);
        settingsBtnRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [settingsOpen]);

  const stepTextScale = (delta) => {
    setTextScale((s) => {
      const next = Math.round((s + delta) * 10) / 10;
      return Math.min(MAX_TEXT_SCALE, Math.max(MIN_TEXT_SCALE, next));
    });
  };

  const updatePlaceholders = (hasDoc = Boolean(doc)) => {
    const next = getPlaceholder(hasDoc);
    setInputPlaceholder(next);
    if (materialInputRef.current) materialInputRef.current.placeholder = next;
    if (askInputRef.current) askInputRef.current.placeholder = next;
  };

  useEffect(() => {
    api.health().then(setHealth).catch(() => {});
    updatePlaceholders(false);
  }, []);

  useEffect(() => {
    updatePlaceholders(Boolean(doc));
  }, [doc, tab]);

  const say = (m) => { setToast(m); setTimeout(() => setToast(""), 2600); };

  const formatApiError = (e) => {
    const msg = String(e?.message || e || "Something went wrong.");
    if (e?.status === 429 || /rate limit|429|quota|short rest/i.test(msg)) {
      return "I need a short rest, please try again in a moment";
    }
    return msg;
  };

  const guard = async (fn) => {
    setErr("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setErr(formatApiError(e));
    }
    setBusy(false);
  };

  const stopSpeaking = () => {
    speakSeq.current += 1;
    if (audioRef.current) { audioRef.current.pause(); audioRef.current.currentTime = 0; audioRef.current = null; }
    if (typeof speechSynthesis !== "undefined") speechSynthesis.cancel();
    setSpeaking(false);
  };
  const addTokens = (n) => { if (n > 0) setTokensUsed((t) => t + n); };

  const showSavedPill = () => {
    if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
    setSavedPill(true);
    savedTimerRef.current = setTimeout(() => setSavedPill(false), 5000);
  };

  const sortByUpdated = (items) => (
    [...items].sort((a, b) => new Date(b.updatedAt || b.createdAt || 0) - new Date(a.updatedAt || a.createdAt || 0))
  );

  const createHistoryEntry = (type, title, previewSource, answer = "", initialChats = [], fullSource = "") => {
    const now = new Date().toISOString();
    const fullText = String(fullSource || previewSource || "");
    const entry = {
      id: (typeof crypto !== "undefined" && crypto.randomUUID)
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      type,
      title: String(title || "").trim().slice(0, 80) || (type === "upload" ? "Uploaded file" : "Question"),
      preview: String(previewSource || fullText).trim().slice(0, 300),
      answer: String(answer || "").trim(),
      chats: initialChats,
      level: cap(level),
      createdAt: now,
      updatedAt: now,
    };
    saveFullSource(entry.id, fullText);
    currentEntryIdRef.current = entry.id;
    setCurrentEntryId(entry.id);
    setSavedHistory((prev) => {
      const next = sortByUpdated([entry, ...prev]);
      persistSavedHistory(next);
      return next;
    });
    setConfirmClear(false);
    showSavedPill();
    return entry.id;
  };

  const updateHistoryAnswer = (id, fullAnswer) => {
    if (!id) return;
    setSavedHistory((prev) => {
      const next = prev.map((item) => (item.id === id ? { ...item, answer: String(fullAnswer || "").trim() } : item));
      persistSavedHistory(next);
      return next;
    });
  };

  const appendHistoryChat = (id, qText, aText, at = new Date().toISOString()) => {
    if (!id) return;
    setSavedHistory((prev) => {
      const next = sortByUpdated(prev.map((item) => (
        item.id === id
          ? {
              ...item,
              chats: [...(item.chats || []), { q: qText, a: aText, at }],
              updatedAt: at,
            }
          : item
      )));
      persistSavedHistory(next);
      return next;
    });
  };

  const updateHistoryChat = (id, qText, at, fullAnswer) => {
    if (!id) return;
    const now = new Date().toISOString();
    setSavedHistory((prev) => {
      const next = sortByUpdated(prev.map((item) => {
        if (item.id !== id) return item;
        const chats = (item.chats || []).map((c) => (
          c.q === qText && (!at || c.at === at) ? { ...c, a: fullAnswer } : c
        ));
        const isFirstSearch = item.type === "search" && item.chats?.[0]?.q === qText && (!at || item.chats?.[0]?.at === at);
        return {
          ...item,
          ...(isFirstSearch ? { answer: fullAnswer } : {}),
          chats,
          updatedAt: now,
        };
      }));
      persistSavedHistory(next);
      return next;
    });
  };

  const openHistoryFromPill = () => {
    if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
    setSavedPill(false);
    setTab("progress");
  };

  const openWorkspace = ({
    docObj,
    contentObj = null,
    entryId = null,
    initialLevel = null,
    initialTab = "learn",
    greeting = "",
    statusMeta = null,
    bigNotice = "",
    bigDocFlag = false,
    initialChat = [],
    initialCache = null,
  }) => {
    stopSpeaking();
    tabInFlightRef.current = "";
    currentEntryIdRef.current = entryId;
    setCurrentEntryId(entryId);
    if (initialLevel && LEVELS.includes(initialLevel)) setLevel(initialLevel);
    setDoc(docObj);
    setCurrentContent(contentObj || (docObj ? {
      title: docObj.analysis?.topic || docObj.name || "Notes",
      text: docObj.text || "",
      source: docObj.doc_id ? "upload" : "search",
    } : null));
    setCache(initialCache || {});
    setChat(initialChat);
    setNodes(null);
    setPractice(null);
    setSageGreeting(greeting);
    setSageMeta(statusMeta);
    setBigDocNotice(bigNotice);
    setHasBigDoc(bigDocFlag || Boolean(bigNotice));
    setTab(initialTab);
    updatePlaceholders(true);
    setTimeout(() => document.getElementById("work")?.scrollIntoView({ behavior: "smooth" }), 20);
  };

  const isShortQuestion = (text) => {
    const t = text.trim();
    return t.length < 200 || t.endsWith("?");
  };

  const reloadHistoryItem = (item) => {
    if (!item) return;
    const itemLevel = item.level && LEVELS.includes(item.level.toLowerCase()) ? item.level.toLowerCase() : level;
    const restoredChats = (item.chats || []).map((c) => ({
      q: c.q,
      mode: "normal",
      parts: [{ num: 1, text: c.a }],
      hasMore: false,
      nextPart: 2,
      sources: [],
      at: c.at,
    }));

    const savedSource = loadFullSource(item.id);
    const hasFullSource = Boolean(savedSource && savedSource.trim().length > 0);

    if (item.type === "search" && isShortQuestion(item.preview || item.title)) {
      const queryText = item.preview || item.title;
      const lastAns = item.chats?.length ? item.chats[item.chats.length - 1].a : (item.answer || "");
      const contentObj = {
        title: queryText,
        text: hasFullSource ? savedSource : (lastAns ? `${queryText}\n\n${lastAns}` : queryText),
        source: "search",
        missingSource: !hasFullSource && !lastAns,
      };
      const docObj = {
        doc_id: null,
        name: item.title,
        text: queryText,
        isQuestionOnly: true,
        analysis: { topic: item.title, jargon: [] },
      };
      const fallbackChats = !restoredChats.length && item.answer ? [{
        q: queryText,
        mode: "normal",
        parts: [{ num: 1, text: item.answer }],
        hasMore: false,
        nextPart: 2,
        sources: [],
        at: item.createdAt,
      }] : restoredChats;

      openWorkspace({
        docObj,
        contentObj,
        entryId: item.id,
        initialLevel: itemLevel,
        initialTab: "ask",
        initialChat: fallbackChats,
      });
      if (!fallbackChats.length) setQ(queryText);
      return;
    }

    const sourceForDoc = hasFullSource ? savedSource : (item.preview || "");
    if (sourceForDoc.trim().length >= 20) {
      guard(async () => {
        const r = await api.clientDoc({ filename: item.title, text: sourceForDoc });
        addTokens(r.tokens_used || 0);
        const docObj = {
          doc_id: r.doc_id,
          name: r.name,
          text: r.text,
          summary: r.summary,
          total_chunks: r.total_chunks,
          big_doc: r.big_doc,
          analysis: { topic: firstNonEmptyLine(r.text, r.name), jargon: [] },
        };
        const contentObj = {
          title: item.title,
          text: hasFullSource ? r.text : "",
          source: item.type === "upload" ? "upload" : "search",
          missingSource: !hasFullSource,
        };
        const fallbackSim = !hasFullSource && item.answer ? {
          [`${itemLevel}|${lang}`]: {
            original: "",
            simplified: item.answer,
            swaps: [],
            verifier: { faithful: true, issues: [] },
            readability: { before: null, after: { fk_grade: grade(item.answer) } },
          },
        } : null;
        openWorkspace({
          docObj,
          contentObj,
          entryId: item.id,
          initialLevel: itemLevel,
          initialTab: "learn",
          greeting: UI_TEXT.en.reloaded(item.title, r.total_chunks),
          statusMeta: { kind: "reloaded", name: item.title, parts: r.total_chunks },
          initialChat: restoredChats,
          initialCache: fallbackSim,
        });
        if (hasFullSource || !item.answer) {
          await runSimplify(r.doc_id, itemLevel, lang);
        }
      });
    } else {
      setErr("Only a short preview was saved for this upload; re-upload the file to continue.");
    }
  };

  useEffect(() => () => {
    stopSpeaking();
    if (highlightTimerRef.current) clearTimeout(highlightTimerRef.current);
    if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
  }, []);

  const deleteHistoryItem = (id) => {
    removeFullSource(id);
    if (currentEntryIdRef.current === id) {
      currentEntryIdRef.current = null;
      setCurrentEntryId(null);
    }
    setSavedHistory((prev) => {
      const next = prev.filter((item) => item.id !== id);
      persistSavedHistory(next);
      return next;
    });
  };

  const clearAllHistory = () => {
    clearAllFullSources(savedHistory);
    currentEntryIdRef.current = null;
    setCurrentEntryId(null);
    setSavedHistory([]);
    persistSavedHistory([]);
    setConfirmClear(false);
  };

  const runSimplify = async (id, lv, lg) => {
    const k = `${lv}|${lg}`;
    if (cache[k]) return cache[k];
    const r = await api.simplify({ doc_id: id, level: lv, lang: lg });
    addTokens(r.tokens_used || 0);
    setCache((c) => ({ ...c, [k]: r }));
    return r;
  };

  const fd = (k, v) => { const f = new FormData(); f.append(k, v); return f; };

  const loadIngest = (formData) => guard(async () => {
    const r = await api.ingest(formData);
    const entryId = createHistoryEntry("upload", r.name || "Notes", r.text || "", "", [], r.text || "");
    openWorkspace({
      docObj: r,
      contentObj: { title: r.name || "Notes", text: r.text || "", source: "upload" },
      entryId,
      initialTab: "learn",
      greeting: UI_TEXT.en.loaded(r.name, r.total_chunks || 1),
      statusMeta: { kind: "loaded", name: r.name, parts: r.total_chunks || 1 },
      bigNotice: r.big_doc ? UI_TEXT.en.bigDoc : "",
      bigDocFlag: Boolean(r.big_doc),
    });
    const sim = await runSimplify(r.doc_id, level, lang);
    updateHistoryAnswer(entryId, sim?.simplified || "");
  });

  const handleTrySample = () => {
    setShowMaterial(true);
    if (highlightTimerRef.current) clearTimeout(highlightTimerRef.current);
    setHighlightSamples(true);
    highlightTimerRef.current = setTimeout(() => setHighlightSamples(false), 1500);
    setTimeout(() => {
      materialRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      firstSampleRef.current?.focus({ preventScroll: true });
    }, 30);
  };

  const loadSample = (sample) => guard(async () => {
    const r = await api.clientDoc({ filename: sample.name, text: sample.text });
    addTokens(r.tokens_used || 0);
    const entryId = createHistoryEntry("upload", sample.name, sample.text, r.summary || "", [], r.text || sample.text);
    openWorkspace({
      docObj: {
        doc_id: r.doc_id,
        name: r.name,
        text: r.text,
        summary: r.summary,
        total_chunks: r.total_chunks,
        big_doc: r.big_doc,
        analysis: { topic: firstNonEmptyLine(r.text || sample.text, sample.name), jargon: [] },
      },
      contentObj: { title: sample.name, text: r.text, source: "upload" },
      entryId,
      initialTab: "learn",
      greeting: UI_TEXT.en.sample(sample.name),
      statusMeta: { kind: "sample", name: sample.name, parts: r.total_chunks || 1 },
      bigNotice: r.big_doc ? UI_TEXT.en.bigDoc : "",
      bigDocFlag: Boolean(r.big_doc),
    });
    const sim = await runSimplify(r.doc_id, level, lang);
    updateHistoryAnswer(entryId, sim?.simplified || r.summary || "");
  });

  const handleFileChange = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setErr("");
    setUploading(true);
    setBusy(true);
    try {
      const text = await extractFileText(file);
      const r = await api.clientDoc({ filename: file.name, text });
      addTokens(r.tokens_used || 0);
      const entryId = createHistoryEntry("upload", file.name, text, r.summary || "", [], r.text || text);
      openWorkspace({
        docObj: {
          doc_id: r.doc_id,
          name: r.name,
          text: r.text,
          summary: r.summary,
          total_chunks: r.total_chunks,
          big_doc: r.big_doc,
          analysis: { topic: firstNonEmptyLine(r.text, r.name), jargon: [] },
        },
        contentObj: { title: file.name, text, source: "upload" },
        entryId,
        initialTab: "learn",
        greeting: UI_TEXT.en.loaded(file.name, r.total_chunks),
        statusMeta: { kind: "loaded", name: file.name, parts: r.total_chunks || 1 },
        bigNotice: r.big_doc ? UI_TEXT.en.bigDoc : "",
        bigDocFlag: Boolean(r.big_doc),
      });
      const sim = await runSimplify(r.doc_id, level, lang);
      updateHistoryAnswer(entryId, sim?.simplified || r.summary || "");
    } catch (ex) {
      setErr(formatApiError(ex));
    } finally {
      e.target.value = "";
      setUploading(false);
      setBusy(false);
    }
  };

  const change = (lv, lg = lang) => {
    stopSpeaking();
    tabInFlightRef.current = "";
    setLevel(lv);
    setLang(lg);
    setErr("");
    setCache({});
    setNodes(null);
    setPractice(null);
    setHistory((h) => (h[h.length - 1].level === lv ? h : [...h, { level: lv }]));
  };

  const handleSmartSimplify = async () => {
    const text = pasted.trim();
    if (!text) {
      setErr("Please type a question or upload a file.");
      return;
    }
    await guard(async () => {
      if (isShortQuestion(text)) {
        const norm = text.toLowerCase().replace(/\s+/g, " ");
        const cKey = `smart|none|${norm}|${level}|${lang}|normal|1`;
        let r = answerCacheRef.current[cKey];
        if (!r) {
          r = await api.smart({ text, doc_id: null, level, lang, mode: "normal", part: 1, history: [] });
          answerCacheRef.current[cKey] = r;
          addTokens(r.tokens_used || 0);
        }
        const askedAt = new Date().toISOString();
        const combinedSearchSrc = `${text}\n\n${r.answer}`;
        const entryId = createHistoryEntry("search", text.slice(0, 60), text, r.answer, [{ q: text, a: r.answer, at: askedAt }], combinedSearchSrc);
        openWorkspace({
          docObj: {
            doc_id: null,
            name: text.slice(0, 60),
            text,
            isQuestionOnly: true,
            analysis: { topic: text.slice(0, 60), jargon: [] },
          },
          contentObj: { title: text, text: `${text}\n\n${r.answer}`, source: "search" },
          entryId,
          initialTab: "ask",
          initialChat: [{
            q: text,
            mode: "normal",
            parts: [{ num: r.part || 1, text: r.answer }],
            hasMore: r.has_more,
            nextPart: (r.part || 1) + 1,
            sources: r.sources || [],
            at: askedAt,
          }],
        });
        setPasted("");
        return;
      }

      const r = await api.clientDoc({ filename: text.slice(0, 60), text });
      addTokens(r.tokens_used || 0);
      const entryId = createHistoryEntry("search", text.slice(0, 60), text, r.summary || "", [], r.text || text);
      openWorkspace({
        docObj: {
          doc_id: r.doc_id,
          name: r.name,
          text: r.text,
          summary: r.summary,
          total_chunks: r.total_chunks,
          big_doc: r.big_doc,
          analysis: { topic: firstNonEmptyLine(r.text, r.name), jargon: [] },
        },
        contentObj: { title: r.name, text: r.text, source: "search" },
        entryId,
        initialTab: "learn",
        greeting: UI_TEXT.en.loaded(r.name, r.total_chunks),
        statusMeta: { kind: "loaded", name: r.name, parts: r.total_chunks || 1 },
        bigNotice: r.big_doc ? UI_TEXT.en.bigDoc : "",
        bigDocFlag: Boolean(r.big_doc),
      });
      const sim = await runSimplify(r.doc_id, level, lang);
      updateHistoryAnswer(entryId, sim?.simplified || r.summary || "");
      setPasted("");
    });
  };

  const askQuestion = (mode = "normal", text = q, targetLevel = level) => guard(async () => {
    const cleanQ = text.trim();
    if (!cleanQ) {
      setErr("Please type a question or upload a file.");
      return;
    }
    if (!doc && !currentContent) return;
    const normQ = cleanQ.toLowerCase().replace(/\s+/g, " ");
    const cKey = `${doc?.doc_id || "none"}|${normQ}|${targetLevel}|${lang}|${mode}|1`;
    let r = answerCacheRef.current[cKey];
    if (!r) {
      const recentHist = chat.slice(-4).map((m) => ({
        q: m.q,
        answer: m.parts.map((p) => p.text).join(" "),
      }));
      r = doc?.doc_id
        ? await api.ask({ doc_id: doc.doc_id, question: cleanQ, level: targetLevel, lang, mode, part: 1, history: recentHist })
        : await api.smart({ text: cleanQ, doc_id: null, level: targetLevel, lang, mode, part: 1, history: recentHist });
      answerCacheRef.current[cKey] = r;
      addTokens(r.tokens_used || 0);
    }
    if (!doc?.doc_id || currentContent?.source === "search") {
      setCurrentContent({ title: cleanQ, text: `${cleanQ}\n\n${r.answer}`, source: "search" });
      setCache({});
      setNodes(null);
      setPractice(null);
    }
    const askedAt = new Date().toISOString();
    appendHistoryChat(currentEntryIdRef.current, cleanQ, r.answer, askedAt);
    setChat((c) => [...c, {
      q: cleanQ,
      mode,
      parts: [{ num: r.part || 1, text: r.answer }],
      hasMore: r.has_more,
      nextPart: (r.part || 1) + 1,
      sources: r.sources || [],
      at: askedAt,
    }]);
    setQ("");
  });

  const reAskAtStep = async (mode, questionText) => {
    const curIdx = LEVELS.indexOf(level);
    const nextIdx = mode === "simpler"
      ? Math.max(0, curIdx - 1)
      : Math.min(LEVELS.length - 1, curIdx + 1);
    const nextLevel = LEVELS[nextIdx];
    if (nextLevel !== level) {
      change(nextLevel, lang);
    }
    await askQuestion(mode, questionText, nextLevel);
  };

  const continuePart = (msgIdx) => guard(async () => {
    const item = chat[msgIdx];
    if (!item || !item.hasMore || (!doc && !currentContent)) return;
    const partNum = item.nextPart;
    const prevParts = item.parts.map((p) => p.text);
    const normQ = item.q.toLowerCase().replace(/\s+/g, " ");
    const cKey = `${doc?.doc_id || "none"}|${normQ}|${level}|${lang}|${item.mode}|${partNum}`;
    let r = answerCacheRef.current[cKey];
    if (!r) {
      const recentHist = chat
        .filter((_, idx) => idx !== msgIdx)
        .slice(-3)
        .map((m) => ({
          q: m.q,
          answer: m.parts.map((p) => p.text).join(" "),
        }));
      r = doc?.doc_id
        ? await api.ask({
            doc_id: doc.doc_id,
            question: item.q,
            level,
            lang,
            mode: item.mode,
            part: partNum,
            history: recentHist,
            previous_parts: prevParts,
          })
        : await api.smart({
            text: item.q,
            doc_id: null,
            level,
            lang,
            mode: item.mode,
            part: partNum,
            history: recentHist,
            previous_parts: prevParts,
          });
      answerCacheRef.current[cKey] = r;
      addTokens(r.tokens_used || 0);
    }
    const combined = [...item.parts, { num: r.part || partNum, text: r.answer }].map((p) => p.text).join("\n\n");
    updateHistoryChat(currentEntryIdRef.current, item.q, item.at, combined);
    if (!doc?.doc_id || currentContent?.source === "search") {
      setCurrentContent({ title: item.q, text: `${item.q}\n\n${combined}`, source: "search" });
    }
    setChat((prev) => prev.map((m, idx) => (idx === msgIdx ? {
      ...m,
      parts: [...m.parts, { num: r.part || partNum, text: r.answer }],
      hasMore: r.has_more,
      nextPart: (r.part || partNum) + 1,
    } : m)));
  });

  const speak = async (t) => {
    if (!t) return;
    if (speaking) { stopSpeaking(); return; }
    stopSpeaking();
    const seq = speakSeq.current;
    setSpeaking(true);
    try {
      const url = URL.createObjectURL(await api.tts(t));
      if (seq !== speakSeq.current) { URL.revokeObjectURL(url); return; }
      const a = new Audio(url);
      audioRef.current = a;
      const done = () => { URL.revokeObjectURL(url); if (audioRef.current === a) audioRef.current = null; if (seq === speakSeq.current) setSpeaking(false); };
      a.onended = done; a.onerror = done;
      await a.play();
    } catch {
      if (seq !== speakSeq.current || typeof speechSynthesis === "undefined") { setSpeaking(false); return; }
      const u = new SpeechSynthesisUtterance(t);
      const done = () => { if (seq === speakSeq.current) setSpeaking(false); };
      u.onend = done; u.onerror = done;
      speechSynthesis.speak(u);
    }
  };

  const loadLearnTab = async (lv = level, lg = lang) => {
    const k = `${lv}|${lg}`;
    if (cache[k]) return cache[k];
    const reqKey = `learn|${k}|${doc?.doc_id || currentContent?.title || ""}`;
    if (tabInFlightRef.current === reqKey) return;
    tabInFlightRef.current = reqKey;
    try {
      await guard(async () => {
        if (doc?.doc_id) {
          await runSimplify(doc.doc_id, lv, lg);
        } else if (currentContent) {
          const r = await api.lesson({ title: currentContent.title, text: currentContent.text, level: lv, lang: lg });
          addTokens(r.tokens_used || 0);
          setCache((c) => ({ ...c, [k]: r }));
        }
      });
    } finally {
      if (tabInFlightRef.current === reqKey) tabInFlightRef.current = "";
    }
  };

  const loadMapTab = async (lv = level) => {
    if (nodes) return nodes;
    const mapKey = getMapCacheKey(currentContent, doc, lv, lang);
    const cachedNodes = mapCacheRef.current?.[mapKey];
    if (Array.isArray(cachedNodes) && cachedNodes.length > 0) {
      setNodes(cachedNodes);
      return cachedNodes;
    }
    const reqKey = `map|${lv}|${mapKey}`;
    if (tabInFlightRef.current === reqKey) return;
    tabInFlightRef.current = reqKey;
    try {
      await guard(async () => {
        const k = `${lv}|${lang}`;
        const lessonText = cache[k]?.lesson || cache[k]?.simplified || "";
        const payload = doc?.doc_id
          ? { doc_id: doc.doc_id, level: lv, lang }
          : {
              title: currentContent?.title || "",
              text: lessonText || currentContent?.text || "",
              source: currentContent?.source || "search",
              has_lesson: Boolean(lessonText),
              level: lv,
              lang,
            };
        let r;
        try {
          r = await api.conceptsFromContent(payload);
        } catch {
          r = await api.conceptsFromContent(payload);
        }
        if (r.tokens_used) addTokens(r.tokens_used);
        if (r.lesson && !lessonText && currentContent) {
          setCache((c) => ({
            ...c,
            [k]: {
              original: currentContent.text,
              simplified: r.lesson,
              lesson: r.lesson,
              level: lv,
              verifier: { faithful: true, issues: [] },
              readability: r.lesson_readability || { before: { fk_grade: 0 }, after: { fk_grade: 0 } },
            },
          }));
        }
        const nextNodes = Array.isArray(r.nodes) ? r.nodes : [];
        if (nextNodes.length > 0) {
          mapCacheRef.current[mapKey] = nextNodes;
          persistMapCache(mapCacheRef.current);
        }
        setNodes(nextNodes);
      });
    } finally {
      if (tabInFlightRef.current === reqKey) tabInFlightRef.current = "";
    }
  };

  const loadPracticeTab = async (lv = level, lg = lang) => {
    if (practice) return practice;
    const reqKey = `practice|${lv}|${lg}|${doc?.doc_id || currentContent?.title || ""}`;
    if (tabInFlightRef.current === reqKey) return;
    tabInFlightRef.current = reqKey;
    try {
      await guard(async () => {
        const k = `${lv}|${lg}`;
        const existingLesson = cache[k]?.lesson || cache[k]?.simplified || "";
        const r = doc?.doc_id
          ? await api.practiceFromContent({ doc_id: doc.doc_id, level: lv })
          : await api.practiceFromContent({
              title: currentContent?.title || "",
              text: currentContent?.text || "",
              lesson: existingLesson,
              source: currentContent?.source || "search",
              level: lv,
              lang: lg,
            });
        if (r.tokens_used) addTokens(r.tokens_used);
        if (r.lesson && !existingLesson && currentContent) {
          setCache((c) => ({
            ...c,
            [k]: {
              original: currentContent.text,
              simplified: r.lesson,
              lesson: r.lesson,
              level: lv,
              verifier: { faithful: true, issues: [] },
              readability: r.lesson_readability || { before: { fk_grade: 0 }, after: { fk_grade: 0 } },
            },
          }));
        }
        setPractice(r);
        setFlipped({});
        setPicked({});
      });
    } finally {
      if (tabInFlightRef.current === reqKey) tabInFlightRef.current = "";
    }
  };

  const mcq = (qi, k, a) => {
    if (picked[qi] !== undefined) return;
    setPicked((p) => ({ ...p, [qi]: k }));
    if (k === a) setRight((r) => r + 1);
  };

  useEffect(() => {
    if (!doc && !currentContent) return;
    if (busy || err) return;
    const k = `${level}|${lang}`;
    if (tab === "learn" && !cache[k]) {
      loadLearnTab(level, lang);
    } else if (tab === "map" && !nodes) {
      loadMapTab(level);
    } else if (tab === "practice" && !practice) {
      loadPracticeTab(level, lang);
    }
  }, [tab, doc, currentContent, level, lang, cache, nodes, practice]);

  const uiDict = UI_TEXT[lang] || null;
  const rawGreetingText = sageMeta
    ? (uiDict ? uiDict[sageMeta.kind](sageMeta.name, sageMeta.parts) : UI_TEXT.en[sageMeta.kind](sageMeta.name, sageMeta.parts))
    : sageGreeting;
  const rawBigNotice = hasBigDoc ? (uiDict ? uiDict.bigDoc : UI_TEXT.en.bigDoc) : bigDocNotice;
  const uiStr = {
    preparingQuiz: uiDict?.preparingQuiz || UI_TEXT.en.preparingQuiz,
    drawingMap: uiDict?.drawingMap || UI_TEXT.en.drawingMap,
    makingPractice: uiDict?.makingPractice || UI_TEXT.en.makingPractice,
    writingLesson: uiDict?.writingLesson || UI_TEXT.en.writingLesson,
    rewriting: uiDict?.rewriting || UI_TEXT.en.rewriting,
    cancel: uiDict?.cancel || UI_TEXT.en.cancel,
  };

  useEffect(() => {
    if (uiDict || lang === "en") return;
    const entries = [
      ["greeting", rawGreetingText],
      ["bigNotice", rawBigNotice],
      ...Object.entries(uiStr),
    ].filter(([, val]) => Boolean(val));
    const missing = entries.filter(([, val]) => !uiTransCacheRef.current[`${lang}|${val}`]);
    if (!missing.length) {
      setTranslatedUi(Object.fromEntries(entries.map(([k, val]) => [k, uiTransCacheRef.current[`${lang}|${val}`]])));
      return;
    }
    api.translate(missing.map(([, val]) => val), lang)
      .then((res) => {
        const tr = res.translations || [];
        missing.forEach(([, val], idx) => {
          uiTransCacheRef.current[`${lang}|${val}`] = tr[idx] || val;
        });
        setTranslatedUi(Object.fromEntries(entries.map(([k, val]) => [k, uiTransCacheRef.current[`${lang}|${val}`] || val])));
      })
      .catch(() => {});
  }, [lang, rawGreetingText, rawBigNotice]);

  const loc = (key, fallback) => (uiDict || lang === "en" ? fallback : (translatedUi[key] || fallback));
  const activeGreeting = loc("greeting", rawGreetingText);
  const activeBigNotice = loc("bigNotice", rawBigNotice);

  const cur = cache[`${level}|${lang}`];

  const learnView = useMemo(() => {
    const origText = !currentContent?.missingSource ? normalizeExtractedStructure(currentContent?.text || cur?.original || "") : "";
    const hasOrig = Boolean(origText && origText.trim().length > 0);
    const formulas = Array.isArray(cur?.formulas) ? cur.formulas : [];
    const splitMain = splitSwapsOutput(cur?.simplified || "", origText || cur?.original || "");
    const cleanSimplified = restoreFormulaText(splitMain.text, formulas);
    const rawBefore = cur?.readability?.before?.fk_grade;
    const rawAfter = cur?.readability?.after?.fk_grade;
    const beforeGrade = hasOrig ? (rawBefore ?? grade(origText)) : "n/a";
    const afterGrade = hasOrig
      ? (rawAfter ?? (cleanSimplified ? grade(cleanSimplified) : "n/a"))
      : (rawAfter && rawAfter > 0 ? rawAfter : "n/a");
    const sections = cur?.sections?.length
      ? cur.sections.map((sec) => ({
          heading: restoreFormulaText(splitSwapsOutput(sec.heading || "", origText).text, formulas),
          paragraphs: (sec.paragraphs || [])
            .map((p) => ensureFormulaBlankLines(splitSwapsOutput(p, origText).text, formulas))
            .filter(Boolean),
        }))
      : (cleanSimplified
          ? [{ heading: "", paragraphs: ensureFormulaBlankLines(cleanSimplified, formulas).split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean) }]
          : []);
    const renderedLessonText = sections
      .flatMap((s) => [s.heading, ...(s.paragraphs || [])])
      .filter(Boolean)
      .join("\n\n") || cleanSimplified;
    const rawSwapsCount = Number(cur?.raw_swaps_count ?? 0) || (cur?.swaps?.length || 0) || splitMain.rawCount;
    const swaps = validateSwapList(
      [...(cur?.swaps || []), ...splitMain.swaps],
      renderedLessonText,
      origText || cur?.original || ""
    );
    const clientFactsOk = !hasOrig || checkFormulasClient(origText, renderedLessonText, formulas);
    const factsOk = cur?.verifier?.faithful !== false && clientFactsOk;
    return {
      origText,
      hasOrig,
      formulas,
      beforeGrade,
      afterGrade,
      sections,
      renderedLessonText,
      rawSwapsCount,
      swaps,
      factsOk,
    };
  }, [cur, currentContent]);

  const runTreeWalkerSwaps = () => {
    const root = lessonRootEl;
    if (!root || tab !== "learn" || !cur || (busy && !cur)) {
      setAppliedSwapCount(0);
      return;
    }
    const matched = applySwapsWithTreeWalker(root, learnView.swaps);
    console.log("[Learn Swaps]", { raw: learnView.rawSwapsCount, valid: learnView.swaps.length, matched });
    setAppliedSwapCount(matched);
  };

  useLayoutEffect(() => {
    const root = lessonRootEl;
    if (!root || tab !== "learn" || !cur) {
      if (root) unwrapLessonSwaps(root);
      setAppliedSwapCount(0);
      return;
    }
    runTreeWalkerSwaps();
    return () => {
      unwrapLessonSwaps(root);
    };
  }, [tab, level, lang, busy, textScale, learnView, lessonRootEl]);

  useEffect(() => {
    const root = lessonRootEl;
    if (!root || tab !== "learn") return undefined;
    const closeOthers = (keep = null) => {
      root.querySelectorAll("mark.swap.swap-open").forEach((m) => {
        if (m !== keep) m.classList.remove("swap-open");
      });
    };
    const onClick = (e) => {
      const mark = e.target?.closest?.("mark.swap");
      if (!mark || !root.contains(mark)) {
        closeOthers(null);
        return;
      }
      e.preventDefault();
      mark.focus();
      const willOpen = !mark.classList.contains("swap-open");
      closeOthers(willOpen ? mark : null);
      mark.classList.toggle("swap-open", willOpen);
    };
    const onFocusOut = (e) => {
      const mark = e.target?.closest?.("mark.swap");
      if (mark && root.contains(mark)) {
        mark.classList.remove("swap-open");
      }
    };
    root.addEventListener("click", onClick);
    root.addEventListener("focusout", onFocusOut);
    return () => {
      root.removeEventListener("click", onClick);
      root.removeEventListener("focusout", onFocusOut);
    };
  }, [tab, cur, learnView, lessonRootEl]);
  const doubtsCount = savedHistory.reduce((sum, h) => sum + (h.chats?.length || 0), 0);
  const progressBadgeCount = savedHistory.reduce((sum, h) => sum + (h.type === "upload" ? 1 : 0) + (h.chats?.length || 0), 0);
  const pill = (on) => `px-4 py-2 rounded-full text-sm whitespace-nowrap transition ${on ? "bg-ibm text-white shadow-lg shadow-ibm/40" : "bg-slate-200/70 dark:bg-white/10 hover:bg-slate-300/70"}`;

  const progressSection = (
    <div className="grid gap-4">
      {!doc && (
        <div className="flex items-center justify-between">
          <h3 className="font-display text-xl">Progress</h3>
          <button type="button" onClick={() => setTab("learn")} className="text-sm underline opacity-80">← Back</button>
        </div>
      )}
      <Card>
        <h4 className="font-display text-lg mb-3">Your level over time</h4>
        <svg viewBox="0 0 300 110" className="w-full">
          <polyline fill="none" stroke="#0F62FE" strokeWidth="3" strokeLinejoin="round" points={history.map((h, i) => `${15 + (i * 270) / Math.max(history.length - 1, 1)},${95 - LEVELS.indexOf(h.level) * 28}`).join(" ")} />
          {history.map((h, i) => <circle key={i} cx={15 + (i * 270) / Math.max(history.length - 1, 1)} cy={95 - LEVELS.indexOf(h.level) * 28} r="5" fill="#3DDBD9" />)}
        </svg>
        <p className="text-xs opacity-60">Bottom is beginner, top is expert.</p>
        <p className="mt-3 text-sm">Practice answers right: <b>{right}</b> · Doubts asked: <b>{doubtsCount}</b></p>
      </Card>
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h4 className="font-display text-lg">Your history</h4>
          {savedHistory.length > 0 && !confirmClear && (
            <button type="button" onClick={() => setConfirmClear(true)} className="text-xs px-3 py-1 rounded-full border border-rose-400/40 text-rose-400 hover:bg-rose-500/10 transition">
              Clear all
            </button>
          )}
          {savedHistory.length > 0 && confirmClear && (
            <div className="flex items-center gap-2 text-xs">
              <span className="opacity-80">Clear all saved history?</span>
              <button type="button" onClick={clearAllHistory} className="px-3 py-1 rounded-full bg-rose-500 text-white font-semibold">Confirm</button>
              <button type="button" onClick={() => setConfirmClear(false)} className="px-3 py-1 rounded-full border border-current/25">Cancel</button>
            </div>
          )}
        </div>
        {savedHistory.length === 0 ? (
          <p className="text-sm opacity-70 py-2">No saved searches or uploads yet.</p>
        ) : (
          <div className="space-y-2 max-h-96 overflow-auto">
            {savedHistory.map((item) => (
              <div key={item.id} className="flex items-start justify-between gap-3 rounded-2xl border border-slate-200/60 dark:border-white/10 p-3 hover:border-ibm/60 transition">
                <button type="button" onClick={() => reloadHistoryItem(item)} className="flex-1 text-left min-w-0">
                  <div className="flex items-center gap-2 text-sm font-semibold">
                    <span aria-hidden>{item.type === "upload" ? "📄" : "🔍"}</span>
                    <span className="truncate">{item.title}</span>
                  </div>
                  <p className="text-xs opacity-65 mt-0.5">
                    {item.level} · {new Date(item.updatedAt || item.createdAt).toLocaleString()}
                  </p>
                  <p className="text-xs opacity-80 mt-1">
                    {item.chats?.length || 0} {(item.chats?.length || 0) === 1 ? "question asked" : "questions asked"}
                  </p>
                </button>
                <button type="button" onClick={() => deleteHistoryItem(item.id)} className="shrink-0 text-xs px-2.5 py-1 rounded-full border border-current/20 opacity-75 hover:opacity-100 hover:border-rose-400 hover:text-rose-400 transition">
                  Delete
                </button>
              </div>
            ))}
          </div>
        )}
        <p className="text-[0.6875rem] opacity-60 mt-3">This data is saved only in your browser.</p>
      </Card>
    </div>
  );

  return (
    <div className="min-h-screen bg-paper text-ink dark:bg-ink dark:text-slate-100 relative overflow-x-hidden">
      <div aria-hidden className="pointer-events-none absolute -top-40 -right-40 w-[34rem] h-[34rem] rounded-full bg-ibm/25 blur-3xl" />
      <div aria-hidden className="pointer-events-none absolute top-96 -left-40 w-[28rem] h-[28rem] rounded-full bg-mint/15 blur-3xl" />

      <input ref={fileInputRef} type="file" accept=".pdf,.docx,.pptx,.txt" className="hidden" onChange={handleFileChange} />

      <header className="relative max-w-6xl mx-auto px-4 py-4 flex flex-wrap items-center gap-3">
        <h1 className="font-display font-extrabold text-2xl">Simpli<span className="text-ibm dark:text-mint">Learn</span> AI</h1>
        <span className="text-xs px-3 py-1 rounded-full bg-ibm/10 text-ibm dark:text-mint">
          Powered by IBM Granite on watsonx.ai{health?.mock_mode ? " · demo mode" : ""}
        </span>
        <span className="text-xs px-3 py-1 rounded-full bg-slate-200/70 dark:bg-white/10 opacity-80">
          Tokens used this session: {tokensUsed}
        </span>
        <div className="ml-auto flex items-center gap-2 relative text-sm">
          <button type="button" onClick={openHistoryFromPill} className="px-4 py-2 rounded-full bg-slate-200/70 dark:bg-white/10 hover:bg-slate-300/70 dark:hover:bg-white/20 transition">
            History ({savedHistory.length})
          </button>
          <button
            ref={settingsBtnRef}
            type="button"
            onClick={() => setSettingsOpen((o) => !o)}
            aria-expanded={settingsOpen}
            aria-haspopup="true"
            className="px-4 py-2 rounded-full bg-slate-200/70 dark:bg-white/10"
          >
            ⚙️ Settings
          </button>
          {settingsOpen && typeof document !== "undefined" && createPortal(
            <div
              ref={settingsPanelRef}
              role="dialog"
              aria-label="Settings"
              style={{
                position: "fixed",
                top: `${panelPos.top}px`,
                left: `${panelPos.left}px`,
                zIndex: 9999,
                maxHeight: "calc(100vh - 24px)",
                maxWidth: "calc(100vw - 24px)",
                overflowY: "auto",
              }}
              className="w-64 rounded-2xl bg-white text-ink dark:bg-slate-800 dark:text-white border border-slate-200 dark:border-white/10 shadow-2xl p-4 space-y-3 text-sm"
            >
              <button type="button" onClick={() => setDark(!dark)} className="block w-full text-left">{dark ? "☀️ Light mode" : "🌙 Dark mode"}</button>
              <div className="flex items-center gap-3">
                <span>Text size</span>
                <div className="ml-auto flex items-center gap-2">
                  <button
                    type="button"
                    aria-label="Smaller text"
                    disabled={textScale <= MIN_TEXT_SCALE}
                    onClick={() => stepTextScale(-STEP_TEXT_SCALE)}
                    className="px-2 py-0.5 rounded-lg border border-current/20 disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    A−
                  </button>
                  <span className="min-w-[3rem] text-center font-semibold tabular-nums">{Math.round(textScale * 100)}%</span>
                  <button
                    type="button"
                    aria-label="Larger text"
                    disabled={textScale >= MAX_TEXT_SCALE}
                    onClick={() => stepTextScale(STEP_TEXT_SCALE)}
                    className="px-2 py-0.5 rounded-lg border border-current/20 disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    A+
                  </button>
                </div>
              </div>
              <button type="button" onClick={() => setDys(!dys)} aria-pressed={dys} className="block w-full text-left">{dys ? "✅" : "⬜"} Dyslexia-friendly font</button>
            </div>,
            document.body
          )}
        </div>
      </header>

      <main className="relative max-w-6xl mx-auto px-4 pb-16">
        {tokensUsed >= SESSION_TOKEN_WARN && (
          <div role="status" className="mb-4 rounded-2xl border border-amber-400/50 bg-amber-500/10 px-4 py-2 text-sm text-amber-300">
            You are nearing the session token limit ({tokensUsed} tokens used). Answers stay concise and cached questions cost 0 tokens.
          </div>
        )}

        {!doc && tab === "progress" && progressSection}

        {!doc && tab !== "progress" && (
          <>
            <Hero
              lang={lang}
              uploading={uploading}
              err={err}
              onUploadClick={() => fileInputRef.current?.click()}
              onStart={handleTrySample}
            />
            <div id="work" ref={materialRef} className="scroll-mt-4" />
            {showMaterial && (
            <Card className="mb-5 sample-reveal">
              <h3 className="font-display text-xl mb-3">Bring your own material</h3>
              <div className="flex flex-wrap gap-2 mb-3">
                {BUILTIN_SAMPLES.map((s, idx) => (
                  <button
                    key={s.file}
                    ref={idx === 0 ? firstSampleRef : undefined}
                    type="button"
                    onClick={() => loadSample(s)}
                    className={`px-4 py-2 rounded-full bg-ibm/10 text-ibm dark:text-mint hover:bg-ibm hover:text-white transition focus:outline-none focus:ring-2 focus:ring-ibm ${highlightSamples ? "sample-glow" : ""}`}
                  >
                    {s.name}
                  </button>
                ))}
              </div>
              <div className="flex gap-2">
                <textarea ref={materialInputRef} value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder={inputPlaceholder} rows={2} className="flex-1 rounded-2xl border border-slate-300 dark:border-white/15 bg-transparent p-3" />
                <button type="button" disabled={busy} onClick={handleSmartSimplify} className="px-5 rounded-2xl bg-ibm text-white font-semibold disabled:opacity-40">
                  {busy ? "Thinking…" : "Simplify"}
                </button>
              </div>
              {err && <p role="alert" className="text-rose-500 mt-2">{err}</p>}
            </Card>
            )}
          </>
        )}

        {doc && (
          <>
            <div id="work" className="scroll-mt-4" />
            <Card className="mb-4">
              <div className="flex flex-wrap items-center gap-3 mb-4">
                <h3 className="font-display text-xl">{firstNonEmptyLine(currentContent?.text || doc.text, doc.analysis?.topic || doc.name)}</h3>
                <button onClick={() => { stopSpeaking(); tabInFlightRef.current = ""; currentEntryIdRef.current = null; setCurrentEntryId(null); setDoc(null); setCurrentContent(null); setCache({}); setNodes(null); setPractice(null); setChat([]); setPasted(""); setErr(""); setSageGreeting(""); setSageMeta(null); setBigDocNotice(""); setHasBigDoc(false); setTab("learn"); updatePlaceholders(false); }} className="text-sm underline opacity-70">Change content</button>
                {doc.doc_id
                  ? <button onClick={() => setQuiz(true)} className="ml-auto text-sm underline text-ibm dark:text-mint">Not sure of your level?</button>
                  : <span className="ml-auto" />}
                <select aria-label="Language" value={lang} onChange={(e) => change(level, e.target.value)} className="rounded-full border bg-transparent px-3 py-2 text-sm">
                  {Object.entries(LANGS).map(([k, v]) => <option key={k} value={k} className="text-ink">{v}</option>)}
                </select>
              </div>
              <Dial value={LEVELS.indexOf(level)} onChange={(idx) => change(LEVELS[idx])} />
            </Card>

            {(activeGreeting || activeBigNotice) && (
              <div className="mb-4 space-y-2">
                {activeGreeting && <Mascot text={activeGreeting} />}
                {activeBigNotice && <p className="text-sm text-ibm dark:text-mint pl-16">{activeBigNotice}</p>}
              </div>
            )}

            <nav className="flex gap-2 overflow-x-auto pb-3" role="tablist">
              {TABS.map(([k, label]) => (
                <button
                  key={k}
                  role="tab"
                  aria-selected={tab === k}
                  onClick={() => {
                    stopSpeaking();
                    setErr("");
                    setTab(k);
                  }}
                  className={pill(tab === k)}
                >
                  {label}
                  {k === "progress" && progressBadgeCount > 0 && (
                    <span className="ml-1.5 px-1.5 py-0.5 text-[0.625rem] rounded-full bg-white/20 font-bold">{progressBadgeCount}</span>
                  )}
                </button>
              ))}
            </nav>

            {err && <p role="alert" className="text-rose-500 mb-3 text-sm">{err}</p>}

            {tab === "learn" && (
              <Card className="ring-2 ring-ibm/40">
                <AnimatePresence mode="wait">
                  <motion.div
                    key={`${level}|${lang}|${!!cur}`}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    className={META[level].font}
                    aria-live="polite"
                  >
                    <div ref={setLessonRootEl}>
                      {busy && !cur ? (
                        <p>{currentContent?.source === "search" ? loc("writingLesson", uiStr.writingLesson) : loc("rewriting", uiStr.rewriting)}</p>
                      ) : (
                        learnView.sections.map((sec, si) => (
                          <section key={si} className={si > 0 ? "mt-5" : ""}>
                            {sec.heading && <h3 className="font-display font-bold text-xl mb-2">{sec.heading}</h3>}
                            {(sec.paragraphs || []).map((para, pi) => (
                              <div key={pi} className="mb-3 last:mb-0">
                                {renderTextAndFormulas(para, learnView.formulas, (s) => s, `sec-${si}-${pi}`)}
                              </div>
                            ))}
                          </section>
                        ))
                      )}
                    </div>
                  </motion.div>
                </AnimatePresence>
                {cur && (
                  <>
                    <p className="text-sm mt-4 opacity-80">
                      Reading grade {learnView.beforeGrade} → <b>{learnView.afterGrade}</b> ·{" "}
                      {learnView.factsOk ? "✅ Numbers and formulas match" : (
                        <span title={(cur.verifier?.issues || ["Check formulas"]).join("; ")} className="text-amber-600 dark:text-amber-400 font-semibold">
                          ⚠️ Check formulas
                        </span>
                      )}
                    </p>
                    <div className="flex gap-4 text-sm mt-3">
                      <button onClick={() => speak(learnView.renderedLessonText)}>{speaking ? "⏹ Stop" : "🔊 Listen"}</button>
                      <button onClick={() => say("Thanks, reported for review")}>🚩 Report incorrect</button>
                    </div>
                    <details className="mt-4">
                      <summary className="cursor-pointer text-sm font-semibold">
                        {learnView.swaps.length > 0 && appliedSwapCount > 0
                          ? "Show original (hover over the text to see the original words)"
                          : "Show original"}
                      </summary>
                      {learnView.hasOrig ? (
                        <div className="mt-2 space-y-2 leading-relaxed">
                          {ensureFormulaBlankLines(normalizeExtractedStructure(learnView.origText), learnView.formulas)
                            .split(/\n\s*\n/)
                            .map((p) => p.trim())
                            .filter(Boolean)
                            .map((p, idx) => (
                              <div key={idx}>
                                {renderTextAndFormulas(
                                  p,
                                  learnView.formulas,
                                  (ln) => <Highlighted text={ln} jargon={doc.analysis?.jargon} swaps={learnView.swaps} mode="original" />,
                                  `orig-${idx}`
                                )}
                              </div>
                            ))}
                        </div>
                      ) : (
                        <p className="mt-2 text-sm opacity-75 italic">Original text not available for this saved item</p>
                      )}
                    </details>
                    <p className="text-[0.6875rem] opacity-60 mt-3">Generated by IBM Granite. Check important facts.</p>
                  </>
                )}
              </Card>
            )}

            {tab === "ask" && (
              <Card>
                <h4 className="font-display text-lg mb-3">Ask Sage anything about your notes. Answers cite the source.</h4>
                {chat.length > 0 && (
                <div className="space-y-4 mb-4 max-h-96 overflow-auto">
                  {chat.map((m, i) => (
                    <div key={i} className="space-y-2 border-b border-slate-200/50 dark:border-white/10 pb-3 last:border-b-0">
                      <p className="font-semibold">🧑 {m.q}</p>
                      {m.parts.map((pt) => (
                        <p key={pt.num} className="mt-1">
                          🦉 <b>Sage (Part {pt.num}):</b> {pt.text}
                        </p>
                      ))}
                      {m.hasMore && (
                        <button disabled={busy} onClick={() => continuePart(i)} className="px-4 py-1.5 rounded-full bg-ibm text-white text-xs font-semibold disabled:opacity-40">
                          {busy ? "Loading…" : "Continue"}
                        </button>
                      )}
                      {m.sources?.length > 0 && (
                        <details className="text-xs opacity-70 mt-1">
                          <summary>Sources used</summary>
                          {m.sources.map((s) => <p key={s.id} className="mt-1">[{s.id}] {s.text.slice(0, 180)}…</p>)}
                        </details>
                      )}
                      {i === chat.length - 1 && (
                        <div className="flex gap-3 text-sm mt-2">
                          <button className={pill(false)} disabled={busy} onClick={() => reAskAtStep("simpler", m.q)}>🪶 Explain again, simpler</button>
                          <button className={pill(false)} disabled={busy} onClick={() => reAskAtStep("deeper", m.q)}>🔬 Go deeper</button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
                )}
                <form onSubmit={(e) => { e.preventDefault(); askQuestion(); }} className="flex gap-2">
                  <input ref={askInputRef} aria-label="Your question" value={q} onChange={(e) => setQ(e.target.value)} placeholder={inputPlaceholder} className="flex-1 rounded-full border border-slate-300 dark:border-white/15 bg-transparent px-4 py-3" />
                  <button disabled={busy} className="px-6 rounded-full bg-ibm text-white font-semibold disabled:opacity-40">{busy ? "Thinking…" : "Ask"}</button>
                </form>
              </Card>
            )}

            {tab === "map" && (
              <Card>
                <h4 className="font-display text-lg mb-2">What to learn first</h4>
                {nodes ? (
                  <>
                    <ConceptMap key={`map-${textScale}`} nodes={nodes} textScale={textScale} />
                    <p className="text-sm opacity-70">Start with the solid blue concepts and move right.</p>
                  </>
                ) : <Mascot text={loc("drawingMap", uiStr.drawingMap)} />}
              </Card>
            )}

            {tab === "practice" && (
              <div className="space-y-4">
                {!practice ? <Mascot text={loc("makingPractice", uiStr.makingPractice)} /> : (
                  <>
                    <Card><h4 className="font-display text-lg mb-1">One-minute cheat sheet</h4><p>{practice.summary}</p></Card>
                    <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
                      {practice.flashcards.map((c, i) => (
                        <button key={i} onClick={() => setFlipped((f) => ({ ...f, [i]: !f[i] }))} className={`flip ${flipped[i] ? "on" : ""} h-40 text-left`} aria-label="Flip card">
                          <div className="h-full">
                            <div className="face rounded-3xl bg-ibm text-white p-5 grid place-items-center text-center font-display text-lg">{c.q}</div>
                            <div className="face back rounded-3xl bg-mint text-ink p-5 grid place-items-center text-center text-sm">{c.a}</div>
                          </div>
                        </button>
                      ))}
                    </div>
                    <Card>
                      <h4 className="font-display text-lg mb-3">Quick quiz</h4>
                      {practice.mcqs.map((m, qi) => (
                        <div key={qi} className="mb-4">
                          <p className="font-semibold mb-2">{m.q}</p>
                          <div className="grid sm:grid-cols-2 gap-2">
                            {m.options.map((o, k) => {
                              const done = picked[qi] !== undefined;
                              return (
                                <button key={k} onClick={() => mcq(qi, k, m.answer)} className={`text-left p-3 rounded-xl border text-sm ${done && k === m.answer ? "bg-emerald-500/20 border-emerald-500" : done && picked[qi] === k ? "bg-rose-500/20 border-rose-500" : "hover:border-ibm"}`}>{o}</button>
                              );
                            })}
                          </div>
                        </div>
                      ))}
                    </Card>
                  </>
                )}
              </div>
            )}

            {tab === "progress" && progressSection}
          </>
        )}
      </main>

      <footer className="relative text-center text-xs opacity-60 py-8">IBM watsonx.ai Granite · SimpliLearn AI</footer>
      <AnimatePresence>
        {savedPill && (
          <motion.button
            type="button"
            initial={{ opacity: 0, y: 16, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 12, scale: 0.96 }}
            onClick={openHistoryFromPill}
            className="fixed bottom-6 right-6 z-50 rounded-full bg-ibm text-white px-5 py-2.5 text-sm font-semibold shadow-2xl shadow-ibm/40 border border-white/15 hover:brightness-110 transition"
          >
            ✓ Saved to Progress · View
          </motion.button>
        )}
      </AnimatePresence>
      {quiz && doc?.doc_id && (
        <Diagnostic
          docId={doc.doc_id}
          lang={lang}
          preparingText={loc("preparingQuiz", uiStr.preparingQuiz)}
          cancelText={loc("cancel", uiStr.cancel)}
          onClose={() => setQuiz(false)}
          onDone={(l) => { setQuiz(false); change(l); }}
        />
      )}
      <Toast msg={toast} />
    </div>
  );
}
