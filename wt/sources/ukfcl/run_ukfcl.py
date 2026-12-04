"""UK Find Case Law driver: search a name as a quoted phrase, with its spelling variants, and hold
the index entries. Lead-emit-only: NO canon write, NO match against canon, NO mint, and no
judgment is fetched. Operator guide: docs/sources/UKFCL_README.md. Catalogue row LEGAL-27.

Modes:
  --probe                    the known-answer control ("Supreme Court": at least 20 entries on
                             page 1); one call, nothing staged.
  --search NAME              the control first (a miss voids the run, exit 2), then NAME as a quoted
                             phrase; page 1 of the feed only, with "page 1 of N" in the log note
                             when more remain.
    --variants               also query the spellings wt.sources._base.name_variants makes of NAME
                             (surname-first order, no middle name, initials, hyphen and apostrophe
                             forms, Latin readings of a non-Latin name). Each is logged with
                             variant_of set to the base query, so the search record shows what each
                             variant found that no other did. A hit on a variant is a lead and
                             names the variant that found it; it is never evidence that two records
                             are one person.
    --max-variants N         at most N queries for the name, base included (default 12); the Latin
                             readings of a non-Latin name and the name without its middle names
                             come first.
  --from-raw DIR             replay a raw cache written by an earlier live run (no egress).
  --outdir DIR               default work/ukfcl; the run writes search_<name>/ with results.csv,
                             search_log.csv, search_record.md and raw/ (index.json, sha256 manifest).

Exit codes: 2 a control MISS, a SCHEMA-MISMATCH (a reply that is not an Atom feed is never an empty
result) or a raw-cache miss; 3 EGRESS-STOP.
"""
import argparse
import csv
import pathlib
import re
import sys

from wt import paths
from wt.sources._base import name_variants as nv
from wt.sources._base.rawcache import EgressBlocked, SchemaMismatch, cache_fetch, write_raw_cache
from wt.sources._base.searchlog import SearchLog, write_search_record
from wt.sources.ukfcl import ukfcl_parse as up
from wt.sources.ukfcl.ukfcl_client import PROBE_MIN, PROBE_PHRASE, UkfclClient

OUTDIR = paths.WORK / "ukfcl"
SOURCE = "uk_find_case_law"
DEFAULT_MAX_VARIANTS = 12
# Which variants to keep when the cap bites. A UK judgment is Latin script, so the readings of a
# non-Latin name come before everything else; the name without its middle names is the form a
# judgment most often prints; the surname-first forms ("Doe, Jane") come last.
PRIORITY = ("as_written", "fold", "reading", "no_middle", "punctuation", "initials", "order")


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return s[:48] or "job"


def quoted(phrase):
    return '"%s"' % " ".join((phrase or "").replace('"', " ").split())


def plan(name, variants=False, max_variants=DEFAULT_MAX_VARIANTS):
    """[(phrase, kind)] to query for `name`, the name as written first."""
    base = " ".join((name or "").split())
    if not variants or max_variants <= 1:
        return [(base, "as_written")]
    rank = {k: i for i, k in enumerate(PRIORITY)}
    ordered = sorted(nv.variants(base), key=lambda v: rank.get(v.kind, len(PRIORITY)))
    return [(v.text, v.kind) for v in ordered[:max(1, max_variants)]]


def control(client, log=None):
    """Run the known-answer control. Returns (hit, entry count)."""
    feed = up.parse_feed(client.feed(PROBE_PHRASE))
    n = len(feed.entries)
    if log is not None:
        log.record(SOURCE, quoted(PROBE_PHRASE), n_results=n, match_rule="contains",
                   note="CONTROL; need >= %d" % PROBE_MIN if n < PROBE_MIN else "CONTROL")
    return n >= PROBE_MIN, n


def _note(kind, feed):
    parts = ["kind=%s" % kind]
    if feed.has_next or (feed.last_page or 0) > 1:
        parts.append("page 1 of %s; later pages not read" % (feed.last_page or "more"))
    return "; ".join(parts)


def stage_search(client, name, outdir, log, variants=False, max_variants=DEFAULT_MAX_VARIANTS):
    """Query each planned phrase, log it, and write results.csv. Returns the result rows."""
    base_q = quoted(name)
    rows = []
    for phrase, kind in plan(name, variants, max_variants):
        feed = up.parse_feed(client.feed(phrase))
        q = quoted(phrase)
        log.record(SOURCE, q, n_results=len(feed.entries), match_rule="contains",
                   variant_of="" if q == base_q else base_q,
                   reviewed=[(e.slug, "the index entry") for e in feed.entries if e.slug],
                   note=_note(kind, feed))
        for e in feed.entries:
            rows.append({"query": q, "variant_of": "" if q == base_q else base_q, "kind": kind,
                         "slug": e.slug, "citation": e.citation, "title": e.title,
                         "court": e.court, "published": e.published, "url": e.url})
    outdir = pathlib.Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    with open(outdir / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=up.COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    write_search_record(log.path, entity=name)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="UK Find Case Law driver (lead-emit-only).")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--search", metavar="NAME")
    ap.add_argument("--variants", action="store_true")
    ap.add_argument("--max-variants", type=int, default=DEFAULT_MAX_VARIANTS)
    ap.add_argument("--from-raw", metavar="DIR")
    ap.add_argument("--outdir", default=str(OUTDIR))
    args = ap.parse_args(argv)
    if not args.probe and not (args.search or "").strip():
        ap.error("one of --probe, --search")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.from_raw:
        client = UkfclClient(fetch=cache_fetch(args.from_raw), min_interval=0, sleep=lambda s: None)
    else:
        client = UkfclClient()
    try:
        if args.probe:
            hit, n = control(client)
            print("probe: %r -> %s (%d entries on page 1; need %d)"
                  % (PROBE_PHRASE, "HIT" if hit else "MISS", n, PROBE_MIN))
            return 0 if hit else 2
        out = pathlib.Path(args.outdir) / ("search_%s" % slug(args.search))
        log = SearchLog(out / "search_log.csv")
        hit, n = control(client, log)
        if not hit:
            print("STOP: control %r returned %d entries (need %d); the source is void for this run, "
                  "so no zero from it counts." % (PROBE_PHRASE, n, PROBE_MIN))
            return 2
        rows = stage_search(client, args.search, out, log, args.variants, args.max_variants)
        found = sorted({r["slug"] for r in rows})
        print("%d queries, %d entries (%d distinct) held under %s"
              % (len(plan(args.search, args.variants, args.max_variants)), len(rows), len(found), out))
        if not args.from_raw:
            index, _ = write_raw_cache(client.raw, out / "raw")
            print("raw cache: %d requests under %s" % (len(index), out / "raw"))
    except EgressBlocked as e:
        print("EGRESS-STOP:", e)
        print("caselaw.nationalarchives.gov.uk is not reachable from this lane. Report the blocked "
              "host; do not route around it. Run the search on a local machine, then replay it with "
              "--from-raw.")
        return 3
    except SchemaMismatch as e:
        print("SCHEMA-MISMATCH STOP:", e)
        return 2
    except RuntimeError as e:
        print("STOP:", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
