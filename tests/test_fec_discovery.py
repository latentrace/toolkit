"""TDD for the FEC contributor-anchored discovery path (Batch 1, P90001/Lindqvist).

Offline only (no api.open.fec.gov egress in CI). Covers:
  - schedule_a_by_contributor keyset pagination (threads last_index, stops on
    exhaustion) against a fake session — the existing schedule_a stays untouched;
  - classify_receipt match/review/no_match against the kickoff §Anchor match key
    (name + employer~Lindqvist Marine OR ME/MA geo; Tomas excluded; Sunniva flagged);
  - schema_gate vs fec_parse.normalize_contribution's expected keys;
  - raw_sha256 determinism, dedup_by_sub_id, receipt_to_row extraction;
  - the offline run() end-to-end into a throwaway dir (no canonical write).
"""
import csv
import json

import pytest

from wt.sources.fec import run_fec_discovery as disc
from wt.sources.fec.run_fec_discovery import (
    classify_receipt, receipt_to_row, schema_gate, raw_sha256,
    dedup_by_sub_id, discover, run, EVIDENCE_COLS,
)


# --------------------------------------------------------------------------- #
# Synthetic Schedule-A records (fabricated; shapes mirror OpenFEC schedule_a).
# --------------------------------------------------------------------------- #
def _rec(sub_id, name, first="", middle="", last="", employer="", city="",
         state="", amount=1000.0, cycle=2024, committee_id="C00ZZZ",
         committee_name="TEST PAC", date="2024-03-15"):
    return {
        "sub_id": sub_id,
        "contributor_name": name,
        "contributor_first_name": first,
        "contributor_middle_name": middle,
        "contributor_last_name": last,
        "contributor_employer": employer,
        "contributor_occupation": "EXECUTIVE",
        "contributor_city": city,
        "contributor_state": state,
        "contribution_receipt_amount": amount,
        "contributor_aggregate_ytd": amount,
        "contribution_receipt_date": date + "T00:00:00",
        "image_number": "IMG" + sub_id,
        "pdf_url": "https://docquery.fec.gov/" + sub_id + ".pdf",
        "committee_id": committee_id,
        "committee": {"committee_id": committee_id, "name": committee_name},
        "two_year_transaction_period": cycle,
        "is_individual": True,
    }


# ----------------------------- classification ------------------------------ #
def test_classify_name_plus_employer_employer_is_match():
    r = _rec("S1", "LINDQVIST, AVERY J", first="AVERY", middle="J",
             last="LINDQVIST", employer="LINDQVIST MARINE CAPITAL MANAGEMENT",
             city="BOSTON", state="MA")
    conf, basis, gflag = classify_receipt(r)
    assert conf == "match" and "employer" in basis and gflag == 0


def test_classify_name_plus_ctny_geo_is_match_even_without_employer():
    r = _rec("S2", "LINDQVIST, AVERY", first="AVERY", last="LINDQVIST",
             employer="SELF", city="PORTLAND", state="ME")
    conf, basis, gflag = classify_receipt(r)
    assert conf == "match" and "geo" in basis


def test_classify_andrew_middle_with_geo_is_match():
    r = _rec("S3", "LINDQVIST, AVERY J", first="AVERY", middle="J",
             last="LINDQVIST", employer="U.S. GOVERNMENT", city="BOSTON", state="MA")
    assert classify_receipt(r)[0] == "match"


def test_classify_steven_misspelling_with_employer_is_match():
    r = _rec("S4", "LINDQVIST, AVERY", first="AVERY", last="LINDQVIST",
             employer="LINDQVIST MARINE", city="BANGOR", state="ME")
    assert classify_receipt(r)[0] == "match"


def test_classify_bare_name_ctny_offlist_city_no_employer_is_review():
    # right name, ME/MA state, but city not in the anchor list and no Lindqvist Marine
    r = _rec("S5", "LINDQVIST, AVERY", first="AVERY", last="LINDQVIST",
             employer="", city="BANGOR", state="ME")
    conf, basis, _ = classify_receipt(r)
    assert conf == "review"


def test_classify_kenneth_lindqvist_is_no_match():
    r = _rec("S6", "LINDQVIST, TOMAS", first="TOMAS", last="LINDQVIST",
             employer="THE LINDQVIST GROUP", city="WASHINGTON", state="DC")
    conf, basis, _ = classify_receipt(r)
    assert conf == "no_match" and "excluded" in basis


def test_classify_wrong_surname_is_no_match():
    r = _rec("S7", "GREENBERG, AVERY", first="AVERY", last="GREENBERG",
             employer="LINDQVIST MARINE", city="BOSTON", state="MA")
    assert classify_receipt(r)[0] == "no_match"


def test_classify_wrong_first_name_is_no_match():
    r = _rec("S8", "LINDQVIST, MICAH", first="MICAH", last="LINDQVIST",
             employer="", city="BOSTON", state="MA")
    assert classify_receipt(r)[0] == "no_match"


def test_classify_spouse_is_flagged_review_not_merged():
    r = _rec("S9", "LINDQVIST, SUNNIVA", first="SUNNIVA", last="LINDQVIST",
             employer="LINDQVIST MARINE", city="BOSTON", state="MA")
    conf, basis, gflag = classify_receipt(r)
    assert gflag == 1 and conf == "review" and conf != "match"


def test_classify_name_ok_but_no_geo_no_employer_is_no_match():
    # right name, but neither Lindqvist Marine nor ME/MA (defensive: e.g. probe bleed)
    r = _rec("S10", "LINDQVIST, AVERY", first="AVERY", last="LINDQVIST",
             employer="ACME LLC", city="CHICAGO", state="IL")
    assert classify_receipt(r)[0] == "no_match"


def test_classify_falls_back_to_contributor_name_when_structured_absent():
    r = _rec("S11", "LINDQVIST, AVERY J", employer="LINDQVIST MARINE CAPITAL",
             city="BOSTON", state="MA")  # no structured first/middle/last
    assert classify_receipt(r)[0] == "match"


def test_classify_structured_first_name_with_jammed_middle_initial_is_match():
    # OpenFEC sometimes jams the middle initial into contributor_first_name
    # ("AVERY J.") with an empty middle field; tokenize it, don't use verbatim.
    r = _rec("S12", "LINDQVIST, AVERY J.", first="AVERY J.", middle="",
             last="LINDQVIST", employer="LINDQVIST MARINE CAPITAL MANAGEMENT",
             city="BOSTON", state="MA")
    conf, basis, _ = classify_receipt(r)
    assert conf == "match", basis


def test_classify_structured_first_name_jammed_non_anchor_middle_not_match():
    # a jammed middle that is NOT in {A, ANDREW} must still fail the name key
    r = _rec("S13", "LINDQVIST, AVERY M.", first="AVERY M.", middle="",
             last="LINDQVIST", employer="LINDQVIST MARINE", city="BOSTON", state="MA")
    assert classify_receipt(r)[0] == "no_match"


# ------------------------------- schema gate ------------------------------- #
def test_schema_gate_passes_when_required_keys_present():
    g = schema_gate([_rec("S1", "LINDQVIST, AVERY J")])
    assert g["ok"] is True and not g["missing"]
    assert "contributor_name" in g["observed"]


def test_schema_gate_fails_on_missing_required_key():
    bad = {"contributor_name": "X", "contribution_receipt_date": "2024-01-01"}  # no sub_id/amount
    g = schema_gate([bad])
    assert g["ok"] is False and "sub_id" in g["missing"]


# --------------------------- sha / dedup / row ----------------------------- #
def test_raw_sha256_is_order_independent():
    a = [_rec("S1", "A"), _rec("S2", "B")]
    assert raw_sha256(a) == raw_sha256(list(reversed(a)))


def test_dedup_by_sub_id_keeps_one_per_subid():
    recs = [_rec("S1", "A"), _rec("S1", "A-dup"), _rec("S2", "B")]
    out = dedup_by_sub_id(recs)
    assert sorted(r["sub_id"] for r in out) == ["S1", "S2"]


def test_receipt_to_row_extracts_all_columns():
    r = _rec("S1", "LINDQVIST, AVERY J", first="AVERY", middle="J",
             last="LINDQVIST", employer="LINDQVIST MARINE CAPITAL MANAGEMENT",
             city="BOSTON", state="MA", amount=5000.0, cycle=2024,
             committee_id="C99000879", committee_name="PENNANT HOLLOW PAC",
             date="2024-08-15")
    row = receipt_to_row(r)
    assert set(row.keys()) == set(EVIDENCE_COLS)
    assert row["sub_id"] == "S1"
    assert row["committee_id"] == "C99000879"
    assert row["committee_name"] == "PENNANT HOLLOW PAC"
    assert row["receipt_date"] == "2024-08-15"
    assert row["match_confidence"] == "match"
    assert str(row["amount"]) in ("5000.0", "5000")


# ----------------------------- client pagination --------------------------- #
class _Resp:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload

    def json(self):
        return self._payload


class _FakeSession:
    """Returns page 1 on the no-cursor call, page 2 when last_index=L1 is in the
    URL, then exhausts (last_indexes null)."""
    def __init__(self):
        self.calls = []

    def get(self, url, timeout=None):
        self.calls.append(url)
        if "last_index=L1" in url:
            return _Resp({"results": [{"sub_id": "P2A"}, {"sub_id": "P2B"}],
                          "pagination": {"last_indexes": None}})
        return _Resp({"results": [{"sub_id": "P1A"}, {"sub_id": "P1B"}],
                      "pagination": {"last_indexes": {
                          "last_index": "L1",
                          "last_contribution_receipt_date": "2024-01-01"}}})


def test_schedule_a_by_contributor_keyset_paginates_to_exhaustion(monkeypatch):
    monkeypatch.setenv("FEC_API_KEY", "TEST_DUMMY_KEY")
    from wt.sources.fec.fec_client import FecClient
    sess = _FakeSession()
    c = FecClient(session=sess)
    recs = c.schedule_a_by_contributor("Avery Lindqvist", "MA", 2024, per_page=2)
    assert [r["sub_id"] for r in recs] == ["P1A", "P1B", "P2A", "P2B"]
    assert len(sess.calls) == 2
    assert "last_index=L1" in sess.calls[1]
    # the api_key is in the query string but must never be the *whole* story we
    # log; here we only assert the cursor threaded, not the key.
    assert "contributor_name=Avery" in sess.calls[0].replace("+", " ") or \
           "Avery" in sess.calls[0]


def test_existing_schedule_a_is_unchanged(monkeypatch):
    # guard: the discovery method is additive; schedule_a still returns Contribution
    monkeypatch.setenv("FEC_API_KEY", "TEST_DUMMY_KEY")
    from wt.sources.fec.fec_client import FecClient
    assert hasattr(FecClient, "schedule_a") and hasattr(FecClient, "schedule_a_by_contributor")


class _IdSession:
    """GET /committee/{id}/ -> single committee (burial-immune, no q= window)."""
    def get(self, url, timeout=None):
        return _Resp({"results": [{"committee_id": "C99000879",
                                   "name": "PENNANT HOLLOW PAC"}]})


def test_committee_by_id_resolves_known_answer(monkeypatch):
    monkeypatch.setenv("FEC_API_KEY", "TEST_DUMMY_KEY")
    from wt.sources.fec.fec_client import FecClient
    c = FecClient(session=_IdSession())
    cm = c.committee_by_id("C99000879")
    assert cm is not None and cm.committee_id == "C99000879" and "PENNANT HOLLOW PAC" in cm.name.upper()


# --------------------------------- probe ----------------------------------- #
class _ProbeClient:
    def __init__(self, sched_rows):
        self._rows = sched_rows

    def committee_by_id(self, committee_id):
        from wt.sources.fec.fec_resolver import Committee
        return Committee("C00401224", "ACTBLUE")

    def schedule_a_by_contributor(self, name, state, cycle, employer=None, per_page=100):
        return [_rec(f"P{i}", "LINDQVIST, X") for i in range(self._rows)]


def test_probe_passes_on_known_answers():
    p = disc.probe(_ProbeClient(141), log=lambda *a: None)
    assert p["ok"] is True and p["pac_ok"] is True and p["sched_ok"] is True


def test_probe_fails_when_schedule_empty():
    # the discovery-endpoint half is the hard egress gate; empty => abort
    p = disc.probe(_ProbeClient(0), log=lambda *a: None)
    assert p["ok"] is False and p["sched_ok"] is False


# ------------------------------- offline run ------------------------------- #
class _FakeClient:
    def __init__(self, records):
        self._records = records

    def committees(self, name):
        from wt.sources.fec.fec_resolver import Committee
        return [Committee("C00401224", "ACTBLUE")]

    def schedule_a_by_contributor(self, name, state, cycle, employer=None, per_page=100):
        return [r for r in self._records
                if r.get("contributor_state") == state
                and int(r.get("two_year_transaction_period", 0)) == int(cycle)]


def test_run_offline_stages_evidence_without_canonical_write(tmp_path):
    recs = [
        _rec("M1", "LINDQVIST, AVERY J", first="AVERY", middle="J",
             last="LINDQVIST", employer="LINDQVIST MARINE CAPITAL MANAGEMENT",
             city="BOSTON", state="MA", amount=5000.0, cycle=2024,
             committee_id="C99000879", committee_name="PENNANT HOLLOW PAC"),
        _rec("R1", "LINDQVIST, AVERY", first="AVERY", last="LINDQVIST",
             employer="", city="BANGOR", state="ME", amount=2900.0, cycle=2024),
        _rec("X1", "LINDQVIST, TOMAS", first="TOMAS", last="LINDQVIST",
             employer="", city="BOSTON", state="MA", amount=1000.0, cycle=2024),
    ]
    summary = run(_FakeClient(recs), str(tmp_path),
                  name_variants=["Avery Lindqvist"], states=["MA", "ME"],
                  cycles=[2024], log=lambda *a: None)
    assert summary["status"] == "staged"
    assert summary["n"] == 3
    ev = tmp_path / "fec_contributions_evidence.csv"
    assert ev.exists()
    with open(ev, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 3
    confs = {r["sub_id"]: r["match_confidence"] for r in rows}
    assert confs["M1"] == "match" and confs["R1"] == "review" and confs["X1"] == "no_match"
    # raw cache + sha sidecar present
    assert (tmp_path / "raw_receipts.json").exists()
    assert (tmp_path / "raw_receipts.json.sha256").exists()
    # no canonical file anywhere under the throwaway dir
    assert not any(p.name.startswith("nodes_v2") or p.name.startswith("edges_v2")
                   for p in tmp_path.rglob("*"))


def test_run_offline_stops_on_false_zero(tmp_path):
    summary = run(_FakeClient([]), str(tmp_path),
                  name_variants=["Avery Lindqvist"], states=["MA"],
                  cycles=[2024], log=lambda *a: None)
    assert summary["status"].startswith("STOP") and "zero" in summary["status"].lower()
    assert not (tmp_path / "fec_contributions_evidence.csv").exists()


def test_run_offline_stops_on_thousands_bleed(tmp_path):
    many = [_rec(f"S{i}", "LINDQVIST, AVERY", first="AVERY", last="LINDQVIST",
                 city="BOSTON", state="MA", cycle=2024) for i in range(2500)]
    summary = run(_FakeClient(many), str(tmp_path),
                  name_variants=["Avery Lindqvist"], states=["MA"],
                  cycles=[2024], thousands_stop=2000, log=lambda *a: None)
    assert summary["status"].startswith("STOP") and "thousand" in summary["status"].lower()
    assert not (tmp_path / "fec_contributions_evidence.csv").exists()
