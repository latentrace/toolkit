#!/usr/bin/env python3
"""Stage a new `sharesValue` column on edges_v2.csv, backfilled from the clean
`value=$<amount>` (also total=/amount=) residue in `notes` on Ownership-family
edges whose typed `amountUsd` is empty.

REDESIGN of the original notes->typed plan: these residue tokens sit on
OWNERSHIP-family verbs (HOLDS_ASSET / SPOUSE_HOLDS_ASSET / ...). FtM Ownership
extends Interest and carries NO amountUsd/amount (amount lives only on Payment).
The verified FtM home for an ownership-stake dollar value is Ownership:sharesValue
(string) -- `py -3.13 tools/ftm/schema_lookup.py Ownership:sharesValue` -> type
string, owner->asset. So this slice adds a NEW `sharesValue` column (NOT
amountUsd); a later projector stage would emit Ownership:sharesValue from it.

Dry-run default: writes ONLY work/ftm_holdingvalue/staged_edges_v2.csv and prints
a PLAN line + verb breakdown. NEVER writes data/. `--apply` (NOT run here) writes
a .bak.holdingvalue then rewrites canonical CRLF-preserving.

Run: py -3.13 tools/ftm/migrate_holdingvalue.py            (dry-run)
     py -3.13 tools/ftm/migrate_holdingvalue.py --apply    (GATED; do not run unprompted)
ASCII-only stdout; UTF-8 file I/O.
"""
from __future__ import annotations
import argparse
import csv
import io
import re
import sys
from collections import Counter
from pathlib import Path

# allow `py -3.13 tools/ftm/migrate_holdingvalue.py` from repo root w/o PYTHONPATH
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wt import paths

# Ownership-family verbs: the only edges whose dollar value belongs on
# Ownership:sharesValue. Payment verbs (DONATED_TO etc.) are deliberately
# excluded -- their amounts route to amountUsd/Payment, not here.
OWNERSHIP_VERBS = {
    "HOLDS_ASSET", "SPOUSE_HOLDS_ASSET", "OWNS", "CONTROLS", "HOLDS",
    "HOLDS_INTEREST_IN", "FORMER_BENEFICIAL_OWNER", "ACQUIRED",
}

# Clean scalar: value=/total=/amount= then $<digits>, NOT followed by a dash
# (the negative-lookahead drops band/range tokens like value=$1,001-$15,000).
SCALAR_RE = re.compile(r"\b(?:value|total|amount)=\$([0-9][0-9,]*)(?!\s*[-–])")
# Band/range token presence -> HELD, never coerced to a scalar.
BAND_RE = re.compile(r"=\$[0-9,]+\s*[-–]")

STAGED_OUT = paths.WORK / "ftm_holdingvalue" / "staged_edges_v2.csv"


def _read_rows():
    with io.open(paths.EDGES, encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    return fieldnames, rows


def plan(rows):
    """Decide sharesValue for each row; return (writes, held_bands, verb_counter,
    held_log). Mutates each row dict in place to add a 'sharesValue' key."""
    writes = 0
    held_bands = 0
    verb_w = Counter()
    held_log = []
    for r in rows:
        r["sharesValue"] = r.get("sharesValue", "") or ""
        rel = (r.get("relationship_canonical") or "").strip()
        amount_usd = (r.get("amountUsd") or "").strip()
        shares = (r.get("sharesValue") or "").strip()
        notes = r.get("notes") or ""
        if rel not in OWNERSHIP_VERBS or amount_usd or shares:
            continue
        band = BAND_RE.search(notes)
        m = SCALAR_RE.search(notes)
        if band:
            held_bands += 1
            held_log.append("HELD {0} BAND_not_scalar".format(r.get("edge_id")))
            continue
        if m:
            r["sharesValue"] = m.group(1).replace(",", "")  # digits only
            writes += 1
            verb_w[rel] += 1
    return writes, held_bands, verb_w, held_log


def _write_csv(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    # CRLF-preserving: lineterminator matches canonical's Windows CRLF so an
    # --apply numstat shows only the new trailing column, no phantom churn.
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\r\n")
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in fieldnames})


def run(apply=False):
    w = sys.stdout.write
    fieldnames, rows = _read_rows()
    if "sharesValue" not in fieldnames:
        fieldnames = fieldnames + ["sharesValue"]  # append after last col (currency)
    writes, held_bands, verb_w, held_log = plan(rows)

    w("PLAN writes={0} held_bands={1} total={2}\n".format(writes, held_bands, len(rows)))
    w("VERB BREAKDOWN (writes):\n")
    for verb in sorted(verb_w):
        w("  {0:24} {1}\n".format(verb, verb_w[verb]))
    if held_log:
        w("HELD (band/range, left as-is): {0}\n".format(len(held_log)))
        for line in held_log[:5]:
            w("  {0}\n".format(line))
        if len(held_log) > 5:
            w("  ... ({0} more)\n".format(len(held_log) - 5))

    if not apply:
        _write_csv(STAGED_OUT, fieldnames, rows)
        w("DRY-RUN: staged -> {0}\n".format(STAGED_OUT))
        w("NO canonical write. data/ untouched.\n")
        return

    # --- GATED apply path (NOT run in this slice) ---
    bak = paths.EDGES.with_suffix(paths.EDGES.suffix + ".bak.holdingvalue")
    with io.open(paths.EDGES, encoding="utf-8", newline="") as src:
        raw = src.read()
    with io.open(bak, "w", encoding="utf-8", newline="") as dst:
        dst.write(raw)
    _write_csv(paths.EDGES, fieldnames, rows)
    w("APPLIED: backup -> {0}\n".format(bak))
    w("APPLIED: rewrote {0}\n".format(paths.EDGES))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true",
                    help="GATED: write canonical edges_v2.csv (.bak.holdingvalue first). "
                         "Do not run without the kickoff apply gate.")
    args = ap.parse_args()
    run(apply=args.apply)


if __name__ == "__main__":
    main()
