"""Gate driver for apply_fec: read fec_edges_diff.csv, apply FEC provenance to the
canonical edges/documents (append-only), with .pre_fec_apply.bak backups.

By default applies ONLY status==matched rows (mint Schedule-A doc + union source_id
+ suggest tier upgrade in the note). Pass --include-attempts to also log
ENRICH_ATTEMPT notes for review/ambiguous/no_match rows.

    python run_apply_fec.py            # the matched rows only
    python run_apply_fec.py --include-attempts
"""
from wt import paths
import argparse
import csv
import shutil
from datetime import date

import pandas as pd
from wt.sources.fec.apply_fec import apply

EDGES, DOCS, DIFF = str(paths.EDGES), str(paths.DOCUMENTS), "fec_edges_diff.csv"


def main(matched_only=True):
    edges = pd.read_csv(EDGES, dtype=str).fillna("")
    docs = pd.read_csv(DOCS, dtype=str).fillna("")
    with open(DIFF, encoding="utf-8") as fh:
        diff = list(csv.DictReader(fh))
    if matched_only:
        diff = [d for d in diff if d.get("status") == "matched"]
    # idempotent: skip edges already FEC-backfilled (notes carry a [FEC ...] tag)
    done = set(edges.loc[edges["notes"].str.contains(r"\[FEC ", na=False), "edge_id"])
    skipped = [d["edge_id"] for d in diff if d["edge_id"] in done]
    diff = [d for d in diff if d["edge_id"] not in done]
    if skipped:
        print(f"skipping already-applied: {', '.join(skipped)}")
    if not diff:
        print("nothing new to apply"); return

    e_out, d_out = apply(edges, docs, diff, date.today().isoformat())
    shutil.copy(EDGES, EDGES + ".pre_fec_apply.bak")
    shutil.copy(DOCS, DOCS + ".pre_fec_apply.bak")
    e_out.to_csv(EDGES, index=False)
    d_out.to_csv(DOCS, index=False)

    minted = len(d_out) - len(docs)
    print(f"applied {len(diff)} rows -> minted {minted} FEC doc(s), unioned source_ids "
          f"(tier upgrade suggested in notes). Backups: *.pre_fec_apply.bak")
    for d in diff:
        print(f"   {d['edge_id']}: committee={d['committee_id']} amount=${float(d.get('amount') or 0):,.0f} sub_id={d.get('sub_id','')}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--include-attempts", action="store_true",
                    help="also log ENRICH_ATTEMPT notes for non-matched rows")
    a = ap.parse_args()
    main(matched_only=not a.include_attempts)