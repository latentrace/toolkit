#!/usr/bin/env python3
"""deltas_lint -- the opt-in fail-closed gate for inputs/deltas_log.csv lesson_type.

The ONLY call site that runs cycle_report.guard_deltas fatally. Run by hand or by
the maintainer (e.g. as a pre-commit habit):  py -3.13 tools/loops/deltas_lint.py

Deliberately NOT auto-invoked at orient / loop_check / cycle_report: the live log
still carries off-vocab historical lesson_types until the (separately-gated) backfill
lands, and a membership guard walks ALL rows -- auto-running it would sys.exit and
brick session start. So the gate is opt-in until the file is in-vocab; reporting the
historical off-vocab rows here is the intended forcing function, not a session break.

Since 2026-10-04 it reads the log through the signature sidecar (inputs/deltas_signature.csv,
shard_logs.read_deltas_rows), which types the hand-written off-vocab rows without editing
another lane's shard; orient WARNs on any it leaves untyped (ops_check.py::check_deltas_vocab).

Exit 0 = every lesson_type is in cycle_report.LESSON_TYPE_VOCAB; exit 2 = a violation.
"""
import csv, sys
from pathlib import Path

# self-bootstrap: tools/loops is not a package -> add this script's dir to the path
# and import the shared vocab + guard from cycle_report. Works under a bare
# `py -3.13 <path>` from any cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cycle_report  # noqa  (LESSON_TYPE_VOCAB, validate_deltas_rows, guard_deltas)
import shard_logs  # noqa  (read_deltas_rows: the shards through the sidecar)

ROOT = Path(__file__).resolve().parents[2]
DELTAS = ROOT / "inputs" / "deltas_log.csv"
DELTAS_SHARDS = ROOT / "inputs" / "deltas"   # per-job shards


def load(p):
    return list(csv.DictReader(open(p, newline="", encoding="utf-8"))) if p.exists() else []


def main():
    shards = sorted(DELTAS_SHARDS.glob("*.csv")) if DELTAS_SHARDS.is_dir() else []
    rows = shard_logs.read_deltas_rows(ROOT, signatures=True)
    print(f"deltas-lint: {len(rows)} rows  ({DELTAS.name} + {len(shards)} shard(s))  "
          f"vocab={len(cycle_report.LESSON_TYPE_VOCAB)} tokens")
    viol = cycle_report.validate_deltas_rows(rows)
    if viol:
        print(f"  {len(viol)} off-vocab lesson_type value(s) -- backfill to LESSON_TYPE_VOCAB or `other`:")
        for rid, field, val in viol:
            print(f"    {rid}: {field}={val!r}")
    accept = cycle_report.validate_deltas_acceptance(rows)
    if accept:
        print(f"  {len(accept)} failure-first violation(s) -- every row dated after "
              f"{cycle_report.DELTAS_ACCEPT_GRANDFATHER} carries red_before ('RED ...', the "
              f"check observed failing first) and green_after ('GREEN ...'):")
        for rid, field, val in accept:
            print(f"    {rid}: {field}={val!r}")
    cycle_report.guard_deltas(rows)  # fail-closed: sys.exit(2) on any violation
    if accept:
        sys.exit(2)                  # fail-closed: PHOENIX Stint B acceptance pair
    print("  OK -- every lesson_type in vocab; failure-first pair present on new rows")


if __name__ == "__main__":
    main()
