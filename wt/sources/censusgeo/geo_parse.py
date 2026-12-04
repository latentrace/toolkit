"""Census geocoder answers: pure parsing, no I/O (catalogue NET-52).

``/geocoder/geographies/onelineaddress`` answers ``{"result": {"input": ..., "addressMatches": [...]}}``.
Each match carries ``matchedAddress``, ``coordinates`` (x is longitude, y latitude), ``tigerLine`` and a
``geographies`` object: layer name -> list of records with ``NAME`` and ``GEOID``. The layer names below
(States, Counties, Incorporated Places, County Subdivisions, "<n>th Congressional Districts", "<year>
State Legislative Districts - Upper/Lower", Census Tracts) are PRIOR KNOWLEDGE from the fitnr/censusgeocode
documentation (read through Context7 on 2026-10-29), so they are matched by their stable words, not by the
whole key, and the first live --probe confirms them.

A zero is the geocoder not matching the text, never "no such address". Two or more matches are a tie that
is reported with every candidate and never chosen between.
"""
from wt.sources._base.rawcache import SchemaMismatch

COLUMNS = ["label", "input", "status", "rank", "matched_address", "lat", "lon", "state", "state_geoid",
           "county", "county_geoid", "place", "place_geoid", "county_subdivision", "congressional_district",
           "congressional_layer", "state_upper", "state_lower", "tract_geoid"]


def _layer(geos, *words, exclude=()):
    """The first layer whose name holds every word (case-insensitive) and none of ``exclude``."""
    for key, recs in (geos or {}).items():
        k = key.lower()
        if all(w.lower() in k for w in words) and not any(x.lower() in k for x in exclude):
            return key, (recs or [{}])[0] if isinstance(recs, list) else {}
    return "", {}


def _match_row(m):
    geos = m.get("geographies") or {}
    coords = m.get("coordinates") or {}
    _, st = _layer(geos, "states")
    _, co = _layer(geos, "counties")
    _, pl = _layer(geos, "incorporated places")
    _, cs = _layer(geos, "county subdivisions")
    cd_key, cd = _layer(geos, "congressional districts")
    _, up = _layer(geos, "state legislative districts", "upper")
    _, lo = _layer(geos, "state legislative districts", "lower")
    _, tr = _layer(geos, "census tracts")
    return {
        "matched_address": m.get("matchedAddress", ""),
        "lat": coords.get("y", ""), "lon": coords.get("x", ""),
        "state": st.get("STUSAB") or st.get("NAME", ""), "state_geoid": st.get("GEOID", ""),
        "county": co.get("NAME", ""), "county_geoid": co.get("GEOID", ""),
        "place": pl.get("NAME", ""), "place_geoid": pl.get("GEOID", ""),
        "county_subdivision": cs.get("NAME", ""),
        "congressional_district": cd.get("NAME", ""), "congressional_layer": cd_key,
        "state_upper": up.get("NAME", ""), "state_lower": lo.get("NAME", ""),
        "tract_geoid": tr.get("GEOID", ""),
    }


def parse(payload):
    """The list of match rows for one address. SchemaMismatch when the answer is not a geocoder result."""
    if not isinstance(payload, dict) or not isinstance(payload.get("result"), dict):
        raise SchemaMismatch("censusgeo: answer has no result object")
    matches = payload["result"].get("addressMatches")
    if not isinstance(matches, list):
        raise SchemaMismatch("censusgeo: result has no addressMatches list")
    return [_match_row(m) for m in matches if isinstance(m, dict)]


def rows_for(label, address, matches):
    """CSV rows: one ``no_match`` row, one ``match`` row, or every candidate of a ``tie``, ranked."""
    if not matches:
        return [{"label": label, "input": address, "status": "no_match"}]
    status = "match" if len(matches) == 1 else "tie"
    return [dict(m, label=label, input=address, status=status, rank=i + 1) for i, m in enumerate(matches)]
