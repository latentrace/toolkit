#!/usr/bin/env python3
"""Read-only FtM export-coverage audit: for each canon column / notes token,
report its FtM target and whether the projector currently emits it. Writes
nothing. Run: py -3.13 tools/ftm/coverage_audit.py  (ASCII-only stdout)."""
from __future__ import annotations
import csv, io, sys
from pathlib import Path
# allow `py -3.13 tools/ftm/coverage_audit.py` from repo root without PYTHONPATH
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wt import paths

def column_coverage(rows, col, emitted_props, ftm_target):
    populated = sum(1 for r in rows if (r.get(col) or "").strip())
    emitted = col in emitted_props
    return {"column": col, "ftm_target": ftm_target, "populated": populated,
            "emitted": emitted,
            "status": "COVERED" if emitted else ("DROPPED" if populated else "EMPTY")}

def _read(path):
    with io.open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))

# the set the projector emits today (keep in sync with project.py; the test of
# record is the golden, this is only the audit lens).
NODE_EMITTED = {"name", "alias", "jurisdiction", "incorporationDate", "leiCode",
                "cikCode", "uniqueEntityId", "taxNumber", "irsCode", "ticker",
                "vatCode", "cageCode", "wikidataId", "dunsCode", "isin", "isinCode",
                "giiNumber", "registrationNumber", "proof"}
EDGE_EMITTED = {"startDate", "endDate", "amount", "currency", "role", "proof",
                "owner", "asset", "payer", "beneficiary", "holder", "post",
                "director", "organization", "employee", "employer", "member",
                "agent", "client", "subject", "object"}

NODE_TARGETS = {"classification": "LegalEntity:classification",
                "legalForm": "LegalEntity:legalForm", "status": "LegalEntity:status",
                "country": "LegalEntity:country", "nationality": "Person:nationality",
                "address": "Thing:address", "topics": "Thing:topics"}
EDGE_TARGETS = {"status": "<edge>:status", "role": "<edge>:role"}

def run():
    w = sys.stdout.write
    nodes = _read(paths.NODES)
    w("== NODE COLUMN COVERAGE ==\n")
    for col, tgt in NODE_TARGETS.items():
        c = column_coverage(nodes, col, NODE_EMITTED, tgt)
        w(f"  {col:16} {c['status']:8} {c['populated']:6}  -> {tgt}\n")
    edges = _read(paths.EDGES)
    w("== EDGE COLUMN COVERAGE ==\n")
    for col, tgt in EDGE_TARGETS.items():
        c = column_coverage(edges, col, EDGE_EMITTED, tgt)
        w(f"  {col:16} {c['status']:8} {c['populated']:6}  -> {tgt}\n")

if __name__ == "__main__":
    run()
