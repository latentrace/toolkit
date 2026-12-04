#!/usr/bin/env python3
"""counts_open -- open a count in a briefing to the items it counted.

    python3 tools/counts_open.py <briefing.md> <figure_id> [--sample K] [--units units.csv] [--folds folds.csv]
        [--documents documents.csv]                                          (keyboard: py -3.13)

Reads the figure's row from the briefing's `<stem>.counts.csv` (wt/checkers/counts.py) and prints each item, or a
seeded sample of K (random.Random over the sha256 of the figure id and the sidecar's sha256, the spotcheck rule),
with where it sits:

* a count unit (`<record>.u0000` or `<record>.m0000`): its record and its pages or time window, read through the
  units file the row's run receipt names (or --units), and the quote of every label in it that counts toward the
  row's label, raw names mapped through --folds when given;
* an `S###`: its documents_v2 row (id, name, outlet, date, URL), read-only through wt.paths;
* anything else: the id alone.

Collected Company's reporter checked a count by opening every mention behind it at its source minute (p. 6
[Secondary]); this is that step for a Latent Trace package. It decides nothing: the checker reads the record.
Read-only; ASCII-only stdout (non-ASCII printed as escapes).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.corpus_map import labels as lb  # noqa
from tools.corpus_map import units as un  # noqa
from wt import paths  # noqa
from wt.checkers import counts as ct  # noqa

UNIT_ID = re.compile(r"\.(?:u|m)\d{4}$")
SOURCE_ID = re.compile(r"^S\d+$")


def ascii_line(s: str) -> str:
    return s.encode("ascii", "backslashreplace").decode("ascii")


def _row(md: Path, figure_id: str):
    side = ct.sidecar(md)
    if side is None:
        raise ValueError("%s has no %s beside it" % (md.name, ct.SUFFIX))
    for row in ct._rows(side):
        if row["figure_id"].strip() == figure_id:
            return side, row
    raise ValueError("%s has no row %s" % (side.name, figure_id))


def _documents(path) -> dict:
    if path is None or not Path(path).is_file():
        return {}
    with open(path, encoding="utf-8", newline="") as fh:
        return {r["id"]: r for r in csv.DictReader(fh)}


def open_count(md, figure_id: str, sample: int = 0, units_path=None, folds_path=None, documents_path=None):
    """(header line, [item lines]) for one figure; the item lines are in the sidecar's order."""
    md = Path(md)
    side, row = _row(md, figure_id)
    items, faults = ct._items(row, side.parent)
    if items is None:
        raise ValueError("; ".join(f for _, f in faults))
    ordered = list(dict.fromkeys(items))
    shown = ordered
    if sample and sample < len(ordered):
        seed = "%s|%s" % (figure_id, hashlib.sha256(side.read_bytes()).hexdigest())
        picked = set(lb.seeded(seed).sample(ordered, sample))
        shown = [i for i in ordered if i in picked]
    receipt, run_dir = None, None
    if (row.get("run") or "").strip():
        rpath = side.parent / row["run"].strip()
        if rpath.is_file():
            receipt, run_dir = json.loads(rpath.read_text(encoding="utf-8")), rpath.parent
    upath = units_path or (receipt or {}).get("units_path")
    by_unit = {u["unit_id"]: u for u in un.read(upath)} if upath and Path(upath).is_file() else {}
    quotes = {}
    if run_dir is not None and (run_dir / "labels.checked.jsonl").is_file():
        canon = lambda raw: raw  # noqa
        if folds_path:
            from tools.corpus_map import folds as fd
            canon = fd.canonical_map(fd.read_folds(folds_path))
        target = lb.label_key(row.get("label") or "")
        for r in lb._checked(run_dir):
            quotes[r["unit_id"]] = [lab["quote"] for lab in r["labels"] if lb.label_key(canon(lab["raw"])) == target]
    docs = _documents(documents_path if documents_path is not None else paths.DOCUMENTS)
    label = (row.get("label") or "").strip()
    head = "%s: '%s' (%s), %d distinct %s(s)%s%s" % (
        figure_id, row["published"].strip(), row["qualifier"].strip(), len(ordered), row["unit"].strip(),
        (", parent %s" % row["parent"].strip()) if (row.get("parent") or "").strip() else "",
        (" | showing a seeded sample of %d" % len(shown)) if shown is not ordered else "")
    lines = []
    for item in shown:
        if UNIT_ID.search(item) and item in by_unit:
            got = quotes.get(item)
            if got is None:
                tail = "no run named, no label quote"
            elif got:
                tail = " | ".join('"%s"' % q for q in got)
            else:
                tail = "no label quote for %s in this unit" % (label or "the label")
            lines.append("%s  %s  %s" % (item, lb.where(by_unit[item]), tail))
        elif UNIT_ID.search(item):
            lines.append("%s  (a unit, but no units file was named: pass --units)" % item)
        elif SOURCE_ID.match(item) and item in docs:
            d = docs[item]
            lines.append("%s  %s | %s | %s | %s" % (item, d.get("name", ""), d.get("outlet", ""), d.get("date", ""),
                                                   d.get("sourceUrl", "")))
        else:
            lines.append(item)
    return head, lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("md")
    ap.add_argument("figure_id")
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--units", default="")
    ap.add_argument("--folds", default="")
    ap.add_argument("--documents", default=None)
    a = ap.parse_args(argv)
    try:
        head, lines = open_count(a.md, a.figure_id, a.sample, a.units or None, a.folds or None, a.documents)
    except (ValueError, OSError) as e:
        print(ascii_line("refused: %s" % e))
        return 1
    print(ascii_line(head))
    for ln in lines:
        print(ascii_line("  " + ln))
    return 0


if __name__ == "__main__":
    sys.exit(main())
