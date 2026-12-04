"""GovInfo driver: search, list and describe federal publications at their custodian, and
stage document candidates. Lead-emit-only: NO canon write, NO merge, NO mint (candidates are
staged in documents_v2 shape for a kickoff and safe_apply). Operator guide:
docs/sources/GOVINFO_README.md.

Modes:
  --probe                       key + egress + known-answer probe (one search); no staging.
  --search "<query>"            search (GovInfo query syntax; e.g. collection:FR "term"),
                                stage results.csv + documents_candidates.csv under work/govinfo/<job>/.
  --package <packageId>         summary + granules staged; --rendition pdf|xml|htm|mods fetches
                                the file beside them with its sha256 (a listing row, method M2).
  --published START END         packages issued in a date window, --collections FR,CPD.
  --preset NAME                 a named catalogue route (PRESETS below): foreign-gifts (OFFL-06,
                                the State Department's annual Federal Register list of gifts from
                                foreign governments) or plum-book (OFFL-08, one edition's package
                                summary and granules; --edition, default 2024).
  --fetch-only                  with any mode: persist the raw cache (index + sha256 manifest)
                                for a replay elsewhere.
  --from-raw <dir>              replay the same mode from a raw cache (no egress, no key).
  --resolve-demo                replay the frozen test fixture cache into work/govinfo/resolve_demo.

Every query lands in work/govinfo/<job>/search_log.csv (the per-job search log). A zero is a
hypothesis: an empty search is recorded as `empty` with the query, never as an absence in the
world. A payload that is not the expected shape is a SchemaMismatch STOP (exit 2); an egress or
policy block is an EGRESS-STOP (exit 3), never retried or routed around; a missing key, or a
key the host refuses with HTTP 401, is a KEY-STOP (exit 4).
"""
import argparse
import csv
import hashlib
import json
import pathlib
import re
import sys
from datetime import date

from wt import paths
from wt.sources._base.listing import LISTING_COLUMNS, write_listing
from wt.sources._base.rawcache import (EgressBlocked, KeyRejected, SchemaMismatch, cache_fetch,
                                       write_raw_cache)
from wt.sources._base.searchlog import SearchLog, stop_of
from wt.sources.govinfo import govinfo_parse as gp
from wt.sources.govinfo.govinfo_client import PROBE_QUERY, GovInfoClient

OUTDIR = paths.WORK / "govinfo"
FIXTURE_RAW = paths.ROOT / "tests" / "fixtures" / "govinfo" / "raw"
SOURCE = "govinfo"

# Catalogue routes through this client, each checked live 2026-09-30: the
# foreign-gifts search returned 14 annual lists (FR-2024-02-15 granule 2024-03129 among them),
# and the Plum Book is collection GPO, package GPO-PLUMBOOK-<edition> (2024 edition dated
# 2024-11-12; GPO also holds a data harvest, GPO-PLUMBOOK-2025-07-10).
PRESETS = {
    "foreign-gifts": ("search", "collection:FR \"Gifts to Federal Employees From Foreign "
                                "Government Sources\""),
    "plum-book": ("package", "GPO-PLUMBOOK-{edition}"),
}

RESULT_COLS = ["package_id", "granule_id", "title", "collection", "date_issued", "last_modified",
               "government_author", "result_link", "pdf_url", "xml_url", "htm_url", "mods_url"]
GRANULE_COLS = ["granule_id", "title", "granule_class", "granule_link"]
PUBLISHED_COLS = ["package_id", "title", "collection", "date_issued", "last_modified",
                  "package_link"]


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


def _manifest(outdir):
    manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(outdir.glob("*.csv"))}
    (outdir / "stage_manifest.sha256.json").write_text(
        json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")


def _log(outdir):
    return SearchLog(outdir / "search_log.csv")


def stage_search(client, query, outdir, today, max_pages=5, page_size=100, log=None):
    """Search -> results.csv + documents_candidates.csv. Returns (rows, count, truncated)."""
    pages = client.search_all(query, page_size=page_size, max_pages=max_pages)
    rows = gp.normalize_search_results(pages)
    count = gp.search_count(pages)
    truncated = len(pages) >= max_pages and bool(pages[-1].get("results"))
    if log is not None:
        log.record(SOURCE, "search %s" % query, n_results=count,
                   note="pages=%d%s" % (len(pages), "; TRUNCATED at max_pages" if truncated else ""))
    _write_csv(outdir / "results.csv", rows, RESULT_COLS)
    cands = [gp.document_candidate(r, today) for r in rows]
    _write_csv(outdir / "documents_candidates.csv", cands, gp.DOC_COLUMNS + gp.CANDIDATE_EXTRA)
    return rows, count, truncated


def stage_package(client, package_id, outdir, today, rendition=None, log=None):
    """Summary + granules (+ one rendition) -> package.json, granules.csv, candidate row."""
    summary = gp.normalize_package_summary(client.package_summary(package_id))
    gpages, mark = [], "*"
    for _ in range(20):
        p = client.granules(package_id, offset_mark=mark)
        gpages.append(p)
        nxt = p.get("nextPage") if isinstance(p, dict) else None
        if not nxt or not p.get("granules"):
            break
        from wt.sources.govinfo.govinfo_client import _offset_mark
        mark = _offset_mark(nxt) or "*"
        if mark == "*":
            break
    granules = gp.normalize_granules(gpages)
    if log is not None:
        log.record(SOURCE, "package %s" % package_id, n_results=1 + len(granules),
                   reviewed=[(package_id, "summary fields only")])
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "package.json").write_text(json.dumps(summary, indent=1, sort_keys=True),
                                         encoding="utf-8")
    _write_csv(outdir / "granules.csv", granules, GRANULE_COLS)
    content_hash, listing = "", []
    if rendition:
        data = client.rendition(package_id, rendition)
        content_hash = hashlib.sha256(data).hexdigest()
        fname = "%s.%s" % (package_id, rendition)
        (outdir / fname).write_bytes(data)
        listing.append({"name": fname, "url": client.rendition_url(package_id, rendition),
                        "bytes": len(data), "sha256": content_hash,
                        "date": summary.get("last_modified") or summary.get("date_issued"),
                        "type": rendition, "container": "govinfo package " + package_id})
        write_listing(outdir / ("listing_%s.csv" % today), listing)
    cand = gp.document_candidate(summary, today, content_hash=content_hash)
    _write_csv(outdir / "documents_candidates.csv", [cand], gp.DOC_COLUMNS + gp.CANDIDATE_EXTRA)
    return summary, granules, listing


def stage_published(client, start, end, collections, outdir, today, log=None, max_pages=10):
    pages = client.published_all(start, end, collections, max_pages=max_pages)
    rows = gp.normalize_published(pages)
    if log is not None:
        stop = stop_of(pages)
        log.record(SOURCE, "published %s..%s %s" % (start, end, ",".join(collections)),
                   verdict="ok" if stop else None, n_results=len(rows), n_total=getattr(pages, "n_total", None),
                   note="pages=%d%s" % (len(pages), "; " + stop if stop else ""))
    _write_csv(outdir / "published.csv", rows, PUBLISHED_COLS)
    return rows


def _digest(outdir, lines):
    (outdir / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="GovInfo driver (lead-emit-only).")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--search", metavar="QUERY")
    ap.add_argument("--package", metavar="PACKAGE_ID")
    ap.add_argument("--rendition", choices=["htm", "pdf", "xml", "mods"], default=None)
    ap.add_argument("--published", nargs=2, metavar=("START", "END"))
    ap.add_argument("--collections", default="FR", help="comma-separated collection codes")
    ap.add_argument("--max-pages", type=int, default=5)
    ap.add_argument("--page-size", type=int, default=100)
    ap.add_argument("--job", default=None, help="work/govinfo/<job>; default from the mode")
    ap.add_argument("--fetch-only", action="store_true", help="also persist the raw cache")
    ap.add_argument("--from-raw", metavar="DIR", help="replay from a raw cache (no egress)")
    ap.add_argument("--resolve-demo", action="store_true")
    ap.add_argument("--preset", choices=sorted(PRESETS))
    ap.add_argument("--edition", default="2024", help="Plum Book edition for --preset plum-book")
    ap.add_argument("--outdir", default=str(OUTDIR))
    args = ap.parse_args(argv)
    today = date.today().isoformat()
    root = pathlib.Path(args.outdir)
    if args.preset:
        kind, value = PRESETS[args.preset]
        if kind == "search":
            args.search = value
            args.job = args.job or "preset_%s" % args.preset.replace("-", "_")
        else:
            args.package = value.format(edition=args.edition)
            args.job = args.job or "preset_%s_%s" % (args.preset.replace("-", "_"), args.edition)

    if args.resolve_demo:
        client = GovInfoClient(api_key="fixture", fetch=cache_fetch(FIXTURE_RAW),
                               min_interval=0, sleep=lambda s: None)
        out = root / "resolve_demo"
        try:
            rows, count, _ = stage_search(client, PROBE_QUERY, out, today, log=_log(out))
            summary, granules, _ = stage_package(client, rows[0]["package_id"], out, today,
                                                 log=_log(out))
        except SchemaMismatch as e:
            print("SCHEMA-MISMATCH STOP:", e)
            return 2
        _manifest(out)
        _digest(out, ["# GovInfo resolve-demo (frozen fixture cache; PARTIAL, not a live run)",
                      "", "search %r: %d hits (custodian count %s)" % (PROBE_QUERY, len(rows), count),
                      "package %s: %d granules" % (summary["package_id"], len(granules))])
        print("resolve-demo staged PARTIAL to %s: %d hits, package %s with %d granules"
              % (out, len(rows), summary["package_id"], len(granules)))
        return 0

    if args.from_raw:
        client = GovInfoClient(api_key="replay", fetch=cache_fetch(args.from_raw),
                               min_interval=0, sleep=lambda s: None)
    else:
        client = GovInfoClient()
        try:
            client.require_key()
        except ValueError as e:
            print("KEY-STOP:", e)
            return 4

    try:
        if args.probe:
            n, titles, hit = client.probe()
            print("probe: %d hits for %s; known answer %s; sample: %s"
                  % (n, PROBE_QUERY, "HIT" if hit else "MISS", titles))
            return 0 if hit else 2
        if args.search:
            out = root / (args.job or slug(args.search))
            rows, count, truncated = stage_search(client, args.search, out, today,
                                                  args.max_pages, args.page_size, _log(out))
            _manifest(out)
            _digest(out, ["# GovInfo search", "", "query: %s" % args.search,
                          "hits staged: %d (custodian count %s)%s" % (
                              len(rows), count, "; TRUNCATED at --max-pages" if truncated else ""),
                          "", "Candidates in documents_candidates.csv are Tier A publications at "
                          "their custodian; they reach canon only through a kickoff."])
            print("search staged to %s: %d hits (count %s)%s"
                  % (out, len(rows), count, " TRUNCATED" if truncated else ""))
        elif args.package:
            out = root / (args.job or slug(args.package))
            summary, granules, listing = stage_package(client, args.package, out, today,
                                                       args.rendition, _log(out))
            _manifest(out)
            _digest(out, ["# GovInfo package", "", "%s: %s" % (summary["package_id"], summary["title"]),
                          "granules: %d" % len(granules)] +
                    ["rendition %s sha256 %s (%d bytes)" % (r["type"], r["sha256"], r["bytes"])
                     for r in listing])
            print("package staged to %s: %s, %d granules%s"
                  % (out, summary["package_id"], len(granules),
                     "; rendition %s held" % args.rendition if args.rendition else ""))
        elif args.published:
            start, end = args.published
            out = root / (args.job or "published_%s_%s" % (start, end))
            cols = [c.strip() for c in args.collections.split(",") if c.strip()]
            rows = stage_published(client, start, end, cols, out, today, _log(out), args.max_pages)
            _manifest(out)
            _digest(out, ["# GovInfo published", "", "%s..%s %s: %d packages"
                          % (start, end, ",".join(cols), len(rows))])
            print("published staged to %s: %d packages" % (out, len(rows)))
        else:
            ap.error("one of --probe, --search, --package, --published, --resolve-demo")
        if args.fetch_only and not args.from_raw:
            index, _ = write_raw_cache(client.raw, out / "raw")
            print("raw cache: %d requests under %s (sha256 manifest written)" % (len(index), out / "raw"))
    except KeyRejected as e:
        print("KEY-STOP:", e)
        print("api.govinfo.gov refused the key read as %s. Use an api.data.gov key GovInfo "
              "accepts (docs/sources/Access_Register.md, GovInfo row names the held one), or "
              "request one at api.data.gov." % client.key_env_name)
        return 4
    except EgressBlocked as e:
        print("EGRESS-STOP:", e)
        print("api.govinfo.gov is not reachable from this lane. Report the blocked host; do not "
              "route around it. Run on a local machine with --fetch-only, commit the raw cache, "
              "then --from-raw here.")
        return 3
    except SchemaMismatch as e:
        print("SCHEMA-MISMATCH STOP:", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
