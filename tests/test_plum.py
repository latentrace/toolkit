"""Contract tests for wt.sources.plum on the frozen fixture cache under tests/fixtures/plum/
(no egress, no live canon). The samples are synthetic
(tests/fixtures/plum/_build.py)."""
import csv
import json
import pathlib

import pytest

from wt.sources._base.rawcache import SchemaMismatch, cache_fetch
from wt.sources.plum import plum_parse as pp
from wt.sources.plum import run_plum as rp
from wt.sources.plum.plum_client import PlumClient

FIX = pathlib.Path(__file__).parent / "fixtures" / "plum"
RAW = FIX / "raw"


def _client():
    return PlumClient(fetch=cache_fetch(RAW), min_interval=0, sleep=lambda s: None)


def test_filter_body_matches_the_page_script():
    b = PlumClient.filter_body(2, 500, "x")
    assert b["currentPage"] == 2 and b["recsPerPage"] == 500 and b["isPaging"] is True
    assert b["textFilter"] == "x" and b["isHistorical"] is False
    assert set(b) == {"agencyId", "componentId", "positionTitle", "positionStatus",
                      "appointmentType", "payPlan", "isCFO", "isHistorical", "textFilter",
                      "sortById", "currentPage", "recsPerPage", "isPaging"}
    assert PlumClient().filter_url == "https://escs.opm.gov/escs-net/api/pbpub/filter-records"


def test_all_pages_stops_when_row_count_is_reached():
    pages = _client().all_pages(size=3)
    assert len(pages) == 2
    rows = pp.flatten(pages)
    assert len(rows) == 5 == pp.row_count(pages)
    assert len({r["record_id"] for r in rows}) == 5


def test_flatten_marks_vacancies_and_trims_dates():
    rows = pp.flatten(_client().all_pages(size=3))
    blank = [r for r in rows if r["vacant"] == "Y"]
    assert blank and all(r["incumbent_name"] == "" or r["position_status"] == "V" for r in blank)
    assert all(len(r["incumbent_begin_date"]) in (0, 10) for r in rows)
    assert set(rows[0]) == set(pp.COLUMNS)


def test_shape_departure_is_a_stop():
    bad = json.loads((FIX / "bad_page.json").read_text(encoding="utf-8"))
    with pytest.raises(SchemaMismatch, match="rowCount"):
        pp.flatten([bad])
    with pytest.raises(SchemaMismatch, match="nameOfIncumbent"):
        pp.flatten([{"results": [{"componentNames": [{"positions": [
            {"id": 1, "positionId": 2, "positionTitle": "T"}]}]}], "rowCount": 1}])


def _row(pid, name, ind, rec=None):
    return {"record_id": rec or pid, "position_id": pid, "individual_id": ind,
            "incumbent_name": name, "vacant": "N" if name else "Y", "agency_name": "A",
            "component_name": "C", "position_title": "T", "incumbent_begin_date": "2026-01-01"}


def test_diff_keys_on_position_id_so_a_seat_change_is_one_row():
    prior = [_row("1", "ALICE", "10"), _row("2", "BOB", "20"), _row("3", "", "0")]
    current = [_row("1", "ALICE", "10"), _row("2", "CAROL", "30"), _row("4", "DAN", "40")]
    d = {r["position_id"]: r for r in pp.diff_rosters(prior, current)}
    assert set(d) == {"2", "3", "4"}
    assert d["2"]["change"] == "incumbent_changed"
    assert (d["2"]["prior_incumbent"], d["2"]["current_incumbent"]) == ("BOB", "CAROL")
    assert d["3"]["change"] == "position_removed" and d["4"]["change"] == "position_added"


def test_pull_diffs_against_the_newest_earlier_snapshot(tmp_path):
    old = tmp_path / "2026-09-01"
    rp._write_csv(old / "positions.csv", [_row("900101", "SOMEONE ELSE", "1")], pp.COLUMNS)
    out = tmp_path / "2026-09-30"
    rows, total, diff, prior = rp.stage_pull(_client(), out, "2026-09-30", tmp_path, size=3)
    assert prior == old and total == 5
    changed = [d for d in diff if d["position_id"] == "900101"]
    assert changed and changed[0]["change"] == "incumbent_changed"
    assert (out / "listing_2026-09-30.csv").exists()


def test_resolve_demo_stages_positions_listing_and_digest(tmp_path):
    assert rp.main(["--resolve-demo", "--outdir", str(tmp_path)]) == 0
    out = tmp_path / "resolve_demo"
    with open(out / "positions.csv", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 5
    digest = (out / "RUN_DIGEST.md").read_text(encoding="utf-8")
    assert "count check: OK" in digest and "baseline" in digest


def test_cache_miss_is_a_stop_never_an_empty_result():
    with pytest.raises(RuntimeError, match="raw cache miss"):
        _client().filter_records(9, 3)
