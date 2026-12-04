"""Frozen fixtures: the first form read live deals_v2/nodes_v2 and
depended on D90042/O90442 existing — a dedup fold collapsing either id would have
broken them. apply_court only touches id+notes; preconditions live here."""
import pandas as pd, pytest
from wt.sources.court.apply_court import apply_diff

TODAY = "2026-06-03"


@pytest.fixture
def deals():
    return pd.DataFrame([
        {"id": "D90042", "name": "Litigation deal", "notes": "seed deal note"},
        {"id": "D90100", "name": "Bystander deal", "notes": ""},
    ], dtype=str)


@pytest.fixture
def nodes():
    return pd.DataFrame([
        {"id": "O90442", "name": "Litigation event org", "notes": ""},
        {"id": "O90900", "name": "Bystander org", "notes": ""},
    ], dtype=str)


def _m(nid, court="uscfc", num="1:20-cv-01580"):
    return {"node_id": nid, "status": "matched", "court": court, "docket_number": num,
            "case_name": "Merrowgate v. US", "date_filed": "2020-10-29",
            "cl_url": "https://www.courtlistener.com/docket/998/"}


def test_deal_node_gets_courtlistener_note(deals, nodes):
    d_out, _ = apply_diff(deals, nodes, [_m("D90042")], TODAY, "S90900")
    note = d_out[d_out["id"] == "D90042"].iloc[0]["notes"]
    assert "[COURTLISTENER 2026-06-03:" in note and "1:20-cv-01580" in note and "S90900" in note


def test_event_node_gets_courtlistener_note(deals, nodes):
    _, n_out = apply_diff(deals, nodes, [_m("O90442")], TODAY, "S90900")
    note = n_out[n_out["id"] == "O90442"].iloc[0]["notes"]
    assert "[COURTLISTENER 2026-06-03:" in note


def test_touches_only_target_rows_and_no_row_count_change(deals, nodes):
    d_out, n_out = apply_diff(deals, nodes, [_m("D90042")], TODAY, "S90900")
    assert set(d_out[(d_out != deals).any(axis=1)]["id"]) == {"D90042"}
    assert (n_out == nodes).all().all()
    assert len(d_out) == len(deals) and len(n_out) == len(nodes)


def test_no_match_records_attempt(deals, nodes):
    d_out, _ = apply_diff(deals, nodes, [{"node_id": "D90042", "status": "no_match",
                                          "candidate_ids": ["1", "2"]}], TODAY, "S90900")
    assert "[ENRICH_ATTEMPT 2026-06-03:" in d_out[d_out["id"] == "D90042"].iloc[0]["notes"]
