"""Draft open-format claims from a delivered package: the data layer of the claim ledger.

A delivered briefing already holds what a claim needs. The editorial judge's writing rule puts one
claim in a sentence; the sentence's chip names its source ids ("[Primary, B5-138]"); the quote it
carries is bound to a span of a held text in <stem>.quotes.json (wt.checkers.quotes); and the seven-column source ledger describes each id. This module reads those four things
and writes three files for the claims.py tooling in the news-atom-lite fork (claims.md, v0.1):

  * ``<stem>.claims.jsonl``      the claims every input fully supports, each one review pending
  * ``<stem>.claims_todo.csv``   one row per chipped sentence it could not complete, with the reasons
  * ``<stem>.sources.map.json``  each source id and the held text file its spans index

It drafts and never adjudicates. A statement is the briefing's own sentence with its chip
removed, so no new prose is written and no judge pass is owed. Nothing is approved here; a
person approves rows with ``approve``, which records who and when. Whatever needs judgment goes to the
to-do list instead of a guess: a chip with no source id, a sentence citing several sources (the quote
cannot be attributed by rule), a bound file that backs two source ids, an inference (its basis claims are a person's call), allegation or
denial wording (the stance and its party), absence wording (it owes a search scope), an id missing
from the ledger, a paraphrase with no bound quote, or a claim with no dated record behind it.

The evidence hash is the bound text capture's (``hash_basis`` in ext). Where the held record is a PDF
whose text was bound, a person replaces it with the native file's hash before the row is approved.
Read-only on canon and on the package; stdlib only; ASCII-only stdout.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wt.checkers.quotes import CHIP, RECEIPT_SUFFIX
from wt.sources.ckan.ckan_parse import neutralise_cell

DRAFTED_BY = "wt.dossier.ledger_claims v0"
SEP = "\x1f"

# A ledger id: a package-local id (B5-138) or a canon document id (S and digits).
LEDGER_ID = re.compile(r"^(?:[A-Z][A-Z0-9]{0,5}-\d+|S\d{3,})$")
LABELS = ("Primary", "Secondary", "Inferred")

# Wording a rule cannot read safely. The first family carries a stance and its party, the second a
# claim about the whole record, which owes the search behind it.
ALLEGATION = re.compile(
    r"\b(alleg\w*|accus\w*|indict\w*|charg(?:ed|es|ing)\b|den(?:y|ies|ied|ial)|disput\w*|"
    r"contend\w*|claim(?:s|ed)?\b|reportedly)", re.IGNORECASE)
ABSENCE = re.compile(
    r"\b(no record|not found|does not show|do not show|did not show|did not find|no evidence|"
    r"none of|nothing in|no filing|no mention|not listed|not named|names no|show no)\b",
    re.IGNORECASE)
MONEY = re.compile(r"[$\u20ac\u00a3]\s?\d|\b\d[\d,.]*\s?(?:%|percent|million|billion|thousand)\b",
                   re.IGNORECASE)
DATED = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|"
                   r"November|December)\s+\d{1,2}\b|\b(?:19|20)\d{2}-\d{2}-\d{2}\b")

ABBREV = frozenset("""jr sr mr mrs ms dr st no nos inc corp co ltd llc plc vs v e.g i.e etc u.s u.k
u.a.e a.m p.m jan feb mar apr jun jul aug sep sept oct nov dec dept gov sen rep gen col capt lt sgt
fig pp p ch art sec approx est al op cit ed eds vol rev hon""".split())

MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}

_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_MD_EMPH = re.compile(r"(\*\*|__|\*|_|`)(?=\S)(.+?)(?<=\S)\1")
_WS = re.compile(r"\s+")


# ---------------------------------------------------------------- small parts

@dataclass
class LedgerRow:
    id: str
    record: str
    url: str
    custodian: str
    date: str
    establishes: str
    status: str
    location: str


@dataclass
class Cite:
    label: str
    ids: List[str]
    descriptors: List[str]


@dataclass
class Sentence:
    line: int           # 1-based line where the sentence starts
    end_line: int       # 1-based line where it ends
    text: str
    section: str


def norm(s: str) -> str:
    """Comparison key: NFC, straight quotes, collapsed whitespace, case folded."""
    s = unicodedata.normalize("NFC", s or "")
    s = s.translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x00AD: None,
                     0x200B: None, 0xFEFF: None})
    return _WS.sub(" ", s).strip().casefold()


_MONTH = r"(January|February|March|April|May|June|July|August|September|October|November|December)"
# "September 11 and 15, 2025", "October 1 to November 12, 2025", "May 3 and June 9, 2024": the year
# closes the run, so every day in it belongs to that year.
_DAY_RUN = re.compile(_MONTH + r"\s+(\d{1,2})((?:\s*(?:,|and|to|through|-|\u2013)\s*(?:"
                      + _MONTH + r"\s+)?\d{1,2})*),?\s+(\d{4})", re.IGNORECASE)
_MONTH_YEAR = re.compile(_MONTH + r"\s+(\d{4})\b", re.IGNORECASE)


def iso_date(text: str) -> Optional[str]:
    """A ledger date to ISO. Exact forms (2026-10-07, October 7, 2026, October 2026, 2026) map
    directly; a cell that names several dates or a range ("read October 7 and 8, 2026", "November
    2024 to March 2025") gives its latest, the date of the newest record behind it. Else None."""
    t = (text or "").strip().rstrip(".")
    if re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", t):
        return t
    found: List[Tuple[int, int, int]] = []
    for m in _DAY_RUN.finditer(t):
        year, month = int(m.group(5)), MONTHS[m.group(1).lower()]
        found.append((year, month, int(m.group(2))))
        for mm in re.finditer(r"(?:" + _MONTH + r"\s+)?(\d{1,2})", m.group(3) or "", re.IGNORECASE):
            if mm.group(1):
                month = MONTHS[mm.group(1).lower()]
            found.append((year, month, int(mm.group(2))))
    if found:
        y, mo, d = max(found)
        return "%04d-%02d-%02d" % (y, mo, d)
    months = [(int(m.group(2)), MONTHS[m.group(1).lower()]) for m in _MONTH_YEAR.finditer(t)]
    if months:
        y, mo = max(months)
        return "%04d-%02d" % (y, mo)
    return None


def plain(text: str) -> str:
    """Markdown link text and emphasis reduced to their words."""
    text = _LINK.sub(r"\1", text)
    for _ in range(3):
        text = _MD_EMPH.sub(r"\2", text)
    return text


# ---------------------------------------------------------------- the source ledger

def _cells(line: str) -> List[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [c.strip() for c in body.split("|")]


def parse_ledger(md_text: str) -> Dict[str, LedgerRow]:
    """Every row of every table whose header starts with an ID column and names a Record column."""
    rows: Dict[str, LedgerRow] = {}
    lines = md_text.splitlines()
    i = 0
    while i < len(lines):
        head = lines[i]
        if head.lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|\s*:?-{3,}", lines[i + 1]):
            cols = [c.lower() for c in _cells(head)]
            if cols and cols[0] == "id" and "record" in cols:
                ix = {name: cols.index(name) for name in cols}
                j = i + 2
                while j < len(lines) and lines[j].lstrip().startswith("|"):
                    cells = _cells(lines[j])
                    j += 1
                    if not cells or not LEDGER_ID.match(cells[0]):
                        continue

                    def cell(name: str) -> str:
                        k = ix.get(name)
                        return cells[k] if k is not None and k < len(cells) else ""
                    rec = cell("record")
                    link = _LINK.search(rec)
                    rows[cells[0]] = LedgerRow(
                        id=cells[0], record=plain(rec).strip(), url=link.group(2) if link else "",
                        custodian=plain(cell("custodian")), date=cell("date"),
                        establishes=plain(cell("establishes")), status=plain(cell("status")),
                        location=plain(cell("location")))
                i = j
                continue
        i += 1
    return rows


# ---------------------------------------------------------------- sentences and chips

def _split_sentences(par: str) -> List[Tuple[int, int]]:
    """(start, end) offsets of the sentences in one paragraph."""
    out, start = [], 0
    for m in re.finditer(r"[.!?][\"\u201d\u2019')\]]*\s+", par):
        pre = par[start:m.start()]
        token = re.search(r"([A-Za-z][A-Za-z.]*)$", pre)
        word = token.group(1).lower().rstrip(".") if token else ""
        nxt = par[m.end():m.end() + 1]
        if word in ABBREV or re.fullmatch(r"[a-z]", word or "") or (token and re.fullmatch(r"(?:[A-Z]\.)+[A-Z]?", token.group(1) + ".")):
            continue
        if nxt and not (nxt.isupper() or nxt.isdigit() or nxt in "\"\u201c'(["):
            continue
        out.append((start, m.end()))
        start = m.end()
    if par[start:].strip():
        out.append((start, len(par)))
    return out


def iter_sentences(md_text: str) -> List[Sentence]:
    """Body sentences, skipping headings, tables, fenced code and HTML comments. A chip that follows
    the full stop ("... them. [Primary, B5-1]") is moved back onto the sentence it cites."""
    sentences: List[Sentence] = []
    section = ""
    par: List[Tuple[int, str]] = []
    in_fence = in_comment = False

    def flush() -> None:
        if not par:
            return
        text, offsets = "", []
        for ln, t in par:
            if text:
                text += " "
            offsets.append((len(text), ln))
            text += t.strip()
        for a, b in _split_sentences(text):
            chunk = text[a:b].strip()
            if not chunk:
                continue
            line = max(ln for off, ln in offsets if off <= a)
            end_line = max(ln for off, ln in offsets if off <= max(a, b - 1))
            lead = re.match(r"^((?:\[(?:Primary|Secondary|Inferred)[^\]]*\]\s*)+)(.*)$", chunk, re.S)
            if lead and sentences and sentences[-1].section == section:
                sentences[-1].text = sentences[-1].text + " " + lead.group(1).strip()
                chunk = lead.group(2).strip()
                if not chunk:
                    continue
            sentences.append(Sentence(line, end_line, chunk, section))
        par.clear()

    for n, raw in enumerate(md_text.splitlines(), start=1):
        s = raw.strip()
        if s.startswith("```") or s.startswith("~~~"):
            flush()
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if in_comment:
            if "-->" in s:
                in_comment = False
            continue
        if s.startswith("<!--"):
            flush()
            in_comment = "-->" not in s
            continue
        if not s or s.startswith("|") or s.startswith("---"):
            flush()
            continue
        if s.startswith("#"):
            flush()
            section = s.lstrip("#").strip()
            continue
        if re.match(r"^(?:[-*+]|\d+[.)])\s+", s):
            flush()
            s = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", s)
        par.append((n, s))
    flush()
    return sentences


def parse_chips(text: str, ledger: Dict[str, LedgerRow]) -> Tuple[List[Cite], List[str]]:
    """The cites in a sentence's chips, and the raw chip strings. Inside one bracket a semicolon
    starts a new cite; a part without its own label inherits the one before it."""
    cites: List[Cite] = []
    raws: List[str] = []
    for m in CHIP.finditer(text):
        raws.append(m.group(0))
        label = m.group(1)
        for part in m.group(0)[1:-1].split(";"):
            tokens = [t.strip() for t in part.split(",") if t.strip()]
            if tokens and tokens[0] in LABELS:
                label = tokens.pop(0)
            ids = [t for t in tokens if t in ledger or LEDGER_ID.match(t)]
            desc = [t for t in tokens if t not in ids]
            cites.append(Cite(label, ids, desc))
    return cites, raws


def statement_of(text: str) -> str:
    """The sentence as a claim statement: chips removed, markdown reduced to its words."""
    s = CHIP.sub("", text)
    s = plain(s)
    s = re.sub(r"\s+([.,;:!?])", r"\1", s)
    return _WS.sub(" ", s).strip()


# ---------------------------------------------------------------- build

@dataclass
class TodoRow:
    line: int
    section: str
    chip: str
    source_ids: str
    reasons: str
    statement: str


@dataclass
class BuildResult:
    claims: List[dict] = field(default_factory=list)
    todo: List[TodoRow] = field(default_factory=list)
    source_map: Dict[str, str] = field(default_factory=dict)
    conflicts: List[str] = field(default_factory=list)
    chipped: int = 0
    batch: str = ""


def _quotes_for(sentence: Sentence, rows: List[dict]) -> List[dict]:
    key = norm(sentence.text)
    return [r for r in rows
            if isinstance(r.get("line"), int) and sentence.line <= r["line"] <= sentence.end_line
            and r.get("quote") and norm(r["quote"]) in key]


def _locator(row: dict, ledger_row: LedgerRow) -> str:
    pages = row.get("pages")
    if isinstance(pages, list) and pages:
        a, b = min(pages), max(pages)
        return "p.%d" % a if a == b else "pp.%d to %d" % (a, b)
    return ledger_row.location or "whole record"


def _prefix(ledger: Dict[str, LedgerRow], given: Optional[str]) -> str:
    if given:
        return given
    heads = {i.split("-")[0] for i in ledger if "-" in i}
    if len(heads) == 1:
        p = heads.pop()
        if re.fullmatch(r"[A-Z0-9]{2,6}", p):
            return p
    return "LT"


def _blockers(sentence: Sentence, cites: List[Cite], quotes: List[dict],
              ledger: Dict[str, LedgerRow]) -> List[str]:
    why: List[str] = []
    ids = sorted({i for c in cites for i in c.ids})
    if any(c.label == "Inferred" for c in cites):
        why.append("inference: its basis claims are a person's call")
    for c in cites:
        if c.label != "Inferred" and not c.ids:
            why.append("a cite has no source id: [%s%s]" % (c.label, "".join(", " + d for d in c.descriptors)))
    missing = [i for i in ids if i not in ledger]
    if missing:
        why.append("not in the source ledger: " + ", ".join(missing))
    if len(ids) > 1:
        why.append("cites %d sources; which quote supports which is a person's call" % len(ids))
    if ALLEGATION.search(statement_of(sentence.text)):
        why.append("allegation, denial or attribution wording: the stance and its party need a person")
    if ABSENCE.search(statement_of(sentence.text)):
        why.append("absence wording: owes the search scope behind it")
    if not quotes:
        why.append("no bound quote in the sentence: the excerpt needs a person (or bind the quote)")
    elif not any(q.get("source_path") and q.get("source_sha256") for q in quotes):
        why.append("its quote is bound to no source file")
    return why


def build(md_path, quotes_path=None, previous: Optional[List[dict]] = None,
          prefix: Optional[str] = None, now: Optional[str] = None,
          extra_ledgers: Optional[List] = None) -> BuildResult:
    md_path = Path(md_path)
    md_text = md_path.read_text(encoding="utf-8")
    qpath = Path(quotes_path) if quotes_path else md_path.with_name(md_path.stem + RECEIPT_SUFFIX)
    rows: List[dict] = []
    if qpath.exists():
        data = json.loads(qpath.read_text(encoding="utf-8"))
        rows = [r for r in data.get("rows", []) if isinstance(r, dict)]
    own = parse_ledger(md_text)
    ledger: Dict[str, LedgerRow] = {}
    for extra in extra_ledgers or []:            # the annex, earlier briefings
        ledger.update(parse_ledger(Path(extra).read_text(encoding="utf-8")))
    ledger.update(own)                           # the document's own ledger wins
    now = now or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    pfx = _prefix(own, prefix)

    prev_ids = _previous_ids(previous)
    used_numbers = [int(m.group(1)) for c in (previous or []) if isinstance(c, dict)
                    for m in [re.search(r"-CLM(\d+)$", str(c.get("claim_id") or ""))] if m]
    counter = max(used_numbers or [0])
    taken: set = set()

    res = BuildResult(batch="%s@%s" % (md_path.stem, now))
    for s in iter_sentences(md_text):
        cites, raws = parse_chips(s.text, ledger)
        if not cites:
            continue
        res.chipped += 1
        quotes = _quotes_for(s, rows)
        stmt = statement_of(s.text)
        why = _blockers(s, cites, quotes, ledger)
        ids = sorted({i for c in cites for i in c.ids})
        if not why:
            lr = ledger[ids[0]]
            if not iso_date(lr.date):
                why.append("no dated record behind it: the ledger date reads %r" % lr.date)
        if why:
            res.todo.append(TodoRow(s.line, s.section, " ".join(raws), ";".join(ids), " | ".join(why), stmt))
            continue

        sid = ids[0]
        lr = ledger[sid]
        label = next(c.label for c in cites if c.ids)
        primary = label == "Primary"
        bound = {id(q): _bound_span(md_path, q) for q in quotes
                 if q.get("source_path") and q.get("source_sha256")}
        stale = [q for q in quotes if id(q) in bound and bound[id(q)] is None]
        if stale:
            res.todo.append(TodoRow(s.line, s.section, " ".join(raws), sid,
                                    "binding is stale: the source changed or moved since it was "
                                    "bound; re-run quote_check --bind", stmt))
            continue
        evidence = []
        for q in quotes:
            if not (q.get("source_path") and q.get("source_sha256")):
                continue
            b = bound[id(q)]
            span = {"start": b["start"], "end": b["end"], "text_sha256": q["source_sha256"],
                    "span_hash": b["span_hash"], "provenance": q.get("provenance") or "native"}
            if q.get("reviewed_by"):
                span["human_read"] = True
            ev = {"source_id": sid, "source_type": "other",
                  "relation": "originating" if primary else "reporting",
                  "title": lr.record or sid, "record_date": iso_date(lr.date),
                  "locator": _locator(q, lr), "excerpt": b["excerpt"], "held": True,
                  "sha256": q["source_sha256"], "span": span}
            if lr.custodian:
                ev["issuer"] = lr.custodian
            if lr.url.startswith(("http://", "https://")):
                ev["url"] = lr.url
            evidence.append(ev)
            target = (md_path.parent / q["source_path"]).resolve()
            have = res.source_map.get(sid)
            if have and Path(have) != target:
                res.conflicts.append("%s is bound to two files: %s and %s" % (sid, Path(have).name, target.name))
            res.source_map.setdefault(sid, str(target))

        cid = None
        pool = prev_ids.get(norm(stmt), [])
        while pool and cid is None:              # one earlier id per occurrence, in order
            cand = pool.pop(0)
            if cand not in taken:
                cid = cand
        if cid is None:
            counter += 1
            cid = "%s-CLM%04d" % (pfx, counter)
        taken.add(cid)
        party = lr.custodian or "the record"
        if not primary:
            outlet = [d for c in cites for d in c.descriptors]
            party = outlet[0] if outlet else party
        claim_type = "quantity" if MONEY.search(stmt) else "event" if DATED.search(stmt) else "attribute"
        res.claims.append({
            "type": "claim", "claim_id": cid, "version": 1, "status": "current",
            "claim_type": claim_type, "statement": stmt,
            "stance": "states", "attributed_to": {"party": party},
            "source_strength": "primary" if primary else "secondary",
            "time": {"as_of": max(e["record_date"] for e in evidence)},
            "evidence": evidence,
            "used_in": [{"ref_type": "narrative", "ref": "%s L%d" % (md_path.name, s.line)}],
            "review": {"automated_annotation": {"annotated_by": DRAFTED_BY, "timestamp": now},
                       "human_review": {"status": "pending"}},
            "language": "en",
            "ext": {"latent_trace": {"package": md_path.stem, "line": s.line, "section": s.section,
                                     "chip": " ".join(raws), "hash_basis": "bound text capture",
                                     "claim_type_guessed": True, "drafted_by": DRAFTED_BY,
                                     "batch": res.batch}},
        })
    _hold_shared_files(res, md_path)
    _hold_split_sources(res)
    return res


def _previous_ids(previous: Optional[List[dict]]) -> Dict[str, List[str]]:
    """Statement key -> the earlier claim ids that carry it, in file order, each id once. An id
    with several versions counts under its latest version's statement. A briefing that repeats a
    sentence keeps one id per occurrence, so a rebuild never gives two rows the same id."""
    latest: Dict[str, Tuple[int, int, str]] = {}
    for n, c in enumerate(previous or []):
        if not (isinstance(c, dict) and c.get("claim_id")):
            continue
        cid = str(c["claim_id"])
        v = c.get("version") if isinstance(c.get("version"), int) else 0
        if cid not in latest or v >= latest[cid][0]:
            latest[cid] = (v, latest.get(cid, (0, n, ""))[1], str(c.get("statement", "")))
    out: Dict[str, List[str]] = {}
    for cid, (_v, n, stmt) in sorted(latest.items(), key=lambda kv: kv[1][1]):
        out.setdefault(norm(stmt), []).append(cid)
    return out


def _universal(raw: str) -> Tuple[str, List[int]]:
    """The text as Path.read_text gives it (universal newlines: CRLF and a lone CR become LF), with
    each character's index in the raw decoded text. wt.checkers.quotes binds against the first;
    the open format's span indexes the second (claims.md, "Span binding")."""
    out: List[str] = []
    idx: List[int] = []
    i, n = 0, len(raw)
    while i < n:
        ch = raw[i]
        idx.append(i)
        if ch == "\r":
            out.append("\n")
            i += 2 if i + 1 < n and raw[i + 1] == "\n" else 1
        else:
            out.append(ch)
            i += 1
    return "".join(out), idx


def _bound_span(md_path: Path, q: dict) -> Optional[dict]:
    """A binding read back from its held file, or None when the file is gone, changed, or the span
    hash no longer matches (quotes.audit would say so too).

    The binder reads the file as Path.read_text does, so its offsets and span hash are in that
    text. The check here reads it the same way. The returned span is restated for the open
    format, whose offsets index the raw decoded file: on a file with only LF line endings the two
    are the same numbers and the same hash. The excerpt is always the record's own words; the
    briefing's rendering of a quote can differ from the record in case or a trailing stop, which
    the binder forgives."""
    path = (md_path.parent / q["source_path"])
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if hashlib.sha256(data).hexdigest() != q.get("source_sha256"):
        return None
    raw = data.decode("utf-8", errors="replace")
    text, idx = _universal(raw)
    start, end = q.get("start"), q.get("end")
    if not (isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(text)):
        return None
    span = text[start:end]
    if spans_hash(start, end, span) != q.get("span_hash"):
        return None
    rs = idx[start]
    re_ = idx[end] if end < len(idx) else len(raw)
    return {"excerpt": span, "start": rs, "end": re_, "span_hash": spans_hash(rs, re_, raw[rs:re_])}


def _span_text(md_path: Path, q: dict) -> Optional[str]:
    """The record's own words at a binding's span (see _bound_span), or None."""
    b = _bound_span(md_path, q)
    return b["excerpt"] if b else None


def spans_hash(start: int, end: int, span: str) -> str:
    """wt.checkers.quotes.span_hash, restated so a change there fails this module's tests."""
    return hashlib.sha256(("%d%s%d%s%s" % (start, SEP, end, SEP, span)).encode("utf-8")).hexdigest()[:16]


def _hold_split_sources(res: BuildResult) -> None:
    """One source id whose quotes are bound to more than one file: the source map can name only one,
    and which file is the record is a person's call. Its claims go back to the to-do list."""
    files: Dict[str, set] = {}
    for c in res.claims:
        for e in c["evidence"]:
            files.setdefault(e["source_id"], set()).add(e["span"]["text_sha256"])
    split = {sid for sid, hs in files.items() if len(hs) > 1}
    if not split:
        return
    keep = []
    for c in res.claims:
        sids = {e["source_id"] for e in c["evidence"]} & split
        if not sids:
            keep.append(c)
            continue
        sid = sorted(sids)[0]
        lt = c["ext"]["latent_trace"]
        res.todo.append(TodoRow(lt["line"], lt["section"], lt["chip"], sid,
                                "%s's quotes are bound to %d different files: which one is the record "
                                "is a person's call" % (sid, len(files[sid])), c["statement"]))
    res.claims = keep
    for sid in split:
        res.source_map.pop(sid, None)
    res.todo.sort(key=lambda r: r.line)

def _hold_shared_files(res: BuildResult, md_path: Path) -> None:
    """A quote is bound to whichever file holds it, which is not always the record the chip cites
    (an article quoting a filing holds the filing's words). One file backing two source ids means
    at least one attribution is wrong, so every claim using that file goes back to the to-do list
    and the source map drops it."""
    backs: Dict[str, set] = {}
    for c in res.claims:
        for e in c["evidence"]:
            backs.setdefault(e["span"]["text_sha256"], set()).add(e["source_id"])
    shared = {h for h, ids in backs.items() if len(ids) > 1}
    if not shared:
        return
    keep = []
    for c in res.claims:
        hit = [e for e in c["evidence"] if e["span"]["text_sha256"] in shared]
        if not hit:
            keep.append(c)
            continue
        others = sorted(backs[hit[0]["span"]["text_sha256"]] - {hit[0]["source_id"]})
        lt = c["ext"]["latent_trace"]
        res.todo.append(TodoRow(lt["line"], lt["section"], lt["chip"], hit[0]["source_id"],
                                "the bound file also backs %s: which record holds this passage is a "
                                "person's call" % ", ".join(others), c["statement"]))
    dropped = {e["source_id"] for c in res.claims if c not in keep for e in c["evidence"]}
    res.claims = keep
    still = {e["source_id"] for c in keep for e in c["evidence"]}
    for sid in dropped - still:
        res.source_map.pop(sid, None)
    res.todo.sort(key=lambda r: r.line)


# ---------------------------------------------------------------- write and approve

def write(res: BuildResult, out_dir, stem: str) -> Dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {"claims": out / (stem + ".claims.jsonl"), "todo": out / (stem + ".claims_todo.csv"),
             "map": out / (stem + ".sources.map.json")}
    with open(paths["claims"], "w", encoding="utf-8", newline="\n") as f:
        for c in res.claims:
            line = json.dumps(c, ensure_ascii=False)
            f.write(line.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029") + "\n")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["line", "section", "chip", "source_ids", "reasons", "statement"])
    for t in res.todo:
        w.writerow([t.line, t.section, t.chip, t.source_ids, t.reasons, t.statement])
    paths["todo"].write_text(buf.getvalue(), encoding="utf-8", newline="")
    mapping = {}
    for sid, target in sorted(res.source_map.items()):
        try:
            mapping[sid] = os.path.relpath(target, out).replace(os.sep, "/")
        except ValueError:                       # another drive on Windows
            mapping[sid] = target
    paths["map"].write_text(json.dumps(mapping, indent=1, ensure_ascii=True) + "\n",
                            encoding="utf-8", newline="\n")
    return paths


REJECT_REASONS = ("wrong", "duplicate", "unreliable_source", "other")
LOG_COLUMNS = ["timestamp", "claim_id", "gate", "decision", "reason", "by", "batch", "file"]


def _decide(claims: List[dict], ids: Optional[List[str]], gate: str, by: str, decision: str,
            reason: str, now: Optional[str]) -> Tuple[List[dict], List[dict]]:
    if not by or not by.strip():
        raise ValueError("a decision needs the person who made it (--by)")
    now = now or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    wanted = None if ids is None else set(ids)
    out, log = [], []
    for c in claims:
        c = json.loads(json.dumps(c))
        if wanted is None or c.get("claim_id") in wanted:
            hr = c.setdefault("review", {}).setdefault("human_review", {"status": "pending"})
            gates = [g for g in hr.get("gates", []) if g.get("gate") != gate]
            gates.append({"gate": gate, "status": decision, "reviewer": by.strip(), "timestamp": now})
            hr["gates"] = gates
            if decision == "rejected":
                hr["status"] = "rejected"
                c.setdefault("ext", {}).setdefault("latent_trace", {})["rejection"] = {
                    "gate": gate, "reason": reason}
            else:
                hr["status"] = ("approved" if all(g.get("status") == "approved" for g in gates)
                                else "rejected" if any(g.get("status") == "rejected" for g in gates)
                                else "pending")
            batch = ((c.get("ext") or {}).get("latent_trace") or {}).get("batch", "")
            log.append({"timestamp": now, "claim_id": c.get("claim_id", ""), "gate": gate,
                        "decision": decision, "reason": reason, "by": by.strip(), "batch": batch})
        out.append(c)
    return out, log


def approve(claims: List[dict], ids: Optional[List[str]], gate: str, by: str,
            now: Optional[str] = None) -> Tuple[List[dict], List[dict]]:
    """Record a person's approval at a gate. Only the named claims (or all, when ids is None) change;
    a claim becomes approved once every gate it carries is approved. This records a decision a person
    made; it decides nothing. Returns the new claims and the decision-log rows."""
    return _decide(claims, ids, gate, by, "approved", "", now)


def reject(claims: List[dict], ids: List[str], gate: str, by: str, reason: str,
           now: Optional[str] = None) -> Tuple[List[dict], List[dict]]:
    """Record a person's rejection, with why: wrong, duplicate, unreliable_source or other. A
    rejected claim never renders; the reason stays in ext and in the decision log, so a pattern of
    rejections (one batch, one source) can be seen and the run withdrawn whole."""
    if reason not in REJECT_REASONS:
        raise ValueError("reason must be one of %s" % ", ".join(REJECT_REASONS))
    if not ids:
        raise ValueError("name the claims to reject")
    return _decide(claims, ids, gate, by, "rejected", reason, now)


def append_log(path, rows: List[dict], file_label: str) -> None:
    """Append-only: rows are added, never rewritten, so the log is the record of every decision."""
    path = Path(path)
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLUMNS, lineterminator="\n")
        if new:
            w.writeheader()
        for r in rows:
            w.writerow(dict(r, file=file_label))


# ---------------------------------------------------------------- the change notice (BERKELEY-4)
#
# A delivered claim is never edited or dropped: a person issues a new version under the same id,
# with a change_note saying why (card C4). The partner then needs to be told, so the notice compares
# a new delivery with the earlier ones and writes, for each delivered claim that changed, the claim
# as delivered, the claim now and the reason. It reports what a person already did and decides
# nothing. The Berkeley Protocol's para 35 (p. 15) asks for a standing way to issue
# corrections; this is that way for a claim sheet.

NOTICE_COLUMNS = ["claim_id", "change", "old_version", "old_statement", "old_sources",
                  "new_version", "new_statement", "new_sources", "new_status", "reason"]
_MONTH_NAMES = ("January February March April May June July August September October November "
                "December").split()


@dataclass
class NoticeResult:
    changes: List[dict] = field(default_factory=list)
    added: List[str] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)


def _version(c: dict) -> int:
    v = c.get("version")
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def _content(c: dict) -> str:
    """A version's content for the never-edited check. Status may change on an old version (it is
    marked replaced), and review fields are the house's, so neither counts as an edit."""
    return json.dumps({k: v for k, v in c.items() if k not in ("status", "review")}, sort_keys=True)


def _sources(c: dict) -> str:
    return ", ".join(str(e.get("source_id", "")) for e in c.get("evidence") or [] if isinstance(e, dict))


def _current(c: dict) -> bool:
    return str(c.get("status", "current")).strip().lower() == "current"


def _versions(claims: List[dict]) -> Dict[str, Dict[int, dict]]:
    out: Dict[str, Dict[int, dict]] = {}
    for c in claims or []:
        if isinstance(c, dict) and c.get("claim_id"):
            out.setdefault(str(c["claim_id"]), {})[_version(c)] = c
    return out


def change_notice(previous: List[dict], new: List[dict]) -> NoticeResult:
    """Compare a new delivery with every earlier delivery (their claims together).

    A delivered claim whose latest version in the new delivery is newer, or no longer current, is a
    change: ``revised``, or ``withdrawn`` when the new latest version is not current. Each change
    needs a change_note on the version that made it. A delivered version missing from the new
    delivery, or present with other content, is a problem, and a notice with problems is not
    written. Claim ids that no earlier delivery carried are listed as added."""
    res = NoticeResult()
    old, now_ = _versions(previous), _versions(new)
    for cid, versions in old.items():
        have = now_.get(cid, {})
        for v, c in sorted(versions.items()):
            if v not in have:
                res.problems.append("%s version %d was delivered and is missing from the new delivery; "
                                    "a delivered version is superseded, never dropped" % (cid, v))
            elif _content(have[v]) != _content(c):
                res.problems.append("%s version %d differs from the version delivered; a delivered "
                                    "version is never edited, a new version supersedes it" % (cid, v))
        if not have:
            continue
        was_v = max(versions)
        was = versions[was_v]
        is_v = max(have)
        now_c = have[is_v]
        if is_v < was_v or (is_v == was_v and _current(now_c) == _current(was)):
            continue
        change = "revised" if _current(now_c) else "withdrawn"
        reason = str(now_c.get("change_note") or "").strip()
        if not reason:
            res.problems.append("%s changed (%s in version %d) with no change_note; the notice needs "
                                "the reason" % (cid, change, is_v))
        res.changes.append({
            "claim_id": cid, "change": change,
            "old_version": was_v, "old_statement": str(was.get("statement", "")), "old_sources": _sources(was),
            "new_version": is_v, "new_statement": str(now_c.get("statement", "")),
            "new_sources": _sources(now_c), "new_status": str(now_c.get("status", "current")),
            "reason": reason})
    res.added = [cid for cid in now_ if cid not in old]
    return res


def _long_date(now: Optional[str]) -> str:
    d = datetime.fromisoformat(now) if now else datetime.now(timezone.utc)
    return "%s %d, %d" % (_MONTH_NAMES[d.month - 1], d.day, d.year)


def render_notice(res: NoticeResult, package: str, handoff: int, now: Optional[str] = None) -> str:
    """The partner's page: one entry per changed claim, in the order of the earlier delivery."""
    n = len(res.changes)
    lines = ["# Changes to delivered claims", "",
             "%s, handoff %d, %s. %d claim%s delivered in an earlier handoff changed in this one. "
             "Each entry gives the claim as delivered, the claim now and the reason for the change."
             % (package, handoff, _long_date(now), n, "" if n == 1 else "s"), ""]
    for c in res.changes:
        lines += ["## %s" % c["claim_id"], ""]
        if c["change"] == "withdrawn":
            lines.append("Withdrawn in version %d." % c["new_version"])
        else:
            lines.append("Revised from version %d to version %d." % (c["old_version"], c["new_version"]))
        lines += ["", "- **As delivered (version %d):** %s Sources: %s."
                  % (c["old_version"], c["old_statement"], c["old_sources"] or "none listed")]
        if c["change"] == "revised":
            lines.append("- **Now (version %d):** %s Sources: %s."
                         % (c["new_version"], c["new_statement"], c["new_sources"] or "none listed"))
        lines += ["- **Why:** %s" % c["reason"], ""]
    if len(res.added) == 1:
        lines += ["One claim is new in this handoff. It is in the claim sheet and not listed here.", ""]
    elif res.added:
        lines += ["%d claims are new in this handoff. They are in the claim sheet and not listed here."
                  % len(res.added), ""]
    return "\n".join(lines)


def write_notice(res: NoticeResult, out_dir, handoff: int, package: str,
                 now: Optional[str] = None) -> Dict[str, Path]:
    """Write notice_v<handoff>.md for the partner and notice_v<handoff>.csv beside it. Refuses a
    notice with problems, and never overwrites an earlier notice."""
    if res.problems:
        raise ValueError("the notice has %d problem(s); fix the delivery first" % len(res.problems))
    out = Path(out_dir)
    paths = {"md": out / ("notice_v%d.md" % handoff), "csv": out / ("notice_v%d.csv" % handoff)}
    for p in paths.values():
        if p.exists():
            raise FileExistsError("%s exists; a delivered notice is never overwritten" % p)
    out.mkdir(parents=True, exist_ok=True)
    paths["md"].write_text(render_notice(res, package, handoff, now), encoding="utf-8", newline="\n")
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=NOTICE_COLUMNS, lineterminator="\n")
    w.writeheader()
    for c in res.changes:                        # the partner opens this in a spreadsheet
        w.writerow({k: neutralise_cell(v) for k, v in c.items()})
    paths["csv"].write_text(buf.getvalue(), encoding="utf-8", newline="")
    return paths


def notice_log(res: NoticeResult, by: str, handoff: int, now: Optional[str] = None) -> List[dict]:
    """Decision-log rows for a notice: who sent it, which claims, which change and why."""
    if not by or not by.strip():
        raise ValueError("a notice needs the person who sends it (--by)")
    now = now or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return [{"timestamp": now, "claim_id": c["claim_id"], "gate": "notice", "decision": c["change"],
             "reason": c["reason"], "by": by.strip(), "batch": "handoff %d" % handoff}
            for c in res.changes]
