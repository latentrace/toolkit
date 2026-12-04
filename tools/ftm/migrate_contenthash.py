#!/usr/bin/env python3
"""Add a `contentHash` column to documents_v2 and backfill it from the `sha256=`
token already recorded in each row's `notes`.

WHY: four Document rows carry a `sha256=<hex>` provenance
token in their `notes` free-text. FtM models this natively as `Document:contentHash`
(type `checksum`; verified via tools/ftm/schema_lookup.py Document:contentHash). This
migration promotes that buried hash to a typed, append-only `contentHash` column so
the projector can later emit it lossless. The projector wiring is a SEPARATE stage --
this script only stages the canonical column add.

DRY-RUN BY DEFAULT (no `data/` write, ever). The dry run writes a staged copy under
work/ftm_contenthash/ and prints the plan. `--apply` (which a human runs, not this
job) writes a CRLF-preserving in-place update with a `.bak.contenthash` alongside.

Run (from repo root):
    py -3.13 tools/ftm/migrate_contenthash.py            # dry-run (default)
    py -3.13 tools/ftm/migrate_contenthash.py --apply    # gated canonical write (human-run)

Exit: 0 on success. stdout is ASCII-only (Windows cp1252).
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from pathlib import Path

# allow `py -3.13 tools/ftm/migrate_contenthash.py` from repo root without PYTHONPATH
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wt import paths

NEW_COL = "contentHash"
# 8..64 hex chars; we promote a full sha256 but tolerate a truncated digest token.
SHA256_RE = re.compile(r"sha256=([0-9a-fA-F]{8,64})")

OUT_DIR = paths.WORK / "ftm_contenthash"
STAGED = OUT_DIR / "staged_documents_v2.csv"


def _read(path):
    """Read canonical CSV preserving CRLF; returns (fieldnames, rows)."""
    with io.open(path, encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return list(reader.fieldnames), rows


def _extract_hash(notes):
    """First sha256=<hex> token in notes, lowercased; or None."""
    m = SHA256_RE.search(notes or "")
    return m.group(1).lower() if m else None


def plan(rows):
    """Return (fieldnames_out, matched_ids) and mutate rows in place.
    Skips a row whose contentHash is already set."""
    matched = []
    for r in rows:
        if (r.get(NEW_COL) or "").strip():
            continue  # already populated -- idempotent re-run, leave it
        h = _extract_hash(r.get("notes"))
        if h:
            r[NEW_COL] = h
            matched.append(r.get("id"))
    return matched


def _write_csv(path, fieldnames, rows):
    """Write CSV CRLF-preserving (newline="" + lineterminator) so an --apply
    in-place write does not reflow line endings on the untouched rows."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(rows)


def run(apply: bool) -> int:
    w = sys.stdout.write
    fieldnames, rows = _read(paths.DOCUMENTS)

    if NEW_COL not in fieldnames:
        fieldnames = fieldnames + [NEW_COL]  # append after the last column (notes)
    for r in rows:  # ensure every row carries the key so DictWriter is uniform
        r.setdefault(NEW_COL, "")

    matched = plan(rows)

    w("== migrate_contenthash ==\n")
    w(f"mode: {'APPLY (canonical write)' if apply else 'DRY-RUN (no data/ write)'}\n")
    w(f"PLAN writes={len(matched)} total={len(rows)}\n")
    w("matched ids: " + (", ".join(str(i) for i in matched) if matched else "(none)") + "\n")

    if not apply:
        _write_csv(STAGED, fieldnames, rows)
        w(f"staged: {STAGED}\n")
        w("DRY-RUN: data/ NOT written.\n")
        return 0

    # --- gated canonical write path (a human runs this, not the staging job) ---
    bak = Path(str(paths.DOCUMENTS) + ".bak.contenthash")
    if not bak.exists():
        # byte-identical backup before the in-place write
        with io.open(paths.DOCUMENTS, "rb") as src, io.open(bak, "wb") as dst:
            dst.write(src.read())
        w(f"backup: {bak}\n")
    else:
        w(f"backup exists, kept: {bak}\n")
    _write_csv(paths.DOCUMENTS, fieldnames, rows)
    w(f"APPLIED: {paths.DOCUMENTS}\n")
    return 0


def main(argv) -> int:
    ap = argparse.ArgumentParser(description="Backfill Document contentHash from notes sha256=.")
    ap.add_argument("--apply", action="store_true",
                    help="write canonical data/ in place (gated; human-run, not this job)")
    args = ap.parse_args(argv)
    return run(apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
