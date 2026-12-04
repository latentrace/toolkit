"""USASpending driver — DoW/DoD award history for the graph's contractor orgs.

Run in the network-enabled terminal lane (needs api.usaspending.gov egress):
    python run_usa.py --validate      # confirm endpoints + that a known UEI resolves
    python run_usa.py --dry-run        # offline wiring proof (no network)
    python run_usa.py --limit 10       # pilot slice
    python run_usa.py                  # all contractor orgs, resumable

Outputs (audit logs; NOT canonical):
    usaspending_extract.csv  per org: uei, DoW obligation total, award count, FY
                             range, top award -> the Wall St -> DoW dollar picture
    usa_nodes_diff.csv       matched orgs -> UEI fill (for apply_usa, behind gate)

No edges. recipient->DoW-agency edges are adjudicated in chat (and the DoW agency
node is itself a dedup target).
Resumable: each org is appended immediately; a re-run skips orgs already in the extract.

Cohort flags (2026-09-08): `--ids` ('O1,O2' or '@file': ids per
line, or a CSV with canon_id/org_id/id and an optional usa_query column) takes the
cohort from a worklist regardless of classification and reads the UEI canon holds
in `uniqueEntityId` as well as the `UEI:` token; `--out` is the extract path, the
done-set scope, and the home of the nodes diff beside it. Cohort mode writes the
DoD-only total BESIDE an all-agency total through the additive `awards` method
(`--max-pages` caps every query; a capped total is a floor and says so), and a
grants total for the ids named by `--grants-for`. An `ambiguous` recipient still
gets name-text totals, flagged as an identity HOLD. Without the flags nothing
changes.
"""
from wt import paths
import argparse
import csv
import os
import re
from pathlib import Path
import pandas as pd
from wt.sources.usa.usa_resolver import match_recipient
from wt.sources.usa.usa_parse import aggregate_awards

OUT = str(paths.WORK / "usaspending_extract.csv")
EXTRACT_COLS = ["org_id", "org_name", "status", "uei", "recipient_name",
                "dod_obligation_total", "award_count", "fy_range", "top_piid",
                "top_amount", "parent_uei", "reject_reasons"]
COHORT_COLS = EXTRACT_COLS + ["query", "basis", "candidate_ueis", "all_agency_total",
                              "all_agency_count", "all_agency_fy_range",
                              "all_agency_top_piid", "all_agency_top_amount",
                              "all_agency_agencies", "grants_total", "grants_count",
                              "grants_fy_range", "capped"]
NODE_COLS = ["org_id", "status", "uei", "dod_obligations", "award_count", "fy_range"]
_ID_COLUMNS = ("canon_id", "org_id", "id")
_QUERY_COLUMNS = ("usa_query", "query")


def parse_ids(spec):
    """Cohort spec -> (ids, queries): 'O1,O2' or '@path' (ids per line, or a CSV
    with an id column and an optional usa_query column; a delimiter inside a
    query is a worklist build failure and raises)."""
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


def cohort_by_ids(nodes_path, ids):
    """Organization rows (not redirects) for the given ids, in order, with the
    uniqueEntityId column the UEI path reads; a Person or unknown id is reported."""
    n = pd.read_csv(nodes_path, dtype=str).fillna("")
    o = n[(n["schema"] == "Organization") & (n["status"] != "redirect")]
    if "uniqueEntityId" not in o.columns:
        o = o.assign(uniqueEntityId="")
    by = {r["id"]: r for _, r in o.iterrows()}
    missing = [i for i in ids if i not in by]
    if missing:
        print("ids not active organizations (skipped): %s" % ",".join(missing))
    cols = ["id", "name", "registrationNumber", "uniqueEntityId"]
    return pd.DataFrame([{c: by[i][c] for c in cols} for i in ids if i in by], columns=cols)


def _fy(agg):
    return f"FY{agg['fy_min']}-FY{agg['fy_max']}" if agg["fy_min"] else ""


def _cohort_totals(client, row, search_name, org_id, grants_for, max_pages):
    """DoD-only beside all-agency (and grants where asked), every query under
    the same page cap; a capped query is named in `capped` and its total is a
    floor."""
    from wt.sources.usa.usa_client import AGENCY_NAMES, GRANT_CODES
    capped = []
    dod = client.awards(search_name, agencies=AGENCY_NAMES, max_pages=max_pages)
    agg = aggregate_awards(dod.rows)
    row.update({"dod_obligation_total": f"{agg['total_obligation']:.2f}",
                "award_count": agg["award_count"], "fy_range": _fy(agg),
                "top_piid": agg["top_piid"], "top_amount": f"{agg['top_amount']:.2f}"})
    if dod.capped:
        capped.append("dod")
    allag = client.awards(search_name, agencies=None, max_pages=max_pages)
    agg_all = aggregate_awards(allag.rows)
    row.update({"all_agency_total": f"{agg_all['total_obligation']:.2f}",
                "all_agency_count": agg_all["award_count"],
                "all_agency_fy_range": _fy(agg_all),
                "all_agency_top_piid": agg_all["top_piid"],
                "all_agency_top_amount": f"{agg_all['top_amount']:.2f}",
                "all_agency_agencies": "|".join(agg_all["agencies"])})
    if allag.capped:
        capped.append("all")
    if org_id in set(grants_for or ()):
        gr = client.awards(search_name, agencies=None, codes=GRANT_CODES,
                           max_pages=max_pages)
        agg_g = aggregate_awards(gr.rows)
        row.update({"grants_total": f"{agg_g['total_obligation']:.2f}",
                    "grants_count": agg_g["award_count"], "grants_fy_range": _fy(agg_g)})
        if gr.capped:
            capped.append("grants")
    row["capped"] = ";".join(capped)
    return agg


class _DryClient:
    def recipients_by_name(self, name): return []
    def dod_awards(self, name): return []


def _our_uei(reg_number):
    m = re.search(r"UEI:([A-Z0-9]+)", reg_number or "", re.I)
    return m.group(1) if m else ""


def _done(path):
    return set(pd.read_csv(path, dtype=str).fillna("")["org_id"]) if os.path.exists(path) else set()


def contractors(nodes_path=str(paths.NODES)):
    n = pd.read_csv(nodes_path, dtype=str).fillna("")
    c = n[(n["schema"] == "Organization") & (n["classification"] == "contractor")
          & (n["status"] != "redirect")]
    return c[["id", "name", "registrationNumber"]].reset_index(drop=True)


def run(client, limit=None, nodes_path=str(paths.NODES), ids=None, out=None,
        queries=None, grants_for=(), max_pages=None):
    cohort = ids is not None
    out = OUT if out is None else str(out)
    queries = queries or {}
    cols = COHORT_COLS if cohort else EXTRACT_COLS
    nodes_diff = (str(Path(out).with_suffix(".nodes_diff.csv")) if cohort
                  else str(paths.WORK / "usa_nodes_diff.csv"))
    orgs = cohort_by_ids(nodes_path, ids) if cohort else contractors(nodes_path)
    done = _done(out)
    todo = orgs[~orgs["id"].isin(done)]
    if limit:
        todo = todo.head(limit)
    print(f"contractors={len(orgs)} done={len(done)} this_run={len(todo)}")

    new_file = not os.path.exists(out)
    node_rows = []
    with open(out, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        if new_file:
            w.writeheader()
        for k, (_, o) in enumerate(todo.iterrows(), 1):
            try:
                name_q = queries.get(o["id"]) or o["name"]
                uei = _our_uei(o["registrationNumber"])
                if cohort and not uei:
                    uei = (o.get("uniqueEntityId") or "").strip()
                cands = client.recipients_by_name(name_q)
                m = match_recipient(name_q, uei, cands)
                row = {c: "" for c in cols}
                row.update({"org_id": o["id"], "org_name": o["name"], "status": m.status,
                            "uei": m.uei, "recipient_name": m.name, "parent_uei": m.parent_uei,
                            "reject_reasons": "|".join(m.reject_reasons)})
                if cohort:
                    row.update({"query": name_q, "basis": m.basis,
                                "candidate_ueis": ";".join(
                                    f"{c.uei}:{c.name}" for c in cands[:10])})
                if m.status == "matched":
                    if cohort:
                        agg = _cohort_totals(client, row, m.name or name_q, o["id"],
                                             grants_for, max_pages)
                        fy = row["fy_range"]
                    else:
                        agg = aggregate_awards(client.dod_awards(m.name or o["name"]))
                        fy = (f"FY{agg['fy_min']}-FY{agg['fy_max']}"
                              if agg["fy_min"] else "")
                        row.update({"dod_obligation_total": f"{agg['total_obligation']:.2f}",
                                    "award_count": agg["award_count"], "fy_range": fy,
                                    "top_piid": agg["top_piid"],
                                    "top_amount": f"{agg['top_amount']:.2f}"})
                    node_rows.append({"org_id": o["id"], "status": "matched", "uei": m.uei,
                                      "dod_obligations": f"${agg['total_obligation']:,.0f}",
                                      "award_count": agg["award_count"], "fy_range": fy})
                else:
                    if cohort and m.status == "ambiguous":
                        _cohort_totals(client, row, name_q, o["id"], grants_for, max_pages)
                        row["basis"] = ("name-text totals on %r; identity HOLD (%s)"
                                        % (name_q, "|".join(m.reject_reasons)))
                    node_rows.append({"org_id": o["id"], "status": m.status, "uei": "",
                                      "dod_obligations": "", "award_count": "",
                                      "fy_range": "|".join(m.reject_reasons)})
            except Exception as e:
                row = {c: "" for c in cols}
                row.update({"org_id": o["id"], "org_name": o["name"], "status": "error",
                            "reject_reasons": str(e)[:200]})
            w.writerow(row); fh.flush()
            if k % 20 == 0:
                print(f"  {k}/{len(todo)} ({o['id']})")

    # rewrite node diff for this run's matches/attempts (append-safe: full rewrite each run)
    nd_new = not os.path.exists(nodes_diff)
    with open(nodes_diff, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=NODE_COLS)
        if nd_new:
            w.writeheader()
        w.writerows(node_rows)

    df = pd.read_csv(out, dtype=str).fillna("")
    print("status mix:", dict(df["status"].value_counts()))
    print(f"wrote {out} + {os.path.basename(nodes_diff)} (no edges minted — adjudicate in chat)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--ids", help="cohort: 'O1,O2' or '@file' (ids per line, or a CSV with "
                                  "canon_id/org_id/id + optional usa_query)")
    ap.add_argument("--out", help="extract path (done-set scope; nodes diff beside it)")
    ap.add_argument("--grants-for", default="", help="comma ids that also get a grants total")
    ap.add_argument("--max-pages", type=int, help="page cap per query (a capped total is a floor)")
    a = ap.parse_args()
    ids, queries = parse_ids(a.ids)
    kwargs = {"ids": ids if a.ids else None, "out": a.out, "queries": queries,
              "grants_for": tuple(x.strip() for x in a.grants_for.split(",") if x.strip()),
              "max_pages": a.max_pages}
    if a.validate:
        from wt.sources.usa.usa_client import BASE, RECIPIENT_SEARCH, SPENDING_BY_AWARD, AGENCY_NAMES
        # print-only by design: exit 2, so nothing keyed on the status reads it as a passed probe
        print("NO REQUEST MADE: --validate prints the endpoints to check by hand; it is not a live probe.\n"
              f"Confirm live:\n  POST {BASE}{RECIPIENT_SEARCH} {{'keyword':'Accenture','award_type':'all'}}"
              f" returns results carrying a UEI\n  POST {BASE}{SPENDING_BY_AWARD} with agency names "
              f"{AGENCY_NAMES} returns DoW/DoD award rows\nIf an agency name changed, edit AGENCY_NAMES in usa_client.py.")
        raise SystemExit(2)
    elif a.dry_run:
        run(_DryClient(), limit=a.limit or 12, **kwargs)
    else:
        from wt.sources.usa.usa_client import UsaClient
        run(UsaClient(), limit=a.limit, **kwargs)
