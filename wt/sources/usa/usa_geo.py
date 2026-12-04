"""USASpending geography aggregates: request body, response parse, state gate (pure, tested).

``POST /api/v2/search/spending_by_geography/`` returns one row per
geographic area (state, county, congressional district or country) with the summed obligation, the
area's population and a per-capita figure. Shape from the API's own contract
(fedspendingtransparency/usaspending-api, ``api_contracts/contracts/v2/search/spending_by_geography.md``):

    request   {"filters": {...}, "scope": "place_of_performance" | "recipient_location",
               "geo_layer": "state" | "county" | "district" | "country",
               "geo_layer_filters": [...]?, "spending_level": "transactions"|"awards"|"subawards"?}
    response  {"scope", "geo_layer", "spending_level", "results": [{"shape_code", "display_name",
               "aggregated_amount", "population", "per_capita", "total_outlays"?}], "messages": [...]}

The endpoint is one response, not a paged list, so there is no page cap and no floor to flag. What the
numbers mean depends on the request, and the parse keeps the request beside them: ``GeoSet.body``.
Amounts are obligations and can be negative after de-obligations. The state, county and district layers
count domestic place of performance only (the contract's ``place_of_performance_scope`` defaults to
domestic); the country layer is the one for foreign work. Not exercised live from this lane (the session
network policy denies the host), so the constants below marked PRIOR KNOWLEDGE are confirmed by the first
live ``run_geo --probe``, and a miss there is a STOP, never an edit in the dark.
"""
import re
from typing import NamedTuple

SPENDING_BY_GEOGRAPHY = "/api/v2/search/spending_by_geography/"
GEO_LAYERS = ("state", "county", "district", "country")
GEO_SCOPES = ("place_of_performance", "recipient_location")
SPENDING_LEVELS = ("transactions", "awards", "subawards")
EARLIEST_FY = 2008          # the search API's earliest date is 2007-10-01 (its own messages say so)
GEO_COLUMNS = ["shape_code", "display_name", "amount", "population", "per_capita", "total_outlays"]

# PRIOR KNOWLEDGE (2026-10-21), not read from the API: federal contract obligations run to several
# hundred billion dollars a fiscal year, Virginia and DC always sit among the large place-of-performance
# states, and the 50 states + DC + territories give 50 or more shapes. Deliberately loose floors: the
# gate catches a wrong endpoint, a wrong filter or a truncated answer, not a close call.
GATE_MIN_ROWS = 50
GATE_MUST_HAVE = ("VA", "DC", "TX", "CA")
GATE_MIN_TOTAL = 300e9
GATE_MIN_VA = 20e9

_STATE = re.compile(r"^[A-Z]{2}$")


class GeoSet(NamedTuple):
    """The parsed answer plus what produced it: ``rows`` (dicts keyed by GEO_COLUMNS), the scope, layer
    and spending level the API echoed, the API's ``messages`` and the request ``body`` that was sent."""
    rows: list
    scope: str
    geo_layer: str
    spending_level: str
    messages: list
    body: dict


def fy_period(fiscal_year):
    """The ``time_period`` entry for a federal fiscal year (1 October to 30 September)."""
    if isinstance(fiscal_year, bool) or not isinstance(fiscal_year, int) or fiscal_year < EARLIEST_FY:
        raise ValueError("fiscal_year must be an int >= %d (the search API starts 2007-10-01), got %r"
                         % (EARLIEST_FY, fiscal_year))
    return {"start_date": "%d-10-01" % (fiscal_year - 1), "end_date": "%d-09-30" % fiscal_year}


def _states(states):
    out = []
    for s in states or ():
        s = str(s).strip().upper()
        if not _STATE.match(s):
            raise ValueError("state must be a two-letter code, got %r" % s)
        if s not in out:
            out.append(s)
    return out


def geography_body(geo_layer="state", scope="place_of_performance", fiscal_year=None,
                   award_type_codes=None, recipient_search_text=None, agencies=None,
                   states=None, geo_layer_filters=None, spending_level=None):
    """The request body. ``states`` limits to US states through the location filter that matches
    ``scope``; ``geo_layer_filters`` is the API's own pass-through list; ``agencies`` are awarding toptier
    agency names (how the API combines several names is confirmed at the first live run)."""
    if geo_layer not in GEO_LAYERS:
        raise ValueError("geo_layer must be one of %s, got %r" % (GEO_LAYERS, geo_layer))
    if scope not in GEO_SCOPES:
        raise ValueError("scope must be one of %s, got %r" % (GEO_SCOPES, scope))
    if spending_level is not None and spending_level not in SPENDING_LEVELS:
        raise ValueError("spending_level must be one of %s, got %r" % (SPENDING_LEVELS, spending_level))
    filters = {}
    if fiscal_year is not None:
        filters["time_period"] = [fy_period(fiscal_year)]
    if award_type_codes:
        filters["award_type_codes"] = list(award_type_codes)
    if recipient_search_text:
        text = [recipient_search_text] if isinstance(recipient_search_text, str) \
            else list(recipient_search_text)
        filters["recipient_search_text"] = text
    if agencies:
        filters["agencies"] = [{"type": "awarding", "tier": "toptier", "name": n} for n in agencies]
    st = _states(states)
    if st:
        key = "place_of_performance_locations" if scope == "place_of_performance" \
            else "recipient_locations"
        filters[key] = [{"country": "USA", "state": s} for s in st]
    if not filters:
        raise ValueError("the API contract says a filter is required: give a fiscal year, award type "
                         "codes, a recipient, an agency or a state")
    body = {"filters": filters, "scope": scope, "geo_layer": geo_layer}
    if geo_layer_filters:
        body["geo_layer_filters"] = list(geo_layer_filters)
    if spending_level:
        body["spending_level"] = spending_level
    return body


def _num(value, label, shape):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("%s for %s is not a number: %r" % (label, shape, value))
    return float(value)


def parse_geography(payload, body):
    """A GeoSet from the API's JSON. Fails closed (ValueError) on a payload that is not the documented
    shape, so a changed contract stops the run rather than yielding an empty or partial table."""
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ValueError("spending_by_geography: expected an object with a results list, got %s"
                         % (type(payload).__name__ if not isinstance(payload, dict)
                            else "keys %s" % sorted(payload)))
    rows = []
    for r in payload["results"]:
        if not isinstance(r, dict) or not str(r.get("shape_code") or "").strip():
            raise ValueError("spending_by_geography: a result row has no shape_code: %r" % (r,))
        code = str(r["shape_code"]).strip()
        rows.append({
            "shape_code": code,
            "display_name": str(r.get("display_name") or "").strip(),
            "amount": _num(r.get("aggregated_amount"), "aggregated_amount", code),
            "population": _num(r.get("population"), "population", code),
            "per_capita": _num(r.get("per_capita"), "per_capita", code),
            "total_outlays": _num(r.get("total_outlays"), "total_outlays", code),
        })
    messages = payload.get("messages")
    return GeoSet(rows=rows, scope=str(payload.get("scope") or body.get("scope") or ""),
                  geo_layer=str(payload.get("geo_layer") or body.get("geo_layer") or ""),
                  spending_level=str(payload.get("spending_level") or ""),
                  messages=[str(m) for m in messages] if isinstance(messages, list) else [],
                  body=body)


def state_gate_failures(geoset):
    """Reasons the unfiltered state-level place-of-performance contract answer is not the answer the
    gate expects; empty means it passed. Run it on the call ``run_geo --probe`` makes, and read a miss as
    a void zero (the call or the endpoint is wrong), never as a quiet year."""
    out = []
    if geoset.geo_layer != "state" or geoset.scope != "place_of_performance":
        out.append("echoed scope/layer is %s/%s, not place_of_performance/state"
                   % (geoset.scope, geoset.geo_layer))
    if len(geoset.rows) < GATE_MIN_ROWS:
        out.append("%d shapes, expected at least %d" % (len(geoset.rows), GATE_MIN_ROWS))
    by = {r["shape_code"]: r for r in geoset.rows}
    for code in GATE_MUST_HAVE:
        if code not in by:
            out.append("shape %s missing" % code)
    total = sum(r["amount"] for r in geoset.rows if r["amount"] is not None and r["amount"] > 0)
    if total < GATE_MIN_TOTAL:
        out.append("positive total $%.1fB is under the $%.0fB floor" % (total / 1e9, GATE_MIN_TOTAL / 1e9))
    va = by.get("VA", {}).get("amount")
    if va is not None and va < GATE_MIN_VA:
        out.append("VA $%.1fB is under the $%.0fB floor" % (va / 1e9, GATE_MIN_VA / 1e9))
    return out
