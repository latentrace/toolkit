#!/usr/bin/env python3
"""gen_schema_stubs.py: regenerate schema/*.md stubs for the five canonical CSVs.

Read-only. Run from anywhere: python3 gen_schema_stubs.py (py -3.13 on the maintainer's
terminal). Stubs are NAVIGATION ONLY (stub-!=-citation invariant): load the
stub instead of a 33K-row file to learn shape; every count in a stub is stale
the moment canonical mutates — re-derive with state.py before relying on one.
"""
import csv
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from wt import paths

OUT = Path(__file__).parent / "schema"
CELL_CAP = 80          # sample cells truncated to this many chars
LOWCARD = 12           # <= this many distinct values -> print full distribution
SAMPLE_ROWS = 5


def classify(values):
    """Cheap shape label for a column from its non-empty values."""
    if not values:
        return "empty"
    probe = values[:500]
    if all(v.lstrip("-").isdigit() for v in probe):
        return "int-like"
    try:
        [float(v) for v in probe]
        return "float-like"
    except ValueError:
        pass
    import re
    if all(re.fullmatch(r"[OPDSE]\d+", v) for v in probe):
        return "id (" + probe[0][0] + "###)"
    if all(re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", v) for v in probe):
        return "date-like"
    return "text"


def stub(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    cols = list(rows[0].keys()) if rows else []
    lines = [f"# Schema stub: {path.name}", ""]
    lines += [f"Generated {date.today()} by gen_schema_stubs.py. NAVIGATION ONLY -",
              "never a citation; counts go stale on any mutation (re-derive: state.py).", ""]
    lines += [f"Rows: {len(rows)}  |  Columns: {len(cols)}", "", "## Columns", "",
              "| column | non-empty | distinct | shape | top values |", "|---|---|---|---|---|"]
    for c in cols:
        vals = [r[c].strip() for r in rows if r[c] and r[c].strip()]
        dist = Counter(vals)
        if 0 < len(dist) <= LOWCARD:
            top = "; ".join(f"{v} ({n})" for v, n in dist.most_common(LOWCARD))
        else:
            top = "; ".join(v[:30] for v, _ in dist.most_common(3))
        lines.append(f"| {c} | {len(vals)}/{len(rows)} | {len(dist)} | {classify(vals)} | {top} |")
    lines += ["", f"## Sample (first {SAMPLE_ROWS} rows, cells capped at {CELL_CAP} chars)", ""]
    lines += ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows[:SAMPLE_ROWS]:
        cells = [(r[c] or "").replace("|", "\\|").replace("\n", " ")[:CELL_CAP] for c in cols]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for p in paths.CANONICAL:
        out = OUT / (p.stem + ".md")
        out.write_text(stub(p), encoding="utf-8")
        print(f"  wrote {out.relative_to(Path(__file__).parent)}")
    print("done — stubs are navigation only, never a citation")
