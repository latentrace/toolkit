"""T1-B leg A1 run driver: fetch company_tickers.json, gate, join, stage diff.

Runs from the maintainer's terminal (sandbox egress to sec.gov is proxy-blocked —
kickoff amendment 2026-06-11):

    py -3.13 -m wt.sources.edgar.run_t1b_a1

Reads LT_SEC_UA from the environment or .env (never the command
line). --offline reuses an existing work/company_tickers.json (lets the
sandbox re-run gate+join on the same bytes for verification).

Writes (all UTF-8, all under work/ — nothing canonical):
  work/company_tickers.json   the fetched dataset of record
  work/t1b_a1_diff.csv        the staged diff for review
  work/t1b_a1_runlog.txt      sha256, fetched-at, gate result, counts

Cohort = schema Organization, status != redirect (state.py's "active orgs"
sense — includes inactive/defunct: identity fields are wanted on those too),
with no CIK: token in registrationNumber. STOPS after staging; apply is a
separate, reviewed step per the kickoff batch plan.

Cohort flags: `--ids` ('O1,O2' or '@file': ids
per line, or a CSV with canon_id/org_id/id and an optional edgar_query column)
takes the cohort from a worklist instead of the registrationNumber rule (which
cannot see a CIK held in cikCode), and `--out` is the diff path (its runlog sits
beside it) so a cohort run never writes the default work/ paths. Without the
flags nothing changes. `--form-tolerant` is a QUERY-layer second pass on the
zeros only: an index title that differs from the query by nothing but a legal
form token is handed to the same exact resolver; several such titles are an
`ambiguous` HOLD, never a pick; the title tried is recorded per row.
"""
import argparse
import csv
import datetime
import hashlib
import json
import os
import sys
from pathlib import Path

import pandas as pd

from wt.paths import NODES, ROOT, WORK
from wt.sources.edgar.t1b_bulk_resolver import (build_index, norm,
                                                resolve_cohort, validate_schema)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
TRAP_TOKENS = ("CAP CORP", "BDC", "INVESTMENT CORP", "TRUST", "FUND",
               "PARTNERS", " GP", "HOLDINGS")  # parent/sub-trap eyeball list
DIFF_COLS = ["org_id", "name", "status", "cik", "basis", "source_id"]
COHORT_COLS = DIFF_COLS + ["query", "retry_title"]
_ID_COLUMNS = ("canon_id", "org_id", "id")
_QUERY_COLUMNS = ("edgar_query", "query")
# Legal-form tokens only. "holding"/"holdings"/"partners"/"trust" are core tokens:
# a firm's Holding Corp is a distinct registrant from the firm, and the resolver's parent/sub trap must keep seeing that.
FORM_TOKENS = {"inc", "incorporated", "corp", "corporation", "co", "company",
               "ltd", "limited", "plc", "llc", "lp"}


def parse_ids(spec):
    """Cohort spec -> (ids, queries); a `;` or `|` inside a query is a worklist
    build failure and raises (it would reach the index as one string)."""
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


def cohort_from_ids(nodes_path, ids, queries):
    """(cohort [(id, query-or-canon-name)], missing ids). Organization rows that
    are not redirects, in the order given; a Person or unknown id is reported."""
    nodes = pd.read_csv(nodes_path, dtype=str).fillna("")
    org = nodes[(nodes["schema"] == "Organization")
                & (nodes["status"].str.lower() != "redirect")]
    names = dict(zip(org["id"], org["name"]))
    cohort, missing = [], []
    for i in ids:
        if i in names:
            cohort.append((i, (queries or {}).get(i) or names[i]))
        else:
            missing.append(i)
    return cohort, missing


def _strip_forms(n):
    return tuple(t for t in n.split() if t not in FORM_TOKENS)


def form_variants(query, idx):
    """Index titles whose core tokens equal the query's (legal-form tokens set
    aside), the exact normalized query excluded; sorted, for the resolver."""
    qn = norm(query)
    core = _strip_forms(qn)
    if not core:
        return []
    return sorted(t for t in idx if t != qn and _strip_forms(t) == core)


def resolve_ids(data, nodes_path, ids, queries, form_tolerant=False):
    """Cohort rows for the given ids: the exact resolver first; with
    form_tolerant, the zeros get one query-layer retry on the equal-core
    titles (one title -> the resolver's verdict on it; several -> ambiguous)."""
    idx = build_index(data)
    cohort, missing = cohort_from_ids(nodes_path, ids, queries)
    if missing:
        print("ids not active organizations (skipped): %s" % ",".join(missing))
    rows = resolve_cohort(cohort, idx, source_id="")
    for row in rows:
        row["query"] = dict(cohort).get(row["org_id"], row["name"])
        row["retry_title"] = ""
        if not form_tolerant or row["status"] != "no_match":
            continue
        variants = form_variants(row["query"], idx)
        if not variants:
            continue
        if len(variants) == 1:
            second = resolve_cohort([(row["org_id"], variants[0])], idx, source_id="")[0]
            row.update({"status": second["status"], "cik": second["cik"],
                        "basis": "form-tolerant retry on %r: %s" % (variants[0], second["basis"]),
                        "retry_title": variants[0]})
        else:
            ciks = sorted({c for t in variants for c in idx[t]}, key=int)
            row.update({"status": "ambiguous", "cik": ";".join(ciks),
                        "basis": "form-tolerant: %d equal-core titles, held" % len(variants),
                        "retry_title": ";".join(variants)})
    return rows


def load_index(offline, bulk_path=None):
    """(data, log_lines). Offline reuses the bulk file; otherwise one fetch
    under the user-agent, written as the dataset of record. A schema-gate
    failure is a STOP (SystemExit) after the runlog lines are returned."""
    bulk_path = Path(bulk_path) if bulk_path else WORK / "company_tickers.json"
    log_lines = []
    if offline and bulk_path.exists():
        raw = bulk_path.read_bytes()
        log_lines.append("mode: offline (reused existing bulk file)")
    else:
        import requests
        r = requests.get(TICKERS_URL, headers={"User-Agent": _ua()}, timeout=60)
        r.raise_for_status()
        raw = r.content
        bulk_path.write_bytes(raw)
        log_lines.append("mode: live fetch")
    sha = hashlib.sha256(raw).hexdigest()
    fetched = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    data = json.loads(raw.decode("utf-8"))
    ok, msg = validate_schema(data)
    log_lines += [f"sha256: {sha}", f"fetched: {fetched}", f"schema gate: {ok} | {msg}"]
    if not ok:
        (WORK / "t1b_a1_runlog.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        sys.exit(f"SCHEMA GATE FAILED — stop and re-plan (kickoff §3): {msg}")
    return data, log_lines


def stage(rows, log_lines, out=None):
    """Write the diff and its runlog. Default: the module's work/ paths; with
    `out`, the diff at that path and the runlog beside it. Returns both paths."""
    if out:
        diff_path = Path(out)
        runlog_path = diff_path.with_suffix(".runlog.txt")
    else:
        diff_path = WORK / "t1b_a1_diff.csv"
        runlog_path = WORK / "t1b_a1_runlog.txt"
    cols = COHORT_COLS if rows and "query" in rows[0] else DIFF_COLS
    diff_path.parent.mkdir(parents=True, exist_ok=True)
    with open(diff_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    log_lines = list(log_lines) + [f"diff counts: {counts}"]
    runlog_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    return diff_path, runlog_path


def _ua():
    ua = os.environ.get("LT_SEC_UA")
    if not ua:
        env = ROOT / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.startswith("LT_SEC_UA="):
                    ua = line.split("=", 1)[1].strip().strip('"')
    if not ua or "@" not in ua:
        sys.exit("Set LT_SEC_UA in env or .env ('Name (email)') — SEC 403s without it.")
    return ua


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true",
                    help="reuse existing work/company_tickers.json; no fetch")
    ap.add_argument("--ids", help="cohort: 'O1,O2' or '@file' (ids per line, or a CSV "
                                  "with canon_id/org_id/id + optional edgar_query)")
    ap.add_argument("--out", help="diff path (runlog beside it); default: the work/ paths")
    ap.add_argument("--form-tolerant", action="store_true",
                    help="second pass on the zeros over equal-core titles (query layer)")
    args = ap.parse_args(argv)

    data, log_lines = load_index(args.offline)

    if args.ids:
        ids, queries = parse_ids(args.ids)
        diff = resolve_ids(data, NODES, ids, queries, form_tolerant=args.form_tolerant)
        log_lines.append(f"cohort (ids from worklist): {len(ids)}; form-tolerant: {args.form_tolerant}")
        retried = sum(1 for r in diff if r.get("retry_title"))
        log_lines.append(f"form-tolerant retries taken: {retried}")
    else:
        nodes = pd.read_csv(NODES, dtype=str)
        org = nodes[(nodes["schema"] == "Organization")
                    & (nodes["status"].fillna("").str.lower() != "redirect")]
        reg = org["registrationNumber"].fillna("")
        cohort_df = org[~reg.str.contains("CIK:", na=False)]
        cohort = list(zip(cohort_df["id"], cohort_df["name"].fillna("")))
        log_lines.append(f"cohort (active orgs without CIK): {len(cohort)}")
        diff = resolve_cohort(cohort, build_index(data), source_id="")

    out = pd.DataFrame(diff)
    matched = out[out["status"] == "matched"]
    flagged = matched[matched["name"].str.upper().str.contains("|".join(TRAP_TOKENS), na=False)]
    log_lines.append(f"matched rows hitting parent/sub-trap tokens (REVIEW THESE): {len(flagged)}")

    diff_path, runlog_path = stage(diff, log_lines, out=args.out)
    print(runlog_path.read_text(encoding="utf-8"))
    print("--- trap-token matched rows ---")
    print(flagged.to_string(index=False) if len(flagged) else "(none)")
    print(f"\nStaged: {diff_path} — review before ANY apply (kickoff §6).")


if __name__ == "__main__":
    main()
