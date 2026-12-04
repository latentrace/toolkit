"""Contract tests for wt.sources.censusgeo: an address to its jurisdictions, on the
synthetic fixture under tests/fixtures/censusgeo/ (no egress)."""
import csv
import importlib.util
import json
import pathlib

import pytest

from wt.sources._base.rawcache import EgressBlocked, SchemaMismatch, fixture_fetch
from wt.sources.censusgeo import geo_parse as gp
from wt.sources.censusgeo import run_censusgeo as rg

FIX = pathlib.Path(__file__).parent / "fixtures" / "censusgeo"
_spec = importlib.util.spec_from_file_location("censusgeo_fixture_build", FIX / "_build.py")
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)


def _client(mapping):
    return rg.GeoClient(fetch=fixture_fetch({k: json.dumps(v) for k, v in mapping.items()}),
                        min_interval=0, sleep=lambda s: None)


def test_a_match_carries_state_county_place_district_and_tract():
    rows = gp.parse(build.demo_responses()[rg.address_url(rg.PROBE_ADDRESS)])
    assert len(rows) == 1
    r = rows[0]
    assert (r["state"], r["county"], r["county_geoid"]) == ("DC", "District of Columbia", "11001")
    assert r["place"] == "Washington city" and r["congressional_layer"] == "119th Congressional Districts"
    assert (r["lat"], r["lon"]) == (38.8977, -77.0365)


def test_layer_names_are_matched_by_their_stable_words():
    m = {"geographies": {"118th Congressional Districts": [{"NAME": "District 3", "GEOID": "2203"}],
                         "2024 State Legislative Districts - Upper": [{"NAME": "Senate District 23"}],
                         "2024 State Legislative Districts - Lower": [{"NAME": "House District 44"}]}}
    r = gp.parse({"result": {"addressMatches": [m]}})[0]
    assert r["congressional_district"] == "District 3" and r["congressional_layer"].startswith("118th")
    assert (r["state_upper"], r["state_lower"]) == ("Senate District 23", "House District 44")


def test_a_tie_keeps_every_candidate_and_a_no_match_is_one_row():
    tie = gp.parse(build.demo_responses()[rg.address_url(rg.DEMO[1][1])])
    rows = gp.rows_for("t", "x", tie)
    assert [(r["status"], r["rank"], r["county_geoid"]) for r in rows] == [("tie", 1, "22998"), ("tie", 2, "22999")]
    assert gp.rows_for("n", "y", []) == [{"label": "n", "input": "y", "status": "no_match"}]


def test_an_answer_that_is_not_a_geocoder_result_is_a_stop():
    with pytest.raises(SchemaMismatch):
        gp.parse({"errors": ["bad"]})
    with pytest.raises(SchemaMismatch):
        gp.parse({"result": {"addressMatches": "x"}})


def test_the_probe_hits_on_dc_and_misses_on_another_county():
    assert rg.probe(_client(build.demo_responses()))[0]
    m = build.demo_responses()
    m[rg.address_url(rg.PROBE_ADDRESS)]["result"]["addressMatches"][0]["geographies"]["Counties"][0]["GEOID"] = "24033"
    assert not rg.probe(_client(m))[0]


def test_a_request_off_the_geocoders_host_is_refused():
    c = _client(build.demo_responses())
    with pytest.raises(EgressBlocked):
        c.get_json("https://evil.example.com/geocoder/geographies/onelineaddress?address=x")


def test_the_address_is_url_encoded():
    url = rg.address_url("1 Main St & 2nd Ave #5, Town")
    assert "&2nd" not in url and "%26" in url and "%23" in url


def test_resolve_demo_writes_the_jurisdictions_and_a_digest(tmp_path):
    assert rg.main(["--resolve-demo", "--outdir", str(tmp_path)]) == 0
    out = tmp_path / "resolve_demo"
    with open(out / "jurisdictions.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [r["status"] for r in rows] == ["match", "tie", "tie", "no_match"]
    digest = (out / "RUN_DIGEST.md").read_text(encoding="utf-8")
    assert "match 1" in digest and "tie 1" in digest and "no_match 1" in digest
    assert "11001" in digest and list(out.glob("listing_*.csv"))
