"""Pins for the worklist FEC sweep (SWEEPS-2, 2026-09-08).

the frozen-fixture rule: fake sessions and clients, tmp paths, synthetic receipts (the shapes
of tests/test_fec_discovery.py). The P90001 driver and its twelve classify tests
are untouched and remain the floor; this module pins the parameterized key,
the classifier's guard shape, the nationwide client path that omits
contributor_state, and the run's row types.
"""
import csv
import io
import os

import pytest

from wt.sources.fec import run_fec_sweep as sw


def _rec(sub_id, name, first="", middle="", last="", employer="", city="", state="",
         amount=1000.0, cycle=2024, committee_id="C00ZZZ", committee_name="TEST PAC",
         date="2024-03-15"):
    return {"sub_id": sub_id, "contributor_name": name, "contributor_first_name": first,
            "contributor_middle_name": middle, "contributor_last_name": last,
            "contributor_employer": employer, "contributor_occupation": "EXECUTIVE",
            "contributor_city": city, "contributor_state": state,
            "contribution_receipt_amount": amount, "contributor_aggregate_ytd": amount,
            "contribution_receipt_date": date + "T00:00:00", "image_number": "IMG" + sub_id,
            "pdf_url": "https://docquery.fec.gov/" + sub_id + ".pdf",
            "committee_id": committee_id,
            "committee": {"committee_id": committee_id, "name": committee_name},
            "two_year_transaction_period": cycle, "is_individual": True}


# --------------------------------------------------------------------------- #
# The key.
# --------------------------------------------------------------------------- #
def test_key_from_row_reads_surname_past_a_suffix_and_first_names_from_variants():
    k = sw.key_from_row("Bertram Lisle Jr.", ["Bertram Lisle; Lisle, Bertram".split("; ")[0],
                                             "Lisle, Bertram"], ["FL"], ["LISLE MARINE"], "x")
    assert k.surname == "LISLE" and k.first_ok == {"BERTRAM"} and k.states == ["FL"]
    k2 = sw.key_from_row("J. Pip Fanshaw", ["J Fanshaw", "Fanshaw, J", "Joss Fanshaw", "Pip Fanshaw"],
                         [], [], "")
    assert k2.surname == "FANSHAW" and k2.first_ok == {"JOSS", "PIP"}, "initials never gate"
    k3 = sw.key_from_row("Tad Pearlstone", ["Tad Pearlstone", "Thaddeus Pearlstone"], [], ["HARROW"], "")
    assert k3.first_ok == {"TAD", "THADDEUS"} and k3.anchored


def test_query_variants_keep_first_last_forms_only():
    assert sw.query_variants("Tad Pearlstone", ["Tad Pearlstone", "Pearlstone, Tad"],
                             ["Thaddeus Pearlstone"]) == ["Tad Pearlstone", "Thaddeus Pearlstone"]


# --------------------------------------------------------------------------- #
# The classifier keeps the P90001 guard shape.
# --------------------------------------------------------------------------- #
KEY = sw.key_from_row("Tad Pearlstone", ["Tad Pearlstone", "Thaddeus Pearlstone"], ["FL"],
                      ["HARROW", "NORTHMARCH"], "canon note")


def test_surname_mismatch_is_no_match():
    conf, basis = sw.classify_receipt_by_key(_rec("1", "SMYTHE, THADDEUS", "THADDEUS", "", "SMYTHE"), KEY)
    assert conf == "no_match" and "surname" in basis


def test_spouse_or_namesake_first_name_is_no_match():
    conf, basis = sw.classify_receipt_by_key(
        _rec("2", "PEARLSTONE, GRETA", "GRETA", "", "PEARLSTONE", employer="HARROW"), KEY)
    assert conf == "no_match" and "spouse/namesake" in basis, "Greta is not Tad, even at Harrow"


def test_name_plus_employer_token_is_match():
    conf, basis = sw.classify_receipt_by_key(
        _rec("3", "PEARLSTONE, THADDEUS", "THADDEUS", "", "PEARLSTONE", employer="HARROW MILLS CORP"), KEY)
    assert conf == "match" and "employer~harrow" in basis


def test_name_plus_state_only_is_review():
    conf, basis = sw.classify_receipt_by_key(
        _rec("4", "PEARLSTONE, TAD", "TAD", "", "PEARLSTONE", employer="RETIRED", state="FL"), KEY)
    assert conf == "review" and "state_only:FL" in basis


def test_anchored_row_without_agreement_is_review_not_no_match():
    conf, basis = sw.classify_receipt_by_key(
        _rec("5", "PEARLSTONE, TAD", "TAD", "", "PEARLSTONE", employer="RETIRED", state="NY"), KEY)
    assert conf == "review" and "no_anchor_agreement" in basis


def test_anchorless_row_is_capped_at_review():
    key = sw.key_from_row("Hugh Hume", ["Hugh Hume"], [], [], "none")
    conf, basis = sw.classify_receipt_by_key(
        _rec("6", "HUME, HUGH", "HUGH", "", "HUME", employer="EASTVALE FUELS", state="OK"), key)
    assert conf == "review" and "capped" in basis, "no record-backed anchor: review at best"


def test_structured_first_name_with_jammed_initial_still_matches():
    conf, _ = sw.classify_receipt_by_key(
        _rec("7", "PEARLSTONE, THADDEUS A.", "THADDEUS A.", "", "PEARLSTONE", employer="NORTHMARCH"), KEY)
    assert conf == "match"


# --------------------------------------------------------------------------- #
# The client paths.
# --------------------------------------------------------------------------- #
class FakeResponse:
    def __init__(self, payload):
        self.status_code = 200
        self._p = payload

    def json(self):
        return self._p


class FakeSession:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.urls = []
        self.headers = {}

    def get(self, url, timeout=None):
        self.urls.append(url)
        return FakeResponse(self.payloads.pop(0))


@pytest.fixture
def client(monkeypatch):
    import wt.sources.fec.fec_client as fc
    monkeypatch.setattr(fc, "_load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("FEC_API_KEY", "FAKE-KEY")

    def make(payloads):
        s = FakeSession(payloads)
        c = sw.SweepClient(session=s, min_interval=0)
        return c, s
    return make


def test_nationwide_query_omits_contributor_state_and_keysets(client):
    page1 = {"results": [_rec(str(i), "X") for i in range(100)],
             "pagination": {"last_indexes": {"last_index": "9", "last_contribution_receipt_date": "2024-01-01"}}}
    page2 = {"results": [_rec("200", "X")], "pagination": {"last_indexes": {}}}
    c, s = client([page1, page2])
    rows, capped = c.schedule_a_nationwide("Hugh Hume", 2024)
    assert len(rows) == 101 and capped is False
    assert "contributor_state" not in s.urls[0] and "None" not in s.urls[0]
    assert "last_index=9" in s.urls[1]
    assert "FAKE-KEY" not in repr(rows)


def test_nationwide_query_caps_pages_and_says_so(client):
    page = {"results": [_rec(str(i), "X") for i in range(100)],
            "pagination": {"last_indexes": {"last_index": "9", "last_contribution_receipt_date": "2024-01-01"}}}
    c, s = client([page, page, page])
    rows, capped = c.schedule_a_nationwide("Ewan Glaser", 2024, max_pages=2)
    assert len(rows) == 200 and capped is True and len(s.urls) == 2


def test_state_query_uses_the_frozen_method_with_a_cap(client):
    page = {"results": [_rec("1", "X")], "pagination": {"last_indexes": {}}}
    c, s = client([page])
    rows, capped = c.schedule_a_state("Kerry Lofgren", "GA", 2024, max_pages=5)
    assert len(rows) == 1 and capped is False
    assert "contributor_state=GA" in s.urls[0]


def test_a_non_retryable_http_error_never_carries_the_api_key(client, monkeypatch):
    """A 504 is not in the frozen client's retry set,
    and requests' HTTPError carries r.url verbatim, api_key included. The
    sweep client re-raises path-only, key scrubbed."""
    class Leaky:
        status_code = 504
        headers = {}

        def json(self):
            return {}

        def raise_for_status(self):
            raise RuntimeError("504 Server Error: Timeout for url: https://api.open.fec.gov/v1/"
                               "schedules/schedule_a/?contributor_name=Lindqvist&api_key=FAKE-KEY")

    class LeakySession:
        headers = {}

        def get(self, url, timeout=None):
            return Leaky()

    import wt.sources.fec.fec_client as fc
    monkeypatch.setattr(fc, "_load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("FEC_API_KEY", "FAKE-KEY")
    c = sw.SweepClient(session=LeakySession(), min_interval=0)
    with pytest.raises(RuntimeError) as e:
        c.schedule_a_nationwide("Lindqvist", 2024)
    assert "FAKE-KEY" not in str(e.value)
    assert "/schedules/schedule_a/" in str(e.value) and "<api_key>" in str(e.value)


def test_probe_retries_once_on_a_transport_error_then_stops(monkeypatch):
    calls = []

    def flaky(client, log=print):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("FEC GET failed: /schedules/schedule_a/ (HTTPError: 504 <api_key>)")
        return {"ok": True, "pac_ok": True, "sched_ok": True, "sched_rows": 3}

    monkeypatch.setattr(sw.disc, "probe", flaky)
    slept = []
    pr = sw.probe_once_retried(object(), sleep=slept.append, log=lambda *_a, **_k: None)
    assert pr["ok"] and len(calls) == 2 and slept == [10]

    calls.clear()
    monkeypatch.setattr(sw.disc, "probe", lambda client, log=print: (_ for _ in ()).throw(RuntimeError("504")))
    pr = sw.probe_once_retried(object(), sleep=lambda s: None, log=lambda *_a, **_k: None)
    assert pr["ok"] is False and "504" in pr["detail"]


def test_run_records_an_error_row_and_continues(tmp_path):
    class Flaky(FakeSweep):
        def committees_raw(self, name):
            raise RuntimeError("FEC GET failed: /committees/ (HTTPError: 504 <api_key>)")

    totals = sw.run(Flaky(), WORKLIST, ANCHORS, tmp_path, cycles=[2024], log=lambda *_a, **_k: None)
    rows = list(csv.DictReader(io.open(tmp_path / "fec_results.csv", encoding="utf-8", newline="")))
    errs = [r for r in rows if r["row_type"] == "error"]
    assert len(errs) == 1 and errs[0]["canon_id"] == "O97307" and "504" in errs[0]["basis"]
    assert totals["errors"] == 1 and totals["receipts"] > 0, "the contributor rows still ran"


def test_committees_raw_keeps_designation_and_treasurer(client):
    c, s = client([{"results": [{"committee_id": "C1", "name": "ALTORIA PAC",
                                 "designation_full": "Lobbyist/Registrant PAC",
                                 "treasurer_name": "JANE DOE", "committee_type_full": "PAC",
                                 "state": "VA"}]}])
    raw = c.committees_raw("Altoria Group")
    assert raw[0]["treasurer_name"] == "JANE DOE" and "q=Altoria" in s.urls[0]


# --------------------------------------------------------------------------- #
# The run over a fake client.
# --------------------------------------------------------------------------- #
class FakeSweep:
    def committees_raw(self, name):
        return [{"committee_id": "C111", "name": name.upper() + " PAC", "designation_full": "D",
                 "treasurer_name": "T", "committee_type_full": "PAC", "state": "DC"}]

    def schedule_a_state(self, name, state, cycle, per_page=100, max_pages=5):
        return [_rec("s-%s-%s" % (state, cycle), "LOFGREN, KERRY", "KERRY", "", "LOFGREN",
                     employer="BAXTER EXCHANGE", state=state, cycle=cycle)], False

    def schedule_a_nationwide(self, name, cycle, employer=None, per_page=100, max_pages=5):
        return [_rec("n-%s-%s" % (name[:3], cycle), "HUME, HUGH", "HUGH", "", "HUME",
                     employer="EASTVALE FUELS", state="OK", cycle=cycle),
                _rec("n2-%s" % cycle, "HUME, JANE", "JANE", "", "HUME", state="OK", cycle=cycle)], cycle == 2024


WORKLIST = [
    {"canon_id": "O97307", "name": "Altoria Group", "fec": "committee",
     "fec_name_variants": "", "fec_states": "", "fec_employer_tokens": "Altoria Group"},
    {"canon_id": "P90988", "name": "Kerry Lofgren", "fec": "contributor",
     "fec_name_variants": "Kerry Lofgren; Lofgren, Kerry", "fec_states": "", "fec_employer_tokens": ""},
    {"canon_id": "P90513", "name": "Hugh Hume", "fec": "contributor",
     "fec_name_variants": "Hugh Hume; Hume, Hugh", "fec_states": "", "fec_employer_tokens": ""},
    {"canon_id": "P90051", "name": "Callum Desrosiers", "fec": "none", "fec_name_variants": "",
     "fec_states": "", "fec_employer_tokens": ""},
]
ANCHORS = [
    {"canon_id": "P90988", "name": "Kerry Lofgren", "extra_variants": "", "fec_states": "GA",
     "fec_employer_tokens": "BAXTER EXCHANGE;HARBOR EXCHANGE", "source": "LittleSis 900139"},
    {"canon_id": "P90513", "name": "Hugh Hume", "extra_variants": "", "fec_states": "",
     "fec_employer_tokens": "", "source": "none"},
]


def test_run_writes_receipts_committees_and_the_anchor_foot(tmp_path):
    totals = sw.run(FakeSweep(), WORKLIST, ANCHORS, tmp_path, cycles=[2022, 2024],
                    log=lambda *_a, **_k: None)
    rows = list(csv.DictReader(io.open(tmp_path / "fec_results.csv", encoding="utf-8", newline="")))
    types = {}
    for r in rows:
        types.setdefault(r["row_type"], []).append(r)
    assert len(types["committee"]) == 1 and types["committee"][0]["classification"] == "candidate"
    assert types["committee"][0]["treasurer"] == "T"
    lofgren = [r for r in types["receipt"] if r["canon_id"] == "P90988"]
    assert len(lofgren) == 2 and {r["classification"] for r in lofgren} == {"match"}
    assert all(r["query_state"] == "GA" for r in lofgren), "the anchor state filtered the query"
    hume = [r for r in types["receipt"] if r["canon_id"] == "P90513"]
    assert {r["classification"] for r in hume} == {"review", "no_match"}
    assert all(r["classification"] == "no_match" for r in hume if "JANE" in r["contributor_name"])
    assert all("capped" in r["basis"] for r in hume if r["classification"] == "review")
    assert any(r["capped"] == "1" for r in hume), "a capped query marks the row"
    anchors = types["anchor"]
    assert {r["canon_id"]: r["classification"] for r in anchors} == {"P90988": "anchored", "P90513": "review-cap"}
    assert "P90051" not in {r["canon_id"] for r in rows}
    assert totals["committees"] == 1 and totals["receipts"] == 6 and totals["match"] == 2
    assert os.path.exists(tmp_path / "fec_raw" / "P90988_receipts.json")
    assert os.path.exists(tmp_path / "fec_raw" / "O97307_committees.json")


def test_p001_driver_is_untouched():
    from wt.sources.fec.run_fec_discovery import NAME_VARIANTS, STATES, classify_receipt
    assert STATES == ["ME", "MA"] and NAME_VARIANTS[0] == "Avery Lindqvist"
    conf, basis, _ = classify_receipt(_rec("9", "LINDQVIST, AVERY", "AVERY", "", "LINDQVIST",
                                           employer="LINDQVIST MARINE"))
    assert conf == "match"
