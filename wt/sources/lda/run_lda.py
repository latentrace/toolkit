"""LDA driver: pull lobbying filings (LD-1, LD-2) and contribution reports (LD-203) by filter and
stage flat rows: one per filing, one per lobbyist on each activity (with the covered position,
the revolving-door field), one per foreign entity or affiliated organization, one per conviction
disclosure (the red-flag field), and one per contribution item. Lead-emit-only: NO canon write, NO match against canon, NO mint. Operator
guide: docs/sources/SENATE-LDA_README.md.

Modes:
  --probe                          egress + key + known-answer probe (one call); no staging.
  --filings  --f key=value ...     filings matching the filters (--max-pages, default 40).
  --contributions --f key=value .. LD-203 reports matching the filters.
  --fetch-only                     with any mode: persist the raw cache (index + sha256 manifest).
  --from-raw <dir>                 replay from a raw cache (no egress, no key).
  --resolve-demo                   replay the frozen fixture cache into work/lda/resolve_demo.

Filters are checked against the list the API honours (lda_client); an unknown one is refused
before any request, because the API answers it with the unfiltered set. A result count above
what was staged is reported as TRUNCATED. Exit codes: 2 SchemaMismatch, a probe MISS or a bad
filter, 3 EGRESS-STOP, 4 KEY-STOP (HTTP 401).
"""
import argparse
import csv
import hashlib
import json
import pathlib
import re
import sys
from collections import Counter

from wt import paths
from wt.sources._base.rawcache import (EgressBlocked, KeyRejected, SchemaMismatch, cache_fetch,
                                       write_raw_cache)
from wt.sources._base.searchlog import SearchLog, stop_of
from wt.sources.lda import lda_parse as lp
from wt.sources.lda.lda_client import PROBE_REGISTRANT_ID, LdaClient

OUTDIR = paths.WORK / "lda"
FIXTURE_RAW = paths.ROOT / "tests" / "fixtures" / "lda" / "raw"
SOURCE = "lda"


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return s[:60] or "job"


def _write_csv(path, rows, cols):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})


def _manifest(outdir):
    manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(outdir.glob("*.csv"))}
    (outdir / "stage_manifest.sha256.json").write_text(
        json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8", newline="\n")


def parse_filters(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise ValueError("filter %r is not key=value" % it)
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def stage_filings(client, filters, outdir, page_size=25, max_pages=40, log=None):
    pages = client.filings(filters, page_size=page_size, max_pages=max_pages)
    filings, acts, foreign = lp.flatten_filings(pages)
    convictions = lp.conviction_rows(pages)
    total, seen = lp.count(pages), lp.rows_seen(pages)
    if log is not None:
        stop = stop_of(pages)
        log.record(SOURCE, "filings %s" % json.dumps(filters, sort_keys=True), verdict="ok" if stop else None,
                   n_results=seen, n_total=total,
                   note="rows %d, distinct filings %d, conviction disclosures %d%s%s" % (
                       seen, len(filings), len(convictions), "; TRUNCATED" if total and seen < total else "",
                       "; " + stop if stop else ""))
    _write_csv(outdir / "filings.csv", filings, lp.FILING_COLUMNS)
    _write_csv(outdir / "activities.csv", acts, lp.ACTIVITY_COLUMNS)
    _write_csv(outdir / "foreign_and_affiliated.csv", foreign, lp.FOREIGN_COLUMNS)
    # always written, header-only when none: "none disclosed" and "not pulled" must read differently
    _write_csv(outdir / "convictions.csv", convictions, lp.CONVICTION_COLUMNS)
    return filings, acts, foreign, total, seen


def stage_contributions(client, filters, outdir, page_size=25, max_pages=40, log=None):
    pages = client.contributions(filters, page_size=page_size, max_pages=max_pages)
    rows = lp.flatten_contributions(pages)
    total, seen = lp.count(pages), lp.rows_seen(pages)
    reports = len({r["filing_uuid"] for r in rows})
    if log is not None:
        stop = stop_of(pages)
        log.record(SOURCE, "contributions %s" % json.dumps(filters, sort_keys=True), verdict="ok" if stop else None,
                   n_results=seen, n_total=total,
                   note="rows %d, distinct reports %d%s%s" % (seen, reports,
                                                              "; TRUNCATED" if total and seen < total else "",
                                                              "; " + stop if stop else ""))
    _write_csv(outdir / "contribution_items.csv", rows, lp.CONTRIBUTION_COLUMNS)
    return rows, total, reports, seen


def _digest(outdir, lines):
    lines = lines + ["", "LDA filings are Tier A at the Senate Office of Public Records. A client "
                     "or registrant name here is not matched to canon; the Senate ids are the "
                     "join keys, and a first stamp on a canon node is an entity-resolution call."]
    (outdir / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="LDA driver (lead-emit-only).")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--filings", action="store_true")
    ap.add_argument("--contributions", action="store_true")
    ap.add_argument("--f", action="append", metavar="KEY=VALUE", help="a filter; repeatable")
    ap.add_argument("--page-size", type=int, default=25)
    ap.add_argument("--max-pages", type=int, default=40)
    ap.add_argument("--job", default=None)
    ap.add_argument("--fetch-only", action="store_true")
    ap.add_argument("--from-raw", metavar="DIR")
    ap.add_argument("--resolve-demo", action="store_true")
    ap.add_argument("--outdir", default=str(OUTDIR))
    args = ap.parse_args(argv)
    root = pathlib.Path(args.outdir)

    if args.resolve_demo or args.from_raw:
        client = LdaClient(use_env=False, fetch=cache_fetch(FIXTURE_RAW if args.resolve_demo
                                                             else args.from_raw),
                           min_interval=0, sleep=lambda s: None)
    else:
        client = LdaClient()

    if args.resolve_demo:
        out = root / "resolve_demo"
        log = SearchLog(out / "search_log.csv")
        try:
            filings, acts, foreign, total, _ = stage_filings(client, {"client_name": "Skerrowmere"}, out,
                                                             page_size=3, max_pages=2, log=log)
            items, ctotal, reports, _ = stage_contributions(
                client, {"filing_year": "2025", "contribution_payee": "Pennant Hollow Fund"},
                out, log=log)
        except SchemaMismatch as e:
            print("SCHEMA-MISMATCH STOP:", e)
            return 2
        _manifest(out)
        _digest(out, ["# LDA resolve-demo (frozen fixture cache; PARTIAL, not a live run)", "",
                      "filings %d of %s; activity rows %d; foreign or affiliated %d" % (
                          len(filings), total, len(acts), len(foreign)),
                      "contribution reports %d of %s; items %d" % (reports, ctotal, len(items))])
        print("resolve-demo staged PARTIAL to %s: %d filings, %d contribution items"
              % (out, len(filings), len(items)))
        return 0

    out = None
    try:
        filters = parse_filters(args.f)
        if args.probe:
            hit, name = client.probe()
            print("probe: registrant %d -> %s (%r); key %s"
                  % (PROBE_REGISTRANT_ID, "HIT" if hit else "MISS", name,
                     "set" if client.api_key else "unset (keyless pacing)"))
            return 0 if hit else 2
        if args.filings or args.contributions:
            if not filters:
                ap.error("give at least one --f key=value filter")
            kind = "filings" if args.filings else "contributions"
            out = root / (args.job or "%s_%s" % (kind, slug("_".join("%s_%s" % kv for kv in sorted(filters.items())))))
            log = SearchLog(out / "search_log.csv")
            if args.filings:
                filings, acts, foreign, total, seen = stage_filings(client, filters, out,
                                                                    args.page_size, args.max_pages, log)
                years = Counter(r["filing_year"] for r in filings)
                covered = sum(1 for a in acts if a["covered_position"])
                trunc = " (TRUNCATED at --max-pages)" if total and seen < total else ""
                _digest(out, ["# LDA filings", "", "filters: %s" % json.dumps(filters, sort_keys=True),
                              "result rows %d of the API's count %s%s; distinct filings %d" % (
                                  seen, total, trunc, len(filings)),
                              "activity-lobbyist rows %d, %d with a covered position" % (len(acts), covered),
                              "foreign entities and affiliated organizations: %d" % len(foreign),
                              "by year: %s" % json.dumps(dict(sorted(years.items())))])
                print("staged %d distinct filings from %d of %s result rows%s (%d activity rows, %d "
                      "covered positions, %d foreign or affiliated) to %s"
                      % (len(filings), seen, total, trunc, len(acts), covered, len(foreign), out))
            else:
                items, total, reports, seen = stage_contributions(client, filters, out, args.page_size,
                                                                  args.max_pages, log)
                trunc = " (TRUNCATED at --max-pages)" if total and seen < total else ""
                _digest(out, ["# LDA contribution reports (LD-203)", "",
                              "filters: %s" % json.dumps(filters, sort_keys=True),
                              "result rows %d of the API's count %s%s; distinct reports %d; item rows %d"
                              % (seen, total, trunc, reports, len(items))])
                print("staged %d reports from %d of %s result rows%s (%d item rows) to %s"
                      % (reports, seen, total, trunc, len(items), out))
            _manifest(out)
        else:
            ap.error("one of --probe, --filings, --contributions, --resolve-demo")
        if args.fetch_only and not args.from_raw and out is not None:
            index, _ = write_raw_cache(client.raw, out / "raw")
            print("raw cache: %d requests under %s" % (len(index), out / "raw"))
    except ValueError as e:
        print("FILTER-STOP:", e)
        return 2
    except KeyRejected as e:
        print("KEY-STOP:", e)
        print("lda.gov refused the key read as %s." % client.key_env_name)
        return 4
    except EgressBlocked as e:
        print("EGRESS-STOP:", e)
        print("lda.gov is not reachable from this lane. Report the blocked host; do not route "
              "around it. Run on a local machine with --fetch-only, then --from-raw here.")
        return 3
    except SchemaMismatch as e:
        print("SCHEMA-MISMATCH STOP:", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
