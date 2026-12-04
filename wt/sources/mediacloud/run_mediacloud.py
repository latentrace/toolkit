"""Media Cloud driver: measure who covered a name, where and in what language, across country and
state collections, and stage story leads. Lead-emit-only: NO canon write, NO merge, NO mint.
Operator guide: docs/sources/MEDIACLOUD_README.md. Catalogue row NET-19.

Modes:
  --probe                       key + egress + known-answer probe (one search call).
  --profile                     the account and the search rate the server reports.
  --directory NAME              collections whose name contains NAME -> collections.csv.
  --sources COLLECTION_ID       the collection's sources with country, state and language.
  --q QUERY | --variants A B..  one query (Media Cloud syntax) or a name's spellings, OR-joined
                                by build_query; --yo adds the ye spelling of any Cyrillic yo form;
                                --ru-cases adds the case forms of a Russian -ov/-ev/-in surname
                                (the index does not stem).
  --anchor NODE_ID              seed --variants with a canon node's name and aliases, read from
                                the SQLite projection (work/canon.db); --surnames adds the last
                                word of each Person form.
  --plan CSV                    one search per row (label, collection, query), so each
                                jurisdiction is searched in its own languages.
     --cs ID|ALIAS [..]         collections to search (JURISDICTIONS aliases or numeric ids).
     --ss ID [..]               sources to search.
     --start, --end             the window (YYYY-MM-DD).
     --with stories,timeline,languages,words,attention
                                what to pull beside the counts (default: counts only).
  --fetch-only                  with any mode: persist the raw cache for a replay elsewhere.
  --from-raw <dir>              replay a mode from a raw cache (no egress, no key).
  --resolve-demo                replay the frozen fixture cache into work/mediacloud/resolve_demo.

A --q or --variants run always writes compare.csv: one row per collection with the stories that
match, the collection's own total for the window, matches per million and a flag. NO-COVERAGE is a
collection that holds nothing in the window (a structural zero, never an absence in the world);
`zero` is a hypothesis to test with more spellings before it is reported. Searches are capped at
two a minute by the server, so a run over N collections and K pulls takes about (N x (1+K)) / 2
minutes.

Every query lands in work/mediacloud/<job>/search_log.csv with match rule `token` (the index
matches words, with no folding of letters and no translation). A payload that is not the expected
shape is a SchemaMismatch STOP (exit 2); an egress or policy block is an EGRESS-STOP (exit 3),
never retried or routed around; a missing or refused key is a KEY-STOP (exit 4).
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
from wt.sources._base.rawcache import (EgressBlocked, KeyRejected, SchemaMismatch, cache_fetch,
                                       write_raw_cache)
from wt.sources._base.searchlog import SearchLog, stop_of
from wt.sources.mediacloud import mediacloud_parse as mp
from wt.sources.mediacloud.mediacloud_client import (MediaCloudClient, more_pages,
                                                     rate_per_minute)

OUTDIR = paths.WORK / "mediacloud"
FIXTURE_RAW = paths.ROOT / "tests" / "fixtures" / "mediacloud" / "raw"
SOURCE = "mediacloud"
PULLS = ("stories", "timeline", "languages", "words", "attention")

# Collection ids for the jurisdictions Latent Trace works, each read from the live directory on
# 2026-10-03 and 2026-10-04. A name absent here is found with --directory; the numeric id
# works everywhere an alias does. The source count is the directory's on that day.
JURISDICTIONS = {
    "us-national": (34412234, "United States - National", 246),
    "us-state-local": (38379429, "United States - State & Local", 9035),
    "us-de": (38381336, "Delaware, United States - State & Local", 29),
    "us-fl": (38379430, "Florida, United States - State & Local", 289),
    "us-nv": (38381325, "Nevada, United States - State & Local", 60),
    "us-ny": (38380053, "New York, United States - State & Local", 430),
    "us-sd": (38381402, "South Dakota, United States - State & Local", 91),
    "us-tx": (38381323, "Texas, United States - State & Local", 593),
    "us-va": (38381404, "Virginia, United States - State & Local", 159),
    "us-wy": (38381410, "Wyoming, United States - State & Local", 78),
    "ru-national": (34412232, "Russian Federation - National", 242),
    "ru-state-local": (38380780, "Russia - State & Local", 36),
    "ru-moskva": (38380781, "Moskva, Russia - State & Local", 36),
    "mn-national": (34412201, "Mongolia - National", 7),
    "kz-national": (34412415, "Kazakhstan - National", 77),
    "uk-national": (34412476, "United Kingdom - National", 90),
    "uk-state-local": (38381111, "United Kingdom - State & Local", 337),
    "lu-national": (38380287, "Luxembourg - National", 23),
    "ch-national": (34411591, "Switzerland - National", 109),
    "cy-national": (34412239, "Cyprus - National", 62),
    "hu-national": (34412252, "Hungary - National", 98),
    "ky-national": (34412207, "Cayman Islands - National", 12),
    "bs-national": (34412268, "Bahamas - National", 19),
    # One pilot's eleven countries, read 2026-10-04.
    "ae-national": (34412114, "United Arab Emirates - National", 30),
    "sa-national": (34412050, "Saudi Arabia - National", 17),
    "ua-national": (38381103, "Ukraine - National", 235),
    "az-national": (34412123, "Azerbaijan - National", 76),
    "qa-national": (34412242, "Qatar - National", 20),
    "ve-national": (34412387, "Venezuela, Bolivarian Republic of - National", 177),
    "my-national": (34412243, "Malaysia - National", 40),
    "ng-national": (38376341, "Nigeria - National", 439),
    "tr-national": (34412131, "Turkey - National", 113),
    "us-nm": (38381388, "New Mexico, United States - State & Local", 63),
}
_BY_ID = {cid: (alias, name) for alias, (cid, name, _n) in JURISDICTIONS.items()}

DEMO = {"variants": ["Москва", "Moscow"],
        "cs": ["ru-national", "us-national", "mn-national"],
        "start": "2025-01-01", "end": "2026-09-30",
        "with": ["stories", "timeline", "languages", "words", "attention"], "page_size": 2}

COMPARE_COLS = ["label", "collection_id", "alias", "collection", "relevant", "total",
                "per_million", "flag", "query"]
TIMELINE_COLS = ["label", "collection_id", "date", "count", "total_count", "per_million"]
LANG_COLS = ["label", "collection_id", "language", "stories", "share", "sample_size"]
WORD_COLS = ["label", "collection_id", "term", "term_count", "doc_count", "doc_share",
             "sample_size"]
ATTN_COLS = ["label", "collection_id", "outlet", "stories"]
PLAN_COLS = ("label", "collection", "query")


def resolve_collections(values):
    """Aliases or numeric ids -> [(id, alias, name)]. An unknown alias is a usage error."""
    out = []
    for v in values or ():
        v = str(v).strip()
        if v.isdigit():
            alias, name = _BY_ID.get(int(v), ("", ""))
            out.append((int(v), alias, name))
        elif v in JURISDICTIONS:
            cid, name, _n = JURISDICTIONS[v]
            out.append((cid, v, name))
        else:
            raise ValueError("unknown collection %r: use a numeric id or one of %s"
                             % (v, ", ".join(sorted(JURISDICTIONS))))
    return out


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


def _log_directory(outdir, query, pages):
    """One search-log row for a directory pull. Returns what the run's own line adds when the page
    cap stopped it, so a row count is never read as the whole directory."""
    stop = stop_of(pages)
    SearchLog(outdir / "search_log.csv").record(SOURCE, query, verdict="ok" if stop else None,
                                                n_results=pages.n_returned, n_total=pages.n_total, note=stop)
    return " (%s)" % stop if stop else ""


def _manifest(outdir):
    manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(outdir.glob("*.csv"))}
    (outdir / "stage_manifest.sha256.json").write_text(
        json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8", newline="\n")


def _digest(outdir, lines):
    (outdir / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _label(cid, alias, name):
    return "%s %s" % (cid, alias or name or "")


def anchor_forms(node_id, db_path=None, surnames=False):
    """A canon node's name and aliases from the SQLite projection (read-only handle), in canon
    order, for --variants. With ``surnames`` a Person also yields the last word of each form,
    which widens recall and brings namesakes in; read the stories before counting them. Canon
    aliases are mostly romanized, so native-script forms still come from the records."""
    from wt.sqlite_export.build import DEFAULT_OUT, connect_ro
    path = pathlib.Path(db_path or DEFAULT_OUT)
    if not path.exists():
        raise ValueError("no canon projection at %s; build it with "
                         "py -3.13 -m wt.sqlite_export.build" % path)
    con = connect_ro(path)
    try:
        row = con.execute('SELECT name, schema FROM nodes WHERE id = ?', (node_id,)).fetchone()
        if row is None:
            raise ValueError("no canon node %s in %s" % (node_id, path))
        aliases = [a for (a,) in con.execute(
            "SELECT alias FROM node_aliases WHERE id = ? ORDER BY rowid", (node_id,))]
    finally:
        con.close()
    forms = [row[0]] + aliases
    if surnames and row[1] == "Person":
        forms += [f.split()[-1] for f in forms if len(f.split()) > 1 and "/" not in f]
    return [f for f in forms if "/" not in f]


def load_plan(path):
    """A plan CSV (label, collection, query): one search per row, so each jurisdiction gets the
    spellings of its own languages. ``collection`` takes an alias or a numeric id. Returns
    [(label, cid, alias, name, query)]; a row missing a field, or an unknown alias, is refused."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in PLAN_COLS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError("plan %s lacks column(s) %s" % (path, ", ".join(missing)))
        rows = []
        for n, r in enumerate(reader, start=2):
            vals = {c: (r.get(c) or "").strip() for c in PLAN_COLS}
            if not all(vals.values()):
                raise ValueError("plan line %d: label, collection and query are all required" % n)
            (cid, alias, name), = resolve_collections([vals["collection"]])
            rows.append((vals["label"], cid, alias, name, vals["query"]))
    if not rows:
        raise ValueError("plan %s has no rows" % path)
    return rows


def stage_query(client, query, collections, start, end, outdir, today, pulls=(), log=None,
                page_size=1000, max_pages=5, sources=()):
    """One query over several collections: a plan whose rows share the query."""
    plan = [(_label(cid, alias, name), cid, alias, name, query)
            for cid, alias, name in collections]
    return stage_plan(client, plan, start, end, outdir, today, pulls, log, page_size, max_pages,
                      sources)


def stage_plan(client, plan, start, end, outdir, today, pulls=(), log=None, page_size=1000,
               max_pages=5, sources=()):
    """Counts per plan row (compare.csv), then each requested pull for a row that matched.
    Returns (compare rows, stories). Each collection is searched on its own so its count keeps
    its own denominator; a combined search would blend jurisdictions."""
    compare, stories, leads, timeline, langs, words, attn = [], [], [], [], [], [], []
    for label, cid, alias, name, query in plan:
        cs = [cid] if cid else []          # a row with no collection is scoped by `sources`
        try:
            payload = client.total_count(query, start, end, cs, sources)
        except (KeyRejected, EgressBlocked, SchemaMismatch):
            raise
        except RuntimeError as e:
            if "returned HTTP 400" not in str(e):
                raise
            # The server refused this query (its grammar); flag the row and keep the run going.
            # Blank metrics, so every reader of the row (the digest, the printout) still works.
            compare.append({"label": label, "collection_id": cid, "alias": alias,
                            "collection": name, "relevant": "", "total": "",
                            "per_million": None, "flag": "QUERY-REFUSED", "query": query})
            if log is not None:
                log.record(SOURCE, "total-count q=%s cs=%s %s..%s" % (query, cid, start, end),
                           verdict="error", match_rule="token", note="HTTP 400: query refused")
            continue
        relevant, total = mp.normalize_count(payload)
        flag = mp.coverage_flag(relevant, total)
        compare.append({"label": label, "collection_id": cid, "alias": alias, "collection": name,
                        "relevant": relevant, "total": total,
                        "per_million": mp.per_million(relevant, total), "flag": flag,
                        "query": query})
        if log is not None:
            note = ("collection holds 0 stories in the window: structural, not an absence"
                    if flag == "NO-COVERAGE" else "of %d stories in the collection" % total)
            log.record(SOURCE, "total-count q=%s cs=%s %s..%s" % (query, cid, start, end),
                       n_results=relevant, match_rule="token", note=note)
        if not relevant:
            continue
        if "stories" in pulls:
            pages = client.story_list_all(query, start, end, cs, sources, page_size, max_pages)
            rows = mp.normalize_stories(pages)
            # Truncated only when the cap stopped paging while the last page still offered more.
            prev = pages[-2].get("pagination_token") if len(pages) > 1 else None
            truncated = len(pages) >= max_pages and more_pages(pages[-1], page_size, prev)
            where = _label(cid, alias, name) if cid else name
            for r in rows:
                r["collection_id"], r["label"] = cid, label
                leads.append(dict(mp.lead_row(r, query, where, today),
                                  collection_id=cid, label=label))
            stories.extend(rows)
            if log is not None:
                log.record(SOURCE, "story-list q=%s cs=%s" % (query, cid), n_results=len(rows),
                           match_rule="token",
                           note="pages=%d%s" % (len(pages), "; TRUNCATED" if truncated else ""),
                           reviewed=[(r["story_id"], "the headline and snippet") for r in rows[:50]])
        for pull, fn, sink, parse in (
                ("timeline", client.count_over_time, timeline, mp.normalize_timeline),
                ("languages", client.languages, langs, mp.normalize_languages),
                ("words", client.words, words, mp.normalize_words),
                ("attention", client.attention_by_source, attn, mp.normalize_attention)):
            if pull not in pulls:
                continue
            rows = parse(fn(query, start, end, cs, sources))
            sink.extend(dict(r, collection_id=cid, label=label) for r in rows)
            if log is not None:
                log.record(SOURCE, "%s q=%s cs=%s" % (pull, query, cid), n_results=len(rows),
                           match_rule="token")
    _write_csv(outdir / "compare.csv", compare, COMPARE_COLS)
    if "stories" in pulls:
        _write_csv(outdir / "stories.csv", stories, ["label", "collection_id"] + mp.STORY_COLS)
        _write_csv(outdir / "leads.csv", leads, ["label", "collection_id"] + mp.LEAD_COLS)
    for pull, rows, cols in (("timeline", timeline, TIMELINE_COLS),
                             ("languages", langs, LANG_COLS), ("words", words, WORD_COLS),
                             ("attention", attn, ATTN_COLS)):
        if pull in pulls:
            _write_csv(outdir / ("%s.csv" % pull), rows, cols)
    return compare, stories


def compare_digest(query, start, end, compare, n_stories):
    """``query`` is the run's one query, or a plan's path; each row carries its own query."""
    lines = ["# Media Cloud query", "", "query: %s" % query, "window: %s..%s" % (start, end), "",
             "| label | collection | matching | collection total | per million | flag |",
             "|---|---|---|---|---|---|"]
    for r in compare:
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            r.get("label", ""), r["collection"] or r["collection_id"], r["relevant"], r["total"],
            "" if r["per_million"] is None else r["per_million"], r["flag"]))
    lines += ["", "stories staged: %d" % n_stories, "",
              "Counts are Media Cloud's measurement of its own collections: cite the query, the "
              "collection, the window and the run date. A story is a lead (Tier C); it enters a "
              "deliverable only after it is read at the outlet, as [Secondary]. NO-COVERAGE is a "
              "structural zero. A `zero` is a hypothesis until every spelling has been tried."]
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description="Media Cloud driver (lead-emit-only).")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("--directory", metavar="NAME")
    ap.add_argument("--sources", metavar="COLLECTION_ID", type=int)
    ap.add_argument("--q", metavar="QUERY")
    ap.add_argument("--variants", nargs="+", metavar="FORM")
    ap.add_argument("--anchor", metavar="NODE_ID",
                    help="seed --variants with a canon node's name and aliases (projection)")
    ap.add_argument("--surnames", action="store_true",
                    help="with --anchor: add each Person form's last word (namesakes come in)")
    ap.add_argument("--canon-db", default=None, help="projection path (default work/canon.db)")
    ap.add_argument("--plan", metavar="CSV",
                    help="one search per row (label, collection, query) for per-language queries")
    ap.add_argument("--yo", action="store_true", help="add the ye spelling of Cyrillic yo forms")
    ap.add_argument("--ru-cases", action="store_true",
                    help="add the masculine case forms of Russian -ov/-ev/-in surnames")
    ap.add_argument("--cs", nargs="+", default=[], metavar="ID|ALIAS")
    ap.add_argument("--ss", nargs="+", default=[], type=int, metavar="ID")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--with", dest="pulls", default="",
                    help="comma list from: " + ",".join(PULLS))
    ap.add_argument("--page-size", type=int, default=1000)
    ap.add_argument("--max-pages", type=int, default=5)
    ap.add_argument("--job", default=None, help="work/mediacloud/<job>; default from the mode")
    ap.add_argument("--fetch-only", action="store_true", help="also persist the raw cache")
    ap.add_argument("--from-raw", metavar="DIR", help="replay from a raw cache (no egress)")
    ap.add_argument("--resolve-demo", action="store_true")
    ap.add_argument("--outdir", default=str(OUTDIR))
    args = ap.parse_args(argv)
    today = date.today().isoformat()
    root = pathlib.Path(args.outdir)

    if args.resolve_demo:
        client = MediaCloudClient(api_key="fixture", fetch=cache_fetch(FIXTURE_RAW),
                                  search_interval=0, min_interval=0, sleep=lambda s: None)
        out = root / "resolve_demo"
        query = mp.build_query(v for f in DEMO["variants"] for v in mp.yo_variants(f))
        try:
            compare, stories = stage_query(
                client, query, resolve_collections(DEMO["cs"]), DEMO["start"], DEMO["end"], out,
                today, DEMO["with"], SearchLog(out / "search_log.csv"),
                page_size=DEMO["page_size"])
        except SchemaMismatch as e:
            print("SCHEMA-MISMATCH STOP:", e)
            return 2
        _manifest(out)
        _digest(out, ["(frozen fixture cache; PARTIAL, not a live run)", ""] +
                compare_digest(query, DEMO["start"], DEMO["end"], compare, len(stories)))
        print("resolve-demo staged PARTIAL to %s: %s; %d stories"
              % (out, ", ".join("%s %s/%s %s" % (r["alias"], r["relevant"], r["total"], r["flag"])
                                for r in compare), len(stories)))
        return 0

    pulls = [p.strip() for p in args.pulls.split(",") if p.strip()]
    bad = [p for p in pulls if p not in PULLS]
    if bad:
        ap.error("--with takes %s; got %s" % (",".join(PULLS), ",".join(bad)))
    try:
        collections = resolve_collections(args.cs)
    except ValueError as e:
        ap.error(str(e))

    if args.from_raw:
        client = MediaCloudClient(api_key="replay", fetch=cache_fetch(args.from_raw),
                                  search_interval=0, min_interval=0, sleep=lambda s: None)
    else:
        client = MediaCloudClient()
        try:
            client.require_key()
        except ValueError as e:
            print("KEY-STOP:", e)
            return 4

    out = None
    try:
        if args.probe:
            n, titles, hit = client.probe()
            print("probe: %d stories in the probe window; known answer %s"
                  % (n, "HIT" if hit else "MISS"))
            return 0 if hit else 2
        if args.profile:
            prof = client.profile()
            rate = rate_per_minute(client.api_params())
            print("account groups=%s quota=%s; search rate %s a minute"
                  % (prof.get("groups"), prof.get("quota"), rate))
            return 0
        if args.directory:
            out = root / (args.job or "directory_" + slug(args.directory))
            pages = client.collections_all(args.directory)
            rows = mp.normalize_collections(pages)
            _write_csv(out / "collections.csv", rows, mp.COLLECTION_COLS)
            stop = _log_directory(out, "directory name %s" % args.directory, pages)
            _manifest(out)
            print("directory staged to %s: %d collections%s" % (out, len(rows), stop))
        elif args.sources:
            out = root / (args.job or "sources_%d" % args.sources)
            pages = client.sources_all(args.sources)
            rows = mp.normalize_sources(pages)
            _write_csv(out / "sources.csv", rows, mp.SOURCE_COLS)
            stop = _log_directory(out, "sources of collection %d" % args.sources, pages)
            _manifest(out)
            blank = sum(1 for r in rows if not r["pub_country"])
            print("sources staged to %s: %d sources (%d with no publication country)%s"
                  % (out, len(rows), blank, stop))
        elif args.plan:
            if not (args.start and args.end):
                ap.error("--start and --end are required with --plan")
            try:
                plan = load_plan(args.plan)
            except ValueError as e:
                ap.error(str(e))
            out = root / (args.job or "plan_" + slug(pathlib.Path(args.plan).stem))
            compare, stories = stage_plan(client, plan, args.start, args.end, out, today, pulls,
                                          SearchLog(out / "search_log.csv"), args.page_size,
                                          args.max_pages)
            _manifest(out)
            _digest(out, compare_digest("plan " + str(args.plan), args.start, args.end, compare,
                                        len(stories)))
            for r in compare:
                print("%-24s %-12s %7s / %-9s %9s  %s" % (
                    r["label"][:24], r["collection_id"], r["relevant"], r["total"],
                    "" if r["per_million"] is None else r["per_million"], r["flag"]))
            print("staged to %s" % out)
        elif args.q or args.variants or args.anchor:
            if not (args.start and args.end):
                ap.error("--start and --end are required with --q, --variants or --anchor")
            if not (collections or args.ss):
                ap.error("scope the search with --cs or --ss")
            if args.anchor:
                try:
                    args.variants = anchor_forms(args.anchor, args.canon_db, args.surnames) + \
                        list(args.variants or [])
                except ValueError as e:
                    print("ANCHOR-STOP:", e)
                    return 2
            if args.variants:
                forms = [c for f in args.variants
                         for c in (mp.ru_surname_forms(f) if args.ru_cases else [f])]
                forms = [v for f in forms for v in (mp.yo_variants(f) if args.yo else [f])]
                query = mp.build_query(forms)
            else:
                query = args.q
            out = root / (args.job or slug(args.anchor or query))
            if collections:
                plan = [(_label(cid, alias, name), cid, alias, name, query)
                        for cid, alias, name in collections]
            else:
                # Scoped by source ids alone: one row, through the same pulls as a collection.
                where = "sources %s" % ",".join(map(str, args.ss))
                plan = [(where, None, "", where, query)]
            compare, stories = stage_plan(
                client, plan, args.start, args.end, out, today, pulls,
                SearchLog(out / "search_log.csv"), args.page_size, args.max_pages, args.ss)
            _manifest(out)
            _digest(out, compare_digest(query, args.start, args.end, compare, len(stories)))
            for r in compare:
                print("%-12s %-45s %7s / %-9s %8s  %s" % (
                    r["collection_id"], (r["collection"] or "")[:45], r["relevant"], r["total"],
                    "" if r["per_million"] is None else r["per_million"], r["flag"]))
            print("staged to %s" % out)
        else:
            ap.error("one of --probe, --profile, --directory, --sources, --q, --variants, "
                     "--anchor, --plan, --resolve-demo")
        if args.fetch_only and not args.from_raw and out is not None:
            index, _ = write_raw_cache(client.raw, out / "raw")
            print("raw cache: %d requests under %s (sha256 manifest written)"
                  % (len(index), out / "raw"))
    except KeyRejected as e:
        print("KEY-STOP:", e)
        print("search.mediacloud.org refused the token read as %s. Check the token on the "
              "account page; never paste it into a command line." % client.key_env_name)
        return 4
    except EgressBlocked as e:
        print("EGRESS-STOP:", e)
        print("search.mediacloud.org is not reachable from this lane. Report the blocked host; do "
              "not route around it. Run on a local machine with --fetch-only, then --from-raw here.")
        return 3
    except SchemaMismatch as e:
        print("SCHEMA-MISMATCH STOP:", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
