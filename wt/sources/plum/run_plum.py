"""PLUM driver: pull OPM's political-appointee roster, hold each dated snapshot with hashes, and
diff it against the last one so a seat that changed hands surfaces as a row. Lead-emit-only: NO
canon write, NO match against canon, NO mint. Operator guide: docs/sources/PLUM_README.md.

Modes:
  --probe               egress + shape + known-answer probe (one call); no staging.
  --pull [--historical] the whole roster to work/plum/<date>/positions.csv with a listing, a
                        count check against OPM's rowCount, and roster_diff.csv against the
                        newest earlier snapshot under work/plum/.
  --search "<text>"     OPM's own text filter (names, titles), staged to work/plum/search_<slug>/.
  --fetch-only          with any mode: persist the raw cache (index + sha256 manifest).
  --from-raw <dir>      replay from a raw cache (no egress).
  --resolve-demo        replay the frozen fixture cache into work/plum/resolve_demo.

A roster row is what OPM certified on its certification date, not a finding about the person.
Exit codes: 2 SchemaMismatch, a probe MISS or a COUNT-STOP (fewer records than rowCount),
3 EGRESS-STOP.
"""
import argparse
import csv
import hashlib
import json
import pathlib
import re
import sys
from collections import Counter
from datetime import date

from wt import paths
from wt.monitor import gate
from wt.sources._base.listing import write_listing
from wt.sources._base.rawcache import EgressBlocked, SchemaMismatch, cache_fetch, write_raw_cache
from wt.sources._base.searchlog import SearchLog
from wt.sources.plum import plum_parse as pp
from wt.sources.plum.plum_client import PROBE_TEXT, PlumClient

OUTDIR = paths.WORK / "plum"
# The monitor gate's spec for this source (instance 2).
GATE_SPEC = paths.ROOT / "wt" / "monitor" / "specs" / "plum.json"
FIXTURE_RAW = paths.ROOT / "tests" / "fixtures" / "plum" / "raw"
SOURCE = "plum"
DATED = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return s[:48] or "job"


def _write_csv(path, rows, cols):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})


def _read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def prior_snapshot(root, today):
    """The newest dated snapshot directory under root older than today, or None."""
    dirs = sorted(d for d in pathlib.Path(root).glob("*") if d.is_dir() and DATED.match(d.name)
                  and d.name < today and (d / "positions.csv").exists())
    return dirs[-1] if dirs else None


def stage_pull(client, outdir, today, root, historical=False, size=500, log=None):
    """Pull, flatten, hold, count-check and diff. Returns (rows, row_count, diff, prior_dir)."""
    pages = client.all_pages(size=size, historical=historical)
    rows = pp.flatten(pages)
    total = pp.row_count(pages)
    if log is not None:
        log.record(SOURCE, "filter-records all%s" % (" historical" if historical else ""),
                   n_results=total or 0, note="records staged %d over %d pages" % (len(rows), len(pages)))
    path = outdir / "positions.csv"
    _write_csv(path, rows, pp.COLUMNS)
    data = path.read_bytes()
    write_listing(outdir / ("listing_%s.csv" % today), [{
        "name": "positions.csv", "url": client.filter_url, "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(), "date": today, "type": "csv",
        "container": "OPM PLUM reporting (%s)" % ("historical" if historical else "current")}])
    prior = prior_snapshot(root, today)
    diff = pp.diff_rosters(pp_rows(prior / "positions.csv"), rows) if prior else []
    _write_csv(outdir / "roster_diff.csv", diff, pp.DIFF_COLUMNS)
    return rows, total, diff, prior


def pp_rows(path):
    return _read_csv(path)


def gate_pull(outdir, rows, total, diff, prior_count=None, url=""):
    """The monitor gate over one pull: route.json and GATE_SUMMARY.md beside the digest. A roster
    change names an incumbent, so each change class routes to review; a first pull seeds the
    baseline on the auto route; fewer records than OPM's rowCount routes to issue."""
    if prior_count is None:
        changes = {"baseline_seeded": ["%d records" % len(rows)]}
    else:
        changes = {}
        for d in diff:
            changes.setdefault(d["change"], []).append(d)
    edited = max((r.get("certification_date") or "" for r in rows), default="")
    stamp = {"fetched_at": date.today().isoformat(), "source_edited": edited,
             "sources": [url] if url else []}
    return gate.run(gate.load_spec(GATE_SPEC), rows, changes, prior_count=prior_count,
                    reported_total=total, stamp=stamp, outdir=outdir)


def _prior_count(prior):
    return len(pp_rows(prior / "positions.csv")) if prior else None


def stage_search(client, text, outdir, log=None):
    pages = client.all_pages(size=500, text=text, max_pages=5)
    rows = pp.flatten(pages)
    if log is not None:
        log.record(SOURCE, "filter-records text %s" % text, n_results=pp.row_count(pages) or 0,
                   note="staged %d" % len(rows))
    _write_csv(outdir / "positions.csv", rows, pp.COLUMNS)
    return rows


def _digest(outdir, rows, total, diff, prior, label):
    by_agency = Counter(r["agency_name"] for r in rows)
    lines = ["# PLUM roster %s" % label, "",
             "records staged: %d; OPM rowCount: %s; count check: %s" % (
                 len(rows), total, "OK" if total is not None and len(rows) >= total else "INCOMPLETE"),
             "vacant: %d; acting: %d" % (sum(r["vacant"] == "Y" for r in rows),
                                         sum(r["is_acting"] == "Y" for r in rows)),
             "diff against %s: %s" % (prior.name if prior else "(no prior snapshot; this is the baseline)",
                                      json.dumps(Counter(d["change"] for d in diff), sort_keys=True)),
             "", "Largest agencies by records:"]
    lines += ["- %s: %d" % (a, n) for a, n in by_agency.most_common(8)]
    lines += ["", "A row is OPM's certified roster as of the agency's certification date. A name "
              "here is not matched to canon; any match is an entity-resolution call."]
    (outdir / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="OPM PLUM driver (lead-emit-only).")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--pull", action="store_true")
    ap.add_argument("--historical", action="store_true")
    ap.add_argument("--search", metavar="TEXT")
    ap.add_argument("--page-size", type=int, default=500)
    ap.add_argument("--fetch-only", action="store_true")
    ap.add_argument("--from-raw", metavar="DIR")
    ap.add_argument("--resolve-demo", action="store_true")
    ap.add_argument("--outdir", default=str(OUTDIR))
    args = ap.parse_args(argv)
    today = date.today().isoformat()
    root = pathlib.Path(args.outdir)

    if args.resolve_demo or args.from_raw:
        client = PlumClient(fetch=cache_fetch(FIXTURE_RAW if args.resolve_demo else args.from_raw),
                            min_interval=0, sleep=lambda s: None)
    else:
        client = PlumClient()

    if args.resolve_demo:
        out = root / "resolve_demo"
        try:
            rows, total, diff, prior = stage_pull(client, out, today, root / "resolve_demo_prior",
                                                  size=3, log=SearchLog(out / "search_log.csv"))
        except SchemaMismatch as e:
            print("SCHEMA-MISMATCH STOP:", e)
            return 2
        _digest(out, rows, total, diff, prior, "resolve-demo (frozen fixture cache; PARTIAL)")
        result = gate_pull(out, rows, total, diff, _prior_count(prior), client.filter_url)
        print("resolve-demo staged PARTIAL to %s: %d records of rowCount %s; gate %s"
              % (out, len(rows), total, result["route"]))
        return 0

    out = None
    try:
        if args.probe:
            hit, found = client.probe()
            print("probe: %r -> %s; %s" % (PROBE_TEXT, "HIT" if hit else "MISS", found[:3]))
            return 0 if hit else 2
        if args.pull:
            out = root / today
            rows, total, diff, prior = stage_pull(client, out, today, root, args.historical,
                                                  args.page_size, SearchLog(out / "search_log.csv"))
            _digest(out, rows, total, diff, prior, "pull %s" % today)
            result = gate_pull(out, rows, total, diff, _prior_count(prior), client.filter_url)
            short = total is None or len(rows) < total
            print("held %d records (OPM rowCount %s) under %s; diff vs %s: %d changes; gate %s%s"
                  % (len(rows), total, out, prior.name if prior else "(baseline)", len(diff),
                     result["route"], "; COUNT-STOP: fewer records than rowCount" if short else ""))
        elif args.search:
            out = root / ("search_%s" % slug(args.search))
            rows = stage_search(client, args.search, out, SearchLog(out / "search_log.csv"))
            print("staged %d records for %r to %s" % (len(rows), args.search, out))
            short = False
        else:
            ap.error("one of --probe, --pull, --search, --resolve-demo")
        if args.fetch_only and not args.from_raw and out is not None:
            index, _ = write_raw_cache(client.raw, out / "raw")
            print("raw cache: %d requests under %s" % (len(index), out / "raw"))
        if short:
            return 2
    except EgressBlocked as e:
        print("EGRESS-STOP:", e)
        print("escs.opm.gov is not reachable from this lane. Report the blocked host; do not route "
              "around it. Run --pull --fetch-only on a local machine, then --from-raw here.")
        return 3
    except SchemaMismatch as e:
        print("SCHEMA-MISMATCH STOP:", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
