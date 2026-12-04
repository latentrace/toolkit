"""Census Bureau geocoder driver: addresses to the jurisdictions whose recorder, assessor or parcel layer
holds them (catalogue NET-52). Lead-emit-only: NO canon write. Operator guide:
docs/sources/CENSUS_GEOCODER_README.md. Built after WhatsMyLA's
address-in-context idea (github.com/stiles, read as data).

Modes:
  --probe               the known-answer probe: 1600 Pennsylvania Avenue NW lands in county 11001
                        (District of Columbia); a miss is a STOP.
  --address TEXT        one address to work/censusgeo/<date>/address_<slug>/jurisdictions.csv.
  --addresses CSV       many (columns label,address) to work/censusgeo/<date>/batch_<slug>/.
  --fetch-only          with any mode: persist the raw cache (index + sha256 manifest).
  --from-raw DIR        replay from a raw cache (no egress).
  --resolve-demo        replay the frozen synthetic fixture (tests/fixtures/censusgeo/raw).

A match places text the geocoder could read on its address ranges; it is not proof anyone lives or owns
there. A no_match is the geocoder not reading the text, never "no such address". A tie is reported with
every candidate and never chosen between.

Exit codes: 2 SchemaMismatch or a probe MISS; 3 EGRESS-STOP.
"""
import argparse
import csv
import hashlib
import pathlib
import re
import sys
import urllib.parse
from datetime import date

from wt import paths
from wt.sources._base.listing import write_listing
from wt.sources._base.rawcache import (EgressBlocked, PacedClient, SchemaMismatch, cache_fetch,
                                       write_raw_cache)
from wt.sources._base.searchlog import SearchLog
from wt.sources.ckan.ckan_parse import pinned_host
from wt.sources.censusgeo import geo_parse as gp

HOST = "geocoding.geo.census.gov"
BASE = "https://%s/geocoder/geographies/onelineaddress" % HOST
BENCHMARK, VINTAGE = "Public_AR_Current", "Current_Current"
OUTDIR = paths.WORK / "censusgeo"
FIXTURE_RAW = paths.ROOT / "tests" / "fixtures" / "censusgeo" / "raw"
SOURCE = "censusgeo"
PROBE_ADDRESS = "1600 Pennsylvania Avenue NW, Washington, DC 20500"
PROBE_COUNTY = "11001"
DEMO = [("demo-probe", PROBE_ADDRESS), ("demo-tie", "100 Courthouse Sq, Demo, LA"),
        ("demo-none", "1 Nowhere Rd, Nowhere")]


class GeoClient(PacedClient):
    """PacedClient reaching only the geocoder's host over HTTPS."""

    def _request(self, url, method="GET", body=None, headers=None):
        if not pinned_host(url, {HOST})[1]:
            raise EgressBlocked("censusgeo: a request left %s (refused before the fetch)" % HOST)
        return super()._request(url, method, body, headers)

    def geocode(self, address):
        return gp.parse(self.get_json(address_url(address)))


def address_url(address):
    return "%s?%s" % (BASE, urllib.parse.urlencode(
        [("address", address), ("benchmark", BENCHMARK), ("format", "json"), ("vintage", VINTAGE)]))


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return s[:48] or "job"


def _client(from_raw=None, resolve_demo=False):
    if resolve_demo or from_raw:
        return GeoClient(fetch=cache_fetch(FIXTURE_RAW if resolve_demo else from_raw), min_interval=0,
                         sleep=lambda s: None)
    return GeoClient(min_interval=1.0)


def probe(client):
    """(hit, detail): the probe address must match once and land in county PROBE_COUNTY."""
    matches = client.geocode(PROBE_ADDRESS)
    counties = sorted({m["county_geoid"] for m in matches})
    hit = len(matches) == 1 and counties == [PROBE_COUNTY]
    return hit, "%d match(es); county %s" % (len(matches), ", ".join(counties) or "none")


def stage(client, pairs, out, today):
    log = SearchLog(out / "search_log.csv")
    rows = []
    for label, address in pairs:
        matches = client.geocode(address)
        rows += gp.rows_for(label, address, matches)
        log.record(SOURCE, address, n_results=len(matches), match_rule="fuzzy",
                   note="%s; %d candidate(s)" % ("tie" if len(matches) > 1 else
                                                  "match" if matches else "no_match", len(matches)))
    out.mkdir(parents=True, exist_ok=True)
    path = out / "jurisdictions.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=gp.COLUMNS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in gp.COLUMNS})
    data = path.read_bytes()
    write_listing(out / ("listing_%s.csv" % today), [{
        "name": "jurisdictions.csv", "url": BASE, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
        "date": today, "type": "csv", "container": "Census geocoder (%s, %s)" % (BENCHMARK, VINTAGE)}])
    counts = {}
    for label in dict(pairs):
        st = next((r["status"] for r in rows if r["label"] == label), "no_match")
        counts[st] = counts.get(st, 0) + 1
    lines = ["# Census geocoder %s" % today, "",
             "addresses: %d; %s" % (len(pairs), ", ".join("%s %d" % kv for kv in sorted(counts.items()))),
             "counties: %s" % (", ".join(sorted({r["county_geoid"] for r in rows if r.get("county_geoid")})) or "none"),
             "", "A match is the geocoder reading the text onto its address ranges, not proof of residence or "
             "ownership; a no_match is not an absence; a tie is never chosen between. The county tells whose "
             "recorder, assessor and parcel layer (ASSET-09, ASSET-12) to read next."]
    (out / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return rows


def _read_pairs(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [(r.get("label") or r.get("address"), r["address"]) for r in csv.DictReader(f)
                if (r.get("address") or "").strip()]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Census geocoder driver (lead-emit-only).")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--address")
    ap.add_argument("--addresses", metavar="CSV")
    ap.add_argument("--fetch-only", action="store_true")
    ap.add_argument("--from-raw", metavar="DIR")
    ap.add_argument("--resolve-demo", action="store_true")
    ap.add_argument("--outdir", default=str(OUTDIR))
    args = ap.parse_args(argv)
    today = date.today().isoformat()
    root = pathlib.Path(args.outdir)
    client = _client(args.from_raw, args.resolve_demo)
    out = None
    try:
        if args.resolve_demo:
            out = root / "resolve_demo"
            hit, detail = probe(client)
            if not hit:
                print("PROBE MISS:", detail)
                return 2
            rows = stage(client, DEMO, out, today)
            print("resolve-demo staged %d row(s) to %s; probe HIT (%s)" % (len(rows), out, detail))
            return 0
        if args.probe:
            hit, detail = probe(client)
            print("probe: %s (%s)" % ("HIT" if hit else "MISS", detail))
            out = root / today / "probe"
            return 0 if hit else 2
        if args.address or args.addresses:
            pairs = [("address", args.address)] if args.address else _read_pairs(args.addresses)
            out = root / today / (("address_" + slug(args.address)) if args.address
                                  else ("batch_" + slug(pathlib.Path(args.addresses).stem)))
            rows = stage(client, pairs, out, today)
            print("geocoded %d address(es) to %s (%d row(s))" % (len(pairs), out, len(rows)))
            return 0
        ap.error("one of --probe, --address, --addresses, --resolve-demo")
    except EgressBlocked as e:
        print("EGRESS-STOP:", e)
        print("%s is not reachable from this lane. Report it; do not route around it. Run --fetch-only "
              "on a local machine, then --from-raw here." % HOST)
        return 3
    except SchemaMismatch as e:
        print("SCHEMA-MISMATCH STOP:", e)
        return 2
    finally:
        if args.fetch_only and out is not None and not args.from_raw:
            index, _ = write_raw_cache(client.raw, out / "raw")
            print("raw cache: %d requests under %s" % (len(index), out / "raw"))


if __name__ == "__main__":
    sys.exit(main())
