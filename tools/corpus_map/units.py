"""Count units of one size, beside the corpus map's reading chunks.

The reading chunks (index.CONFIG: 500 to 3,500
characters, cut at paragraph boundaries) are the right shape for reading and the wrong one for counting: a record
twice as long carries twice the chances to be tagged, so a count per chunk or per record measures length as much as
frequency. Collected Company's podcast tool counted one-minute units for that reason ("Every unit is the same size,
so how often something gets tagged reflects how often it came up, not how long the episode ran"; Soares, Kerson and
Salzman, October 16, 2026, p. 3 [Secondary]). A count unit here is the same size in the record's own measure:

* text mode, ``--chars`` characters of one record's text in reading order (the pages joined with a blank line, as
  index.build joins them). The end moves back to the last whitespace inside the window's final tenth; with none
  there (CJK, a long URL) it falls before the last code point that is not a mark (categories Mn, Mc, Me), not a
  format character (Cf) and not just after a zero-width joiner, so no unit splits a combining sequence, a ZWJ
  sequence or a CR LF pair. A unit never spans two records. The record's last unit is ``short`` when it holds
  under half the size.
* timed mode, ``--seconds`` windows from 0:00 of each record over a time-coded transcript (columns record_id,
  timecode, speaker_hint, text: one sweep's parsed lines, plus the record id). A
  line belongs to the window its time code falls in. A window with no line is a unit marked ``empty``: it stays in
  the file and leaves the denominator. The last window is ``short`` when the transcript ends in its first half.

    python3 -m tools.corpus_map units --name <n> [--chars 1200]                 # over a built index
    python3 -m tools.corpus_map units --name <n> --seconds 60 --timed lines.csv  # over a transcript

units.csv sits beside index.json. Each row carries its unit's text, so a label run and a reader need nothing else;
the same index (or lines file) and settings give a byte-identical file, and its fingerprint is printed.
``denominator()`` is the one line every share the corpus tools print goes through, and it says when shares overlap.
Navigation and counting only: a unit is never a citation; quote from the record. Stdlib only; UTF-8; LF.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

FORMAT = "count-units-1"
DEFAULT_CHARS = 1200
DEFAULT_SECONDS = 60
TAIL = 0.1
ZWJ = "\u200d"
COLUMNS = ("unit_id", "record_id", "seq", "measure", "size", "page_start", "offset_start", "page_end",
           "offset_end", "start_s", "end_s", "chars", "short", "empty", "prev_unit", "next_unit", "text_sha256",
           "text")
TIMED_COLUMNS = ("record_id", "timecode", "speaker_hint", "text")
MULTI_LABEL = "multi-label: a unit can carry several labels, so the shares do not add to 100"
_TC = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{1,2}(?:\.\d+)?)\s*$")


# ---------------------------------------------------------------- text mode

def safe_cut(text: str, i: int) -> bool:
    """True when a unit may end before text[i]: never inside a mark sequence, a ZWJ sequence or a CR LF pair."""
    if i <= 0 or i >= len(text):
        return True
    c, prev = text[i], text[i - 1]
    if unicodedata.category(c) in ("Mn", "Mc", "Me", "Cf") or unicodedata.combining(c):
        return False
    if prev == ZWJ or (prev == "\r" and c == "\n"):
        return False
    if 0xDC00 <= ord(c) <= 0xDFFF:            # the second half of a pair decoded with surrogateescape
        return False
    return True


def cut_points(text: str, size: int) -> List[Tuple[int, int]]:
    """[(start, end)] spans that tile `text` exactly, each at most `size` characters unless no safe cut exists."""
    if size < 1:
        raise ValueError("a unit needs a size of at least one character")
    spans, start, n = [], 0, len(text)
    while start < n:
        end = start + size
        if end >= n:
            spans.append((start, n))
            break
        lo = end - max(1, int(size * TAIL))
        cut = None
        for j in range(end - 1, max(lo, start) - 1, -1):
            if text[j].isspace() and safe_cut(text, j + 1):
                cut = j + 1
                break
        if cut is None:
            cut = end
            while cut > start + 1 and not safe_cut(text, cut):
                cut -= 1
            if not safe_cut(text, cut):                     # a run of marks longer than the unit
                cut = end
                while cut < n and not safe_cut(text, cut):
                    cut += 1
        spans.append((start, cut))
        start = cut
    return spans


def _page_at(starts: Sequence[Tuple[int, int, int]], pos: int, is_end: bool) -> Tuple[int, int]:
    """(page number, offset in that page) of a position in the joined text; an end position is exclusive."""
    chosen = starts[0]
    for page, a, b in starts:
        if (a < pos if is_end else a <= pos):
            chosen = (page, a, b)
    page, a, b = chosen
    return page, min(max(pos - a, 0), b - a)


def text_units(index: dict, chars: int = DEFAULT_CHARS) -> List[Dict[str, str]]:
    """Every count unit of every record in a corpus-map index, in record and reading order."""
    rows: List[Dict[str, str]] = []
    for d in index["docs"]:
        pages = d["pages"]
        starts, pos, parts = [], 0, []
        for k, (n, t) in enumerate(pages):
            if k:
                pos += 2
            starts.append((int(n), pos, pos + len(t)))
            parts.append(t)
            pos += len(t)
        text = "\n\n".join(parts)
        if not text:
            continue
        spans = cut_points(text, chars)
        recs = []
        for seq, (a, b) in enumerate(spans):
            p0, o0 = _page_at(starts, a, False)
            p1, o1 = _page_at(starts, b, True)
            body = text[a:b]
            recs.append({"unit_id": "%s.u%04d" % (d["doc_id"], seq), "record_id": d["doc_id"], "seq": str(seq),
                         "measure": "characters", "size": str(chars), "page_start": str(p0),
                         "offset_start": str(o0), "page_end": str(p1), "offset_end": str(o1), "start_s": "",
                         "end_s": "", "chars": str(len(body)),
                         "short": "yes" if seq == len(spans) - 1 and len(body) < chars / 2 else "",
                         "empty": "", "text_sha256": _sha(body), "text": body})
        rows.extend(_link(recs))
    return rows


# ---------------------------------------------------------------- timed mode

def parse_timecode(tc: str) -> float:
    """Seconds from "HH:MM:SS", "MM:SS" (either with decimals) or a plain number of seconds."""
    s = (tc or "").strip()
    try:
        return float(s)
    except ValueError:
        pass
    m = _TC.match(s)
    if not m:
        raise ValueError("not a time code: %r" % tc)
    h, mi, se = m.group(1), m.group(2), m.group(3)
    return int(h or 0) * 3600 + int(mi) * 60 + float(se)


def _clock(seconds: float) -> str:
    s = int(seconds)
    return "%d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


def read_lines(path) -> List[Dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if rows and set(TIMED_COLUMNS) - set(rows[0]):
        raise ValueError("%s lacks the columns %s" % (path, ", ".join(sorted(set(TIMED_COLUMNS) - set(rows[0])))))
    return rows


def timed_units(lines: Iterable[Dict[str, str]], seconds: int = DEFAULT_SECONDS) -> List[Dict[str, str]]:
    """Fixed windows of `seconds` per record, in record order (first seen) and time order."""
    if seconds < 1:
        raise ValueError("a window needs at least one second")
    by_record: Dict[str, List[Tuple[float, int, str]]] = {}
    for i, row in enumerate(lines):
        by_record.setdefault(row["record_id"], []).append((parse_timecode(row["timecode"]), i, row["text"]))
    rows: List[Dict[str, str]] = []
    for rid, items in by_record.items():
        items.sort()
        last = items[-1][0]
        n = int(last // seconds) + 1
        windows: List[List[str]] = [[] for _ in range(n)]
        for t, _, text in items:
            windows[int(t // seconds)].append(text)
        recs = []
        for k, texts in enumerate(windows):
            body = "\n".join(texts)
            recs.append({"unit_id": "%s.m%04d" % (rid, k), "record_id": rid, "seq": str(k), "measure": "seconds",
                         "size": str(seconds), "page_start": "", "offset_start": "", "page_end": "",
                         "offset_end": "", "start_s": str(k * seconds), "end_s": str((k + 1) * seconds),
                         "chars": str(len(body)),
                         "short": "yes" if k == n - 1 and (last - k * seconds) < seconds / 2 else "",
                         "empty": "" if texts else "yes", "text_sha256": _sha(body), "text": body})
        rows.extend(_link(recs))
    return rows


# ---------------------------------------------------------------- files and the denominator

def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _link(recs: List[Dict[str, str]]) -> List[Dict[str, str]]:
    for k, r in enumerate(recs):
        r["prev_unit"] = recs[k - 1]["unit_id"] if k else ""
        r["next_unit"] = recs[k + 1]["unit_id"] if k + 1 < len(recs) else ""
    return recs


def render(units: Sequence[Dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    for u in units:
        w.writerow({k: u.get(k, "") for k in COLUMNS})
    return buf.getvalue()


def fingerprint(units: Sequence[Dict[str, str]]) -> str:
    return hashlib.sha256(render(units).encode("utf-8")).hexdigest()[:12]


def write(units: Sequence[Dict[str, str]], path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(render(units).encode("utf-8"))
    return path


def read(path) -> List[Dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if rows and tuple(rows[0]) != COLUMNS:
        raise ValueError("%s is not a %s file" % (path, FORMAT))
    return rows


def _n(count: int, noun: str) -> str:
    return "%s %s%s" % (format(count, ","), noun, "" if count == 1 else "s")


def counted(units: Sequence[Dict[str, str]]) -> List[Dict[str, str]]:
    """The units a share is taken over: every unit but an empty window."""
    return [u for u in units if u.get("empty") != "yes"]


def denominator(units: Sequence[Dict[str, str]], labels_per_unit: Optional[Dict[str, int]] = None) -> str:
    """The line a share table prints: what one unit is, how many count, and whether the shares overlap."""
    if not units:
        return "share of 0 units"
    base = counted(units)
    measure, size = units[0]["measure"], units[0]["size"]
    short = sum(1 for u in base if u.get("short") == "yes")
    if measure == "seconds":
        line = "share of %s of %s seconds (%s left out, %s)" % (
            _n(len(base), "unit"), size, _n(len(units) - len(base), "empty window"), _n(short, "short final unit"))
    else:
        line = "share of %s of %s characters (%s)" % (_n(len(base), "unit"), size, _n(short, "short final unit"))
    if labels_per_unit and any(labels_per_unit.get(u["unit_id"], 0) >= 2 for u in base):
        line += "; " + MULTI_LABEL
    return line


def shares(units: Sequence[Dict[str, str]], unit_labels: Dict[str, Set[str]]) -> Tuple[List[Tuple[str, int, float]], str]:
    """([(label, units carrying it, percent of counted units)], the denominator line), largest first."""
    base = {u["unit_id"] for u in counted(units)}
    n = len(base)
    tally: Dict[str, int] = {}
    for uid, labels in unit_labels.items():
        if uid in base:
            for lab in set(labels):
                tally[lab] = tally.get(lab, 0) + 1
    table = sorted(((lab, c, 100.0 * c / n if n else 0.0) for lab, c in tally.items()), key=lambda r: (-r[1], r[0]))
    per_unit = {uid: len(set(labels)) for uid, labels in unit_labels.items()}
    return table, denominator(units, per_unit)


# ---------------------------------------------------------------- command line

def register(sub) -> None:
    p = sub.add_parser("units", help="count units of one size beside the reading chunks")
    p.add_argument("--chars", type=int, default=DEFAULT_CHARS, help="text mode: characters per unit")
    p.add_argument("--seconds", type=int, default=0, help="timed mode: seconds per window (needs --timed)")
    p.add_argument("--timed", default="", help="a time-coded lines CSV: record_id, timecode, speaker_hint, text")
    p.add_argument("--out", default="", help="the units.csv path (default beside the index)")


def run(a) -> int:
    from tools.corpus_map import index as ix
    if bool(a.seconds) != bool(a.timed):
        raise SystemExit("timed mode needs both --seconds and --timed")
    if a.timed:
        if not (a.name or a.out):
            raise SystemExit("timed mode needs --name or --out")
        rows = timed_units(read_lines(a.timed), a.seconds)
        mode = "timed, %d seconds" % a.seconds
    else:
        path = Path(a.index) if a.index else ix.index_dir(a.name) / "index.json"
        if not path.exists():
            raise SystemExit("no index at %s; build it first" % path)
        rows = text_units(ix.load_index(path), a.chars)
        mode = "text, %d characters" % a.chars
    out = Path(a.out) if a.out else ix.index_dir(a.name) / "units.csv"
    write(rows, out)
    records = len({r["record_id"] for r in rows})
    print("units %s: %d units over %d records (%s) | fingerprint %s | %s" % (
        a.name or out.parent.name, len(rows), records, mode, fingerprint(rows), out))
    print(denominator(rows))
    return 0
