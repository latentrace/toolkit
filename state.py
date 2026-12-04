#!/usr/bin/env python3
"""
state.py — Latent Trace graph state, re-derived from the CSVs on demand.

Why this exists: point-in-time metrics in the project instructions go stale the
moment they're written, and a trusted-but-wrong baseline is worse than none. This
script computes the numbers instead of remembering them. Run it at the start of a
session that needs "where do things stand", and after any mutation to re-check.

Usage:
    python state.py                # reads the 5 CSVs from the current directory
    python state.py --dir /path    # or from another directory
    python state.py > STATE.md     # capture a snapshot (treat as a throwaway view,
                                    # never as a source of truth — re-run instead)

Assumes the five canonical files are present and named:
    nodes_v2.csv  edges_v2.csv  edges_v2_leaf.csv  deals_v2.csv  documents_v2.csv

Invariants encoded (keep in sync with project instructions if those change):
    - ground_truth confidence floor = 0.69
    - edge id column is `edge_id`; node/deal/doc id column is `id`
    - referential integrity unions three id spaces (nodes, deals, docs)
"""
import argparse, os, re, sys

from wt import paths
import pandas as pd

GROUND_TRUTH_FLOOR = 0.69
KNOWN_COLLISION = set()
FILES = ["nodes_v2.csv", "edges_v2.csv", "edges_v2_leaf.csv",
         "deals_v2.csv", "documents_v2.csv"]


def load(d):
    out = {}
    for f in FILES:
        p = os.path.join(d, f)
        if not os.path.exists(p):
            sys.exit(f"missing required file: {p}")
        out[f] = pd.read_csv(p, dtype=str).fillna("")
    return out


def hdr(t):
    return f"\n{'='*4} {t} {'='*(72-len(t))}"


def counts(g):
    print(hdr("COUNTS"))
    n, e, el = g["nodes_v2.csv"], g["edges_v2.csv"], g["edges_v2_leaf.csv"]
    d, s = g["deals_v2.csv"], g["documents_v2.csv"]
    print(f"  nodes            {len(n):>7}")
    print(f"  edges (core)     {len(e):>7}")
    print(f"  edges (leaf)     {len(el):>7}")
    print(f"  deals            {len(d):>7}")
    print(f"  documents        {len(s):>7}")
    print(f"  schema mix       { {k: int(v) for k, v in n['schema'].value_counts().items()} }")


def tier_mix(g):
    print(hdr("TIER MIX (core edges)"))
    e = g["edges_v2.csv"]
    for t, c in e["tier"].value_counts().items():
        print(f"  {t:<14} {c:>6}")
    # mislabeled ground_truth: tier=ground_truth but confidence below floor
    conf = pd.to_numeric(e["confidence_score"], errors="coerce")
    bad = e[(e["tier"] == "ground_truth") & (conf < GROUND_TRUTH_FLOOR)]
    flag = "OK" if len(bad) == 0 else f"{len(bad)} MISLABELED (below {GROUND_TRUTH_FLOOR})"
    print(f"  ground_truth floor check: {flag}")
    if len(bad):
        for eid in bad["edge_id"].head(10):
            print(f"    - {eid}")


def fill_rates(g):
    print(hdr("IDENTITY FIELD FILL (active orgs)"))
    n = g["nodes_v2.csv"]
    orgs = n[(n["schema"] == "Organization") & (n["status"] != "redirect")]
    tot = len(orgs) or 1
    for fld in ["jurisdiction", "registrationNumber", "leiCode", "taxNumber",
                "incorporationDate", "external_ids"]:
        filled = (orgs[fld].str.strip() != "").sum()
        print(f"  {fld:<20} {filled:>5}/{tot} ({100*filled//tot:>3}%)")


def checks(g):
    print(hdr("STRUCTURAL CHECKS (the verification gate)"))
    n, e, el = g["nodes_v2.csv"], g["edges_v2.csv"], g["edges_v2_leaf.csv"]
    d, s = g["deals_v2.csv"], g["documents_v2.csv"]

    # 1. unique ids
    print(f"  [nodes] rows={len(n)} unique={n['id'].nunique()} "
          f"dup={len(n)-n['id'].nunique()}")
    print(f"  [edges core] rows={len(e)} unique={e['edge_id'].nunique()} "
          f"dup={len(e)-e['edge_id'].nunique()}")
    print(f"  [edges leaf] rows={len(el)} unique={el['edge_id'].nunique()} "
          f"dup={len(el)-el['edge_id'].nunique()}")

    # 2. cross-file edge_id collisions (a graph may name known debt above)
    col = set(e["edge_id"]) & set(el["edge_id"])
    new = col - KNOWN_COLLISION
    print(f"  [cross-file collisions] {len(col)} {sorted(col)} "
          f"-> new (excl. known debt): {len(new)} {sorted(new) if new else ''}")

    # 3. referential integrity across three id spaces
    valid = set(n["id"]) | set(d["id"]) | set(s["id"])
    allE = pd.concat([e, el])
    bs = (~allE["source"].isin(valid)).sum()
    bt = (~allE["target"].isin(valid)).sum()
    print(f"  [referential] dangling sources={bs} targets={bt} "
          f"(union of nodes+deals+docs)")

    # 4. redirect-target safety
    redir = set(n[n["status"] == "redirect"]["id"])
    badr = allE[(allE["target"].isin(redir)) &
                (allE["relationship_canonical"] != "NODE_REDIRECT_OF")]
    print(f"  [redirect] edges into redirect nodes (non-NODE_REDIRECT_OF)={len(badr)}")


def gaps(g):
    print(hdr("OPEN STRUCTURAL GAPS"))
    n, e = g["nodes_v2.csv"], g["edges_v2.csv"]
    d, s = g["deals_v2.csv"], g["documents_v2.csv"]
    allids = set(e["source"]) | set(e["target"])

    # orphan deals: no edge references them
    orphan_deals = [x for x in d["id"] if x not in allids]
    print(f"  orphan deals (no edge wires to them): {len(orphan_deals)}"
          + (f" e.g. {orphan_deals[:6]}" if orphan_deals else ""))

    # orphan docs: S-id never cited in any source_ids or notes
    cited = set()
    for col in (e["source_ids"], e["notes"], n["notes"], d["notes"], s["notes"]):
        for v in col:
            cited |= set(re.findall(r"S\d+", v))
    orphan_docs = [x for x in s["id"] if x not in cited]
    print(f"  uncited documents: {len(orphan_docs)}"
          + (f" e.g. {orphan_docs[:6]}" if orphan_docs else ""))

    # POSSIBLE_DUPLICATE tags still open
    pd_open = n[n["notes"].str.contains("POSSIBLE_DUPLICATE", na=False)]
    print(f"  open POSSIBLE_DUPLICATE tags: {len(pd_open)}")

    # token-set org duplicate candidates (pre-existing dedup backlog)
    orgs = n[(n["schema"] == "Organization") & (n["status"] != "redirect")]
    stop = {"the", "inc", "llc", "lp", "co", "corp", "company", "group", "of", "and"}
    seen, duppairs = {}, 0
    for _, r in orgs.iterrows():
        toks = frozenset(t for t in re.findall(r"[a-z0-9]+", r["name"].lower())
                         if t not in stop)
        if len(toks) < 2:
            continue
        if toks in seen:
            duppairs += 1
        else:
            seen[toks] = r["id"]
    print(f"  token-set org duplicate candidates (dedup backlog): {duppairs}")

    # id-prefix mismatches: an id whose prefix belongs to another file (the 09-05 O-id
    # document rows; a referential check cannot see them because the id exists somewhere)
    from wt.graph.id_prefix import mismatches
    ids = {name: list(frame["edge_id"] if "edge_id" in frame.columns else frame["id"])
           for name, frame in g.items()}
    mm = mismatches(ids)
    print(f"  id-prefix mismatches (an id filed under another file's prefix): {len(mm)}"
          + (f" e.g. {mm[:4]}" if mm else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(paths.DATA), help="directory holding the 5 CSVs")
    a = ap.parse_args()
    g = load(a.dir)
    print("LATENTRACE STATE  (re-derived; not a stored baseline)")
    counts(g)
    tier_mix(g)
    fill_rates(g)
    checks(g)
    gaps(g)
    print("\n(For a completion claim, run the verification-before-completion "
          "checks fresh and paste their output — this summary is orientation, "
          "not the gate.)")


if __name__ == "__main__":
    main()
