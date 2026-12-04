#!/usr/bin/env python3
"""Turnkey applier for the Tier-C notes->typed-column slices.

Applies country (nodes_v2), sharesValue (edges_v2), contentHash (documents_v2).
GAV/amountUsd is HELD (see the SLICES note + CHANGELOG 2026-06-21). Runs each gated
`migrate_*.py --apply` IN ORDER, then verifies each applied file == its `.bak` PLUS exactly the new
trailing column(s) -- zero phantom churn on existing fields -- and finally runs the
structural gate `state.py`. It writes `data/*.csv` (via the migrations' --apply), so
run it from YOUR terminal (the agent's data/ write-guardrail does not apply to you).
It does NOT commit and does NOT touch the projector (already wired + tested).

Each slice is independently gated: every migration was dry-run-proven byte-identical
(canon + new column) before staging, and writes a `.bak.<slice>` restore point here.

Run (repo root):
    py -3.13 tools/ftm/apply_tier_c.py            # apply all 4 + verify + state.py
    py -3.13 tools/ftm/apply_tier_c.py --dry-run  # re-confirm the 4 PLAN lines, write nothing

After it prints ALL-GREEN: add the CHANGELOG entry, run
`py -3.13 -m pytest -q -m "not live_graph"`, then commit scoped (see the handoff).
ASCII-only stdout; UTF-8 file I/O.
"""
from __future__ import annotations

import argparse
import csv
import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable or "py"

# (migration script, canonical file, .bak suffix, new column(s) it appends)
# GAV/amountUsd (migrate_gav.py) is HELD per the velocity gate -- only 9/192 export
# (the 183 Organization-routed funds carry no FtM money prop) and GAV in a generic
# amountUsd column loses the GAV-vs-AUM/NAV distinction (CHANGELOG 2026-06-21). It
# stays staged + the projector emit is wired (inert); re-add the line below to apply.
SLICES = [
    ("migrate_country.py",     "data/nodes_v2.csv",     ".bak.country",     ["country"]),
    ("migrate_holdingvalue.py", "data/edges_v2.csv",    ".bak.holdingvalue", ["sharesValue"]),
    ("migrate_contenthash.py", "data/documents_v2.csv", ".bak.contenthash", ["contentHash"]),
]


def _read(path):
    with io.open(path, encoding="utf-8", newline="") as fh:
        r = csv.DictReader(fh)
        return list(r), list(r.fieldnames or [])


def verify(canon_path: str, bak_suffix: str, new_cols: list) -> bool:
    """applied == bak + exactly new_cols (existing fields byte-identical, same rows)."""
    bak = canon_path + bak_suffix
    bak_rows, bak_f = _read(bak)
    cur_rows, cur_f = _read(canon_path)
    added = [c for c in cur_f if c not in bak_f]
    if added != new_cols:
        print("  VERIFY FAIL: added cols {0} != expected {1}".format(added, new_cols))
        return False
    if len(bak_rows) != len(cur_rows):
        print("  VERIFY FAIL: row count {0} -> {1}".format(len(bak_rows), len(cur_rows)))
        return False
    drift = sum(1 for b, c in zip(bak_rows, cur_rows)
                for k in bak_f if (b.get(k) or "") != (c.get(k) or ""))
    filled = {nc: sum(1 for c in cur_rows if (c.get(nc) or "").strip()) for nc in new_cols}
    print("  VERIFY: +{0} | rows={1} | existing-field drift={2} | filled={3}".format(
        new_cols, len(cur_rows), drift, filled))
    return drift == 0


def run(dry: bool) -> int:
    mode = "DRY-RUN" if dry else "APPLY"
    print("=== Tier C {0} ({1} slices) ===".format(mode, len(SLICES)))
    ok = True
    for script, canon, bak_suffix, new_cols in SLICES:
        args = [PY, str(ROOT / "tools" / "ftm" / script)] + ([] if dry else ["--apply"])
        print("\n--- {0} {1} ---".format(mode, script))
        res = subprocess.run(args, cwd=str(ROOT))
        if res.returncode != 0:
            print("  ERROR: {0} exited {1} -- STOP".format(script, res.returncode))
            return 2
        if not dry:
            if not verify(str(ROOT / canon), bak_suffix, new_cols):
                print("  STOP: verification failed for {0}".format(script))
                return 3
    if dry:
        print("\nDRY-RUN complete -- nothing written. Re-run without --dry-run to apply.")
        return 0
    print("\n=== structural gate: state.py ===")
    sres = subprocess.run([PY, str(ROOT / "state.py")], cwd=str(ROOT))
    if sres.returncode != 0:
        print("STOP: state.py exited {0}".format(sres.returncode))
        return 4
    print("\nALL-GREEN. data/{nodes,edges,documents}_v2.csv now carry the typed columns.")
    print("NEXT (yours): add the CHANGELOG entry; run pytest -m 'not live_graph';")
    print("              regenerate schema/*.md if maintained; commit scoped.")
    print(".bak restore points: data/nodes_v2.csv.bak.country (original 34-col) is the")
    print("full nodes rollback; .bak.gav is post-country; edges/.bak.holdingvalue,")
    print("documents/.bak.contenthash are per-file.")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="Apply the 4 Tier-C migrations + verify + state.py.")
    ap.add_argument("--dry-run", action="store_true", help="Re-confirm PLAN lines, write nothing.")
    return run(dry=ap.parse_args().dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
