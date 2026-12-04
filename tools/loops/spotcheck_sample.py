#!/usr/bin/env python3
"""Stratified sampler for the per-batch semantic spot-check.

Turns "spot-check a sample of every batch" (structural-green is not
semantic-correct, exposure 3b) into a specified,
receipted sample: deterministic strata over fields the batch already carries,
a seeded reproducible draw, and a manifest whose sha256 the kickoff close-out
completion block names. The judgment stays human; this only picks WHICH rows
the human judges. No new dependency, no embedding, no model.

Budget discipline: real batches are
tens of rows, so unbudgeted five-way strata degenerate to singleton cells.
The sample is capped at a pinned budget and strata DIMENSIONS are dropped
from the END of the priority list until the surviving cells fit the budget.
Every surviving cell contributes one row before any cell contributes two.

Seeding: sha256 of the batch id — never wall-clock, never global random
state — so a re-run reproduces the manifest byte-for-byte.

Usage: py -3.13 tools/loops/spotcheck_sample.py <staged_batch.csv> <batch_id>
           [--budget N] [--out path]
Writes spotcheck/<batch_id>_sample.csv under work by default; prints the manifest
sha256 for the completion-block receipt. Stages to work/, never canon.
"""
import argparse
import csv
import hashlib
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wt import paths  # noqa

# Priority order; dropped last-first when cells exceed the budget.
DIMENSIONS = ("source", "schema", "tier", "trap_adjacent", "note_band")
DEFAULT_BUDGET = 8

# Trap-class adjacency: name tokens marking the parent/sub, fund-vs-GP, and
# related-vehicle families (the highest-cost error class) — mirrors the
# near-miss ROLE_TOKENS family without importing pandas-heavy modules.
TRAP_TOKENS = {
    "gp", "management", "mgmt", "manager", "managers", "advisor", "advisors",
    "adviser", "advisers", "holdings", "holdco", "holding", "aiv", "spv",
    "issuer", "propco",
    "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x",
}


def trap_adjacent(name):
    toks = {t.strip(".,()").lower() for t in str(name).split()}
    return bool(toks & TRAP_TOKENS)


def note_band(text):
    n = len(str(text))
    return "none" if n == 0 else ("short" if n <= 140 else "long")


def _dim_value(row, dim):
    if dim == "trap_adjacent":
        return "trap" if trap_adjacent(row.get("name", "")) else "plain"
    if dim == "note_band":
        return note_band(row.get("notes", ""))
    if dim == "source":
        return str(row.get("source", row.get("source_ids", ""))) or "-"
    return str(row.get(dim, "")) or "-"


def strata_key(row, dims):
    return "|".join("%s=%s" % (d, _dim_value(row, d)) for d in dims)


def _cells(rows, dims):
    cells = {}
    for i, r in enumerate(rows):
        cells.setdefault(strata_key(r, dims), []).append(i)
    return cells


def draw_sample(rows, batch_id, budget=DEFAULT_BUDGET):
    """Return (sampled_rows, dims_used). Deterministic in (rows, batch_id,
    budget); the budget is a hard ceiling."""
    budget = min(budget, len(rows))
    dims = list(DIMENSIONS)
    while len(dims) > 1 and len(_cells(rows, dims)) > budget:
        dims.pop()  # drop the lowest-priority dimension first
    cells = _cells(rows, dims)
    rng = random.Random(int(hashlib.sha256(batch_id.encode("utf-8")).hexdigest(), 16))
    # One per cell first (largest cells first, ties by key for determinism),
    # then round-robin seconds from the largest cells until the budget fills.
    order = sorted(cells.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    picked = []
    for key, idxs in order:
        if len(picked) >= budget:
            break
        picked.append(rng.choice(idxs))
    for key, idxs in order:
        if len(picked) >= budget:
            break
        remaining = [i for i in idxs if i not in picked]
        if remaining:
            picked.append(rng.choice(remaining))
    picked = picked[:budget]
    return [rows[i] for i in sorted(picked)], tuple(dims)


def write_manifest(rows, batch_id, budget, out_path):
    """Draw and write the manifest; return its sha256 (the receipt value)."""
    sample, dims = draw_sample(rows, batch_id, budget)
    index = {id(r): i for i, r in enumerate(rows)}
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["batch_id", "row_index", "strata_key", "id", "name",
                    "spot_verdict", "spot_note"])
        for r in sample:
            w.writerow([batch_id, index[id(r)], strata_key(r, dims),
                        r.get("id", ""), r.get("name", ""), "", ""])
    return hashlib.sha256(out_path.read_bytes()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("batch_csv")
    ap.add_argument("batch_id")
    ap.add_argument("--budget", type=int, default=DEFAULT_BUDGET)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    with open(args.batch_csv, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = Path(args.out) if args.out else (
        paths.WORK / "spotcheck" / ("%s_sample.csv" % args.batch_id))
    sha = write_manifest(rows, args.batch_id, args.budget, out)
    sample, dims = draw_sample(rows, args.batch_id, args.budget)
    print("spot-check sample: %d of %d rows, strata %s" %
          (len(sample), len(rows), "+".join(dims)))
    print("manifest -> %s (staged; no canonical write)" % out)
    print("receipt line: spot-check manifest sha256=%s" % sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
