"""TDD for the CourtListener gate.
  - match_docket: case-name matching is fuzzy (our labels are descriptive, not
    formal captions), so we score on distinctive proper-noun overlap and SURFACE
    candidates; auto-match only when one docket clearly shares the key tokens.
  - match_graph_node: ties a docket party (person/org) back to an existing graph
    node so we know which parties are already present vs net-new.

The three match_graph_node tests are LIVE-GRAPH CANARIES (@pytest.mark.live_graph):
they deliberately read nodes_v2.csv to validate the resolver-to-graph contract
against the real graph. If one breaks after a dedup/merge pass, first check
whether the expected node id was folded — that is the canary working, not a
resolver regression. Exclude with: pytest -m "not live_graph".
"""
from wt import paths
from wt.sources.court.court_resolver import Docket, match_docket, match_graph_node
import pandas as pd
import pytest
def _d(did, case, court="dcd", num="1:20-cv-01"):
    return Docket(docket_id=did, case_name=case, court=court, docket_number=num)


def test_match_docket_picks_unique_entity_overlap():
    m = match_docket("Merrowgate Marine DoD Lawsuit",
                     [_d("1", "Merrowgate Marine, Inc. v. United States"),
                      _d("2", "Acme Corp v. United States")])
    assert m.status == "matched" and m.docket_id == "1"


def test_match_docket_ambiguous_when_tokens_tie():
    m = match_docket("Sasso Securities Case",
                     [_d("1", "SEC v. Sasso"), _d("2", "Doe v. Sasso")])
    assert m.status in ("ambiguous", "review")
    assert set(m.candidate_ids) == {"1", "2"}


def test_match_docket_no_overlap_is_no_match():
    m = match_docket("Merrowgate Marine DoD Lawsuit",
                     [_d("9", "Smythe v. Jonesby")])
    assert m.status == "no_match"


@pytest.mark.live_graph
def test_match_graph_node_ties_org_party_to_existing_node():
    n = pd.read_csv(str(paths.NODES), dtype=str).fillna("")
    m = match_graph_node("Merrowgate Marine, Inc.", n)
    assert m.status == "matched" and m.node_id == "O90219"


@pytest.mark.live_graph
def test_match_graph_node_ties_person_party_to_existing_node():
    n = pd.read_csv(str(paths.NODES), dtype=str).fillna("")
    m = match_graph_node("Jonah Sasso", n)
    assert m.status == "matched" and m.node_id == "P90384"


@pytest.mark.live_graph
def test_match_graph_node_unknown_party_is_no_match():
    n = pd.read_csv(str(paths.NODES), dtype=str).fillna("")
    m = match_graph_node("Wexford Capital Partners XII", n)
    assert m.status == "no_match" and m.node_id == ""
