"""TDD for the CT SEEC (eCRIS) contributor-anchored discovery path (Batch 1,
P90001 / Avery A. Lindqvist).

Offline only (no seec.ct.gov egress in CI). The live route is eCRIS Receipt
Search (SearchingContribution.aspx) -> "Export" -> a real CSV; this suite pins
the PURE logic against the schema discovered live in Batch 1:
  - name_parts on eCRIS's FIRST [MIDDLE] LAST order (NOT FEC's "LAST, FIRST");
  - build_colmap exact-mapping the 26-col export header (and not colliding
    'State' with 'File To State', or 'Committee' with 'Committee Type');
  - classify_receipt against the kickoff Anchor match key (surname LINDQVIST ^
    first in {the given name, its variant} ^ middle in {none, the initial, the full name} AND (Hartford/Fairfield
    city OR state=CT OR employer~Quillmere); Tomas excluded; Sunniva flagged;
    bare-name -> review);
  - cycle_of / filer_type_of derivations (no committee_id/report_url in export);
  - schema_gate, raw_sha256, dedup_by_receipt_id, receipt_to_row;
  - run() end-to-end into a throwaway dir: a genuine zero is a FINDING (not a
    STOP), schema-mismatch and thousands-bleed are STOPs, no canonical write;
  - ECrisClient search->export payload construction against a fake session.
"""
import csv
import io
import os

import pytest

from wt.sources.ct_seec import ct_seec_parse as P
from wt.sources.ct_seec.ct_seec_parse import (
    name_parts, parse_amount, cycle_of, filer_type_of,
    build_colmap, parse_export_csv, normalize_record,
)
from wt.sources.ct_seec import run_ct_seec_discovery as disc
from wt.sources.ct_seec.run_ct_seec_discovery import (
    classify_receipt, schema_gate, raw_sha256, dedup_by_receipt_id,
    receipt_to_row, run, probe, EVIDENCE_COLS,
)

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "ct_seec_export_sample.csv")

# The real 26-column eCRIS export header, discovered live (Batch 1).
REAL_HEADER = ["Committee", "Contributor Name", "City", "State", "District",
               "Office Sought", "Employer", "Receipt Type", "Committee Type",
               "Transaction Date", "File To State", "Amount", "Receipt Status",
               "Occupation", "Election Year", "Contractor Executive Branch",
               "Contractor Legislative Branch", "Contractor", "Lobbyist",
               "Receipt ID", "", "Data Source", "Refiled Electronically",
               "Committee Party Affiliation", "Method of Payment", "Contribution ID"]


def _norm(name="", city="", state="", employer="", receipt_id="R1",
          receipt_date="06/01/2024", amount="1000.00", committee_name="C",
          committee_type="Candidate Committee", office_sought="State Senator",
          occupation=""):
    """A normalized (post-colmap) record — what classify_receipt/receipt_to_row read."""
    return {"receipt_id": receipt_id, "contributor_name": name, "city": city,
            "state": state, "employer": employer, "occupation": occupation,
            "receipt_date": receipt_date, "amount": amount,
            "committee_name": committee_name, "committee_type": committee_type,
            "office_sought": office_sought, "election_year": ""}


# ------------------------------- name parsing ------------------------------ #
def test_name_parts_first_middle_last():
    assert name_parts("Avery J Lindqvist") == ("LINDQVIST", "AVERY", "J")


def test_name_parts_no_middle():
    assert name_parts("Avery Lindqvist") == ("LINDQVIST", "AVERY", "")


def test_name_parts_three_token_middle():
    assert name_parts("Avery J Lindqvist") == ("LINDQVIST", "AVERY", "J")


def test_name_parts_comma_fallback():
    assert name_parts("Lindqvist, Avery J") == ("LINDQVIST", "AVERY", "J")


def test_name_parts_strips_suffix():
    assert name_parts("Avery Lindqvist Jr") == ("LINDQVIST", "AVERY", "")


def test_name_parts_single_token():
    assert name_parts("Lindqvist") == ("LINDQVIST", "", "")


# ------------------------------ scalar helpers ----------------------------- #
def test_parse_amount():
    assert parse_amount("2,900.00") == 2900.0
    assert parse_amount("$5,000") == 5000.0
    assert parse_amount("") == 0.0


def test_cycle_of_even_year_is_itself():
    assert cycle_of("07/07/2016") == 2016
    assert cycle_of("06/01/2024") == 2024


def test_cycle_of_odd_year_rolls_to_next_even():
    assert cycle_of("10/10/2023") == 2024
    assert cycle_of("03/01/2019") == 2020


def test_filer_type_state_office():
    assert filer_type_of("State Senator", "Candidate Committee") == "state"
    assert filer_type_of("Governor", "Candidate Committee") == "state"
    assert filer_type_of("State Representative", "Candidate Committee") == "state"


def test_filer_type_municipal_office():
    assert filer_type_of("Mayor", "Candidate Committee") == "municipal"
    assert filer_type_of("Judge of Probate", "Candidate Committee") == "municipal"


def test_filer_type_non_candidate_when_no_office():
    assert filer_type_of("", "Political Action Committee") == "non_candidate"
    assert filer_type_of("", "Party Committee") == "non_candidate"


# ------------------------------ schema / colmap ---------------------------- #
def test_build_colmap_maps_discovered_header():
    colmap, missing = build_colmap(REAL_HEADER)
    assert missing == []
    assert colmap["receipt_id"] == "Receipt ID"
    assert colmap["contributor_name"] == "Contributor Name"
    assert colmap["amount"] == "Amount"
    assert colmap["receipt_date"] == "Transaction Date"
    assert colmap["committee_name"] == "Committee"


def test_build_colmap_exact_match_avoids_collisions():
    # 'State' must not bind to 'File To State'; 'Committee' must not bind to 'Committee Type'.
    colmap, _ = build_colmap(REAL_HEADER)
    assert colmap["state"] == "State"
    assert colmap["committee_name"] == "Committee"
    assert colmap["committee_type"] == "Committee Type"


def test_build_colmap_flags_missing_required():
    header = [h for h in REAL_HEADER if h != "Receipt ID"]
    colmap, missing = build_colmap(header)
    assert "receipt_id" in missing


def test_parse_export_csv_reads_fixture():
    with open(FIXTURE, encoding="utf-8") as fh:
        header, rows = parse_export_csv(fh.read())
    assert "Receipt ID" in header
    assert len(rows) == 9
    assert rows[0]["Contributor Name"] == "Avery J Lindqvist"
    assert rows[0]["Receipt ID"] == "C9000001"


def test_normalize_record_maps_canonical_fields():
    with open(FIXTURE, encoding="utf-8") as fh:
        header, rows = parse_export_csv(fh.read())
    colmap, _ = build_colmap(header)
    n = normalize_record(rows[0], colmap)
    assert n["receipt_id"] == "C9000001"
    assert n["contributor_name"] == "Avery J Lindqvist"
    assert n["city"] == "Hartford" and n["state"] == "CT"
    assert "Lindqvist Marine" in n["employer"]


# ------------------------------ classification ----------------------------- #
def test_classify_initial_hometown_employer_is_match():
    conf, basis, g = classify_receipt(_norm("Avery J Lindqvist", "Hartford", "CT",
                                             "Lindqvist Marine Engineering"))
    assert conf == "match" and g == 0


def test_classify_given_name_employer_employer_out_of_state_is_match():
    conf, basis, _ = classify_receipt(_norm("Avery Lindqvist", "New York", "NY",
                                            "Lindqvist Marine Engineering LLC"))
    assert conf == "match" and "employer" in basis


def test_classify_full_middle_hometown_is_match():
    conf, basis, _ = classify_receipt(_norm("Avery J Lindqvist", "Hartford", "CT", "Self"))
    assert conf == "match" and "geo" in basis


def test_classify_steven_ct_state_is_match():
    conf, basis, _ = classify_receipt(_norm("Avery Lindqvist", "Stamford", "CT", "Retired"))
    assert conf == "match"


def test_classify_given_name_out_of_state_no_employer_is_review():
    conf, basis, _ = classify_receipt(_norm("Avery Lindqvist", "Beverly Hills", "CA", "Acme LLC"))
    assert conf == "review"


def test_classify_kenneth_is_no_match():
    conf, basis, _ = classify_receipt(_norm("Tomas Lindqvist", "Washington", "DC", "The Lindqvist Group"))
    assert conf == "no_match" and "excluded" in basis


def test_classify_spouse_is_flagged_review():
    conf, basis, g = classify_receipt(_norm("Sunniva Lindqvist", "Hartford", "CT", "Homemaker"))
    assert g == 1 and conf == "review" and conf != "match"


def test_classify_wrong_first_name_is_no_match():
    assert classify_receipt(_norm("Micah Lindqvist", "Hartford", "CT", "Stop Shop"))[0] == "no_match"


def test_classify_wrong_surname_is_no_match():
    assert classify_receipt(_norm("Avery Greenberg", "Hartford", "CT", "Quillmere"))[0] == "no_match"


# -------------------------------- gates / utils ---------------------------- #
def test_schema_gate_passes_on_discovered_header():
    g = schema_gate(REAL_HEADER)
    assert g["ok"] is True and not g["missing"]
    assert g["colmap"]["receipt_id"] == "Receipt ID"


def test_schema_gate_fails_on_missing_required():
    g = schema_gate([h for h in REAL_HEADER if h != "Amount"])
    assert g["ok"] is False and "amount" in g["missing"]


def test_raw_sha256_is_order_independent():
    assert raw_sha256(["payloadA", "payloadB"]) == raw_sha256(["payloadB", "payloadA"])


def test_dedup_by_receipt_id_keeps_one():
    rows = [_norm(receipt_id="R1"), _norm(receipt_id="R1"), _norm(receipt_id="R2")]
    out = dedup_by_receipt_id(rows)
    assert sorted(r["receipt_id"] for r in out) == ["R1", "R2"]


def test_receipt_to_row_columns_and_values():
    row = receipt_to_row(_norm("Avery J Lindqvist", "Hartford", "CT",
                               "Lindqvist Marine Engineering", receipt_id="C9000001",
                               receipt_date="10/15/2022", amount="1000.00",
                               committee_name="Hartford Town Committee",
                               office_sought="Mayor"))
    assert set(row.keys()) == set(EVIDENCE_COLS)
    assert row["receipt_id"] == "C9000001"
    assert row["amount"] == 1000.0
    assert row["cycle"] == 2022
    assert row["filer_type"] == "municipal"
    assert row["committee_id"] == "" and row["report_url"] == ""  # not in eCRIS export
    assert row["match_confidence"] == "match"
    assert row["address_city_state_zip"] == "Hartford, CT"


# --------------------------------- offline run ----------------------------- #
class _FakeClient:
    """Returns surname-substring-filtered fixture CSV (mirrors eCRIS txtContributorName),
    or an override csv_text for the zero/bleed/schema variants."""
    def __init__(self, csv_text=None):
        if csv_text is None:
            with open(FIXTURE, encoding="utf-8") as fh:
                csv_text = fh.read()
        self._text = csv_text

    def fetch_receipts(self, contributor_name, start_date, end_date, committee_type="All"):
        header, rows = parse_export_csv(self._text)
        sub = (contributor_name or "").upper()
        keep = [r for r in rows if sub in (r.get("Contributor Name") or "").upper()]
        out = io.StringIO()
        w = csv.DictWriter(out, fieldnames=header, extrasaction="ignore")
        w.writeheader()
        for r in keep:
            w.writerow(r)
        return out.getvalue()


def _header_only_csv():
    out = io.StringIO()
    csv.writer(out).writerow(REAL_HEADER)
    return out.getvalue()


def test_run_offline_stages_evidence_without_canonical_write(tmp_path):
    summary = run(_FakeClient(), str(tmp_path), name_variants=["Lindqvist"],
                  start="01/01/2015", end="12/31/2026", log=lambda *a: None)
    assert summary["status"] == "staged"
    assert summary["n"] == 8  # 8 Lindqvist-surname rows (Smythe excluded by the substring filter)
    assert summary["totals"]["match"] == 4
    assert summary["totals"]["review"] == 2
    assert summary["totals"]["no_match"] == 2
    assert summary["totals"]["spouse"] == 1
    ev = tmp_path / "ct_seec_contributions_evidence.csv"
    assert ev.exists()
    with open(ev, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 8
    confs = {r["receipt_id"]: r["match_confidence"] for r in rows}
    assert confs["C9000001"] == "match" and confs["C9000005"] == "review"
    assert confs["C9000006"] == "no_match"
    assert (tmp_path / "ct_seec_raw_receipts.csv").exists()
    assert (tmp_path / "ct_seec_raw_receipts.csv.sha256").exists()
    # no canonical artifact anywhere under the throwaway dir
    assert not any(p.name.startswith("nodes_v2") or p.name.startswith("edges_v2")
                   for p in tmp_path.rglob("*"))


def test_run_offline_genuine_zero_is_finding_not_stop(tmp_path):
    summary = run(_FakeClient(_header_only_csv()), str(tmp_path),
                  name_variants=["Lindqvist"], start="01/01/2015", end="12/31/2026",
                  log=lambda *a: None)
    assert summary["n"] == 0
    assert summary["status"] == "staged_zero"
    assert not summary["status"].startswith("STOP")
    # the evidence file is written (header only) so the zero is an auditable finding
    assert (tmp_path / "ct_seec_contributions_evidence.csv").exists()


def test_run_offline_stops_on_thousands_bleed(tmp_path):
    # synthesize a CSV with > thousands_stop Lindqvist rows
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=REAL_HEADER, extrasaction="ignore")
    w.writeheader()
    for i in range(2500):
        w.writerow({"Receipt ID": "Z%d" % i, "Contributor Name": "Avery Lindqvist",
                    "City": "Hartford", "State": "CT", "Amount": "10",
                    "Transaction Date": "01/01/2024", "Committee": "X",
                    "Committee Type": "Party Committee", "Office Sought": ""})
    summary = run(_FakeClient(out.getvalue()), str(tmp_path), name_variants=["Lindqvist"],
                  start="01/01/2015", end="12/31/2026", thousands_stop=2000,
                  log=lambda *a: None)
    assert summary["status"].startswith("STOP") and "bleed" in summary["status"].lower()
    assert not (tmp_path / "ct_seec_contributions_evidence.csv").exists()


def test_run_offline_stops_on_schema_gate_mismatch(tmp_path):
    bad_header = [h for h in REAL_HEADER if h != "Receipt ID"]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(bad_header)
    w.writerow(["x"] * len(bad_header))
    summary = run(_FakeClient(out.getvalue()), str(tmp_path), name_variants=["Lindqvist"],
                  start="01/01/2015", end="12/31/2026", log=lambda *a: None)
    assert summary["status"].startswith("STOP") and "schema" in summary["status"].lower()
    assert not (tmp_path / "ct_seec_contributions_evidence.csv").exists()


def test_probe_passes_when_control_returns_rows():
    p = probe(_FakeClient(), control_term="Lindqvist", start="01/01/2015",
              end="12/31/2026", log=lambda *a: None)
    assert p["ok"] is True and p["rows"] > 0
    assert "Receipt ID" in p["header"]


def test_probe_fails_on_header_only_control():
    p = probe(_FakeClient(_header_only_csv()), control_term="Lindqvist",
              start="01/01/2015", end="12/31/2026", log=lambda *a: None)
    assert p["ok"] is False


# ------------------------------- client transport -------------------------- #
class _Resp:
    def __init__(self, text="", content=b"", headers=None, status=200):
        self.text = text
        self.content = content
        self.headers = headers or {}
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http %d" % self.status_code)


_PAGE = ('<input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="VS1" />'
         '<input type="hidden" name="__VIEWSTATEGENERATOR" id="__VIEWSTATEGENERATOR" value="G1" />')
_CSV = b"Committee,Contributor Name,City,State,District,Office Sought,Employer,Receipt Type,Committee Type,Transaction Date,File To State,Amount,Receipt Status,Occupation,Election Year,Contractor Executive Branch,Contractor Legislative Branch,Contractor,Lobbyist,Receipt ID,,Data Source,Refiled Electronically,Committee Party Affiliation,Method of Payment,Contribution ID\r\nX,Avery J Lindqvist,Hartford,CT,,Mayor,Quillmere,Itemized Contributions from Individuals,Party Committee,10/15/2022,10/20/2022,1000.00,Original,Exec,2022,,,NO,NO,C1,,eFILE,NO,Rep,Check,0001\r\n"


class _FakeSession:
    def __init__(self):
        self.headers = {}
        self.posts = []

    def get(self, url, timeout=None):
        return _Resp(text=_PAGE)

    def post(self, url, data=None, timeout=None):
        self.posts.append(data)
        if data and any(k.endswith("btnPrint") for k in data):
            return _Resp(content=_CSV,
                         headers={"Content-Disposition": "attachment; filename=Receipts.csv",
                                  "Content-Type": "application/octet-stream"})
        return _Resp(text=_PAGE)  # the search postback


def test_client_search_then_export_returns_csv():
    from wt.sources.ct_seec.ct_seec_client import ECrisClient
    sess = _FakeSession()
    c = ECrisClient(session=sess, min_interval=0)
    text = c.fetch_receipts("Lindqvist", "01/01/2015", "12/31/2026")
    assert "Avery J Lindqvist" in text
    assert "Contributor Name" in text.splitlines()[0]
    # two posts: search then export
    assert len(sess.posts) == 2
    search, export = sess.posts
    assert any(k.endswith("txtContributorName") and v == "Lindqvist" for k, v in search.items())
    assert any(k.endswith("btnSearch") for k in search)
    assert any(k.endswith("btnPrint") and v == "Export" for k, v in export.items())
    assert any(k.endswith("rblPageRange") and v == "A" for k, v in export.items())


def test_client_raises_when_export_not_csv():
    from wt.sources.ct_seec.ct_seec_client import ECrisClient

    class _NoCsvSession(_FakeSession):
        def post(self, url, data=None, timeout=None):
            self.posts.append(data)
            return _Resp(text="<html>not a csv</html>")

    c = ECrisClient(session=_NoCsvSession(), min_interval=0)
    with pytest.raises(RuntimeError):
        c.fetch_receipts("Lindqvist", "01/01/2015", "12/31/2026")
