"""CKAN driver: probe a pinned open-data portal, search or show its datasets, hold each dated
snapshot, and diff it against the last one so a changed or vanished file leaves a row.
Lead-emit-only: NO canon write, NO match against canon, NO mint. Operator guide:
docs/sources/CKAN_README.md. Catalogue row NET-28.

Modes (--portal names one of the pinned portals; there is no URL argument):
  --list-portals        the pinned portals, their catalogue rows and probes; no egress.
  --probe               the known-answer probe for the portal (one or two calls); no staging.
                        With --fetch-only the probe's raw answers are kept under <date>/probe/raw.
  --search TEXT         package_search, paged, to work/ckan/<portal>/<date>/search_<slug>/:
                        datasets.csv, resources.csv, a listing, a count check against CKAN's own
                        count, a diff against the newest earlier snapshot of the same search.
  --show ID             package_show for one dataset to work/ckan/<portal>/<date>/show_<id>/, with
                        the raw package JSON and a diff against the newest earlier snapshot; a
                        dataset the portal no longer serves leaves gone.csv and a STOP.
  --fetch-only          with any mode: persist the raw cache (index + sha256 manifest).
  --from-raw <dir>      replay from a raw cache (no egress).
  --resolve-demo        replay the frozen fixture cache into work/ckan/resolve_demo.

A dataset row is what a portal published on the date read, not a finding about anyone. No resource
file is fetched; resources.csv records each URL, its host and whether the portal pins that host.
Portal text is data: it is flagged by the injection scan and never printed into the run digest.

Exit codes: 2 SchemaMismatch, a probe MISS, a COUNT-STOP (fewer datasets staged than the portal's
count) or a dataset no longer served; 3 EGRESS-STOP (a proxy denial or a PinBreach).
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
from wt.sources._base.listing import write_listing
from wt.sources._base.rawcache import EgressBlocked, SchemaMismatch, cache_fetch, write_raw_cache
from wt.sources._base.searchlog import SearchLog
from wt.sources.ckan import ckan_parse as cp
from wt.sources.ckan.ckan_client import MAX_PAGES, PORTALS, ROWS_MAX, CkanClient, PinBreach

OUTDIR = paths.WORK / "ckan"
FIXTURE_RAW = paths.ROOT / "tests" / "fixtures" / "ckan" / "raw"
SOURCE = "ckan"
DATED = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# The formats the digest names; anything else a portal sends is counted as "other", because a format
# string is portal text.
FORMATS = frozenset({"CSV", "JSON", "XML", "ZIP", "GZ", "XLS", "XLSX", "ODS", "PDF", "HTML", "TXT",
                     "RDF", "GEOJSON", "SHP", "KML", "WMS", "WFS", "API", "SERVICE"})
DEMO = {"portal": "data.gov.ua", "q": "state register",
        "show": PORTALS["data.gov.ua"]["probe"][1]}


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


def prior_leaf(portal_root, today, leaf):
    """The newest dated ``<leaf>`` directory under portal_root older than today, or None."""
    dirs = sorted(d / leaf for d in pathlib.Path(portal_root).glob("*")
                  if d.is_dir() and DATED.match(d.name) and d.name < today
                  and (d / leaf / "datasets.csv").exists())
    return dirs[-1] if dirs else None


def _hold(outdir, ds, res, today, listing_url, container):
    _write_csv(outdir / "datasets.csv", ds, cp.DATASET_COLUMNS)
    _write_csv(outdir / "resources.csv", res, cp.RESOURCE_COLUMNS)
    rows = []
    for name in ("datasets.csv", "resources.csv"):
        data = (outdir / name).read_bytes()
        rows.append({"name": name, "url": listing_url, "bytes": len(data),
                     "sha256": hashlib.sha256(data).hexdigest(), "date": today, "type": "csv",
                     "container": container})
    write_listing(outdir / ("listing_%s.csv" % today), rows)


def _diff(outdir, prior, ds, res):
    if prior is None:
        diff = []
    else:
        diff = cp.diff_snapshots(_read_csv(prior / "datasets.csv"), _read_csv(prior / "resources.csv"),
                                 ds, res)
    _write_csv(outdir / "snapshot_diff.csv", diff, cp.DIFF_COLUMNS)
    return diff


def stage_search(client, q, fq, outdir, today, portal_root, rows=ROWS_MAX, max_pages=MAX_PAGES,
                 log=None):
    """Search, flatten, hold, count-check and diff. Returns (ds, res, count, diff, prior)."""
    pages = client.all_pages(q, fq, rows, max_pages)
    ds, res = cp.flatten_search(pages, client.hosts, client.cfg["site"])
    ds, res = cp.neutralise_rows(ds), cp.neutralise_rows(res)
    count = cp.search_count(pages)
    query = "%s q=%s%s" % (client.portal, q or "*:*", " fq=%s" % fq if fq else "")
    if log is not None:
        log.record(SOURCE, query, n_results=count, match_rule="token",
                   note="staged %d of count %s over %d pages (CKAN text search; a zero is a zero "
                        "for this string)" % (len(ds), count, len(pages)))
    _hold(outdir, ds, res, today, client.url("package_search", q=q or "*:*", rows=rows, fq=fq),
          "CKAN %s package_search" % client.portal)
    prior = prior_leaf(portal_root, today, outdir.name)
    return ds, res, count, _diff(outdir, prior, ds, res), prior


def stage_show(client, ident, outdir, today, portal_root):
    """package_show for one dataset. Returns (ds, res, diff, prior); CkanError propagates."""
    pkg = client.package_show(ident)
    ds_row, res_rows = cp.flatten_package(pkg, client.hosts, client.cfg["site"])
    ds_row, res_rows = cp.neutralise_rows([ds_row])[0], cp.neutralise_rows(res_rows)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "package.json").write_text(json.dumps(pkg, indent=1, sort_keys=True, ensure_ascii=False),
                                         encoding="utf-8", newline="\n")
    _hold(outdir, [ds_row], res_rows, today, client.url("package_show", id=ident),
          "CKAN %s package_show" % client.portal)
    prior = prior_leaf(portal_root, today, outdir.name)
    return [ds_row], res_rows, _diff(outdir, prior, [ds_row], res_rows), prior


def _digest(outdir, label, portal, ds, res, count, diff, prior):
    flagged = [cp.safe_id(r["dataset_id"]) for r in ds if r["scan"]] + [
        cp.safe_id(r["resource_id"]) for r in res if r["scan"]]
    fmts = Counter((r["format"].strip().upper() if r["format"].strip().upper() in FORMATS else "other")
                   if r["format"].strip() else "(none)" for r in res)
    off_host = [r["resource_id"] for r in res if r["host_pinned"] == "N"]
    complete = "n/a (single dataset)" if count is None else (
        "OK" if len(ds) >= count else "INCOMPLETE")
    lines = ["# CKAN %s" % label, "",
             "portal: %s (%s)" % (portal, PORTALS[portal]["row"]),
             "datasets staged: %d; resources: %d; portal count: %s; count check: %s" % (
                 len(ds), len(res), "n/a" if count is None else count, complete),
             "resource formats: %s" % json.dumps(fmts, sort_keys=True),
             "resources on a host the portal does not pin: %d" % len(off_host),
             "rows flagged by the injection scan: %d%s" % (
                 len(flagged), " (%s)" % ", ".join(flagged[:10])
                 if flagged else ""),
             "diff against %s: %s" % (prior.parent.name if prior else "(no prior snapshot; this is "
                                      "the baseline)",
                                      json.dumps(Counter(d["change"] for d in diff), sort_keys=True)),
             "", "A row is what the portal published on the date read. Titles and descriptions are "
             "portal text and stay in datasets.csv; this digest carries ids and counts only. No "
             "resource file was fetched. Nothing here is matched to canon."]
    (outdir / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _gone(outdir, ident, err, prior, today):
    _write_csv(outdir / "gone.csv", cp.neutralise_rows([{
        "date": today, "dataset": cp.printable(ident, 120), "kind": err.kind,
        "message": err.portal_message, "last_held": prior.parent.name if prior else ""}]),
        ["date", "dataset", "kind", "message", "last_held"])


def main(argv=None):
    ap = argparse.ArgumentParser(description="CKAN open-data portal driver (lead-emit-only).")
    ap.add_argument("--portal", choices=sorted(PORTALS))
    ap.add_argument("--list-portals", action="store_true")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--search", metavar="TEXT")
    ap.add_argument("--fq", default="", help="CKAN filter query for --search (Solr syntax)")
    ap.add_argument("--show", metavar="ID", help="dataset id or name")
    ap.add_argument("--rows", type=int, default=ROWS_MAX)
    ap.add_argument("--max-pages", type=int, default=MAX_PAGES)
    ap.add_argument("--fetch-only", action="store_true")
    ap.add_argument("--from-raw", metavar="DIR")
    ap.add_argument("--resolve-demo", action="store_true")
    ap.add_argument("--outdir", default=str(OUTDIR))
    ap.add_argument("--date", default=None, help="snapshot date YYYY-MM-DD (replay and tests)")
    args = ap.parse_args(argv)
    today = args.date or date.today().isoformat()
    if not DATED.match(today):
        ap.error("--date must be YYYY-MM-DD")
    root = pathlib.Path(args.outdir)

    if args.list_portals:
        for key in sorted(PORTALS):
            cfg = PORTALS[key]
            print("%-16s %-8s %s | probe: %s" % (key, cfg["row"], cfg["base"], cfg["probe"][0]))
        return 0

    if args.resolve_demo:
        portal = DEMO["portal"]
        client = CkanClient(portal, fetch=cache_fetch(FIXTURE_RAW), min_interval=0, sleep=lambda s: None)
        out = root / "resolve_demo"
        proot = root / "resolve_demo_prior" / portal
        try:
            ds, res, count, diff, prior = stage_search(
                client, DEMO["q"], "", out / portal / today / "search_demo", today, proot,
                log=SearchLog(out / "search_log.csv"))
            _digest(out / portal / today / "search_demo", "resolve-demo search (frozen fixture; "
                    "SYNTHETIC)", portal, ds, res, count, diff, prior)
            sds, sres, sdiff, sprior = stage_show(
                client, DEMO["show"], out / portal / today / "show_demo", today, proot)
            _digest(out / portal / today / "show_demo", "resolve-demo show (frozen fixture; "
                    "SYNTHETIC)", portal, sds, sres, None, sdiff, sprior)
        except (SchemaMismatch, cp.CkanError) as e:
            print("SCHEMA-MISMATCH STOP:", cp.printable(e, 200))
            return 2
        print("resolve-demo staged to %s: search %d datasets of count %s; show %d resources"
              % (out, len(ds), count, len(sres)))
        return 0

    if not args.portal:
        ap.error("--portal is required (one of %s)" % ", ".join(sorted(PORTALS)))
    client = CkanClient(args.portal, fetch=cache_fetch(args.from_raw) if args.from_raw else None,
                        **({"min_interval": 0, "sleep": lambda s: None} if args.from_raw else {}))
    proot = root / args.portal
    out, short, rc = None, False, 0
    try:
        if args.probe:
            hit, detail = client.probe()
            print("probe %s: %s; %s" % (args.portal, "HIT" if hit else "MISS", detail))
            if args.fetch_only and not args.from_raw:
                index, _ = write_raw_cache(client.raw, proot / today / "probe" / "raw")
                print("raw cache: %d requests under %s" % (len(index), proot / today / "probe" / "raw"))
            return 0 if hit else 2
        if args.search is not None:
            out = proot / today / ("search_%s" % slug(args.search + args.fq))
            ds, res, count, diff, prior = stage_search(
                client, args.search, args.fq, out, today, proot, args.rows, args.max_pages,
                SearchLog(out / "search_log.csv"))
            _digest(out, "search %s" % today, args.portal, ds, res, count, diff, prior)
            short = len(ds) < count
            print("held %d datasets, %d resources (portal count %s) under %s; diff vs %s: %d changes%s"
                  % (len(ds), len(res), count, out, prior.parent.name if prior else "(baseline)",
                     len(diff), "; COUNT-STOP: fewer datasets than the portal's count" if short else ""))
        elif args.show:
            out = proot / today / ("show_%s" % slug(args.show))
            try:
                ds, res, diff, prior = stage_show(client, args.show, out, today, proot)
            except cp.CkanError as e:
                if e.kind not in ("not-found", "not-authorized"):
                    raise
                prior = prior_leaf(proot, today, out.name)
                _gone(out, args.show, e, prior, today)
                print("%s STOP: %s no longer serves %s (%s)%s" % (
                    "REMOVED" if prior else "NOT-FOUND", args.portal, cp.printable(args.show, 60),
                    e.kind, "; last held %s" % prior.parent.name if prior else ""))
                return 2
            _digest(out, "show %s" % today, args.portal, ds, res, None, diff, prior)
            print("held %s: %d resources under %s; diff vs %s: %d changes"
                  % (cp.printable(args.show, 60), len(res), out,
                     prior.parent.name if prior else "(baseline)", len(diff)))
        else:
            ap.error("one of --probe, --search, --show, --list-portals, --resolve-demo")
        if args.fetch_only and not args.from_raw and out is not None:
            index, _ = write_raw_cache(client.raw, out / "raw")
            print("raw cache: %d requests under %s" % (len(index), out / "raw"))
        rc = 2 if short else 0
    except EgressBlocked as e:
        print("EGRESS-STOP:", cp.printable(e, 200))
        if isinstance(e, PinBreach):
            where = proot / today / "breach.csv"
            _write_csv(where, cp.neutralise_rows([{"date": today, "portal": args.portal, "url": e.url,
                                                   "pinned_hosts": " ".join(e.hosts)}]),
                       ["date", "portal", "url", "pinned_hosts"])
            print("The target is portal-controlled text and is not printed; it is in %s. Do not "
                  "follow it." % where)
        else:
            print("%s is not reachable from this lane. Report the blocked host; do not route around "
                  "it. Run --fetch-only on a local machine, then --from-raw here." % args.portal)
        return 3
    except (SchemaMismatch, cp.CkanError) as e:
        print("SCHEMA-MISMATCH STOP:", cp.printable(e, 200))
        return 2
    return rc


if __name__ == "__main__":
    sys.exit(main())
