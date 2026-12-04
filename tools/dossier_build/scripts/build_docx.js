#!/usr/bin/env node
/*
 * build_docx.js — render a filled dossier template into a styled .docx.
 *
 * Reads a content markdown file (see content.template.md for the contract) and
 * emits an intelligence-report-styled Word document set in Chakra Petch. Font
 * embedding is a separate step (embed_fonts.py); this script only references the
 * font by name so the build stays auditable in two clean passes.
 *
 * Usage:
 *   node build_docx.js --in content.md --out dossier.docx
 *
 * Design intent: a sober document-of-record, not a campaign flyer. One accent
 * color, generous whitespace, confidence chips that make the labeling visible at
 * a glance. The restraint is the point — a 501(c)(3) public-education product
 * should read as evidentiary, not persuasive.
 */
"use strict";
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell,
  Header, Footer, AlignmentType, LevelFormat, HeadingLevel, BorderStyle,
  WidthType, ShadingType, PageNumber, PageBreak, TableOfContents, Tab,
  TabStopType, ExternalHyperlink, UnderlineType,
} = require("docx");

// ---- design tokens --------------------------------------------------------
const FONT = "Chakra Petch";
const INK = "16191D";          // near-black body text
const ACCENT = "234E52";       // dark teal-slate: rules, section marks, numbers
const MUTED = "5B6770";        // secondary text
const RULE = "C9CFD4";         // hairline borders
const TINT = "EEF2F4";         // table header / callout background
const CALLOUT_BG = "16191D";   // central-tension panel: near-black, to focus the eye on the core takeaway

// confidence label -> chip color. Echoes the tier ladder: confirmed reads as
// settled, alleged as caution, inference as a reading, do-not-publish as a stop.
const LABELS = {
  "confirmed":      { text: "CONFIRMED",      fill: "1B5E3F" },
  "corroborated":   { text: "CORROBORATED",   fill: "246B57" },
  "alleged":        { text: "ALLEGED",        fill: "9A6B00" },
  "alleged/unverified": { text: "ALLEGED / UNVERIFIED", fill: "9A6B00" },
  "unverified":     { text: "UNVERIFIED",     fill: "9A6B00" },
  "inference":      { text: "INFERENCE",      fill: "2B5C82" },
  "do not publish": { text: "DO NOT PUBLISH", fill: "8A2A22" },
};

const PAGE = { width: 12240, height: 15840 };
const MARGIN = 1440;                       // 1 inch
const CONTENT_W = PAGE.width - 2 * MARGIN;  // 9360 DXA

// ---- argument parsing -----------------------------------------------------
function args() {
  const a = process.argv.slice(2);
  const o = { in: "content.md", out: "dossier.docx" };
  for (let i = 0; i < a.length; i++) {
    if (a[i] === "--in") o.in = a[++i];
    else if (a[i] === "--out") o.out = a[++i];
  }
  return o;
}

// ---- frontmatter ----------------------------------------------------------
function splitFrontmatter(src) {
  const m = src.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?/);
  if (!m) return { meta: {}, body: src };
  const meta = {};
  for (const line of m[1].split(/\r?\n/)) {
    const mm = line.match(/^(\w+):\s*(.*)$/);
    if (mm) meta[mm[1]] = mm[2].trim();
  }
  return { meta, body: src.slice(m[0].length) };
}

// Strip HTML comments (writer guidance) before parsing.
function stripComments(src) {
  return src.replace(/<!--[\s\S]*?-->/g, "");
}

// Separate the document into: the cover title (# ...), the cover preamble (any
// prose between the title and the first "## section" — this is the methodology
// block, which belongs on the cover), and the sections (first "##" onward, which
// become the body and start on page 2).
function splitSections(clean) {
  const lines = clean.split(/\r?\n/);
  let title = null, titleIdx = -1, firstSec = lines.length;
  for (let i = 0; i < lines.length; i++) {
    const t = lines[i].trim();
    if (titleIdx === -1 && /^#\s+/.test(t)) { title = t.replace(/^#\s+/, "").trim(); titleIdx = i; continue; }
    if (/^##\s/.test(t)) { firstSec = i; break; }
  }
  const preStart = titleIdx === -1 ? 0 : titleIdx + 1;
  const preamble = lines.slice(preStart, firstSec).join("\n").trim();
  const sections = lines.slice(firstSec).join("\n");
  return { title, preamble, sections };
}

// ---- inline rendering -----------------------------------------------------
// Handles **bold** and [text](url). Returns an array of TextRun / ExternalHyperlink
// runs. A [text](url) span renders as a TRUE Word hyperlink: the anchor text only,
// accent-colored and underlined, with the URL embedded as the link target — no
// trailing muted "(url)". (vendor patch: the upstream skill printed
// the URL inline as muted text, which clutters a record-of-reference document and
// is not clickable; an embedded hyperlink keeps the minimal-anchor RDP style.)
function inlineRuns(text, base = {}) {
  const runs = [];
  // tokenize on ** and [..](..)
  const re = /(\*\*[^*]+\*\*)|(\[[^\]]+\]\([^)]+\))/g;
  let last = 0, m;
  const push = (t, extra = {}) => {
    if (t) runs.push(new TextRun({ text: t, font: FONT, color: INK, size: 21, ...base, ...extra }));
  };
  while ((m = re.exec(text)) !== null) {
    push(text.slice(last, m.index));
    if (m[1]) {
      push(m[1].slice(2, -2), { bold: true });
    } else if (m[2]) {
      const lm = m[2].match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      runs.push(new ExternalHyperlink({
        link: lm[2],
        children: [new TextRun({
          text: lm[1], font: FONT, size: 21, color: ACCENT,
          underline: { type: UnderlineType.SINGLE, color: ACCENT },
          ...base,
        })],
      }));
    }
    last = re.lastIndex;
  }
  push(text.slice(last));
  return runs;
}

// A confidence chip: white bold text on a colored fill, with hair spaces so it
// reads as a pill rather than a highlight.
function chip(key) {
  const def = LABELS[key];
  return new TextRun({
    text: ` ${def.text} `,
    font: FONT, bold: true, size: 16, color: "FFFFFF",
    shading: { type: ShadingType.CLEAR, fill: def.fill, color: "auto" },
  });
}

// Detect a leading [[Label]] token; return {key, rest} or null.
function leadingLabel(text) {
  const m = text.match(/^\[\[([^\]]+)\]\]\s*/);
  if (!m) return null;
  const key = m[1].trim().toLowerCase();
  if (!LABELS[key]) return null;
  return { key, rest: text.slice(m[0].length) };
}

// ---- block-level paragraph builders --------------------------------------
function bodyParagraph(text) {
  const lab = leadingLabel(text);
  const children = [];
  if (lab) {
    children.push(chip(lab.key), new TextRun({ text: "  ", font: FONT }));
    children.push(...inlineRuns(lab.rest));
  } else {
    children.push(...inlineRuns(text));
  }
  return new Paragraph({
    children,
    spacing: { after: 140, line: 276 },
    alignment: AlignmentType.LEFT,
  });
}

function bullet(text, level) {
  return new Paragraph({
    numbering: { reference: "bullets", level },
    children: inlineRuns(text),
    spacing: { after: 60, line: 264 },
  });
}

function numbered(text) {
  return new Paragraph({
    numbering: { reference: "numbers", level: 0 },
    children: inlineRuns(text),
    spacing: { after: 80, line: 264 },
  });
}

function callout(text) {
  // Central-tension pull-quote: white text on a near-black panel (CALLOUT_BG). The
  // high contrast pulls the eye straight to the core takeaway. A one-cell table is
  // what gives a filled block real interior padding in docx (paragraph shading
  // alone has none), so the box reads as a deliberate callout, not a highlight.
  const none = { style: BorderStyle.NONE, size: 0, color: "auto" };
  const borders = { top: none, bottom: none, left: none, right: none,
                    insideHorizontal: none, insideVertical: none };
  return new Table({
    width: { size: CONTENT_W, type: WidthType.DXA },
    columnWidths: [CONTENT_W],
    borders,
    rows: [new TableRow({ children: [new TableCell({
      borders,
      width: { size: CONTENT_W, type: WidthType.DXA },
      shading: { type: ShadingType.CLEAR, fill: CALLOUT_BG, color: "auto" },
      margins: { top: 200, bottom: 200, left: 240, right: 240 },
      children: [new Paragraph({
        spacing: { line: 300, before: 60, after: 60 },
        children: inlineRuns(text, { color: "FFFFFF", size: 23 }),
      })],
    })] })],
  });
}

function sectionHeader(num, title) {
  // "/ N. TITLE" with the slash + number in accent, a bottom rule, outlineLevel
  // for optional TOC. Kept as styled runs (not a built-in heading style) so the
  // accent mark survives; outlineLevel still feeds the TOC.
  return new Paragraph({
    spacing: { before: 320, after: 120 },
    outlineLevel: 0,
    border: { bottom: { style: BorderStyle.SINGLE, size: 8, color: ACCENT, space: 6 } },
    children: [
      new TextRun({ text: "/ ", font: FONT, bold: true, size: 26, color: ACCENT }),
      num ? new TextRun({ text: num + ".  ", font: FONT, bold: true, size: 26, color: ACCENT }) : new TextRun(""),
      new TextRun({ text: title.toUpperCase(), font: FONT, bold: true, size: 26, color: INK }),
    ],
  });
}

function subHeader(title) {
  return new Paragraph({
    spacing: { before: 180, after: 60 },
    outlineLevel: 1,
    children: [new TextRun({ text: title, font: FONT, bold: true, size: 22, color: ACCENT })],
  });
}

// A thin vertical gap (used around block panels that have no external spacing).
function spacer(after = 80) {
  return new Paragraph({ spacing: { after }, children: [new TextRun({ text: "", font: FONT, size: 8 })] });
}

// ---- tables ---------------------------------------------------------------
function buildTable(rows) {
  const ncol = rows[0].length;
  const colW = Math.floor(CONTENT_W / ncol);
  const widths = Array(ncol).fill(colW);
  widths[ncol - 1] = CONTENT_W - colW * (ncol - 1); // absorb rounding
  const border = { style: BorderStyle.SINGLE, size: 2, color: RULE };
  const borders = { top: border, bottom: border, left: border, right: border };

  const trows = rows.map((cells, ri) => new TableRow({
    tableHeader: ri === 0,
    children: cells.map((c, ci) => new TableCell({
      borders,
      width: { size: widths[ci], type: WidthType.DXA },
      shading: ri === 0 ? { type: ShadingType.CLEAR, fill: ACCENT, color: "auto" }
                        : { type: ShadingType.CLEAR, fill: "FFFFFF", color: "auto" },
      margins: { top: 70, bottom: 70, left: 110, right: 110 },
      children: [new Paragraph({
        children: ri === 0
          ? [new TextRun({ text: c, font: FONT, bold: true, size: 19, color: "FFFFFF" })]
          : inlineRuns(c, { size: 19 }),
      })],
    })),
  }));

  return new Table({
    width: { size: CONTENT_W, type: WidthType.DXA },
    columnWidths: widths,
    rows: trows,
  });
}

// ---- the parser -----------------------------------------------------------
// Line-oriented and deliberately small: it understands exactly the constructs
// the template uses, nothing more. Auditable top to bottom.
function parseBody(body) {
  const lines = body.split(/\r?\n/);
  const out = [];          // array of docx elements
  let i = 0;
  let title = null;

  const flushTable = (buf) => {
    // buf: array of raw "| a | b |" lines; drop the |---| separator row
    const rows = buf
      .filter((l) => !/^\s*\|?[\s:|-]+\|?\s*$/.test(l) || l.replace(/[^|]/g, "").length === 0)
      .map((l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim()));
    if (rows.length) out.push(buildTable(rows));
  };

  while (i < lines.length) {
    let line = lines[i];
    const t = line.trim();

    if (t === "") { i++; continue; }

    // table block
    if (/^\|.*\|/.test(t)) {
      const buf = [];
      while (i < lines.length && /^\s*\|.*\|/.test(lines[i].trim())) { buf.push(lines[i].trim()); i++; }
      flushTable(buf);
      continue;
    }

    // headings
    let m;
    if ((m = t.match(/^#\s+(.*)$/))) { title = m[1].trim(); i++; continue; } // cover title, handled separately
    if ((m = t.match(/^##\s+(\d+)\.\s+(.*)$/))) { out.push(sectionHeader(m[1], m[2].trim())); i++; continue; }
    if ((m = t.match(/^##\s+(.*)$/))) { out.push(sectionHeader(null, m[1].trim())); i++; continue; }
    if ((m = t.match(/^###\s+(.*)$/))) { out.push(subHeader(m[1].trim())); i++; continue; }

    // callout
    if ((m = t.match(/^>\s?(.*)$/))) {
      let buf = [m[1]];
      i++;
      while (i < lines.length && /^>\s?/.test(lines[i].trim())) { buf.push(lines[i].trim().replace(/^>\s?/, "")); i++; }
      out.push(spacer(80), callout(buf.join(" ")), spacer(120));
      continue;
    }

    // bullets (two-space indent => sub-level)
    if (/^(\s*)[-*]\s+/.test(line)) {
      while (i < lines.length && /^(\s*)[-*]\s+/.test(lines[i])) {
        const lm = lines[i].match(/^(\s*)[-*]\s+(.*)$/);
        const level = Math.min(1, Math.floor(lm[1].length / 2));
        // a bullet line may itself open with a label chip
        out.push(bulletMaybeLabeled(lm[2], level));
        i++;
      }
      continue;
    }

    // numbered (N.  or  N/)
    if (/^\s*\d+[.\/]\s+/.test(line)) {
      while (i < lines.length && /^\s*\d+[.\/]\s+/.test(lines[i])) {
        const lm = lines[i].match(/^\s*\d+[.\/]\s+(.*)$/);
        out.push(numbered(lm[1]));
        i++;
      }
      continue;
    }

    // paragraph: gather until blank / next block marker
    {
      const buf = [t];
      i++;
      while (i < lines.length) {
        const n = lines[i].trim();
        if (n === "" || /^(#{1,3}\s|>\s?|\||\s*[-*]\s|\s*\d+[.\/]\s)/.test(lines[i])) break;
        buf.push(n);
        i++;
      }
      out.push(bodyParagraph(buf.join(" ")));
    }
  }
  return { title, elements: out };
}

function bulletMaybeLabeled(text, level) {
  const lab = leadingLabel(text);
  if (!lab) return bullet(text, level);
  return new Paragraph({
    numbering: { reference: "bullets", level },
    spacing: { after: 60, line: 264 },
    children: [chip(lab.key), new TextRun({ text: "  ", font: FONT }), ...inlineRuns(lab.rest)],
  });
}

// ---- cover page -----------------------------------------------------------
function coverPage(meta, title, preamble) {
  const el = [];
  el.push(new Paragraph({ spacing: { before: 1200 } }));
  el.push(new Paragraph({
    spacing: { after: 40 },
    children: [new TextRun({ text: "PUBLIC-EDUCATION DOSSIER", font: FONT, bold: true, size: 20, color: ACCENT, characterSpacing: 60 })],
  }));
  el.push(new Paragraph({
    border: { bottom: { style: BorderStyle.SINGLE, size: 12, color: ACCENT, space: 8 } },
    spacing: { after: 220 },
    children: [new TextRun({ text: (meta.subject || title || "Subject").toUpperCase(), font: FONT, bold: true, size: 48, color: INK })],
  }));
  if (meta.locale) el.push(new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: meta.locale, font: FONT, size: 24, color: MUTED })] }));
  if (meta.descriptor) el.push(new Paragraph({ spacing: { after: 240, line: 300 }, children: inlineRuns(meta.descriptor, { size: 22, color: INK }) }));

  // meta rows
  const metaRow = (k, v) => new Paragraph({
    spacing: { after: 40 },
    children: [
      new TextRun({ text: k + "   ", font: FONT, bold: true, size: 18, color: ACCENT }),
      new TextRun({ text: v, font: FONT, size: 18, color: INK }),
    ],
  });
  if (meta.compiled) el.push(metaRow("COMPILED", meta.compiled));

  // sources & method — the lead-in prose, rendered as a cover block (not floated
  // onto page 2). Split on blank lines so multiple short paragraphs stay separate.
  if (preamble) {
    el.push(new Paragraph({ spacing: { before: 280, after: 80 }, children: [new TextRun({ text: "SOURCES & METHOD", font: FONT, bold: true, size: 18, color: ACCENT })] }));
    for (const para of preamble.split(/\n\s*\n/)) {
      const flat = para.replace(/\s*\n\s*/g, " ").trim();
      if (flat) el.push(new Paragraph({ spacing: { after: 100, line: 264 }, children: inlineRuns(flat, { size: 19, color: INK }) }));
    }
  }

  // confidence legend — transparency about the labeling system, on the cover
  el.push(new Paragraph({ spacing: { before: 280, after: 80 }, children: [new TextRun({ text: "CONFIDENCE LABELS", font: FONT, bold: true, size: 18, color: ACCENT })] }));
  const legend = [
    ["confirmed", "rests on a primary record cited in this document"],
    ["alleged", "asserted but not in the public record; not published as fact"],
    ["inference", "the author's reading of the records, marked as such"],
    ["do not publish", "tracked internally; withheld from the public product"],
  ];
  for (const [k, desc] of legend) {
    el.push(new Paragraph({
      spacing: { after: 50 },
      children: [chip(k), new TextRun({ text: "   " + desc, font: FONT, size: 18, color: MUTED })],
    }));
  }
  el.push(new Paragraph({ children: [new PageBreak()] }));
  return el;
}

// ---- assemble -------------------------------------------------------------
function main() {
  const o = args();
  const src = fs.readFileSync(o.in, "utf8");
  const { meta, body } = splitFrontmatter(src);
  const clean = stripComments(body);
  const { title, preamble, sections } = splitSections(clean);
  const { elements } = parseBody(sections);

  const children = [...coverPage(meta, title, preamble)];
  if (String(meta.toc).toLowerCase() === "true") {
    children.push(new Paragraph({ spacing: { after: 160 }, children: [new TextRun({ text: "CONTENTS", font: FONT, bold: true, size: 24, color: INK })] }));
    children.push(new TableOfContents("Contents", { hyperlink: true, headingStyleRange: "1-1" }));
    children.push(new Paragraph({ children: [new PageBreak()] }));
  }
  children.push(...elements);

  const footerLine = (meta.author && /501\(c\)\(3\)/.test(meta.author))
    ? "Public-education dossier. Compiled for civic transparency. Findings labeled Confirmed / Alleged / Inference."
    : "Public-education dossier. Findings labeled Confirmed / Alleged / Inference.";

  const doc = new Document({
    creator: "Public-Education Dossier Builder",
    title: meta.subject || title || "Dossier",
    description: "Public-education power map",
    styles: { default: { document: { run: { font: FONT, size: 21, color: INK } } } },
    numbering: {
      config: [
        { reference: "bullets", levels: [
          { level: 0, format: LevelFormat.BULLET, text: "\u2013", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 460, hanging: 240 } } } },
          { level: 1, format: LevelFormat.BULLET, text: "\u00B7", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 900, hanging: 240 } } } },
        ]},
        { reference: "numbers", levels: [
          { level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 460, hanging: 280 } } } },
        ]},
      ],
    },
    sections: [{
      properties: { page: { size: { width: PAGE.width, height: PAGE.height }, margin: { top: MARGIN, right: MARGIN, bottom: MARGIN, left: MARGIN } } },
      footers: {
        default: new Footer({ children: [
          new Paragraph({
            border: { top: { style: BorderStyle.SINGLE, size: 4, color: RULE, space: 6 } },
            tabStops: [{ type: TabStopType.RIGHT, position: CONTENT_W }],
            children: [
              new TextRun({ text: footerLine, font: FONT, size: 14, color: MUTED }),
              new TextRun({ children: [new Tab()], font: FONT }),
              new TextRun({ text: "p. ", font: FONT, size: 14, color: MUTED }),
              new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 14, color: MUTED }),
            ],
          }),
        ]}),
      },
      children,
    }],
  });

  Packer.toBuffer(doc).then((buf) => {
    fs.writeFileSync(o.out, buf);
    console.log("wrote", o.out, "(" + buf.length + " bytes)");
  });
}

main();
