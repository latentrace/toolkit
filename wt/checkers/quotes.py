"""Quoted passages bound to their held sources, and audited at every receipt.

The failure this encodes: a held transcript is replaced, and the replacement changes the wording
of a passage already quoted on the page ("as long as there's 24 hour notice" becomes "As long as
there's 24-hour notice, then"). A check that finds each quote in a corpus text at receipt time and
does not bind it cannot see that drift.
muck binds a quote to (document, start, end, hash of the span) and
re-derives the span from the source file on every audit. This module does that for our documents:

  * ``bind``   finds each quote in the named source texts and records the source file's SHA-256,
               the raw offsets, a 16-hex span hash and the text's provenance
  * ``write``  stores the rows beside the document as ``<stem>.quotes.json`` (the receipt, like the
               judge's ``.judge.json``)
  * ``audit``  re-reads each source and reports verified, moved, changed, missing or unlocated per
               row, plus unbound for a quote the document now carries that the binding does not
  * ``check``  the gate deliverable_qa asks: what withholds the ship verdict

Provenance says what verification proves. ``native`` and ``human`` text is the record or a person's
reading of it; ``ocr`` is a deterministic engine's reading (a character can be misread, a sentence
cannot be invented); ``model`` is a model's transcription of pixels, which can invent a sentence, so
a model row never verifies without a recorded human read of the page (``reviewed_by``). That is the
one place a quote that matches its transcript still fails.

Scope: a standard-stamped document published on or after GATE_SINCE that quotes a transcript owes a
binding; an earlier document or a legacy memo owes only what it carries. The matching core (the
normalization, the corpus, the quote scan) lives here and tools/quote_check.py imports it, so there
is one implementation. Static and read-only: no network, no canon. ASCII-only stdout.

Pages (merged here with the binding: Hagar's FieldGuide audit coded "the
right document, the wrong page" as its own error). A source text with page marks, the house capture's
"[page N]" lines or the form feed pdftotext writes between pages, gives each hit its page: the page the
quote's first word sits on, and both pages when it runs over a break. A PDF in the corpus is read page
by page through tools/page_map.py. The chip that follows a quote is its cite; ``cited_pages`` reads a
page named there ("page 3", "p. 3", "pp. 2-4"), and the tool compares the two under --strict-pages. A
bound row carries the pages it was found on.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections import namedtuple
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

QUOTE = re.compile(r"[\"\u201c]([^\"\u201c\u201d]{3,}?)[\"\u201d]")
CHIP = re.compile(r"\[(Primary|Secondary|Inferred)[^\]]*\]")
BLOCK_STAMP = re.compile(r"\*\*\((\d+:\d\d) - \d+:\d\d\)\*\*")
INLINE_STAMP = re.compile(r"\[(\d\d[:]\d\d[:]\d\d)\]")
PAGE_MARK = re.compile(r"\[page (\d+)\]")
FORM_FEED = "\f"
CITED_PAGE = re.compile(r"\b(?:pp?\.|pages?)\s*(\d+)(?:\s*(?:-|\u2013|to)\s*(\d+))?", re.I)
MAX_RANGE = 500
META_PUBLISHED = re.compile(r"<!--\s*meta:[^>]*?published=(\d{4}-\d{2}-\d{2})")
TRANSCRIPT_WORD = re.compile(r"\btranscri(?:pt|ption)s?\b", re.I)
TRANSCRIPT_IN_PROSE = "[transcript named in prose]"

Hit = namedtuple("Hit", "name path start end mark pages")

CURLY = {"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"'}
INVISIBLE = frozenset("\u00ad\u200b\u2060\ufeff")   # soft hyphen, zero-width space, word joiner, BOM

RECEIPT_SUFFIX = ".quotes.json"
SCHEMA = 1
PROVENANCE = ("native", "ocr", "human", "model")
GATE_SINCE = date(2026, 10, 3)
_SEP = "\x1f"


# ---------------------------------------------------------------- the matching core

def _fold(ch):
    """One source character as the check compares it: dropped if no reader sees it, a curly quote
    straightened, and a compatibility form unfolded (NFKC), so U+FB01 becomes the two letters "fi"."""
    if ch in INVISIBLE:
        return ""
    ch = CURLY.get(ch, ch)
    return unicodedata.normalize("NFKC", ch) if ord(ch) > 127 else ch


def norm(s):
    s = "".join(_fold(c) for c in s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _norm_map(raw):
    """The normalized text and, for each of its characters, the offset in the raw text (a character
    that unfolds to several maps each of them to its own offset, so a time mark stays exact)."""
    out, where, prev_space = [], [], False
    for i, raw_ch in enumerate(raw):
        for ch in _fold(raw_ch):
            if ch.isspace():
                if prev_space:
                    continue
                ch, prev_space = " ", True
            else:
                prev_space = False
            for low in ch.lower():
                out.append(low)
                where.append(i)
    return "".join(out), where


def time_mark(raw, pos):
    best = None
    for m in re.finditer(BLOCK_STAMP.pattern + "|" + INLINE_STAMP.pattern, raw):
        if m.start() > pos:
            break
        best = m.group(1) or m.group(2)
    if best and best.count(":") == 2:
        h, mnt, sec = best.split(":")
        best = f"{int(h) * 60 + int(mnt)}:{sec}"
    return best


def _fragments(quote):
    return [norm(f).rstrip(",.;:") for f in re.split(r"\.\.\.|\u2026", quote) if norm(f).strip(" ,.")]


def _locate_in(n, where, raw, quote):
    """(raw_start, raw_end, time_mark) of ``quote`` in one normalized text, or None."""
    pos, first, last = 0, None, None
    for f in _fragments(quote):
        i = n.find(f, pos)
        if i < 0:
            return None
        first = i if first is None else first
        pos = i + len(f)
        last = pos - 1
    if first is None:
        return None
    return where[first], where[last] + 1, time_mark(raw, where[first])


def page_starts(raw):
    """[(offset, page)] for each page a source text marks, in order, or [] when it marks none. A
    "[page N]" line opens page N; failing those, a form feed closes a page and the text opens on 1."""
    marks = [(m.start(), int(m.group(1))) for m in PAGE_MARK.finditer(raw)]
    if marks:
        return marks
    if FORM_FEED not in raw:
        return []
    starts, page = [(0, 1)], 1
    for i, ch in enumerate(raw):
        if ch == FORM_FEED:
            page += 1
            starts.append((i + 1, page))
    return starts


def page_at(starts, offset):
    """The page an offset falls on, or None (no marks, or text above the first mark)."""
    k = bisect.bisect_right([o for o, _ in starts], offset) - 1
    return starts[k][1] if k >= 0 else None


def cited_pages(cite):
    """The pages a chip names: "page 826", "p. 3", "pp. 2-4", "pages 2 to 3". An open or reversed
    range ("pp.1026-") keeps its first page."""
    out = set()
    for m in CITED_PAGE.finditer(cite or ""):
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        out.update(range(a, b + 1) if a <= b <= a + MAX_RANGE else (a,))
    return out


def _pages_label(pages):
    a, b = pages
    return f"p. {a}" if a == b else f"pp. {a}-{b}"


def _cited_label(cited):
    pages = sorted(cited)
    return f"p. {pages[0]}" if len(pages) == 1 else "pp. " + ", ".join(map(str, pages))


def _pdf_text(path):
    """A PDF's text layer as a house capture, "[page N]" at the head of each page, read through
    tools/page_map.py (pypdf, else pdftotext; neither is a STOP there). Imported here, not at the
    top, because page_map imports the tool that imports this module."""
    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.insert(0, root)
    from tools import page_map
    return "\n\n".join("[page %d]\n%s" % (n, text) for n, text in page_map.load(path).pages)


class Corpus:
    def __init__(self, paths):
        self.files = []
        for p in paths:
            if Path(p).suffix.lower() == ".pdf":
                raw = _pdf_text(p)
            else:
                raw = Path(p).read_text(encoding="utf-8", errors="replace")
            starts = page_starts(raw)
            # a capture's page markers fall mid-sentence ("... to benefit [page 2] from an ad valorem ...")
            raw = PAGE_MARK.sub(lambda m: " " * len(m.group(0)), raw)
            n, where = _norm_map(raw)
            self.files.append((Path(p).name, raw, n, where, str(p), starts))

    def locate(self, quote):
        """A Hit (file name, file path, raw start, raw end, time mark, pages) for the first file carrying
        every fragment in order, or None. ``pages`` is (first, last) when the file marks its pages, else
        None."""
        for name, raw, n, where, path, starts in self.files:
            hit = _locate_in(n, where, raw, quote)
            if hit:
                start, end, mark = hit
                a, b = page_at(starts, start), page_at(starts, end - 1)
                pages = (a, b) if a is not None and b is not None else None
                return Hit(name, path, start, end, mark, pages)
        return None

    def find(self, quote):
        hit = self.locate(quote)
        return (hit.name, hit.mark) if hit else None


def quotes_in(md_text, min_words=3):
    """(line number, quote, the paragraph's chip text, the quote's cite) for each quote in the body.
    The cite is the first chip after the quote in its paragraph, or "" when none follows. A paragraph
    that names a transcript in its prose (one briefing's ledger: "as YouTube's automatic
    transcript renders it", with a bare [Secondary] chip) adds TRANSCRIPT_IN_PROSE to its chip text, so
    transcript_cited() reads the sentence as well as the chip."""
    out = []
    paras, cur, start = [], [], 1
    for n, ln in enumerate(md_text.split("\n"), 1):
        if ln.strip().startswith("<!--"):
            continue
        if not ln.strip():
            if cur:
                paras.append((start, "\n".join(cur)))
            cur, start = [], n + 1
            continue
        if not cur:
            start = n
        cur.append(ln)
    if cur:
        paras.append((start, "\n".join(cur)))
    # a Markdown table is one paragraph, and its rows cite different records: scope each row by itself, or
    # one row naming a transcript makes every quoted title in the table transcript-cited (one briefing's ledger)
    units = []
    for start, p in paras:
        lines = p.split("\n")
        if all(ln.lstrip().startswith("|") for ln in lines):
            units.extend((start + i, ln) for i, ln in enumerate(lines))
        else:
            units.append((start, p))
    for start, p in units:
        chips = " ".join(m.group(0) for m in CHIP.finditer(p))
        if TRANSCRIPT_WORD.search(p):
            chips = (chips + " " + TRANSCRIPT_IN_PROSE).strip()
        for m in QUOTE.finditer(p):
            q = m.group(1).strip()
            if len(q.split()) >= min_words:
                after = CHIP.search(p, m.end())
                out.append((start + p[:m.start()].count("\n"), q, chips, after.group(0) if after else ""))
    return out


def transcript_cited(chips):
    return "transcript" in (chips or "").lower()


# ---------------------------------------------------------------- the binding

def receipt_path(md_path: Path) -> Path:
    md_path = Path(md_path)
    return md_path.parent / (md_path.stem + RECEIPT_SUFFIX)


def span_hash(start: int, end: int, span: str) -> str:
    return hashlib.sha256(f"{start}{_SEP}{end}{_SEP}{span}".encode("utf-8")).hexdigest()[:16]


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _rel(path, md_path):
    try:
        return os.path.relpath(path, Path(md_path).parent).replace(os.sep, "/")
    except ValueError:        # a different drive on Windows
        return str(path)


def bind(md_path, corpus_paths, provenance: Optional[Dict[str, str]] = None, min_words=3,
         text: Optional[str] = None) -> List[dict]:
    """One row per quote in the document: its source span and digests, or ``source`` None when the
    quote is found in no corpus file (kept, never dropped, so the audit can say so)."""
    md_path = Path(md_path)
    text = md_path.read_text(encoding="utf-8") if text is None else text
    prov = {}
    for k, v in (provenance or {}).items():
        if v not in PROVENANCE:
            raise ValueError("provenance %r not in %s" % (v, PROVENANCE))
        prov[Path(k).name] = v
    corpus = Corpus(corpus_paths)
    rows = []
    for line, quote, chips, _cite in quotes_in(text, min_words):
        row = {"quote": quote, "line": line, "transcript_cited": transcript_cited(chips), "source": None,
               "source_path": None, "source_sha256": None, "start": None, "end": None, "span_hash": None,
               "provenance": None, "reviewed_by": None, "time_mark": None, "pages": None}
        hit = corpus.locate(quote)
        if hit:
            raw = Path(hit.path).read_text(encoding="utf-8", errors="replace")
            row.update(source=hit.name, source_path=_rel(hit.path, md_path), source_sha256=_sha(hit.path),
                       start=hit.start, end=hit.end, span_hash=span_hash(hit.start, hit.end, raw[hit.start:hit.end]),
                       provenance=prov.get(hit.name, "native"), time_mark=hit.mark,
                       pages=list(hit.pages) if hit.pages else None)
        rows.append(row)
    return rows


def write(md_path, rows: List[dict]) -> Path:
    out = receipt_path(md_path)
    body = {"schema": SCHEMA, "bound_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "document": Path(md_path).name, "rows": rows}
    out.write_text(json.dumps(body, indent=1, ensure_ascii=True) + "\n", encoding="utf-8", newline="\n")
    return out


def load(md_path) -> Optional[dict]:
    p = receipt_path(md_path)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        return None
    return data


def _resolve_source(row, md_path):
    cands = []
    if row.get("source_path"):
        cands.append(Path(md_path).parent / row["source_path"])
    if row.get("source"):
        cands.append(Path(md_path).parent / row["source"])
    for c in cands:
        if c.exists():
            return c
    return None


def audit(md_path, text: Optional[str] = None, receipt: Optional[dict] = None) -> List[dict]:
    """Each bound row with a status, then an ``unbound`` row for each quote the document now carries
    that the binding does not. Statuses: verified (the span re-derives to the same hash), moved (the
    passage is intact at another offset), changed (the text at the offsets differs and the passage
    is nowhere in the file), missing (the source file is gone), unlocated (never found at binding)."""
    md_path = Path(md_path)
    receipt = receipt if receipt is not None else load(md_path)
    rows = list((receipt or {}).get("rows") or [])
    out = []
    for r in rows:
        res = dict(r)
        if r.get("source") is None:
            res["status"] = "unlocated"
            out.append(res)
            continue
        src = _resolve_source(r, md_path)
        if src is None:
            res["status"] = "missing"
            out.append(res)
            continue
        raw = src.read_text(encoding="utf-8", errors="replace")
        start, end = int(r["start"]), int(r["end"])
        res["source_changed"] = _sha(src) != r.get("source_sha256")
        if 0 <= start <= end <= len(raw) and span_hash(start, end, raw[start:end]) == r.get("span_hash"):
            res["status"] = "verified"
        else:
            hit = Corpus([src]).locate(r["quote"])
            if hit:
                res.update(status="moved", new_start=hit.start, new_end=hit.end)
            else:
                res["status"] = "changed"
        out.append(res)
    text = md_path.read_text(encoding="utf-8") if text is None else text
    bound = {norm(r["quote"]) for r in rows}
    for line, quote, chips, _cite in quotes_in(text):
        if norm(quote) not in bound:
            out.append({"quote": quote, "line": line, "transcript_cited": transcript_cited(chips),
                        "source": None, "status": "unbound"})
    return out


def published_on(text: str) -> Optional[date]:
    m = META_PUBLISHED.search(text or "")
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def check(md_path, text: str, standard: bool = True, since: date = GATE_SINCE) -> List[Tuple[str, str]]:
    """What withholds the ship verdict. Kinds: quotes_unverified (a bound row that is changed, moved,
    missing, or unlocated while citing a transcript), quotes_unreviewed_model (a model-transcription
    row with no reviewed_by), quotes_unbound (a transcript-cited quote with no binding, on a
    standard document published on or after ``since``, or on any document that carries a binding)."""
    md_path = Path(md_path)
    receipt = load(md_path)
    pub = published_on(text)
    gated = bool(standard and pub is not None and pub >= since)
    if receipt is None:
        if not gated:
            return []
        owed = [q for _, q, chips, _c in quotes_in(text) if transcript_cited(chips)]
        if not owed:
            return []
        return [("quotes_unbound", "%d transcript-cited quote(s) and no %s; bind them with "
                 "tools/quote_check.py <md> --corpus <texts> --bind" % (len(owed), receipt_path(md_path).name))]
    out = []
    results = audit(md_path, text, receipt)
    bad = [r for r in results if r["status"] in ("changed", "moved", "missing")
           or (r["status"] == "unlocated" and r.get("transcript_cited"))]
    if bad:
        out.append(("quotes_unverified", "; ".join("%s: %s (%s)" % (r["status"], r["quote"][:60],
                                                                     r.get("source") or "no source")
                                                   for r in bad)))
    unreviewed = sorted({r.get("source") or "" for r in results
                         if r.get("provenance") == "model" and not r.get("reviewed_by")})
    if unreviewed:
        out.append(("quotes_unreviewed_model", "model-transcribed source(s) with no recorded human read of the "
                                                "page: %s" % ", ".join(unreviewed)))
    unbound = [r for r in results if r["status"] == "unbound" and r.get("transcript_cited")]
    if unbound:
        out.append(("quotes_unbound", "%d transcript-cited quote(s) added after binding; re-run --bind: %s"
                    % (len(unbound), "; ".join(r["quote"][:60] for r in unbound))))
    return out
