"""Contract tests for wt.sources.sam on the frozen fixture cache under tests/fixtures/sam/
(no egress, no live canon, no key). The samples are synthetic
(tests/fixtures/sam/_build.py)."""
import csv
import json
import pathlib

import pytest

import os
os.environ["LT_SAM_PROBE_UEI"] = "DEMOUEI90001"
os.environ["LT_SAM_PROBE_EXCL_UEI"] = "DEMOUEI90003"

from wt.sources._base.rawcache import SchemaMismatch, cache_fetch, fixture_fetch
from wt.sources.sam import run_sam as rs
from wt.sources.sam import sam_parse as spz
from wt.sources.sam.sam_client import (PROBE_EXCL_UEI, PROBE_UEI, QuotaExhausted, SamClient,
                                       uei_param)

FIX = pathlib.Path(__file__).parent / "fixtures" / "sam"
RAW = FIX / "raw"


def _client():
    return SamClient(api_key="fixture", fetch=cache_fetch(RAW), min_interval=0, sleep=lambda s: None)


def test_url_builders_are_pinned_and_carry_no_key():
    c = SamClient(api_key="sekrit")
    assert c.entity_url(ueis=["demouei90001"]) == \
        "https://api.sam.gov/entity-information/v3/entities?ueiSAM=DEMOUEI90001&page=0&size=10"
    assert c.entity_url(ueis=["A", "B"]) == \
        "https://api.sam.gov/entity-information/v3/entities?ueiSAM=%5BA~B%5D&page=0&size=10"
    assert c.exclusions_url(q="Harrow", page=1) == \
        "https://api.sam.gov/entity-information/v4/exclusions?q=Harrow&page=1&size=10"
    assert "sekrit" not in c.entity_url(name="X") and "sekrit" not in repr(c)
    assert c.headers["X-Api-Key"] == "sekrit"
    assert "hal+json" in c.headers["Accept"]          # application/json alone draws 406
    with pytest.raises(ValueError):
        c.entity_url()
    with pytest.raises(ValueError):
        uei_param([" "])


def test_probe_reports_both_known_answers():
    ent_hit, exc_hit, detail = _client().probe()
    assert ent_hit and exc_hit
    assert detail["entity"] == [(PROBE_UEI, "HARROW SYSTEMS LLC", "9DEM1")]
    assert detail["exclusion"][0][0] == PROBE_EXCL_UEI


def test_entities_flatten_without_points_of_contact():
    rows = spz.normalize_entities(_client().entities_by_uei([PROBE_UEI, "DEMOUEI90002"]))
    by = {r["uei"]: r for r in rows}
    assert set(by) == {PROBE_UEI, "DEMOUEI90002"}
    red = by[PROBE_UEI]
    assert red["cage"] == "9DEM1" and red["legal_business_name"] == "HARROW SYSTEMS LLC"
    assert red["state_of_incorporation"] == "DE" and red["physical_state"] == "VA"
    assert red["exclusion_status_flag"] == "N"
    assert set(red) == set(spz.ENTITY_COLUMNS)       # no POC column exists to fill


def test_exclusions_flatten_with_cross_references():
    rows = spz.normalize_exclusions(_client().exclusions_search(uei=PROBE_EXCL_UEI))
    assert len(rows) == 1
    r = rows[0]
    assert r["entity_name"] == "Harrow Leasing Co." and r["excluding_agency_code"] == "DLA"
    assert r["termination_type"] == "Definite" and r["cross_references"].count(";") == 2


def test_shape_departure_is_a_stop():
    bad = json.loads((FIX / "bad_entities.json").read_text(encoding="utf-8"))
    with pytest.raises(SchemaMismatch, match="totalRecords"):
        spz.normalize_entities([bad])
    with pytest.raises(SchemaMismatch, match="ueiSAM"):
        spz.normalize_entities([{"totalRecords": 1, "entityData": [{"coreData": {}}]}])
    assert spz.normalize_exclusions([{"totalRecords": 0}]) == []


def test_http_429_is_a_quota_stop_raised_once():
    calls = []

    def fetch(url, timeout, method="GET", body=None, headers=None):
        calls.append(url)
        return 429, b""
    c = SamClient(api_key="k", fetch=fetch, min_interval=0, sleep=lambda s: None)
    with pytest.raises(QuotaExhausted):
        c.entities(ueis=[PROBE_UEI])
    assert len(calls) == 1                          # never retried


def test_quota_stop_part_way_stages_the_batches_in_hand(tmp_path):
    c0 = SamClient(api_key="k")
    first = [PROBE_UEI, "DEMOUEI90002"] + ["AAAAAAAAAA%02d" % i for i in range(8)]
    ueis = first + ["BBBBBBBBBB01"]
    fetch = fixture_fetch({c0.entity_url(ueis=first): (FIX / "samples" / "entity_two.json").read_bytes(),
                           c0.entity_url(ueis=["BBBBBBBBBB01"]): (429, b"")})
    c = SamClient(api_key="k", fetch=fetch, min_interval=0, sleep=lambda s: None)
    with pytest.raises(QuotaExhausted):
        rs.stage_ueis(c, ueis, tmp_path, with_exclusions=True)
    with open(tmp_path / "entities.csv", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 2
    with open(tmp_path / "not_asked.csv", encoding="utf-8") as f:
        assert [r["uei"] for r in csv.DictReader(f)] == ["BBBBBBBBBB01"]


def test_cli_quota_stop_exits_5(monkeypatch, capsys):
    monkeypatch.setattr(rs, "SamClient", lambda: SamClient(
        api_key="k", fetch=fixture_fetch({}), min_interval=0, sleep=lambda s: None))

    def boom(self):
        raise QuotaExhausted("HTTP 429")
    monkeypatch.setattr(SamClient, "probe", boom)
    assert rs.main(["--probe"]) == 5
    assert "QUOTA-STOP" in capsys.readouterr().out


def test_missing_key_is_a_key_stop(monkeypatch, capsys):
    import wt.graphdb._env as _e
    monkeypatch.setattr(_e, "env", lambda key, default=None: default)
    assert rs.main(["--probe"]) == 4
    assert "KEY-STOP" in capsys.readouterr().out


def test_read_ueis_validates_and_dedups(tmp_path):
    p = tmp_path / "u.csv"
    p.write_text("uei,label\nDEMOUEI90001,red\ndemouei90001,dup\n", encoding="utf-8")
    assert rs.read_ueis("DEMOUEI90002", str(p)) == ["DEMOUEI90002", PROBE_UEI]
    with pytest.raises(SystemExit):
        rs.read_ueis("SHORT")


def test_resolve_demo_stages_entities_exclusions_and_log(tmp_path):
    assert rs.main(["--resolve-demo", "--outdir", str(tmp_path)]) == 0
    out = tmp_path / "resolve_demo"
    with open(out / "entities.csv", encoding="utf-8") as f:
        assert {r["uei"] for r in csv.DictReader(f)} == {PROBE_UEI}
    with open(out / "exclusions_uei" / "exclusions.csv", encoding="utf-8") as f:
        assert [r["uei"] for r in csv.DictReader(f)] == [PROBE_EXCL_UEI]
    assert (out / "search_log.csv").exists() and (out / "stage_manifest.sha256.json").exists()


def test_cache_miss_is_a_stop_never_an_empty_result():
    with pytest.raises(RuntimeError, match="raw cache miss"):
        _client().entities(ueis=["ZZZZZZZZZZZZ"])
