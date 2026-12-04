"""The account that outgrows its appropriation: a ratio over every account in an SF133 cycle
(the pattern library's measurement block, docs/Investigation_Records_Map.md).

The shape: a budget account whose resources run far beyond what Congress gave it, fed by
reimbursements, gifts or offsetting collections. This module ranks every account in a set of SF133
workbooks by collections over appropriation, so such an account surfaces on its own.

    python3 -m wt.sources.omb.sf133_ratio --extract <extract.csv> [<extract.csv> ...] \
        --out work/sf133_ratio/<job> [--xlsx <volume.xlsx> ...] [--min-ratio 2.0] \
        [--min-collections 1000000] [--k 50] [--expect <agency-account> ...] [--expect-top 10]

Lines (SF133 numbering): appropriation is the discretionary and mandatory appropriation totals (1160,
1260; the detail lines 1100 and 1200 when a volume carries no total); collections are the spending
authority from offsetting collections totals (1750, 1850; the detail lines 1700, 1701, 1740 and 1800,
1801, 1840 when no total), split into cash collected (1700, 1800) and anticipated (1740, 1840); total
budgetary resources is 1910 (1900, 2500 as fallbacks) and obligations 2190. Each account's figures
are read at its latest month with any value and summed over its periods of availability, so a
collection that moved from the discretionary line to the mandatory line mid-year is counted once.

Every output row is a LEAD. The kill check, from the library: a revolving or working-capital fund
built to run on collections, or a supplemental the account was opened for. ``symbol_group`` (the
Treasury fund group by symbol range) and ``name_flag`` (a title that says revolving, working capital,
trust, franchise or reimbursable) carry that check onto the row; they never remove a row. An account
with no appropriation at all goes to its own table, ranked by collections. ``--expect`` plants a known
answer (an account that must sit in the top ``--expect-top`` rows); a miss voids the run (exit 2,
PROBE-MISS in the digest), because a zero on a cheap sweep is never a result. Stdlib only.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import OrderedDict, defaultdict
from pathlib import Path

from wt.sources.omb import sf133

LINES = OrderedDict([
    ("appropriation", ["1160", "1260", "1100", "1200"]),
    ("collections_total", ["1750", "1850", "1700", "1701", "1740", "1800", "1801", "1840"]),
    ("collected", ["1700", "1800"]),
    ("anticipated", ["1740", "1840"]),
    ("budgetary_resources", ["1910", "1900", "2500"]),
    ("obligations", ["2190"]),
])
# Within each measure, the first group whose lines exist in the account is used: totals before details.
LINE_TIERS = {
    "appropriation": [["1160", "1260"], ["1100", "1200"]],
    "collections_total": [["1750", "1850"], ["1700", "1701", "1740", "1800", "1801", "1840"]],
    "collected": [["1700", "1800"]],
    "anticipated": [["1740", "1840"]],
    "budgetary_resources": [["1910"], ["1900"], ["2500"]],
    "obligations": [["2190"]],
}
NAME_FLAG = re.compile(r"revolving|working capital|trust fund|franchise|reimbursable", re.I)

COLUMNS = ["rank", "account", "title", "symbol_group", "name_flag", "n_tafs", "month", "appropriation",
           "collections_total", "collected", "anticipated", "ratio", "ratio_collected",
           "budgetary_resources", "obligations", "workbooks", "why", "query_json"]
NO_APPROP_COLUMNS = ["rank", "account", "title", "symbol_group", "name_flag", "n_tafs", "month",
                     "collections_total", "collected", "anticipated", "budgetary_resources", "obligations",
                     "workbooks", "why", "query_json"]


def _num(v):
    try:
        return float(str(v).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _month_cols(rows):
    return [c for c in (rows[0].keys() if rows else []) if c in sf133.MONTH_COLUMNS]


def accounts(rows):
    """One record per account (Treasury agency-account, from the TAFS label), summed over its periods
    of availability at the account's latest month with any value."""
    cols = _month_cols(rows)
    groups = defaultdict(list)
    for r in rows:
        p = sf133.parse_tafs(r.get("tafs", ""))
        if not p:
            continue
        agency, acct, period, title = p
        groups["%s-%s" % (agency, acct)].append((r, period, title))
    out = {}
    for key, items in groups.items():
        # the latest month with any non-zero value on any line of the account
        last = -1
        for r, _, _ in items:
            for i, c in enumerate(cols):
                if _num(r.get(c)) and i > last:
                    last = i
        month = cols[last] if last >= 0 else (cols[-1] if cols else "")
        by_line = defaultdict(float)
        present = set()
        for r, _, _ in items:
            ln = str(r.get("line_no", "")).strip()
            v = _num(r.get(month)) if month else 0.0
            by_line[ln] += v
            if ln in sum(LINES.values(), []) and any(_num(r.get(c)) for c in cols):
                present.add(ln)
        measures = {}
        for name, tiers in LINE_TIERS.items():
            val = 0.0
            for tier in tiers:
                if any(ln in present for ln in tier):
                    val = sum(by_line.get(ln, 0.0) for ln in tier)
                    break
            measures[name] = val
        title = items[0][2]
        out[key] = {
            "account": key, "title": title, "symbol_group": sf133.fund_group(key[-4:]),
            "name_flag": "yes" if NAME_FLAG.search(title) else "no",
            "n_tafs": len({p for _, p, _ in items}), "month": month,
            "workbooks": "; ".join(sorted({(r.get("workbook") or "").strip() for r, _, _ in items if r.get("workbook")})),
            **{k: round(v, 2) for k, v in measures.items()},
        }
    return out


def _fmt(v):
    return str(int(v)) if float(v) == int(v) else "%.2f" % v


def _query(**params):
    return json.dumps({"hunt": "appropriation_ratio", "lines": {k: v for k, v in LINES.items()}, **params},
                      sort_keys=True)


def ratio_hunt(rows, min_ratio=2.0, min_collections=1_000_000.0, k=50):
    """(leads, no_appropriation): accounts ranked by collections over appropriation, and the accounts
    with no appropriation at all ranked by collections. Both floors apply to the leads; the second
    table applies the collections floor only."""
    accts = accounts(rows)
    q = _query(min_ratio=min_ratio, min_collections=min_collections, k=k)
    leads, no_approp = [], []
    for a in accts.values():
        coll, approp = a["collections_total"], a["appropriation"]
        if coll < min_collections:
            continue
        flags = []
        if a["symbol_group"] != "general":
            flags.append("a %s fund by symbol" % a["symbol_group"])
        if a["name_flag"] == "yes":
            flags.append("the title says so")
        if approp <= 0:
            why = "no appropriation on the books; %s in collections%s" % (
                _fmt(coll), (" (" + ", ".join(flags) + ")") if flags else "")
            no_approp.append({**a, "why": why, "query_json": q})
            continue
        ratio = coll / approp
        if ratio < min_ratio:
            continue
        rc = a["collected"] / approp
        why = "collections at %.1f times the appropriation" % ratio
        if a["collected"] <= 0 < a["anticipated"]:
            why += "; anticipated only, nothing collected yet"
        elif a["anticipated"] > a["collected"]:
            why += "; more anticipated than collected"
        if flags:
            why += " (" + ", ".join(flags) + ")"
        leads.append({**a, "ratio": round(ratio, 2), "ratio_collected": round(rc, 2), "why": why, "query_json": q})
    leads.sort(key=lambda r: (-r["ratio"], -r["collections_total"], r["account"]))
    no_approp.sort(key=lambda r: (-r["collections_total"], r["account"]))
    leads, no_approp = leads[:k], no_approp[:k]
    for i, r in enumerate(leads, 1):
        r["rank"] = i
    for i, r in enumerate(no_approp, 1):
        r["rank"] = i
    return [_strs(r, COLUMNS) for r in leads], [_strs(r, NO_APPROP_COLUMNS) for r in no_approp]


def _strs(r, cols):
    out = {}
    for c in cols:
        v = r.get(c, "")
        out[c] = _fmt(v) if isinstance(v, float) else str(v)
    return out


def _write(path, rows, cols):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def run(rows, out, min_ratio=2.0, min_collections=1_000_000.0, k=50, expect=None, expect_top=10):
    """Write ratio.csv, no_appropriation.csv, RUN_DIGEST.md and MANIFEST.sha256 under ``out``.
    Returns (leads, no_approp, misses): misses are the planted accounts not in the top rows."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    leads, no_approp = ratio_hunt(rows, min_ratio=min_ratio, min_collections=min_collections, k=k)
    _write(out / "ratio.csv", leads, COLUMNS)
    _write(out / "no_appropriation.csv", no_approp, NO_APPROP_COLUMNS)
    top = [r["account"] for r in leads[:expect_top]]
    misses = [a for a in (expect or []) if a not in top]
    n_acc = len(accounts(rows))
    lines = ["# SF133 appropriation-ratio hunt",
             "",
             "Every row is a LEAD: an account to read with its kill check (the pattern library, "
             "docs/Investigation_Records_Map.md, the account that outgrows its appropriation) before anything "
             "is written down: a revolving or working-capital fund is built to run on collections, and a "
             "supplemental can open an account for one purpose. The apportionment's funds-provided-by field "
             "is the first record on each lead; the SF133 line is the figure's citation.",
             "",
             "- accounts read: %d; leads at ratio >= %s and collections >= %s: %d; accounts with no "
             "appropriation and collections >= %s: %d" % (n_acc, _fmt(min_ratio), _fmt(min_collections),
                                                         len(leads), _fmt(min_collections), len(no_approp)),
             "- symbol groups among the leads: %s" % (", ".join(
                 "%s %d" % (g, sum(1 for r in leads if r["symbol_group"] == g))
                 for g in ("general", "revolving", "special", "deposit", "trust", "other")
                 if any(r["symbol_group"] == g for r in leads)) or "none"),
             "- no-appropriation table by group: %s" % (", ".join(
                 "%s %d" % (g, sum(1 for r in no_approp if r["symbol_group"] == g))
                 for g in ("general", "revolving", "special", "deposit", "trust", "other")
                 if any(r["symbol_group"] == g for r in no_approp)) or "none"),
             ""]
    if leads:
        lines += ["| rank | account | title | ratio | collected | appropriation | group | why |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in leads[:15]:
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
                r["rank"], r["account"], r["title"][:48], r["ratio"], r["collected"], r["appropriation"],
                r["symbol_group"], r["why"].replace("|", "/")))
        lines.append("")
    for a in (expect or []):
        lines.append("- known answer %s: %s" % (a, "HIT" if a in top else "PROBE-MISS; the run is VOID"))
    if expect:
        lines.append("")
    (out / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    man = []
    for p in sorted(out.iterdir()):
        if p.name != "MANIFEST.sha256" and p.is_file():
            man.append("%s  %s" % (hashlib.sha256(p.read_bytes()).hexdigest(), p.name))
    (out / "MANIFEST.sha256").write_text("\n".join(man) + "\n", encoding="utf-8", newline="\n")
    return leads, no_approp, misses


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--extract", nargs="*", default=[], help="flat SF133 extract CSVs")
    ap.add_argument("--xlsx", nargs="*", default=[], help="SF133 workbooks to extract first (needs openpyxl)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-ratio", type=float, default=2.0)
    ap.add_argument("--min-collections", type=float, default=1_000_000.0)
    ap.add_argument("--k", type=int, default=50)
    ap.add_argument("--expect", action="append", default=[], metavar="ACCOUNT",
                    help="a planted known answer (agency-account, as 11-0000); a miss voids the run (exit 2)")
    ap.add_argument("--expect-top", type=int, default=10)
    a = ap.parse_args(argv)
    if not a.extract and not a.xlsx:
        ap.error("give --extract and/or --xlsx")
    rows = []
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for x in a.xlsx:
        got = sf133.extract_workbook(x)
        print("EXTRACT %s: %d line rows" % (Path(x).name, len(got)))
        rows.extend(got)
    if a.xlsx:
        sf133.write_extract(out / "extract.csv", rows)
    for e in a.extract:
        rows.extend(sf133.read_extract(e))
    leads, no_approp, misses = run(rows, out, min_ratio=a.min_ratio, min_collections=a.min_collections,
                                   k=a.k, expect=a.expect, expect_top=a.expect_top)
    print("accounts: %d  leads: %d  no-appropriation: %d  -> %s" % (len(accounts(rows)), len(leads),
                                                                   len(no_approp), out))
    for r in leads[:10]:
        print("  %2s  %-9s %-44s ratio %8s  %s" % (r["rank"], r["account"], r["title"][:44], r["ratio"],
                                                   r["symbol_group"]))
    for m in misses:
        print("PROBE-MISS: %s is not in the top %d; the run is VOID" % (m, a.expect_top))
    return 2 if misses else 0


if __name__ == "__main__":
    sys.exit(main())
