"""Build the frozen Census geocoder raw cache under tests/fixtures/censusgeo/raw/ (not a test).

SYNTHETIC answers, shaped to the geocoder's documented ``onelineaddress`` JSON (fitnr/censusgeocode docs,
read through Context7 on 2026-10-29), not read from geocoding.geo.census.gov. The probe answer uses the
District of Columbia's fixed codes (state 11, county 11001); the other two addresses are fictional ("Demo
Parish", GEOIDs 22998 and 22999) and plant a tie and a no-match. Replace with live bytes on a local machine
(`--probe --fetch-only`) before NET-52 moves off `candidate`.

    python3 tests/fixtures/censusgeo/_build.py
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from wt.sources._base.rawcache import request_key, write_raw_cache  # noqa
from wt.sources.censusgeo.run_censusgeo import DEMO, address_url  # noqa

HERE = pathlib.Path(__file__).resolve().parent
RAW = HERE / "raw"


def _match(addr, x, y, state, county, county_geoid, place=None, cd=None):
    geos = {"States": [{"NAME": state[0], "STUSAB": state[1], "GEOID": state[2]}],
            "Counties": [{"NAME": county, "GEOID": county_geoid}],
            "Census Tracts": [{"GEOID": county_geoid + "000100"}]}
    if place:
        geos["Incorporated Places"] = [{"NAME": place[0], "GEOID": place[1]}]
    if cd:
        geos["119th Congressional Districts"] = [{"NAME": cd[0], "GEOID": cd[1]}]
    return {"matchedAddress": addr, "coordinates": {"x": x, "y": y},
            "tigerLine": {"tigerLineId": "0", "side": "L"}, "geographies": geos}


def _result(matches):
    return {"result": {"input": {"benchmark": {"benchmarkName": "Public_AR_Current"},
                                 "vintage": {"vintageName": "Current_Current"}},
                       "addressMatches": matches}}


def demo_responses():
    dc = ("District of Columbia", "DC", "11")
    demo = ("Louisiana", "LA", "22")
    return {
        address_url(DEMO[0][1]): _result([_match("1600 PENNSYLVANIA AVE NW, WASHINGTON, DC, 20500", -77.0365,
                                                 38.8977, dc, "District of Columbia", "11001",
                                                 ("Washington city", "1150000"),
                                                 ("Delegate District (at Large)", "1198"))]),
        address_url(DEMO[1][1]): _result([
            _match("100 COURTHOUSE SQ, DEMO, LA, 70000", -92.0, 30.2, demo, "Demo Parish", "22998"),
            _match("100 COURTHOUSE SQ, DEMO, LA, 70001", -92.5, 30.4, demo, "Other Demo Parish", "22999")]),
        address_url(DEMO[2][1]): _result([]),
    }


def main():
    raw = {request_key(u): json.dumps(a, sort_keys=True).encode("utf-8") for u, a in demo_responses().items()}
    index, _ = write_raw_cache(raw, RAW)
    print("wrote %d synthetic answers under %s" % (len(index), RAW))


if __name__ == "__main__":
    main()
