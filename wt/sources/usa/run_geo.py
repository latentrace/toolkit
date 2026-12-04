"""run_geo -- USAspending obligations by state, county, district or country, to a CSV under work/.

    python3 -m wt.sources.usa.run_geo --fy 2024 --layer state                  # contracts, place of performance
    python3 -m wt.sources.usa.run_geo --fy 2024 --layer county --state VA,MD   # counties of two states
    python3 -m wt.sources.usa.run_geo --fy 2024 --layer district --kind grants
    python3 -m wt.sources.usa.run_geo --fy 2024 --recipient "Acme Corp" --layer state
    python3 -m wt.sources.usa.run_geo --fy 2024 --probe    # the live gate: unfiltered state table vs usa_geo's floors
    python3 -m wt.sources.usa.run_geo --fy 2024 --plan     # print the request, make none

catalogue row GOVM-01 (Tier A, keyless). Retrieval only: nothing here reads
or writes canonical. Each run writes the table (``<out>.csv``) and a sidecar (``<out>.json``) holding the
request body, the API's own messages, the fetch date and the row count, so a figure traces to the call.
Dry runs and tests write to throwaway paths, never the live default (``work/usa_geo/``).

Exit 0 done (or --plan), 1 the --probe gate missed (the table is not trusted; read it as a wrong call,
never a quiet year), 2 a usage error. Not run live from the remote lane: the session network policy denies
api.usaspending.gov, and the USASpending README records a TLS failure on a local machine. The first live
--probe is owed.
"""
import argparse
import csv
import datetime as _dt
import json
import sys
from pathlib import Path

from wt import paths
from wt.sources.usa.usa_client import BASE, CONTRACT_CODES, GRANT_CODES, UsaClient
from wt.sources.usa.usa_geo import (GEO_COLUMNS, GEO_LAYERS, GEO_SCOPES, SPENDING_BY_GEOGRAPHY,
                                    SPENDING_LEVELS, geography_body, state_gate_failures)

OUT_DIR = paths.WORK / "usa_geo"
KINDS = ("contracts", "grants", "all")


def award_codes(kind):
    return {"contracts": CONTRACT_CODES, "grants": GRANT_CODES, "all": None}[kind]


def default_out(layer, scope, fiscal_year, kind, states=None):
    tag = "_".join(p for p in (layer, "pop" if scope == "place_of_performance" else "recip",
                               "fy%s" % fiscal_year, kind, "-".join(states or [])) if p)
    return OUT_DIR / ("%s.csv" % tag)


def _amount_key(row):
    return (row["amount"] is None, -(row["amount"] or 0.0))


def write_outputs(geoset, out, kind, fiscal_year, fetched):
    """The table at ``out`` (sorted by amount, largest first) and the sidecar at ``out`` + .json."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=GEO_COLUMNS)
        w.writeheader()
        for r in sorted(geoset.rows, key=_amount_key):
            w.writerow({c: ("" if r[c] is None else r[c]) for c in GEO_COLUMNS})
    side = out.with_suffix(".json")
    with open(side, "w", encoding="utf-8", newline="") as fh:
        json.dump({"source": "GOVM-01 USAspending", "endpoint": "POST " + BASE + SPENDING_BY_GEOGRAPHY,
                   "fetched": fetched, "kind": kind, "fiscal_year": fiscal_year, "request": geoset.body,
                   "echoed": {"scope": geoset.scope, "geo_layer": geoset.geo_layer,
                              "spending_level": geoset.spending_level},
                   "api_messages": geoset.messages, "rows": len(geoset.rows)}, fh, indent=2)
        fh.write("\n")
    return out, side


def _split(text):
    return [p.strip() for p in (text or "").split(",") if p.strip()]


def main(argv=None, client_factory=None, today=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--fy", type=int, required=True, help="federal fiscal year (Oct to Sep)")
    ap.add_argument("--layer", choices=GEO_LAYERS, default="state")
    ap.add_argument("--scope", choices=GEO_SCOPES, default="place_of_performance")
    ap.add_argument("--kind", choices=KINDS, default="contracts")
    ap.add_argument("--state", help="comma two-letter state codes to limit to")
    ap.add_argument("--recipient", help="recipient search text")
    ap.add_argument("--agency", action="append", help="awarding toptier agency name (repeatable)")
    ap.add_argument("--spending-level", choices=SPENDING_LEVELS)
    ap.add_argument("--out", help="CSV path (default work/usa_geo/...); the sidecar sits beside it")
    ap.add_argument("--plan", action="store_true", help="print the request and the output path; make none")
    ap.add_argument("--probe", action="store_true",
                    help="live gate: the unfiltered state / place-of-performance / contract table, checked")
    a = ap.parse_args(argv)
    states = [x.upper() for x in _split(a.state)]
    if a.probe:
        a.layer, a.scope, a.kind = "state", "place_of_performance", "contracts"
        states, a.recipient, a.agency, a.spending_level = [], None, None, None
    kw = dict(geo_layer=a.layer, scope=a.scope, fiscal_year=a.fy, codes=award_codes(a.kind),
              recipient_search_text=a.recipient, agencies=a.agency, states=states,
              spending_level=a.spending_level)
    out = a.out or default_out(a.layer, a.scope, a.fy, a.kind, states)
    if a.plan:
        body = geography_body(**{("award_type_codes" if k == "codes" else k): v for k, v in kw.items()})
        print("NO REQUEST MADE (--plan)\nwould POST /api/v2/search/spending_by_geography/\n"
              + json.dumps(body, indent=2) + "\nwould write %s" % out)
        return 0
    client = (client_factory or UsaClient)()
    geoset = client.geography(**kw)
    fetched = (today or _dt.date.today()).isoformat()
    csv_path, side = write_outputs(geoset, out, a.kind, a.fy, fetched)
    print("%d rows -> %s (+ %s)" % (len(geoset.rows), csv_path, side.name))
    for m in geoset.messages:
        print("API message:", m)
    if a.probe:
        failures = state_gate_failures(geoset)
        if failures:
            print("PROBE: FAIL -- the table is not trusted; do not read it as a quiet year")
            for f in failures:
                print("  -", f)
            return 1
        print("PROBE: PASS (%d states and territories, floors in usa_geo met)" % len(geoset.rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
