"""SEC enforcement driver: stage litigation releases and administrative proceedings by month or
from the newest-items feeds, and screen names against them. Lead-emit-only: NO canon write, NO
match against canon, NO mint. Operator guide: docs/sources/SEC-EDGAR_README.md, "Enforcement
releases".

Modes:
  --probe                          UA + egress + known-answer probe (one month listing).
  --months YYYY-MM:YYYY-MM         every release in the months, both kinds unless --kinds lr|ap,
                                   staged to work/sec_enforcement/<job>/releases.csv.
  --feed                           the two RSS feeds (the newest releases of each kind).
  --screen names.csv               with --months or --feed: screen a CSV (label, name) against the
                                   staged releases; hits to screen_results.csv.
  --fetch-only / --from-raw <dir>  persist or replay the raw cache.
  --resolve-demo                   replay the frozen fixture cache into work/sec_enforcement/resolve_demo.

A screen hit is a respondent-name token match: a lead to read at the release, never an identity
call. A month with no releases is recorded as empty for that month, not as an absence of
enforcement. Exit codes: 2 SchemaMismatch or a probe MISS, 3 EGRESS-STOP (SEC answers 403 to a
missing or bare User-Agent), 4 UA-STOP (LT_SEC_UA unset).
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
from wt.sources._base.rawcache import EgressBlocked, SchemaMismatch, cache_fetch, write_raw_cache
from wt.sources._base.searchlog import SearchLog, stop_of
from wt.sources.edgar import enforcement as en

OUTDIR = paths.WORK / "sec_enforcement"
FIXTURE_RAW = paths.ROOT / "tests" / "fixtures" / "sec_enforcement" / "raw"
SOURCE = "sec_enforcement"
SCREEN_COLUMNS = ["label", "query"] + en.COLUMNS
MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


def _write_csv(path, rows, cols):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})


def month_range(spec):
    """'2025-01:2025-03' -> [(2025,1),(2025,2),(2025,3)]; a single 'YYYY-MM' is one month."""
    a, _, b = spec.partition(":")
    b = b or a
    ma, mb = MONTH_RE.match(a.strip()), MONTH_RE.match(b.strip())
    if not ma or not mb:
        raise ValueError("months must be YYYY-MM or YYYY-MM:YYYY-MM")
    y, m = int(ma.group(1)), int(ma.group(2))
    end = (int(mb.group(1)), int(mb.group(2)))
    out = []
    while (y, m) <= end:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    if not out or len(out) > 240:
        raise ValueError("month range is empty or longer than twenty years")
    return out


def load_names(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows or "name" not in rows[0]:
        raise SystemExit("names file needs a header with a `name` column (and optionally `label`)")
    return [((r.get("label") or r["name"]).strip(), r["name"].strip()) for r in rows
            if (r.get("name") or "").strip()]


def stage_months(client, months, kinds, outdir, log=None):
    rows = []
    for kind in kinds:
        for y, m in months:
            got, pages = client.month(kind, y, m)
            rows += got
            if log is not None:
                stop = stop_of(got)
                log.record(SOURCE, "%s listing %04d-%02d" % (kind, y, m), verdict="ok" if stop else None,
                           n_results=len(got),
                           note="pages=%d%s%s" % (pages, "" if got else "; empty month", "; " + stop if stop else ""))
    rows = _dedup(rows)
    _write_csv(outdir / "releases.csv", rows, en.COLUMNS)
    return rows


def stage_feed(client, kinds, outdir, log=None):
    rows = []
    for kind in kinds:
        got = client.feed(kind)
        rows += got
        if log is not None:
            log.record(SOURCE, "%s feed" % kind, n_results=len(got))
    rows = _dedup(rows)
    _write_csv(outdir / "releases.csv", rows, en.COLUMNS)
    return rows


def _dedup(rows):
    seen, out = set(), []
    for r in rows:
        key = (r["kind"], r["release_no"], r["url"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def stage_screen(names, rows, outdir, log=None):
    hits = en.screen(names, rows)
    out = [dict(r, label=label, query=name) for label, name, r in hits]
    hit_labels = {h[0] for h in hits}
    if log is not None:
        for label, name in names:
            n = sum(1 for h in hits if h[0] == label)
            log.record(SOURCE, "screen %s" % name, n_results=n,
                       note="" if n else "no respondent-token match in the staged releases")
    for label, name in names:
        if label not in hit_labels:
            out.append({"label": label, "query": name, "kind": "", "release_no": "(none)"})
    _write_csv(outdir / "screen_results.csv", out, SCREEN_COLUMNS)
    return hits


def _finish(outdir, rows, lines):
    by = Counter((r["kind"], r["date"][:7]) for r in rows)
    lines = lines + ["", "| Kind | Month | Releases |", "|---|---|---|"]
    lines += ["| %s | %s | %d |" % (en.KIND_LABEL[k], m, n) for (k, m), n in sorted(by.items())]
    lines += ["", "SEC releases are Tier A at the SEC. A respondent name here is not matched to "
              "canon; a screen hit is a lead to read at the release."]
    (outdir / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(outdir.glob("*.csv"))}
    (outdir / "stage_manifest.sha256.json").write_text(json.dumps(manifest, indent=1, sort_keys=True),
                                                       encoding="utf-8", newline="\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="SEC enforcement releases driver (lead-emit-only).")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--months")
    ap.add_argument("--kinds", default="lr,ap")
    ap.add_argument("--feed", action="store_true")
    ap.add_argument("--screen", metavar="NAMES_CSV")
    ap.add_argument("--job")
    ap.add_argument("--fetch-only", action="store_true")
    ap.add_argument("--from-raw", metavar="DIR")
    ap.add_argument("--resolve-demo", action="store_true")
    ap.add_argument("--outdir", default=str(OUTDIR))
    args = ap.parse_args(argv)
    root = pathlib.Path(args.outdir)
    kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]

    if args.resolve_demo or args.from_raw:
        client = en.EnforcementClient(user_agent="replay (fixture@example.org)",
                                      fetch=cache_fetch(FIXTURE_RAW if args.resolve_demo else args.from_raw),
                                      min_interval=0, sleep=lambda s: None)
    else:
        try:
            client = en.EnforcementClient()
        except ValueError as e:
            print("UA-STOP:", e)
            return 4

    if args.resolve_demo:
        out = root / "resolve_demo"
        log = SearchLog(out / "search_log.csv")
        try:
            rows = stage_months(client, [(2024, 1)], ["lr"], out, log)
            rows += stage_months(client, [(2024, 9)], ["ap"], out / "ap", log)
            feed = stage_feed(client, ["lr", "ap"], out / "feed", log)
            hits = stage_screen([("harrow", "Harrow Mills")], rows, out, log)
        except SchemaMismatch as e:
            print("SCHEMA-MISMATCH STOP:", e)
            return 2
        _finish(out, rows, ["# SEC enforcement resolve-demo (frozen fixture cache; PARTIAL)", "",
                            "listing rows %d; feed rows %d; screen hits %d" % (len(rows), len(feed), len(hits))])
        print("resolve-demo staged PARTIAL to %s: %d listing rows, %d feed rows, %d screen hits"
              % (out, len(rows), len(feed), len(hits)))
        return 0

    out = None
    try:
        if args.probe:
            hit, n, sample = client.probe()
            print("probe: %s %04d-%02d listing %d rows; %s %s -> %s %s"
                  % (en.PROBE["kind"], en.PROBE["year"], en.PROBE["month"], n, en.PROBE["release_no"],
                     en.PROBE.get("respondents") or "the respondent held as a digest", "HIT" if hit else "MISS",
                     [(r["release_no"], r["date"], r["respondents"]) for r in sample]))
            return 0 if hit else 2
        if args.months:
            months = month_range(args.months)
            out = root / (args.job or "months_%s" % args.months.replace(":", "_"))
            log = SearchLog(out / "search_log.csv")
            rows = stage_months(client, months, kinds, out, log)
            label = "months %s, kinds %s" % (args.months, ",".join(kinds))
        elif args.feed:
            out = root / (args.job or "feed")
            log = SearchLog(out / "search_log.csv")
            rows = stage_feed(client, kinds, out, log)
            label = "feeds %s" % ",".join(kinds)
        else:
            ap.error("one of --probe, --months, --feed, --resolve-demo")
        hits = stage_screen(load_names(args.screen), rows, out, log) if args.screen else []
        _finish(out, rows, ["# SEC enforcement releases", "", label,
                            "releases staged %d%s" % (len(rows), "; screen hits %d" % len(hits) if args.screen else "")])
        print("staged %d releases to %s%s" % (len(rows), out, "; %d screen hits" % len(hits) if args.screen else ""))
        if args.fetch_only and not args.from_raw:
            index, _ = write_raw_cache(client.raw, out / "raw")
            print("raw cache: %d requests under %s" % (len(index), out / "raw"))
    except ValueError as e:
        print("ARG-STOP:", e)
        return 2
    except EgressBlocked as e:
        print("EGRESS-STOP:", e)
        print("www.sec.gov refused the request. SEC answers 403 to a bare User-Agent; check "
              "LT_SEC_UA, and do not route around the block.")
        return 3
    except SchemaMismatch as e:
        print("SCHEMA-MISMATCH STOP:", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
