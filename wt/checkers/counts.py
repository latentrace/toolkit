"""The count sidecar lint: a count in a package opens to the items it counted.

The `.derived.csv` sidecar recomputes a briefing's arithmetic. A count is a claim of another
kind: its evidence is a list. Collected Company's fact-check view "starts from each recommendation, pulls up every
mention and endorsement behind it, and takes the reporter directly to the source minute" (p. 6 [Secondary]). A
briefing may carry `<stem>.counts.csv` beside it, one row per count it prints:

    figure_id, published, qualifier, unit, items, items_sha256, parent, run, label
    C1, 445, exact, row, file:counts/C1.txt, <sha256 of that file>, 964 episodes, ,

`published` is the figure as printed (a count, or a percent of `parent`). `qualifier` is the one the items support
(exact, about, more than, at least, less than; wt/checkers/derived.py's words). `unit` is the noun one item is, and
the sentence that prints the figure names it. `items` is ids separated by ";" or `file:<path beside the sidecar>`
with one id per line, whose bytes `items_sha256` pins (an inline list may pin "".join(id + "\n")). `parent` is the
population, "964 episodes", wherever the page prints a share or "N of M". `run` is a label run's receipt.json
(tools/corpus_map/labels.py) when the items came from one, and `label` the label the count is of.

check() returns (kind, snippet) pairs for `counted_figures` (fail class; no sidecar, no check):
counted_mismatch (the distinct items do not support the figure under its qualifier), counted_qualifier (the page
prints it with another qualifier), counted_duplicate, counted_not_found, counted_no_unit, counted_parent (a printed
"of M" or a percent that disagrees with the parent), counted_items_missing, counted_items_changed,
counted_run_missing, counted_run_unchecked, counted_probe_missed (the run missed a known answer), counted_zero_unprobed
(a zero, or a figure the sentence qualifies with never, none, rarely, not once or "no <unit>", whose run has no
negatives read for that label; a zero with no run at all), counted_bad_row.

unrecorded() returns the `counts_unrecorded` warning (warn class): a sentence that counts mentions (the deliverable
checker's MENTION_COUNT, imported, or "in N of M <records>") with no sidecar row printing it. Calibrated on the 62
shipped deliverables (brief probe 4): "N times" with no verb of mention is arithmetic, and "2025 Times" is the
newspaper. A presence count ("in 12 of 964 episodes") is lawful and is not a frequency; the warn asks for its items,
not for another wording. Read-only, no network; ASCII-only stdout.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wt.checkers import derived as _derived

SUFFIX = ".counts.csv"
COLUMNS = ("figure_id", "published", "qualifier", "unit", "items", "items_sha256", "parent", "run", "label")
REQUIRED = ("figure_id", "published", "qualifier", "unit", "items")
_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)"
_PARENT = re.compile(r"^\s*(?P<n>" + _NUM + r")\s+(?P<noun>\S.*?)\s*$")
_OF_M = re.compile(r"^\s*%?\s*(?:percent\s+)?(?:\w+\s+){0,3}?of\s+(?:the\s+|his\s+|her\s+|its\s+|their\s+|all\s+)?"
                   r"(?P<m>" + _NUM + r")\b", re.I)
_PERCENT = re.compile(r"(?:%|\bpercent)\s*$", re.I)
_NEVER = r"\b(?:never|none|rarely|not once)\b"
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)|\n")
RECORDS = (r"(?:episodes?|posts?|passages?|messages?|stories|articles?|minutes?|units?|videos?|pages?|filings?|"
           r"documents?|records?|broadcasts?|transcripts?|shows?)")
IN_N_OF_M = re.compile(r"\bin\s+" + _NUM + r"\s+of\s+(?:the\s+|his\s+|her\s+|its\s+|their\s+)?" + _NUM +
                       r"\s+(?:\w+\s+)?" + RECORDS + r"\b", re.I)
PROBE_PASSED, PROBE_MISSED = "probe_passed", "probe_missed"


def sidecar(md_path) -> Optional[Path]:
    if md_path is None:
        return None
    p = Path(md_path)
    side = p.with_name(p.stem + SUFFIX)
    return side if side.is_file() else None


def list_bytes(items: List[str]) -> bytes:
    """The bytes an inline list pins, the same a one-id-per-line file holds."""
    return "".join(i + "\n" for i in items).encode("utf-8")


def _rows(path: Path) -> List[Dict[str, str]]:
    text = path.read_text(encoding="utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    if rows and [c for c in REQUIRED if c not in rows[0]]:
        raise ValueError("%s lacks the column(s) %s" % (path.name, ", ".join(c for c in REQUIRED if c not in rows[0])))
    return rows


def _items(row: Dict[str, str], side_dir: Path) -> Tuple[Optional[List[str]], List[Tuple[str, str]]]:
    fid, spec, pin = row["figure_id"], (row.get("items") or "").strip(), (row.get("items_sha256") or "").strip()
    if spec.startswith("file:"):
        path = side_dir / spec[5:].strip()
        if not path.is_file():
            return None, [("counted_items_missing", "%s: %s is not beside the sidecar" % (fid, spec[5:].strip()))]
        raw = path.read_bytes()
        if not pin:
            return None, [("counted_items_changed", "%s: a file of items needs items_sha256" % fid)]
        if hashlib.sha256(raw).hexdigest() != pin:
            return None, [("counted_items_changed", "%s: %s no longer hashes to items_sha256" % (fid, path.name))]
        return [ln.strip() for ln in raw.decode("utf-8").splitlines() if ln.strip()], []
    items = [i.strip() for i in spec.split(";") if i.strip()]
    if pin and hashlib.sha256(list_bytes(items)).hexdigest() != pin:
        return None, [("counted_items_changed", "%s: the inline list no longer hashes to items_sha256" % fid)]
    return items, []


def _sentence(text: str, start: int, end: int) -> str:
    a = 0
    for m in _SENTENCE_END.finditer(text, 0, start):
        a = m.end()
    m = _SENTENCE_END.search(text, end)
    return text[a:m.start() if m else len(text)]


def _receipt(row: Dict[str, str], side_dir: Path) -> Tuple[Optional[dict], List[Tuple[str, str]]]:
    run = (row.get("run") or "").strip()
    if not run:
        return None, []
    path = side_dir / run
    if not path.is_file():
        return None, [("counted_run_missing", "%s: no run receipt at %s" % (row["figure_id"], run))]
    receipt = json.loads(path.read_text(encoding="utf-8"))
    status = receipt.get("status")
    if status == PROBE_MISSED:
        return receipt, [("counted_probe_missed", "%s: its run %s missed a known answer; its counts are a floor and "
                                                 "its zeros void" % (row["figure_id"], receipt.get("run_id", run)))]
    if status != PROBE_PASSED:
        return receipt, [("counted_run_unchecked", "%s: its run reads %r, not a checked run" % (row["figure_id"], status))]
    return receipt, []


def check_row(row: Dict[str, str], text: str, side_dir: Path) -> List[Tuple[str, str]]:
    fid = (row.get("figure_id") or "?").strip()
    missing = [c for c in REQUIRED if not (row.get(c) or "").strip()]
    if missing:
        return [("counted_bad_row", "%s: missing %s" % (fid, ", ".join(missing)))]
    published, qualifier, unit = row["published"].strip(), row["qualifier"].strip(), row["unit"].strip()
    if qualifier not in _derived.QUALIFIERS:
        return [("counted_bad_row", "%s: qualifier %r is not one of %s" % (fid, qualifier, ", ".join(_derived.QUALIFIERS)))]
    try:
        value, half = _derived.parse_number(published)
    except ValueError as e:
        return [("counted_bad_row", "%s: %s" % (fid, e))]
    parent_n, parent_txt = None, (row.get("parent") or "").strip()
    if parent_txt:
        pm = _PARENT.match(parent_txt)
        if not pm:
            return [("counted_bad_row", "%s: parent %r is not 'N <noun>'" % (fid, parent_txt))]
        parent_n = int(pm.group("n").replace(",", ""))
    items, out = _items(row, side_dir)
    receipt, run_faults = _receipt(row, side_dir)
    out += run_faults
    if items is None:
        return out
    dups = sorted({i for i in items if items.count(i) > 1})
    if dups:
        out.append(("counted_duplicate", "%s: listed more than once: %s" % (fid, ", ".join(dups[:5]))))
    n = len(set(items))
    percent = bool(_PERCENT.search(published))
    if percent and not parent_n:
        return out + [("counted_bad_row", "%s: a percent needs its parent" % fid)]
    computed = 100.0 * n / parent_n if percent else float(n)
    if not _derived.supports(computed, value, half, qualifier):
        out.append(("counted_mismatch", "%s: %d distinct item(s)%s do not support '%s' (%s)" % (
            fid, n, (" of %d, %.1f%%" % (parent_n, computed)) if percent else "", published, qualifier)))
    where = _derived.occurrences(text, published)
    if not where:
        return out + [("counted_not_found", "%s: the document does not print '%s'" % (fid, published))]
    never = re.compile(_NEVER + r"|\bno\s+" + re.escape(unit) + r"(?:s|es)?\b", re.I)
    zero_checked = False
    for off, line in where:
        q = _derived.qualifier_before(text, off)
        if q != qualifier:
            out.append(("counted_qualifier", "%s L%d: the page reads '%s' as %s, the items support %s" % (
                fid, line, published, q, qualifier)))
        end = off + len(published)
        sent = _sentence(text, off, end)
        if not re.search(r"\b" + re.escape(unit) + r"(?:s|es)?\b", sent, re.I):
            out.append(("counted_no_unit", "%s L%d: the sentence printing '%s' never says what one %s is" % (
                fid, line, published, unit)))
        m = _OF_M.match(text[end:end + 60])
        if m:
            printed = int(m.group("m").replace(",", ""))
            if parent_n is None or printed != parent_n:
                out.append(("counted_parent", "%s L%d: the page prints 'of %s', the parent is %s" % (
                    fid, line, m.group("m"), parent_txt or "not given")))
        if not zero_checked and (n == 0 or never.search(sent)):
            zero_checked = True
            label = (row.get("label") or "").strip()
            neg = ((receipt or {}).get("negatives") or {}).get(label) if label else None
            if receipt is None or not neg or int(neg.get("read", 0)) < 1:
                out.append(("counted_zero_unprobed", "%s L%d: '%s' states an absence or a zero; it needs the run that "
                            "probed it, with a negatives read for %s" % (fid, line, sent.strip()[:70],
                                                                       label or "its label")))
    return out


def check(text: str, md_path=None) -> List[Tuple[str, str]]:
    """The `counted_figures` violations for a document, read from its sidecar; [] when there is none."""
    side = sidecar(md_path)
    if side is None:
        return []
    try:
        rows = _rows(side)
    except (ValueError, csv.Error) as e:
        return [("counted_bad_row", str(e))]
    return [v for row in rows for v in check_row(row, text, side.parent)]


def unrecorded(text: str, md_path=None) -> List[Tuple[str, str]]:
    """The `counts_unrecorded` warning: a line that counts mentions and holds no sidecar row's figure."""
    from wt.checkers.deliverable import MENTION_COUNT
    if md_path is None:
        return []
    side = sidecar(md_path)
    try:
        published = [r["published"].strip() for r in _rows(side)] if side else []
    except (ValueError, csv.Error, KeyError):
        published = []
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for pat in (MENTION_COUNT, IN_N_OF_M):
            m = pat.search(line)
            if m and not any(p and _derived.occurrences(line, p) for p in published):
                out.append(("counts_unrecorded", "L%d: '%s' counts mentions; give it a row in %s so a reader can open "
                            "its items" % (n, m.group(0)[:70], Path(md_path).stem + SUFFIX)))
                break
    return out
