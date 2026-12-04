import pandas as pd
import pytest
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
from wt.sources.usa.apply_usa import apply_diff, _add_uei

TODAY = "2026-06-03"


# Frozen fixture (not the live, mutating canonical CSV) so the suite stays stable
# across enrichment/hydration passes — mirrors test_apply_gleif.py. Pins the two
# preconditions these tests rely on: O90011 empty registrationNumber, and O90023 holding
# UEI:DEMOUEI00009. (Reading live nodes_v2.csv broke once O90011's UEI was hydrated.)
@pytest.fixture
def nodes():
    return pd.read_csv(FIXTURES / "test_fixture_usa_nodes.csv", dtype=str).fillna("")


def _row(df, oid):
    return df[df["id"] == oid].iloc[0]


def _m(oid, uei, obl="12,500,000", n=2, fy="FY2019-FY2021"):
    return {"org_id": oid, "status": "matched", "uei": uei,
            "dod_obligations": obl, "award_count": n, "fy_range": fy}


def test_fills_uei_into_empty_registration_number(nodes):
    out = apply_diff(nodes, [_m("O90011", "ZEPHYRUEI00001")], TODAY, "S90700")
    r = _row(out, "O90011")
    assert "UEI:ZEPHYRUEI00001" in r["registrationNumber"]
    assert "[USASPENDING 2026-06-03:" in r["notes"] and "S90700" in r["notes"]
    assert "12,500,000" in r["notes"]


def test_existing_matching_uei_is_already_present(nodes):
    assert "UEI:DEMOUEI00009" in _row(nodes, "O90023")["registrationNumber"]
    out = apply_diff(nodes, [_m("O90023", "DEMOUEI00009")], TODAY, "S90700")
    assert _row(out, "O90023")["registrationNumber"] == _row(nodes, "O90023")["registrationNumber"]
    assert "already present" in _row(out, "O90023")["notes"]


def test_conflicting_uei_flagged_not_overwritten(nodes):
    out = apply_diff(nodes, [_m("O90023", "DIFFERENTUEI0001")], TODAY, "S90700")
    r = _row(out, "O90023")
    assert "UEI:DEMOUEI00009" in r["registrationNumber"] and "DIFFERENTUEI0001" not in r["registrationNumber"]
    assert "ENRICH_CONFLICT" in r["notes"]


def test_no_match_records_attempt_only(nodes):
    out = apply_diff(nodes, [{"org_id": "O90011", "status": "no_match",
                              "reject_reasons": ["core_token_diff"]}], TODAY, "S90700")
    assert _row(out, "O90011")["registrationNumber"] == ""
    assert "[ENRICH_ATTEMPT 2026-06-03:" in _row(out, "O90011")["notes"]


def test_touches_only_diff_rows(nodes):
    out = apply_diff(nodes, [_m("O90011", "ZEPHYRUEI00001")], TODAY, "S90700")
    assert set(out[(out != nodes).any(axis=1)]["id"]) == {"O90011"}
    assert len(out) == len(nodes)


def test_add_uei_conflict_branch():
    val, oc = _add_uei("UEI:AAA", "BBB")
    assert oc == "conflict" and val == "UEI:AAA"
