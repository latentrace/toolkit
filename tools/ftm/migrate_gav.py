#!/usr/bin/env python3
"""add an `amountUsd` column to nodes_v2 and backfill it from the
`GAV=<int>` (gross asset value, USD) token that today lives inside `notes`.

This makes canon store fund GAV in a typed, FtM-named column instead of buried
in freetext. WHAT IT CANNOT DO (the honest verdict, see the kickoff): the FtM
export carries this value for only the ~9 GAV nodes that route to FtM `Company`
(they have a CIK; Company has `capital`/`amountUsd`). The other ~183 GAV nodes
are plain FtM `Organization`, which has NO money property -- for them the column
is canon-storage-only and the projector records a PROP_DROPPED export loss. So
this slice is mostly a canon-enrichment column; its export value is limited.

DEFAULT = dry-run (writes work/ftm_gav/staged_nodes_v2.csv, read-only over
canon, NEVER touches data/). --apply writes canon + a .bak.gav alongside.
Run: py -3.13 tools/ftm/migrate_gav.py            (dry-run; ASCII-only stdout)
     py -3.13 tools/ftm/migrate_gav.py --apply    (GATED; the maintainer only)
"""
from __future__ import annotations
import csv, io, re, sys, shutil
from pathlib import Path
# allow `py -3.13 tools/ftm/migrate_gav.py` from repo root without PYTHONPATH
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wt import paths

APPLY = "--apply" in sys.argv
GAV = re.compile(r"GAV=(\d+)")          # gross asset value, USD; integer token in notes
COLUMN = "amountUsd"                     # FtM-named; appended after dunsCode


def _has_cik(row):
    """FtM-home test: a CIK routes the Organization node to FtM Company (which
    carries capital/amountUsd, so the GAV value can be emitted). No CIK -> plain
    FtM Organization (no money property) -> recorded export loss. We honor either
    the structured cikCode column or a CIK: token in registrationNumber."""
    if (row.get("cikCode") or "").strip():
        return True
    return "CIK:" in (row.get("registrationNumber") or "")


def _read(path):
    with io.open(path, encoding="utf-8", newline="") as fh:
        r = csv.DictReader(fh)
        return r.fieldnames, list(r)


def run():
    w = sys.stdout.write
    fields, rows = _read(paths.NODES)

    if COLUMN in fields:
        out_fields = list(fields)
    else:
        # append as a TRUE TRAILING column (after the current last column). At
        # 2026-06-21 that was dunsCode (header 34 -> 35); since 4e68283 landed the
        # `country` column, the current last column is `country`, so append at the
        # END -> ...,dunsCode,country,amountUsd (header 35 -> 36), matching
        # tests/fixtures/ftm_demo/nodes.csv. A mid-column insert (the old
        # "after dunsCode") would now push `country` right one field and break the
        # trailing-column diff signature the apply gate asserts (strip-last-field ==
        # .bak). Trailing append keeps every existing column byte-identical.
        out_fields = list(fields)
        out_fields.append(COLUMN)

    writes = 0
    emit_company = 0       # CIK -> FtM Company: GAV is exportable (capital/amountUsd)
    canon_only_org = 0     # no CIK -> FtM Organization: no money prop, export loss
    for row in rows:
        if COLUMN not in row:
            row[COLUMN] = ""
        if (row.get(COLUMN) or "").strip():
            continue  # already set: do not overwrite
        m = GAV.search(row.get("notes", "") or "")
        if not m:
            continue
        row[COLUMN] = m.group(1)   # integer string, USD
        writes += 1
        if _has_cik(row):
            emit_company += 1
        else:
            canon_only_org += 1

    dest = paths.WORK / "ftm_gav"
    dest.mkdir(parents=True, exist_ok=True)

    if APPLY:
        # GATED path -- run by the maintainer only, never by the staging job.
        shutil.copy2(paths.NODES, str(paths.NODES) + ".bak.gav")
        out_path = paths.NODES
    else:
        out_path = dest / "staged_nodes_v2.csv"

    # CRLF-preserving write: canon is CRLF; pin lineterminator so the apply path
    # writes byte-for-byte CRLF on any platform (numstat must show only the new
    # trailing column, never a line-ending reflow).
    with io.open(out_path, "w", encoding="utf-8", newline="") as fh:
        wtr = csv.DictWriter(fh, fieldnames=out_fields, lineterminator="\r\n")
        wtr.writeheader()
        wtr.writerows(rows)

    w("MODE: %s\n" % ("APPLY (canon + .bak.gav)" if APPLY else "DRY-RUN (work/ftm_gav/)"))
    w("PLAN writes=%d total=%d -> %s\n" % (writes, len(rows), out_path))
    w("EXPORT-EMITS (CIK->Company)=%d | CANON-ONLY (Organization, export-loss)=%d\n"
      % (emit_company, canon_only_org))
    if not APPLY:
        w("DRY-RUN: data/ untouched. --apply is GATED (the maintainer only); not run here.\n")


if __name__ == "__main__":
    run()
