"""Contract tests for wt.graph.near_miss_jev: the decision-model second look.

The one rule: the model may raise a disposition and never lower one. A CLEAR whose name has a
neighbour the model calls the same entity becomes REVIEW; LINK, HOLD and REVIEW stay where Phase 0
put them whatever the model says, and only gain a probability to sort the queue by. Synthetic nodes
and a fake decider.
"""
import pandas as pd
import pytest

from wt.graph import near_miss as nm
from wt.graph import near_miss_jev as nj

NM_COLS = ["id", "name", "schema", "leiCode", "taxNumber",
           "registrationNumber", "external_ids", "alias", "legalForm", "jurisdiction"]


def _n(nid, name, schema="Organization", **over):
    row = {c: "" for c in NM_COLS}
    row.update(id=nid, name=name, schema=schema)
    row.update(over)
    return row


@pytest.fixture
def nodes():
    rows = [
        _n("O1", "Quillmere Capital Management LP", leiCode="DEMO00GRAPH000012931"),
        _n("O2", "Meridian Harbor Logistics Co", jurisdiction="us"),
        _n("O3", "Gamma LP"),
        _n("O4", "Acme Corporation", registrationNumber="CIK:123"),
        _n("P1", "John Smythe", schema="Person"),
    ]
    return pd.DataFrame(rows, dtype=str)[NM_COLS]


class _Decision:
    def __init__(self, p):
        self._p = p
        self.input_tokens = 50
        self.cost_usd = 50 * 0.042e-6
        self.model = "jev-1.13.0"

    def noul(self, qid):
        return self._p


class _Fake:
    """p(same) chosen by the neighbour's name found in the state."""

    def __init__(self, by_node, default=0.02):
        self.by_node, self.default, self.sent = by_node, default, []

    def decide(self, state, questions, purpose=""):
        self.sent.append(state)
        for nid, p in self.by_node.items():
            if state.get("existing_record", {}).get("name") == nid:
                return _Decision(p)
        return _Decision(self.default)


def _run(nodes, cands, fake):
    findings = nm.check_candidates(cands, nodes)
    return {f.cand_id: f for f in nj.annotate(findings, cands, nodes, fake)}


def test_clear_with_a_neighbour_the_model_calls_same_becomes_review(nodes):
    cand = {"cand_id": "C1", "name": "Meridian Harbour Logistic", "schema": "Organization"}
    assert nm.check_candidates([cand], nodes)[0].disposition == "CLEAR"
    f = _run(nodes, [cand], _Fake({"Meridian Harbor Logistics Co": 0.91}))["C1"]
    assert f.disposition == "REVIEW"
    assert f.near_id == "O2"
    assert f.basis.startswith("jev_neighbour:")
    assert f.jev_p == pytest.approx(0.91)


def test_clear_stays_clear_when_the_model_says_different(nodes):
    cand = {"cand_id": "C1", "name": "Meridian Harbour Logistic", "schema": "Organization"}
    f = _run(nodes, [cand], _Fake({"Meridian Harbor Logistics Co": 0.10}))["C1"]
    assert f.disposition == "CLEAR"
    assert f.jev_p == pytest.approx(0.10)
    assert f.near_id == ""


def test_the_model_never_lowers_a_hold_link_or_review(nodes, monkeypatch):
    monkeypatch.setattr(nm, "SPINE_FAMILY", frozenset({"quillmere"}))
    cands = [
        {"cand_id": "H", "name": "Gamma LP", "schema": "Organization"},
        {"cand_id": "L", "name": "Acme Corporation", "schema": "Organization", "cik": "123"},
        {"cand_id": "R", "name": "Quillmere Harbor Ventures", "schema": "Organization"},
    ]
    before = {f.cand_id: (f.disposition, f.near_id, f.basis)
              for f in nm.check_candidates(cands, nodes)}
    assert sorted(d for d, _n, _b in before.values()) == ["HOLD", "LINK", "REVIEW"]
    after = _run(nodes, cands, _Fake({}, default=0.0))
    for cid, (disp, near, basis) in before.items():
        assert (after[cid].disposition, after[cid].near_id, after[cid].basis) == (disp, near, basis)
        assert after[cid].jev_p in (None, 0.0)


def test_a_review_without_a_neighbour_keeps_its_basis_even_at_high_p(nodes, monkeypatch):
    monkeypatch.setattr(nm, "SPINE_FAMILY", frozenset({"quillmere"}))
    cand = {"cand_id": "R", "name": "Quillmere Harbor Ventures", "schema": "Organization"}
    before = nm.check_candidates([cand], nodes)[0]
    assert (before.disposition, before.near_id) == ("REVIEW", "")
    after = _run(nodes, [cand], _Fake({}, default=0.99))["R"]
    assert after.disposition == before.disposition
    assert after.basis == before.basis


def test_neighbours_stay_within_the_schema(nodes):
    cand = {"cand_id": "C1", "name": "John Smyth", "schema": "Organization"}
    fake = _Fake({"John Smythe": 0.99})
    f = _run(nodes, [cand], fake)["C1"]
    assert all(s["existing_record"]["name"] != "John Smythe" for s in fake.sent)
    assert f.disposition == "CLEAR"


def test_the_state_carries_both_records_and_not_the_whole_graph(nodes):
    cand = {"cand_id": "C1", "name": "Meridian Harbour Logistic", "schema": "Organization",
            "jurisdiction": "us"}
    fake = _Fake({"Meridian Harbor Logistics Co": 0.91})
    _run(nodes, [cand], fake)
    s = fake.sent[0]
    assert set(s) == {"candidate_record", "existing_record"}
    assert s["candidate_record"]["name"] == "Meridian Harbour Logistic"
    assert s["existing_record"]["name"] == "Meridian Harbor Logistics Co"
    assert all(v for v in s["existing_record"].values())
    assert "id" not in s["existing_record"] and "cand_id" not in s["candidate_record"]


def test_report_gains_the_model_columns_only_when_asked(nodes):
    cand = {"cand_id": "C1", "name": "Meridian Harbour Logistic", "schema": "Organization"}
    findings = nj.annotate(nm.check_candidates([cand], nodes), [cand], nodes, _Fake({"Meridian Harbor Logistics Co": 0.91}))
    plain = nm.to_report_df(nm.check_candidates([cand], nodes))
    withp = nj.to_report_df(findings)
    assert list(withp.columns) == list(plain.columns) + ["jev_p", "jev_near"]
    assert withp.loc[0, "jev_near"] == "O2"
