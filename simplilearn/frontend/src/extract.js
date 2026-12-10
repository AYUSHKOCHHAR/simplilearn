const MAX_FILE_BYTES = 20 * 1024 * 1024;
const PDF_WORKER_URL = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";

function collectSlideText(xmlStr) {
  const doc = new DOMParser().parseFromString(xmlStr, "application/xml");
  const pNodes = doc.getElementsByTagName("a:p");
  const paras = pNodes.length ? pNodes : doc.getElementsByTagNameNS("*", "p");
  if (paras.length) {
    const out = [];
    for (let i = 0; i < paras.length; i += 1) {
      const tNodes = paras[i].getElementsByTagName("a:t");
      const fallback = tNodes.length ? tNodes : paras[i].getElementsByTagNameNS("*", "t");
      const lineParts = [];
      for (let j = 0; j < fallback.length; j += 1) {
        const val = (fallback[j].textContent || "").trim();
        if (val) lineParts.push(val);
      }
      const line = lineParts.join(" ").trim();
      if (line) out.push(line);
    }
    return out.join("\n\n");
  }
  const nodes = doc.getElementsByTagName("a:t");
  const fallback = nodes.length ? nodes : doc.getElementsByTagNameNS("*", "t");
  const parts = [];
  for (let i = 0; i < fallback.length; i += 1) {
    const val = (fallback[i].textContent || "").trim();
    if (val) parts.push(val);
  }
  return parts.join("\n\n");
}

const _HEADING_LINE_RE = /^(?:\d+(?:\.\d+)*[.):\-]\s+\S.+|#{1,4}\s+\S.+)$/;
const _SENT_END_RE = /[.!?:।]["')\]]*$/;
const _FORMULA_MATH_RE = /(?:[+\-*/^_∑Σ∏√∫≤≥≠≈×÷±]|_[A-Za-z0-9]|\^\d|\([^)]*[/+\-*^][^)]*\))/;

function parenBalance(s = "") {
  let bal = 0;
  for (const ch of String(s)) {
    if (ch === "(") bal += 1;
    else if (ch === ")") bal -= 1;
  }
  return bal;
}

function isFormulaCandidate(ln = "") {
  return ln.length <= 260 && ln.includes(" = ") && (_FORMULA_MATH_RE.test(ln) || parenBalance(ln) > 0);
}

export function normalizeExtractedStructure(rawText = "") {
  const rawLines = String(rawText || "").replace(/\r\n?/g, "\n").split("\n").map((l) => l.replace(/[ \t]+/g, " ").trim());

  // 1. Join broken formula lines (contains " = " + math symbols) with up to 3 following lines until parens balance
  const formulaJoined = [];
  for (let i = 0; i < rawLines.length; i += 1) {
    let ln = rawLines[i];
    if (!ln) {
      formulaJoined.push("");
      continue;
    }
    if (isFormulaCandidate(ln) && parenBalance(ln) > 0) {
      let steps = 0;
      let j = i + 1;
      while (parenBalance(ln) > 0 && steps < 3 && j < rawLines.length) {
        if (!rawLines[j]) {
          j += 1;
          continue;
        }
        const nextLn = rawLines[j];
        if ((_HEADING_LINE_RE.test(nextLn) && !nextLn.includes(" = ")) || /^Summary\s*:/i.test(nextLn)) break;
        ln = `${ln} ${nextLn}`;
        steps += 1;
        i = j;
        j += 1;
      }
    }
    formulaJoined.push(ln);
  }

  // 2. Rejoin lone digit line (2-9) following a line ending with ")" as superscript ^digit
  const merged = [];
  for (const trimmed of formulaJoined) {
    if (!trimmed) {
      merged.push("");
      continue;
    }
    if (/^[2-9]$/.test(trimmed)) {
      let prevIdx = merged.length - 1;
      let blanks = 0;
      while (prevIdx >= 0 && merged[prevIdx] === "") {
        blanks += 1;
        prevIdx -= 1;
      }
      if (
        prevIdx >= 0 &&
        /\)\s*$/.test(merged[prevIdx]) &&
        (blanks === 0 || (blanks <= 1 && /[=+\-*/^_∑Σ∏]/.test(merged[prevIdx])))
      ) {
        while (merged.length - 1 > prevIdx) merged.pop();
        merged[prevIdx] = `${merged[prevIdx].replace(/\s+$/, "")}^${trimmed}`;
        continue;
      }
    }
    merged.push(trimmed);
  }

  // 3. Keep headings, Summary:, and formula lines isolated; always put a blank line after headings and formulas
  const spaced = [];
  for (const ln of merged) {
    if (!ln) {
      if (spaced.length && spaced[spaced.length - 1] !== "") spaced.push("");
      continue;
    }
    const isFormula = isFormulaCandidate(ln);
    const isHeading = !isFormula && _HEADING_LINE_RE.test(ln) && ln.length <= 120;
    const isSummary = /^Summary\s*:/i.test(ln);
    if ((isHeading || isSummary || isFormula) && spaced.length && spaced[spaced.length - 1] !== "") {
      spaced.push("");
    }
    spaced.push(ln);
    if (isHeading || isFormula) {
      spaced.push("");
    }
  }
  return spaced.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

export function joinPages(pages = []) {
  let out = "";
  for (const rawPage of pages) {
    const p = String(rawPage || "").trim();
    if (!p) continue;
    if (!out) {
      out = p;
      continue;
    }
    const prevEndedSentence = _SENT_END_RE.test(out);
    const firstLine = p.split("\n")[0].trim();
    const nextStartsBlock =
      (_HEADING_LINE_RE.test(firstLine) && !firstLine.includes(" = ")) ||
      /^Summary\s*:/i.test(firstLine);
    out += (prevEndedSentence || nextStartsBlock ? "\n\n" : " ") + p;
  }
  return normalizeExtractedStructure(out);
}

function extractPdfPageText(items = []) {
  const heights = items
    .filter((it) => typeof it.str === "string" && it.str.trim())
    .map((it) => Math.abs(it.transform?.[3] || it.height || 12))
    .filter((h) => h > 0)
    .sort((a, b) => a - b);
  const bodyH = heights.length ? heights[Math.floor(heights.length / 2)] : 12;

  const lines = [];
  let cur = "";
  let baseY = null;
  let baseH = bodyH;
  let lastEndX = null;
  let subSupState = "";

  const flush = () => {
    const trimmed = cur.replace(/[ \t]+/g, " ").trim();
    if (trimmed) lines.push(trimmed);
    cur = "";
    lastEndX = null;
    subSupState = "";
  };

  for (const it of items) {
    const str = typeof it.str === "string" ? it.str : "";
    const trimmed = str.trim();
    const tr = it.transform || [];
    const x = typeof tr[4] === "number" ? tr[4] : null;
    const y = typeof tr[5] === "number" ? tr[5] : null;
    const h = Math.abs(tr[3] || it.height || bodyH) || bodyH;

    // Detect inline superscript / subscript via font size and baseline shift
    const inlineX = x !== null && lastEndX !== null && x >= lastEndX - 8 && x - lastEndX < baseH * 3;
    if (trimmed && y !== null && baseY !== null && inlineX && cur) {
      const refH = Math.max(baseH, bodyH);
      const isSmaller = h <= refH * 0.86;
      const dyUp = y - baseY;
      const dyDown = baseY - y;

      // Superscript (e.g. )^2 or x^2)
      if (
        (isSmaller && dyUp > refH * 0.12 && dyUp <= refH * 1.1) ||
        (/^[2-9]$/.test(trimmed) && /\)\s*$/.test(cur) && dyUp > refH * 0.16 && dyUp <= refH * 1.2)
      ) {
        if (subSupState === "sup") {
          cur += trimmed;
        } else if (/[A-Za-z0-9)\]]$/.test(cur)) {
          cur += `^${trimmed}`;
          subSupState = "sup";
        } else {
          cur += trimmed;
          subSupState = "sup";
        }
        lastEndX = x + (typeof it.width === "number" ? it.width : trimmed.length * h * 0.5);
        continue;
      }

      // Subscript (e.g. y_i, y_pred,i)
      if (isSmaller && dyDown > refH * 0.08 && dyDown <= refH * 0.9) {
        if (subSupState === "sub") {
          const gap = x - lastEndX;
          cur += (gap > 3 && !trimmed.startsWith(",") ? " " : "") + trimmed;
        } else if (/[A-Za-z0-9)\]]$/.test(cur)) {
          cur += `_${trimmed}`;
          subSupState = "sub";
        } else {
          cur += (cur.endsWith(" ") ? "" : " ") + trimmed;
          subSupState = "sub";
        }
        lastEndX = x + (typeof it.width === "number" ? it.width : trimmed.length * h * 0.5);
        continue;
      }
    }

    if (y !== null && baseY !== null) {
      const dy = Math.abs(y - baseY);
      if (dy > Math.max(4, baseH * 0.45)) {
        flush();
        if (dy > Math.max(baseH, h) * 1.65 && lines.length && lines[lines.length - 1] !== "") {
          lines.push("");
        }
      }
    }

    if (str) {
      subSupState = "";
      if (cur && !cur.endsWith(" ") && !str.startsWith(" ")) {
        const gap = x !== null && lastEndX !== null ? x - lastEndX : 4;
        if (gap > 2) cur += " ";
      }
      cur += str;
    }

    if (y !== null) {
      baseY = y;
      baseH = h;
    }
    if (x !== null) {
      lastEndX = x + (typeof it.width === "number" ? it.width : 0);
    }
    if (it.hasEOL) {
      flush();
    }
  }
  flush();
  return normalizeExtractedStructure(lines.join("\n"));
}

export function splitWordChunks(text, targetWords = 550) {
  const cleaned = text.replace(/\r\n?/g, "\n").trim();
  if (!cleaned) return [];
  const words = cleaned.split(/\s+/);
  const chunks = [];
  for (let i = 0; i < words.length; i += targetWords) {
    chunks.push(words.slice(i, i + targetWords).join(" "));
  }
  return chunks;
}

export async function extractFileText(file) {
  if (!file) throw new Error("No file selected.");
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  if (!["pdf", "docx", "pptx", "txt"].includes(ext)) {
    throw new Error("Unsupported file type. Please upload a PDF, DOCX, PPTX, or TXT file.");
  }
  if (file.size === 0) {
    throw new Error("This file is empty.");
  }
  if (file.size > MAX_FILE_BYTES) {
    throw new Error("File is too large (maximum size is 20 MB).");
  }

  const buffer = await file.arrayBuffer();
  let text = "";

  if (ext === "txt") {
    text = normalizeExtractedStructure(new TextDecoder("utf-8").decode(buffer));
  } else if (ext === "pdf") {
    const pdfjsLib = window.pdfjsLib;
    if (!pdfjsLib) throw new Error("PDF parser failed to load. Please refresh and try again.");
    pdfjsLib.GlobalWorkerOptions.workerSrc = PDF_WORKER_URL;
    const pdf = await pdfjsLib.getDocument({ data: new Uint8Array(buffer) }).promise;
    const pages = [];
    for (let p = 1; p <= pdf.numPages; p += 1) {
      const page = await pdf.getPage(p);
      const content = await page.getTextContent();
      const pageText = extractPdfPageText(content.items);
      if (pageText) pages.push(pageText);
    }
    text = joinPages(pages);
    if (!text) {
      throw new Error("No text found in this PDF. Scanned or image-only PDFs cannot be read.");
    }
  } else if (ext === "docx") {
    const mammoth = window.mammoth;
    if (!mammoth) throw new Error("DOCX parser failed to load. Please refresh and try again.");
    const res = await mammoth.extractRawText({ arrayBuffer: buffer });
    text = normalizeExtractedStructure(
      (res.value || "")
        .replace(/\r\n?/g, "\n")
        .split(/\n+/)
        .map((p) => p.trim())
        .filter(Boolean)
        .join("\n\n")
    );
  } else if (ext === "pptx") {
    const JSZip = window.JSZip;
    if (!JSZip) throw new Error("PPTX parser failed to load. Please refresh and try again.");
    const zip = await JSZip.loadAsync(buffer);
    const slideFiles = Object.keys(zip.files)
      .map((name) => {
        const m = /^ppt\/slides\/slide(\d+)\.xml$/i.exec(name);
        return m ? { name, num: Number(m[1]) } : null;
      })
      .filter(Boolean)
      .sort((a, b) => a.num - b.num);
    const slides = [];
    for (const s of slideFiles) {
      const xml = await zip.files[s.name].async("string");
      const slideText = collectSlideText(xml).trim();
      if (slideText) slides.push(slideText);
    }
    text = normalizeExtractedStructure(slides.join("\n\n"));
  }

  if (!text.trim()) {
    throw new Error("No readable text could be extracted from this file.");
  }
  return text.trim();
}
