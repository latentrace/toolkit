"""Pins for the USAspending geography client.

the frozen-fixture rule: fake session, tmp paths, in-test fixtures shaped like the API contract's response
(fedspendingtransparency/usaspending-api, spending_by_geography.md). The fixtures are SYNTHETIC: their
amounts are not USAspending figures. Nothing here touched the live API (the session network policy denies
the host); the gate's floors in usa_geo are PRIOR KNOWLEDGE until the first live ``run_geo --probe``.
"""
import csv
import datetime
import json

import pytest

from wt.sources.usa import run_geo, usa_geo
from wt.sources.usa.usa_client import CONTRACT_CODES, GRANT_CODES, UsaClient
from wt.sources.usa.usa_geo import (GATE_MIN_ROWS, GATE_MIN_TOTAL, GATE_MIN_VA, GeoSet,
                                    fy_period, geography_body, parse_geography, state_gate_failures)


class FakeResponse:
    def __init__(self, payload, status=200):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("HTTP %d" % self.status_code)


class FakeSession:
    def __init__(self, *payloads):
        self.payloads = list(payloads)
        self.calls = []
        self.headers = {}

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        return FakeResponse(self.payloads.pop(0))


def _row(code, name, amount, pop=1_000_000, per=None, outlays=None):
    r = {"shape_code": code, "display_name": name, "aggregated_amount": amount, "population": pop,
         "per_capita": per if per is not None else (round(amount / pop, 2) if pop and amount is not None else None)}
    if outlays is not None:
        r["total_outlays"] = outlays
    return r


def _payload(rows, scope="place_of_performance", layer="state", level="transactions", messages=None):
    return {"scope": scope, "geo_layer": layer, "spending_level": level, "results": rows,
            "messages": messages if messages is not None else ["time periods start no earlier than 2007-10-01"]}


def _good_states():
    """53 synthetic shapes whose total clears the gate's floors."""
    rows = [_row("VA", "Virginia", 60e9), _row("DC", "District of Columbia", 40e9),
            _row("TX", "Texas", 70e9), _row("CA", "California", 90e9)]
    rows += [_row("S%02d" % i, "State %d" % i, 3e9) for i in range(49)]
    return rows


# --------------------------------------------------------------------------- #
# Fiscal-year window and request body.
# --------------------------------------------------------------------------- #
def test_fy_period_runs_october_to_september():
    assert fy_period(2024) == {"start_date": "2023-10-01", "end_date": "2024-09-30"}
    assert fy_period(2008) == {"start_date": "2007-10-01", "end_date": "2008-09-30"}


@pytest.mark.parametrize("bad", [2007, 1999, "2024", 2024.0, True, None])
def test_fy_period_rejects_what_the_search_api_cannot_serve(bad):
    with pytest.raises(ValueError):
        fy_period(bad)


def test_body_defaults_and_the_documented_shape():
    b = geography_body(fiscal_year=2024, award_type_codes=CONTRACT_CODES)
    assert b == {"filters": {"time_period": [{"start_date": "2023-10-01", "end_date": "2024-09-30"}],
                             "award_type_codes": ["A", "B", "C", "D"]},
                 "scope": "place_of_performance", "geo_layer": "state"}


def test_body_carries_every_optional_filter():
    b = geography_body(geo_layer="county", scope="recipient_location", fiscal_year=2023,
                       award_type_codes=GRANT_CODES, recipient_search_text="Acme",
                       agencies=["Department of Defense", "Department of War"], states=["va", "MD", "VA"],
                       geo_layer_filters=["51"], spending_level="awards")
    f = b["filters"]
    assert f["recipient_search_text"] == ["Acme"]
    assert f["agencies"] == [{"type": "awarding", "tier": "toptier", "name": "Department of Defense"},
                             {"type": "awarding", "tier": "toptier", "name": "Department of War"}]
    assert f["recipient_locations"] == [{"country": "USA", "state": "VA"}, {"country": "USA", "state": "MD"}]
    assert "place_of_performance_locations" not in f, "the location filter follows the scope"
    assert b["geo_layer_filters"] == ["51"] and b["spending_level"] == "awards" and b["geo_layer"] == "county"


def test_place_of_performance_scope_uses_its_own_location_filter():
    b = geography_body(fiscal_year=2024, states=["TX"])
    assert b["filters"]["place_of_performance_locations"] == [{"country": "USA", "state": "TX"}]


@pytest.mark.parametrize("kw", [{"geo_layer": "city"}, {"scope": "congress"}, {"spending_level": "fiscal"},
                                {"states": ["Virginia"]}, {"states": ["V"]}, {}])
def test_body_rejects_bad_input_and_an_empty_filter(kw):
    base = {} if kw == {} else {"fiscal_year": 2024}
    with pytest.raises(ValueError):
        geography_body(**{**base, **kw})


# --------------------------------------------------------------------------- #
# Parse.
# --------------------------------------------------------------------------- #
def test_parse_keeps_rows_echo_messages_and_the_request():
    body = geography_body(fiscal_year=2024)
    gs = parse_geography(_payload([_row("ND", "North Dakota", 4771026.93, 762062, 6.26),
                                   _row("OH", "Ohio", -1500.0, 11689100, -0.0, outlays=12.5)]), body)
    assert isinstance(gs, GeoSet) and gs.body is body
    assert (gs.scope, gs.geo_layer, gs.spending_level) == ("place_of_performance", "state", "transactions")
    assert gs.messages == ["time periods start no earlier than 2007-10-01"]
    nd, oh = gs.rows
    assert nd == {"shape_code": "ND", "display_name": "North Dakota", "amount": 4771026.93,
                  "population": 762062.0, "per_capita": 6.26, "total_outlays": None}
    assert oh["amount"] == -1500.0, "a de-obligation stays negative"
    assert oh["total_outlays"] == 12.5


def test_parse_keeps_null_population_and_per_capita():
    gs = parse_geography(_payload([{"shape_code": "PR", "display_name": "Puerto Rico",
                                    "aggregated_amount": 5.0, "population": None, "per_capita": None}]),
                         geography_body(fiscal_year=2024))
    r = gs.rows[0]
    assert r["population"] is None and r["per_capita"] is None and r["amount"] == 5.0


def test_parse_an_empty_answer_is_an_empty_table_not_an_error():
    gs = parse_geography(_payload([]), geography_body(fiscal_year=2024, states=["WY"]))
    assert gs.rows == []


@pytest.mark.parametrize("payload", [None, [], "html", {"detail": "bad"}, {"results": {"a": 1}},
                                     {"results": [{"display_name": "no code"}]},
                                     {"results": ["x"]},
                                     {"results": [{"shape_code": "VA", "aggregated_amount": "12"}]}])
def test_parse_fails_closed_on_a_payload_that_is_not_the_contract(payload):
    with pytest.raises(ValueError):
        parse_geography(payload, geography_body(fiscal_year=2024))


# --------------------------------------------------------------------------- #
# Client method over a fake session.
# --------------------------------------------------------------------------- #
def test_client_posts_the_body_to_the_documented_path_and_returns_a_geoset():
    s = FakeSession(_payload(_good_states()))
    gs = UsaClient(session=s, min_interval=0).geography(fiscal_year=2024)
    url, body = s.calls[0]
    assert url == "https://api.usaspending.gov/api/v2/search/spending_by_geography/"
    assert body["scope"] == "place_of_performance" and body["geo_layer"] == "state"
    assert body["filters"]["award_type_codes"] == ["A", "B", "C", "D"], "contracts by default"
    assert body["filters"]["time_period"] == [{"start_date": "2023-10-01", "end_date": "2024-09-30"}]
    assert len(gs.rows) == 53 and gs.body == body and len(s.calls) == 1, "one POST: the endpoint does not page"


def test_client_codes_none_means_every_award_type():
    s = FakeSession(_payload([]))
    UsaClient(session=s, min_interval=0).geography(fiscal_year=2024, codes=None)
    assert "award_type_codes" not in s.calls[0][1]["filters"]


def test_client_bad_arguments_make_no_request():
    s = FakeSession()
    with pytest.raises(ValueError):
        UsaClient(session=s, min_interval=0).geography(geo_layer="zip", fiscal_year=2024)
    assert s.calls == []


# --------------------------------------------------------------------------- #
# The state gate (known-answer probe) catches a wrong or truncated answer.
# --------------------------------------------------------------------------- #
def _gs(rows, scope="place_of_performance", layer="state"):
    return parse_geography(_payload(rows, scope=scope, layer=layer), geography_body(fiscal_year=2024))


def test_gate_passes_on_a_shaped_answer():
    assert state_gate_failures(_gs(_good_states())) == []


def test_gate_fails_on_each_class_of_wrong_answer():
    assert any("shapes" in f for f in state_gate_failures(_gs(_good_states()[:10])))
    no_va = [r for r in _good_states() if r["shape_code"] != "VA"]
    assert any("VA missing" in f for f in state_gate_failures(_gs(no_va)))
    small = [dict(r, aggregated_amount=1e6, per_capita=1.0) for r in _good_states()]
    fails = state_gate_failures(_gs(small))
    assert any("floor" in f and "total" in f for f in fails) and any("VA" in f and "floor" in f for f in fails)
    assert any("not place_of_performance/state" in f
               for f in state_gate_failures(_gs(_good_states(), layer="county")))
    assert any("not place_of_performance/state" in f
               for f in state_gate_failures(_gs(_good_states(), scope="recipient_location")))


def test_gate_floors_are_the_ones_the_module_documents():
    assert (GATE_MIN_ROWS, GATE_MIN_TOTAL, GATE_MIN_VA) == (50, 300e9, 20e9)
    just_under = [dict(r, aggregated_amount=r["aggregated_amount"] * 0.1) for r in _good_states()]
    assert state_gate_failures(_gs(just_under)), "a tenth of the synthetic total is under the floor"


def test_gate_ignores_negative_rows_in_the_total():
    rows = _good_states() + [_row("XX", "Net de-obligation", -500e9)]
    assert state_gate_failures(_gs(rows)) == [], "negatives are not netted against the floor"


# --------------------------------------------------------------------------- #
# The driver: table, sidecar, plan, probe exit codes. Throwaway paths only.
# --------------------------------------------------------------------------- #
DAY = datetime.date(2026, 10, 21)


def _factory(*payloads):
    s = FakeSession(*payloads)
    return (lambda: UsaClient(session=s, min_interval=0)), s


def test_driver_writes_a_sorted_table_and_a_sidecar_with_the_request(tmp_path, capsys):
    out = tmp_path / "t.csv"
    factory, s = _factory(_payload([_row("B", "Beta", 5.0), _row("N", "Null", None), _row("A", "Alpha", 9.0)],
                                   messages=["API says hello"]))
    rc = run_geo.main(["--fy", "2024", "--layer", "state", "--out", str(out)], client_factory=factory, today=DAY)
    assert rc == 0
    rows = list(csv.DictReader(open(out, encoding="utf-8", newline="")))
    assert [r["shape_code"] for r in rows] == ["A", "B", "N"], "largest first, null amounts last"
    assert rows[2]["amount"] == "" and list(rows[0]) == usa_geo.GEO_COLUMNS
    side = json.load(open(out.with_suffix(".json"), encoding="utf-8"))
    assert side["fetched"] == "2026-10-21" and side["fiscal_year"] == 2024 and side["kind"] == "contracts"
    assert side["request"] == s.calls[0][1] and side["rows"] == 3
    assert side["api_messages"] == ["API says hello"]
    assert side["endpoint"].endswith("/api/v2/search/spending_by_geography/")
    assert "API message: API says hello" in capsys.readouterr().out


def test_driver_grants_kind_sends_the_grant_codes(tmp_path):
    factory, s = _factory(_payload([]))
    run_geo.main(["--fy", "2023", "--kind", "grants", "--state", "va,md", "--layer", "county",
                  "--out", str(tmp_path / "g.csv")], client_factory=factory, today=DAY)
    f = s.calls[0][1]["filters"]
    assert f["award_type_codes"] == ["02", "03", "04", "05"]
    assert [x["state"] for x in f["place_of_performance_locations"]] == ["VA", "MD"]


def test_driver_plan_makes_no_request_and_writes_nothing(tmp_path, capsys):
    def boom():
        raise AssertionError("--plan must not build a client")
    out = tmp_path / "p.csv"
    assert run_geo.main(["--fy", "2024", "--plan", "--out", str(out)], client_factory=boom) == 0
    assert "NO REQUEST MADE" in capsys.readouterr().out and not out.exists()


def test_driver_probe_passes_a_good_table_and_fails_a_wrong_one(tmp_path, capsys):
    factory, s = _factory(_payload(_good_states()))
    assert run_geo.main(["--fy", "2024", "--probe", "--out", str(tmp_path / "ok.csv")],
                        client_factory=factory, today=DAY) == 0
    assert "PROBE: PASS" in capsys.readouterr().out
    factory, s = _factory(_payload(_good_states()[:5]))
    assert run_geo.main(["--fy", "2024", "--probe", "--out", str(tmp_path / "bad.csv")],
                        client_factory=factory, today=DAY) == 1
    assert "PROBE: FAIL" in capsys.readouterr().out


def test_driver_probe_ignores_narrowing_flags(tmp_path):
    factory, s = _factory(_payload(_good_states()))
    run_geo.main(["--fy", "2024", "--probe", "--layer", "county", "--state", "VA", "--recipient", "Acme",
                  "--kind", "grants", "--out", str(tmp_path / "x.csv")], client_factory=factory, today=DAY)
    body = s.calls[0][1]
    assert body["geo_layer"] == "state" and body["filters"].keys() == {"time_period", "award_type_codes"}
    assert body["filters"]["award_type_codes"] == ["A", "B", "C", "D"]


def test_default_output_path_is_under_work_and_names_the_request(monkeypatch):
    p = run_geo.default_out("county", "place_of_performance", 2024, "contracts", ["VA", "MD"])
    assert p.parent == run_geo.OUT_DIR and p.parent.parts[-2:] == ("work", "usa_geo")
    assert p.name == "county_pop_fy2024_contracts_VA-MD.csv"
