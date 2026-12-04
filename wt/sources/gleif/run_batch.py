"""GLEIF batch driver — hydrate LEI/jurisdiction/legalForm/address for all active orgs.

RESUMABLE by design (3,095 orgs x ~1-3 calls at 60/min = roughly 1-2.5 hours):
each resolved org is appended to the diff CSV immediately, and a re-run skips any
org already present. A 429, a crash, or a Ctrl-C loses at most the in-flight org.

Run in the network-enabled terminal lane (needs gleif.org egress):
    python run_batch.py --limit 50      # pilot slice first — sanity check the diff
    python run_batch.py                 # full 3,095, resumable
    python run_batch.py --dry-run       # offline wiring proof (no network)
    python run_batch.py --ids <id>,<id> --out work/<job>/gleif_batch_diff.csv
                                        # a cohort run on its OWN diff/checkpoint

Output (audit log; NOT canonical):
    gleif_batch_diff.csv   one row per org: status, lei, jurisdiction, legalForm,
                           hq_address, confidence, basis, reject_reasons

It does NOT write nodes_v2.csv. Review, then run apply_gleif behind the gate.

Cohort flags (2026-09-08): `--ids` is a comma list or `@file` (one id per line, or
a CSV whose header carries canon_id/org_id/id and an optional gleif_query column)
that filters the active-orgs cohort; `--out` is the diff path and therefore the
scope of the resumable done-set, so a cohort run never marks ids done in the
full-graph checkpoint (README gotcha 2). Without the flags nothing changes. A
per-id query overrides the name SENT to GLEIF only; org_name in the diff stays
the canon name so apply_run reads the same columns.
"""
from wt import paths
import argparse
import csv
import os
import sys
import pandas as pd

OUT = str(paths.WORK / "gleif_batch_diff.csv")
_ID_COLUMNS = ("canon_id", "org_id", "id")
_QUERY_COLUMNS = ("gleif_query", "query")
COLS = ["org_id", "org_name", "status", "lei", "jurisdiction", "legalForm",
        "hq_address", "category", "matched_name", "confidence", "basis",
        "reject_reasons", "candidate_leis"]

# Integrity gate (sec-hardening #8; mirrors the Wayback availability first-N
# schema gate): validate the SHAPE of the first few resolved records before
# trusting a ~3,095-org batch, so a parser/contract drift (a dict, a missing
# field, an unknown status) aborts instead of silently writing garbage. Value
# checks are deliberately omitted — only the contract and status vocabulary are
# pinned — so legitimate field values always pass.
SCHEMA_GATE_N = 5
_GLEIF_STATUSES = {"matched", "no_match", "ambiguous", "review"}
_GLEIF_FIELDS = ("status", "lei", "matched_name", "legal_form", "jurisdiction",
                 "hq_address", "category", "basis", "confidence",
                 "reject_reasons", "candidate_leis")


def _schema_check(r):
    """Return (ok, reason) for a resolved GLEIF record's structural contract."""
    for attr in _GLEIF_FIELDS:
        if not hasattr(r, attr):
            return False, f"missing field {attr!r}"
    if not isinstance(r.status, str) or r.status not in _GLEIF_STATUSES:
        return False, f"unknown status {r.status!r}"
    if not isinstance(r.lei, str):
        return False, "lei is not a string"
    if not isinstance(r.reject_reasons, (list, tuple)):
        return False, "reject_reasons is not a list"
    if not isinstance(r.candidate_leis, (list, tuple)):
        return False, "candidate_leis is not a list"
    return True, ""


class _DryClient:
    def resolve(self, name):
        from wt.sources.gleif.gleif_resolver import adjudicate
        return adjudicate(name, [])


def _done_ids(path):
    if not os.path.exists(path):
        return set()
    return set(pd.read_csv(path, dtype=str, encoding="utf-8").fillna("")["org_id"])


def active_orgs(nodes_path=str(paths.NODES)):
    n = pd.read_csv(nodes_path, dtype=str).fillna("")
    o = n[(n["schema"] == "Organization") & (n["status"] != "redirect")]
    return o[["id", "name"]].reset_index(drop=True)


def parse_ids(spec):
    """Cohort spec -> (ids, queries). Accepts 'O1,O2' or '@path'; the file is
    one id per line ('#' comments and blanks skipped) or a CSV with an id column
    and an optional query column. A `;` or `|` inside a query is a worklist
    build failure (it would reach GLEIF as one string and miss), so it raises."""
    if not spec:
        return [], {}
    if not spec.startswith("@"):
        return [s.strip() for s in spec.split(",") if s.strip()], {}
    with open(spec[1:], encoding="utf-8", newline="") as fh:
        rows = [[c.strip() for c in r] for r in csv.reader(fh)]
    rows = [r for r in rows if any(r) and not r[0].startswith("#")]
    if not rows:
        return [], {}
    header = rows[0]
    id_col = next((c for c in _ID_COLUMNS if c in header), None)
    if id_col is None:
        return [r[0] for r in rows if r[0]], {}
    q_col = next((c for c in _QUERY_COLUMNS if c in header), None)
    ids, queries = [], {}
    for r in rows[1:]:
        rec = dict(zip(header, r))
        i = rec.get(id_col, "")
        if not i:
            continue
        ids.append(i)
        q = rec.get(q_col, "") if q_col else ""
        if q:
            if ";" in q or "|" in q:
                raise ValueError(f"delimiter in the query for {i}: {q!r} "
                                 "(a worklist build failure, not a query)")
            queries[i] = q
    return ids, queries


def run(client, limit=None, nodes_path=str(paths.NODES), ids=None, out=None,
        queries=None):
    out = OUT if out is None else out
    queries = queries or {}
    orgs = active_orgs(nodes_path)
    if ids is not None:
        wanted = list(ids)
        present = set(orgs["id"])
        missing = [i for i in wanted if i not in present]
        orgs = orgs[orgs["id"].isin(wanted)].reset_index(drop=True)
        print(f"ids={len(wanted)} active_in_cohort={len(orgs)} "
              f"not_active_orgs={','.join(missing) or '-'}")
    done = _done_ids(out)
    todo = orgs[~orgs["id"].isin(done)]
    if limit:
        todo = todo.head(limit)
    print(f"active={len(orgs)} done={len(done)} this_run={len(todo)}")

    new_file = not os.path.exists(out)
    gate_remaining = SCHEMA_GATE_N
    with open(out, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        if new_file:
            w.writeheader()
        for k, (_, o) in enumerate(todo.iterrows(), 1):
            try:
                r = client.resolve(queries.get(o["id"]) or o["name"])
                if gate_remaining > 0:
                    ok, why = _schema_check(r)
                    if not ok:
                        fh.flush()
                        # SystemExit bypasses the per-row `except Exception`
                        # below, so a shape drift is a hard stop, not an error row.
                        sys.exit(f"GLEIF schema gate failed on {o['id']}: {why}")
                    gate_remaining -= 1
                row = {"org_id": o["id"], "org_name": o["name"], "status": r.status,
                       "lei": r.lei, "jurisdiction": r.jurisdiction,
                       "legalForm": r.legal_form, "hq_address": r.hq_address,
                       "category": r.category, "matched_name": r.matched_name,
                       "confidence": r.confidence, "basis": r.basis,
                       "reject_reasons": "|".join(r.reject_reasons),
                       "candidate_leis": "|".join(r.candidate_leis)}
            except Exception as e:  # network/parse failure: log, keep going, resumable
                row = {c: "" for c in COLS}
                row.update({"org_id": o["id"], "org_name": o["name"],
                            "status": "error", "reject_reasons": str(e)[:200]})
            w.writerow(row)
            fh.flush()
            if k % 25 == 0:
                print(f"  {k}/{len(todo)} ({o['id']})")
    df = pd.read_csv(out, dtype=str, encoding="utf-8").fillna("")
    print("status mix:", dict(df["status"].value_counts()))
    print(f"wrote {out} (review before apply; nothing canonical changed)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--ids", help="cohort: 'O1,O2' or '@file' (ids per line, or a "
                                  "CSV with canon_id/org_id/id + optional gleif_query)")
    ap.add_argument("--out", help="diff path (also the resumable done-set scope); "
                                  "default: the module checkpoint")
    a = ap.parse_args()
    cohort, cohort_queries = parse_ids(a.ids)
    kwargs = {"ids": cohort if a.ids else None, "out": a.out,
              "queries": cohort_queries}
    if a.dry_run:
        run(_DryClient(), limit=a.limit or 20, **kwargs)
    else:
        from wt.sources.gleif.gleif_client import GleifClient
        run(GleifClient(), limit=a.limit, **kwargs)
