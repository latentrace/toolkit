"""Pins for the USASpending cohort flags and the additive awards method
(SWEEPS-2, 2026-09-08).

the frozen-fixture rule: fake session / fake client, tmp paths, frozen fixture nodes. The
frozen `dod_awards` is untouched; `awards()` is the additive method that posts
the same spending_by_award body with the agency filter OPTIONAL (None = every
agency), the award-type codes a parameter (grants), and a page cap that marks
a capped result as a floor. `--ids` takes the cohort from a worklist and reads
the UEI canon holds in `uniqueEntityId` as well as the `UEI:` token; `--out`
scopes the extract, its done-set and the nodes diff beside it. Default mode is
the June behavior.
"""
import csv
import io

import pytest

from wt.sources.usa import run_usa
from wt.sources.usa.usa_client import (AGENCY_NAMES, CONTRACT_CODES, GRANT_CODES,
                                       AwardSet, UsaClient)
from wt.sources.usa.usa_resolver import Recipient


# --------------------------------------------------------------------------- #
# The client's additive method over a fake session.
# --------------------------------------------------------------------------- #
class FakeResponse:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []
        self.headers = {}

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        return FakeResponse(self.pages.pop(0))


def _page(n, has_next):
    return {"results": [{"Award ID": "A%d-%d" % (n, i), "Award Amount": 100.0 * (10 - i),
                         "Awarding Agency": "Department of War" if i % 2 else "Department of Energy",
                         "Start Date": "2024-01-01"} for i in range(3)],
            "page_metadata": {"hasNext": has_next}}


def test_awards_lifts_the_agency_filter_when_agencies_is_none():
    s = FakeSession([_page(1, False)])
    c = UsaClient(session=s, min_interval=0)
    res = c.awards("Harrow Mills Defense Corp")
    assert isinstance(res, AwardSet) and len(res.rows) == 3 and res.capped is False
    body = s.calls[0][1]
    assert "agencies" not in body["filters"], "all-agency: no agency filter in the body"
    assert body["filters"]["award_type_codes"] == CONTRACT_CODES
    assert body["filters"]["recipient_search_text"] == ["Harrow Mills Defense Corp"]


def test_awards_with_agencies_posts_one_body_per_agency_and_dedups_by_award_id():
    s = FakeSession([_page(1, False), _page(1, False)])
    c = UsaClient(session=s, min_interval=0)
    res = c.awards("Harrow Mills Defense Corp", agencies=AGENCY_NAMES)
    assert [call[1]["filters"]["agencies"][0]["name"] for call in s.calls] == AGENCY_NAMES
    assert len(res.rows) == 3, "the same award ids across both agency names count once"


def test_awards_grants_codes_are_a_parameter():
    s = FakeSession([_page(1, False)])
    c = UsaClient(session=s, min_interval=0)
    c.awards("Trust for the Harbor Green", codes=GRANT_CODES)
    assert s.calls[0][1]["filters"]["award_type_codes"] == GRANT_CODES
    assert GRANT_CODES == ["02", "03", "04", "05"]


def test_awards_page_cap_marks_a_capped_result_as_a_floor():
    s = FakeSession([_page(1, True), _page(2, True), _page(3, True)])
    c = UsaClient(session=s, min_interval=0)
    res = c.awards("Big Recipient", max_pages=2)
    assert res.pages == 2 and res.capped is True
    assert len(res.rows) == 6 and len(s.calls) == 2
    s2 = FakeSession([_page(1, True), _page(2, False)])
    res2 = UsaClient(session=s2, min_interval=0).awards("Small Recipient", max_pages=5)
    assert res2.capped is False and res2.pages == 2


def test_dod_awards_is_unchanged():
    s = FakeSession([_page(1, False), _page(1, False)])
    c = UsaClient(session=s, min_interval=0)
    rows = c.dod_awards("Harrow Mills Defense Corp")
    assert isinstance(rows, list) and len(rows) == 3
    assert all("agencies" in call[1]["filters"] for call in s.calls)


# --------------------------------------------------------------------------- #
# The driver's cohort mode over a fake client.
# --------------------------------------------------------------------------- #
NODES = [
    {"id": "O90175", "name": "Harrow Mills Defense Corp", "schema": "Organization", "status": "active",
     "classification": "contractor", "registrationNumber": "", "uniqueEntityId": "DEMOUEI00001"},
    {"id": "O97296", "name": "Trust for the Harbor Green", "schema": "Organization",
     "status": "active", "classification": "gov_related", "registrationNumber": "",
     "uniqueEntityId": ""},
    {"id": "O94424", "name": "Harrow Mills (DEMA)", "schema": "Organization", "status": "active",
     "classification": "donor", "registrationNumber": "", "uniqueEntityId": ""},
    {"id": "O97315", "name": "Merrowgate America", "schema": "Organization", "status": "active",
     "classification": "donor", "registrationNumber": "", "uniqueEntityId": ""},
]

RECIPIENTS = {
    "Harrow Mills Defense Corp": [Recipient(uei="DEMOUEI00001", name="HARROW MILLS DEFENSE CORPORATION",
                                       recipient_id="r1", parent_uei="DEMOUEI00001"),
                             Recipient(uei="OTHER111111", name="HARROW MILLS DEFENSE CORPORATION",
                                       recipient_id="r2", parent_uei="DEMOUEI00001")],
    "Trust for the Harbor Green": [Recipient(uei="TNM111111111", name="TRUST FOR THE HARBOR GREEN",
                                              recipient_id="r3")],
    # The dotted core: "Harrow com Inc" would never equal "AMAZON.COM, INC." under
    # the shared tokenizer (amazoncom), so the cohort query carries the dot.
    "Amazon.com Inc": [Recipient(uei="AMZ111111111", name="AMAZON.COM, INC.", recipient_id="r4"),
                       Recipient(uei="AMZ222222222", name="AMAZON.COM, INC.", recipient_id="r5")],
    "Merrowgate America": [],
}


class FakeUsa:
    def __init__(self):
        self.award_calls = []

    def recipients_by_name(self, name):
        return RECIPIENTS.get(name, [])

    def dod_awards(self, name):
        return _page(1, False)["results"]

    def awards(self, name, agencies=None, codes=CONTRACT_CODES, max_pages=None):
        self.award_calls.append((name, tuple(agencies or ()), tuple(codes), max_pages))
        rows = _page(1, False)["results"]
        if agencies:
            rows = [r for r in rows if r["Awarding Agency"] in agencies]
        if codes == GRANT_CODES:
            rows = rows[:1]
        return AwardSet(rows=rows, capped=bool(max_pages == 1), pages=1)


@pytest.fixture
def nodes_csv(tmp_path):
    p = tmp_path / "nodes.csv"
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(NODES[0].keys()))
        w.writeheader()
        w.writerows(NODES)
    return str(p)


@pytest.fixture
def module_out(tmp_path, monkeypatch):
    p = tmp_path / "default_extract.csv"
    monkeypatch.setattr(run_usa, "OUT", str(p))
    monkeypatch.setattr(run_usa.paths, "WORK", tmp_path / "work")
    (tmp_path / "work").mkdir()
    return p


def _rows(path):
    with io.open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_cohort_reads_uniqueentityid_and_writes_both_totals(nodes_csv, module_out, tmp_path):
    out = tmp_path / "usa_results.csv"
    c = FakeUsa()
    run_usa.run(c, nodes_path=nodes_csv, ids=["O90175", "O97296", "O94424", "O97315"], out=str(out),
                queries={"O94424": "Amazon.com Inc"}, grants_for=("O97296",), max_pages=5)
    by = {r["org_id"]: r for r in _rows(out)}
    lm = by["O90175"]
    assert lm["status"] == "matched" and lm["uei"] == "DEMOUEI00001" and lm["basis"] == "uei"
    assert float(lm["all_agency_total"]) >= float(lm["dod_obligation_total"]) > 0
    assert lm["grants_total"] == "", "grants only where the row asks"
    assert "DEMOUEI00001:HARROW MILLS DEFENSE CORPORATION" in lm["candidate_ueis"]
    tnm = by["O97296"]
    assert tnm["status"] == "matched" and tnm["grants_count"] == "1"
    amz = by["O94424"]
    assert amz["status"] == "ambiguous" and amz["query"] == "Amazon.com Inc"
    assert amz["all_agency_total"] != "", "an ambiguous row still gets name-text totals, flagged"
    assert "identity HOLD" in amz["basis"]
    teth = by["O97315"]
    assert teth["status"] == "no_match" and teth["all_agency_total"] == ""
    assert not module_out.exists() and not (tmp_path / "work" / "usa_nodes_diff.csv").exists()
    assert (tmp_path / "usa_results.nodes_diff.csv").exists()
    assert any(call[3] == 5 for call in c.award_calls), "the page cap reaches the client"


def test_capped_flag_is_written(nodes_csv, module_out, tmp_path):
    out = tmp_path / "usa_results.csv"
    run_usa.run(FakeUsa(), nodes_path=nodes_csv, ids=["O90175"], out=str(out), max_pages=1)
    lm = _rows(out)[0]
    assert "dod" in lm["capped"] and "all" in lm["capped"]


def test_default_mode_is_unchanged(nodes_csv, module_out, tmp_path):
    c = FakeUsa()
    run_usa.run(c, nodes_path=nodes_csv)
    rows = _rows(module_out)
    assert [r["org_id"] for r in rows] == ["O90175"], "the default selector is still classification == contractor"
    assert list(rows[0].keys()) == run_usa.EXTRACT_COLS
    assert c.award_calls == [], "default mode never touches the additive method"
    assert (tmp_path / "work" / "usa_nodes_diff.csv").exists()


def test_parse_ids_accepts_a_query_column(tmp_path):
    p = tmp_path / "ids.csv"
    p.write_text("canon_id,name,usa_query\nO94424,Harrow Mills (DEMA),Harrow com Inc\nO90175,Harrow Mills Defense Corp,\n",
                 encoding="utf-8")
    ids, queries = run_usa.parse_ids("@" + str(p))
    assert ids == ["O94424", "O90175"] and queries == {"O94424": "Harrow com Inc"}
