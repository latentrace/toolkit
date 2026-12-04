"""SAM.gov driver: look up entity registrations by UEI or name and search the exclusions list,
staging flat rows for a reviewer. Lead-emit-only: NO canon write, NO merge, NO mint. Operator
guide: docs/sources/SAM_README.md.

Modes:
  --probe                     key + egress + two known-answer calls (entity, exclusion).
  --uei U1,U2 | --uei-file F  registrations for the UEIs (ten a call), staged to entities.csv;
                              --with-exclusions also pulls the exclusion records of any entity
                              whose registration carries exclusionStatusFlag Y.
  --name "<legal name>"       registrations by legal business name (--max-pages, default 2).
  --exclusions-q "<text>"     search the exclusions list (--max-pages, default 2).
  --exclusions-uei U1,U2      the exclusion records for each UEI.
  --fetch-only                with any mode: persist the raw cache (index + sha256 manifest).
  --from-raw <dir>            replay from a raw cache (no egress, no key).
  --resolve-demo              replay the frozen fixture cache into work/sam/resolve_demo.

Every query lands in work/sam/<job>/search_log.csv. A zero is bounded by the query and the
registry's as-of moment, never an absence in the world. Exit codes: 2 SchemaMismatch or a probe
MISS, 3 EGRESS-STOP, 4 KEY-STOP (missing key or HTTP 401), 5 QUOTA-STOP (HTTP 429, not retried).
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
from wt.sources._base.searchlog import SearchLog
from wt.sources.sam import sam_parse as spz
from wt.sources.sam.sam_client import (PAGE_SIZE, PROBE_EXCL_UEI, PROBE_UEI, QuotaExhausted,
                                       SamClient)

OUTDIR = paths.WORK / "sam"
FIXTURE_RAW = paths.ROOT / "tests" / "fixtures" / "sam" / "raw"
SOURCE = "sam"
UEI_RE = re.compile(r"^[A-Z0-9]{12}$")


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
        json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8", newline="\n")


def read_ueis(text=None, path=None):
    """UEIs from a comma list or a CSV with a `uei` column; each must be 12 characters."""
    ueis = []
    if text:
        ueis += [u.strip().upper() for u in text.split(",") if u.strip()]
    if path:
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if rows and "uei" not in rows[0]:
            raise SystemExit("UEI file needs a header with a `uei` column")
        ueis += [(r.get("uei") or "").strip().upper() for r in rows if (r.get("uei") or "").strip()]
    bad = [u for u in ueis if not UEI_RE.match(u)]
    if bad:
        raise SystemExit("not a 12-character UEI: %s" % ", ".join(bad[:5]))
    return list(dict.fromkeys(ueis))


def stage_ueis(client, ueis, outdir, with_exclusions=False, log=None):
    """Look up UEIs ten to a call and stage what came back. A QUOTA-STOP part way stages the
    batches already fetched, lists the UEIs never asked in not_asked.csv, and re-raises, so a
    low daily allowance spends no call twice."""
    pages, asked, quota = [], [], None
    for i in range(0, len(ueis), PAGE_SIZE):
        batch = ueis[i:i + PAGE_SIZE]
        try:
            pages.append(client.entities(ueis=batch))
        except QuotaExhausted as e:
            quota = e
            break
        asked += batch
    rows = spz.normalize_entities(pages)
    found = {r["uei"] for r in rows}
    if log is not None:
        for u in asked:
            log.record(SOURCE, "entity uei %s" % u, n_results=1 if u in found else 0,
                       note="" if u in found else "no registration returned for this UEI")
    _write_csv(outdir / "entities.csv", rows, spz.ENTITY_COLUMNS)
    missing = [u for u in asked if u not in found]
    not_asked = [u for u in ueis if u not in set(asked)]
    if not_asked:
        _write_csv(outdir / "not_asked.csv", [{"uei": u, "reason": "QUOTA-STOP"} for u in not_asked],
                   ["uei", "reason"])
    excl = []
    if with_exclusions and quota is None:
        for r in rows:
            if r["exclusion_status_flag"].upper() == "Y":
                try:
                    excl += stage_exclusions(client, outdir, uei=r["uei"], log=log, write=False)
                except QuotaExhausted as e:
                    quota = e
                    break
        _write_csv(outdir / "exclusions.csv", excl, spz.EXCLUSION_COLUMNS)
    if quota is not None:
        _manifest(outdir)
        raise quota
    return rows, missing, excl


def stage_name(client, name, outdir, max_pages=2, log=None):
    pages = client.entities_by_name(name, max_pages=max_pages)
    rows = spz.normalize_entities(pages)
    tot = spz.total(pages)
    if log is not None:
        log.record(SOURCE, "entity legalBusinessName %s" % name, n_results=tot or 0,
                   note="staged %d%s" % (len(rows), "; TRUNCATED" if tot and len(rows) < tot else ""))
    _write_csv(outdir / "entities.csv", rows, spz.ENTITY_COLUMNS)
    return rows, tot


def stage_exclusions(client, outdir, q=None, uei=None, max_pages=2, log=None, write=True):
    pages = client.exclusions_search(q=q, uei=uei, max_pages=max_pages)
    rows = spz.normalize_exclusions(pages)
    tot = spz.total(pages)
    if log is not None:
        log.record(SOURCE, "exclusions %s" % ("uei %s" % uei if uei else "q %s" % q),
                   n_results=tot or 0,
                   note="staged %d%s" % (len(rows), "; TRUNCATED" if tot and len(rows) < tot else ""))
    if write:
        _write_csv(outdir / "exclusions.csv", rows, spz.EXCLUSION_COLUMNS)
    return rows


def _digest(outdir, lines):
    lines = lines + ["", "SAM.gov registrations and exclusions are Tier A at GSA. A name hit is a "
                     "lead: the UEI or CAGE code is the identity key, never the name."]
    (outdir / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _replay_client(raw_dir):
    return SamClient(api_key="replay", fetch=cache_fetch(raw_dir), min_interval=0,
                     sleep=lambda s: None)


def main(argv=None):
    ap = argparse.ArgumentParser(description="SAM.gov driver (lead-emit-only).")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--uei")
    ap.add_argument("--uei-file")
    ap.add_argument("--with-exclusions", action="store_true")
    ap.add_argument("--name")
    ap.add_argument("--exclusions-q")
    ap.add_argument("--exclusions-uei")
    ap.add_argument("--max-pages", type=int, default=2)
    ap.add_argument("--job", default=None, help="work/sam/<job>; default from the mode")
    ap.add_argument("--fetch-only", action="store_true")
    ap.add_argument("--from-raw", metavar="DIR")
    ap.add_argument("--resolve-demo", action="store_true")
    ap.add_argument("--outdir", default=str(OUTDIR))
    args = ap.parse_args(argv)
    today = date.today().isoformat()
    root = pathlib.Path(args.outdir)

    if args.resolve_demo:
        client = _replay_client(FIXTURE_RAW)
        out = root / "resolve_demo"
        log = SearchLog(out / "search_log.csv")
        try:
            rows, missing, excl = stage_ueis(client, [PROBE_UEI], out,
                                             with_exclusions=True, log=log)
            ex = stage_exclusions(client, out / "exclusions_uei", uei=PROBE_EXCL_UEI, log=log)
        except SchemaMismatch as e:
            print("SCHEMA-MISMATCH STOP:", e)
            return 2
        _manifest(out)
        _digest(out, ["# SAM.gov resolve-demo (frozen fixture cache; PARTIAL, not a live run)", "",
                      "entities: %d; missing: %d; exclusions by UEI: %d" % (len(rows), len(missing),
                                                                             len(ex))])
        print("resolve-demo staged PARTIAL to %s: %d entities, %d exclusion rows"
              % (out, len(rows), len(ex)))
        return 0

    if args.from_raw:
        client = _replay_client(args.from_raw)
    else:
        client = SamClient()
        try:
            client.require_key()
        except ValueError as e:
            print("KEY-STOP:", e)
            return 4

    out = None
    try:
        if args.probe:
            ent_hit, exc_hit, detail = client.probe()
            print("probe: entity %s -> %s (%s); exclusion %s -> %s (%s)"
                  % (PROBE_UEI, "HIT" if ent_hit else "MISS", detail["entity"],
                     PROBE_EXCL_UEI, "HIT" if exc_hit else "MISS", detail["exclusion"]))
            return 0 if (ent_hit and exc_hit) else 2
        if args.uei or args.uei_file:
            ueis = read_ueis(args.uei, args.uei_file)
            out = root / (args.job or "uei_%s" % today)
            log = SearchLog(out / "search_log.csv")
            rows, missing, excl = stage_ueis(client, ueis, out, args.with_exclusions, log)
            _manifest(out)
            _digest(out, ["# SAM.gov registrations by UEI", "",
                          "UEIs asked: %d; registrations returned: %d; none returned for: %s"
                          % (len(ueis), len(rows), ", ".join(missing) or "(none)"),
                          "entities flagged as excluded: %d; exclusion rows staged: %d"
                          % (sum(r["exclusion_status_flag"].upper() == "Y" for r in rows), len(excl))])
            print("staged %d registrations for %d UEIs to %s%s"
                  % (len(rows), len(ueis), out, "; none for %s" % missing if missing else ""))
        elif args.name:
            out = root / (args.job or "name_%s" % slug(args.name))
            rows, tot = stage_name(client, args.name, out, args.max_pages,
                                   SearchLog(out / "search_log.csv"))
            _manifest(out)
            _digest(out, ["# SAM.gov registrations by name", "", "legalBusinessName: %s" % args.name,
                          "staged %d of %s" % (len(rows), tot)])
            print("staged %d of %s registrations to %s" % (len(rows), tot, out))
        elif args.exclusions_q or args.exclusions_uei:
            out = root / (args.job or "exclusions_%s" % slug(args.exclusions_q or args.exclusions_uei))
            log = SearchLog(out / "search_log.csv")
            rows = []
            if args.exclusions_q:
                rows += stage_exclusions(client, out, q=args.exclusions_q,
                                         max_pages=args.max_pages, log=log, write=False)
            for u in read_ueis(args.exclusions_uei) if args.exclusions_uei else []:
                rows += stage_exclusions(client, out, uei=u, log=log, write=False)
            _write_csv(out / "exclusions.csv", rows, spz.EXCLUSION_COLUMNS)
            _manifest(out)
            _digest(out, ["# SAM.gov exclusions", "", "rows staged: %d" % len(rows)])
            print("staged %d exclusion rows to %s" % (len(rows), out))
        else:
            ap.error("one of --probe, --uei, --uei-file, --name, --exclusions-q, --exclusions-uei, "
                     "--resolve-demo")
        if args.fetch_only and not args.from_raw and out is not None:
            index, _ = write_raw_cache(client.raw, out / "raw")
            print("raw cache: %d requests under %s (sha256 manifest written)" % (len(index), out / "raw"))
    except QuotaExhausted as e:
        print("QUOTA-STOP:", e)
        if out is not None and client.raw:
            if args.fetch_only and not args.from_raw:
                index, _ = write_raw_cache(client.raw, out / "raw")
                print("raw cache: %d requests fetched before the stop, under %s" % (len(index),
                                                                                      out / "raw"))
            print("partial stage under %s; UEIs never asked are in not_asked.csv" % out)
        print("The SAM.gov key's daily allowance is spent. Do not retry today; the allowance "
              "resets the next day (docs/sources/SAM_README.md, Access).")
        return 5
    except KeyRejected as e:
        print("KEY-STOP:", e)
        print("api.sam.gov refused the key read as %s." % client.key_env_name)
        return 4
    except EgressBlocked as e:
        print("EGRESS-STOP:", e)
        print("api.sam.gov is not reachable from this lane. Report the blocked host; do not route "
              "around it. Run on a local machine with --fetch-only, then --from-raw here.")
        return 3
    except SchemaMismatch as e:
        print("SCHEMA-MISMATCH STOP:", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
