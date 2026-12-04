"""Pins for the EDGAR A1 driver's cohort flags (SWEEPS-2, 2026-09-08).

the frozen-fixture rule: frozen fixtures on tmp paths; the pure resolver (t1b_bulk_resolver) is
untouched and still the gate. `--ids` takes the cohort from the worklist
(bypassing the registrationNumber-based cohort builder, which cannot see a CIK
held in cikCode) with a per-id query column, and `--out` scopes the diff and
its runlog so the driver's default work/ paths are never written by a cohort
run. The form-tolerant pass is a QUERY-layer retry: a title that differs from
the query only by a legal-form token is handed back to the same exact resolver.
"""
import csv
import io

import pytest

from wt.sources.edgar import run_t1b_a1 as a1
from wt.sources.edgar.t1b_bulk_resolver import build_index

TICKERS = {
    "0": {"cik_str": 9900320, "ticker": "AAPL", "title": "Ashgrove Kiln Inc."},
    "1": {"cik_str": 9909364, "ticker": "HMD", "title": "HARROW MILLS DEFENSE CORP"},
    "2": {"cik_str": 9913268, "ticker": "HRWP", "title": "Harrow Platforms, Inc."},
    "3": {"cik_str": 9911666, "ticker": "QCST", "title": "QUAYCAST CORP"},
    "4": {"cik_str": 9914436, "ticker": "BAX", "title": "Brindle Allston Holding Corp"},
    "5": {"cik_str": 9907533, "ticker": "NME", "title": "NORTHMARCH ENERGY INC"},
    "6": {"cik_str": 9916031, "ticker": "NMP", "title": "NORTHMARCH ENERGY PARTNERS, LP"},
    "7": {"cik_str": 111111, "ticker": "VNTV", "title": "Vantara Inc"},
    "8": {"cik_str": 222222, "ticker": "VNTQ", "title": "Vantara Corp"},
}

NODES = [
    {"id": "O90519", "name": "Ashgrove Kiln Inc.", "schema": "Organization", "status": "active",
     "registrationNumber": "", "cikCode": "9900320"},
    {"id": "O94428", "name": "Harrow Platforms (HRWP)", "schema": "Organization",
     "status": "active", "registrationNumber": "", "cikCode": ""},
    {"id": "O97309", "name": "Quaycast Corporation", "schema": "Organization",
     "status": "active", "registrationNumber": "", "cikCode": ""},
    {"id": "O90501", "name": "Brindle Allston", "schema": "Organization",
     "status": "active", "registrationNumber": "", "cikCode": ""},
    {"id": "O97317", "name": "Vantara", "schema": "Organization", "status": "active",
     "registrationNumber": "", "cikCode": ""},
    {"id": "P1", "name": "Some Person", "schema": "Person", "status": "active",
     "registrationNumber": "", "cikCode": ""},
]


@pytest.fixture
def nodes_csv(tmp_path):
    p = tmp_path / "nodes.csv"
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(NODES[0].keys()))
        w.writeheader()
        w.writerows(NODES)
    return str(p)


@pytest.fixture
def idx():
    return build_index(TICKERS)


def test_parse_ids_comma_list_and_csv_with_query_column(tmp_path):
    assert a1.parse_ids("O90519, O94428") == (["O90519", "O94428"], {})
    p = tmp_path / "ids.csv"
    p.write_text("canon_id,name,edgar_query\nO94428,Harrow Platforms (HRWP),Harrow Platforms\n"
                 "O90519,Ashgrove Kiln Inc.,\n", encoding="utf-8")
    ids, queries = a1.parse_ids("@" + str(p))
    assert ids == ["O94428", "O90519"]
    assert queries == {"O94428": "Harrow Platforms"}
    bad = tmp_path / "bad.csv"
    bad.write_text("canon_id,edgar_query\nO90519,Ashgrove Kiln Inc;Ashgrove Kiln Inc.\n", encoding="utf-8")
    with pytest.raises(ValueError):
        a1.parse_ids("@" + str(bad))


def test_cohort_from_ids_uses_the_query_and_reports_missing_ids(nodes_csv):
    cohort, missing = a1.cohort_from_ids(nodes_csv, ["O94428", "O90519", "P1", "O90999"],
                                         {"O94428": "Harrow Platforms"})
    assert cohort == [("O94428", "Harrow Platforms"), ("O90519", "Ashgrove Kiln Inc.")]
    assert missing == ["P1", "O90999"], "a Person or an unknown id is reported, never silently dropped"


def test_ids_run_writes_to_out_and_leaves_the_default_paths_alone(nodes_csv, tmp_path, monkeypatch):
    monkeypatch.setattr(a1, "WORK", tmp_path / "work")
    (tmp_path / "work").mkdir()
    out = tmp_path / "edgar_results.csv"
    rows = a1.resolve_ids(TICKERS, nodes_csv, ["O90519", "O94428"], {"O94428": "Harrow Platforms"})
    diff_path, runlog_path = a1.stage(rows, ["mode: test"], out=out)
    assert diff_path == out and runlog_path == tmp_path / "edgar_results.runlog.txt"
    got = list(csv.DictReader(io.open(out, encoding="utf-8", newline="")))
    assert [(r["org_id"], r["status"], r["cik"]) for r in got] == [
        ("O90519", "matched", "9900320"), ("O94428", "no_match", "")]
    assert not (tmp_path / "work" / "t1b_a1_diff.csv").exists()
    assert not (tmp_path / "work" / "t1b_a1_runlog.txt").exists()


def test_default_stage_paths_are_the_module_work_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(a1, "WORK", tmp_path)
    diff_path, runlog_path = a1.stage([{"org_id": "O90519", "name": "Ashgrove Kiln Inc.",
                                        "status": "matched", "cik": "9900320",
                                        "basis": "x", "source_id": ""}], ["mode: test"])
    assert diff_path == tmp_path / "t1b_a1_diff.csv"
    assert runlog_path == tmp_path / "t1b_a1_runlog.txt"


def test_known_answers_resolve_on_the_index(nodes_csv):
    rows = {r["org_id"]: r for r in a1.resolve_ids(TICKERS, nodes_csv, ["O90519"], {})}
    assert rows["O90519"]["status"] == "matched" and rows["O90519"]["cik"] == "9900320"
    cohort = [("O90175", "Harrow Mills Defense Corp")]
    from wt.sources.edgar.t1b_bulk_resolver import resolve_cohort
    r = resolve_cohort(cohort, build_index(TICKERS))[0]
    assert r["status"] == "matched" and r["cik"] == "9909364"


# --------------------------------------------------------------------------- #
# The form-tolerant pass (query layer; resolver untouched).
# --------------------------------------------------------------------------- #
def test_form_variants_finds_a_title_differing_only_by_a_legal_form_token(idx):
    assert a1.form_variants("Harrow Platforms", idx) == ["harrow platforms inc"]
    assert a1.form_variants("Quaycast Corporation", idx) == ["quaycast corp"]
    assert a1.form_variants("Northmarch Energy", idx) == ["northmarch energy inc"], \
        "Northmarch Energy Partners LP carries an extra core token and is not a variant"


def test_form_variants_never_strips_holding_or_other_core_tokens(idx):
    assert a1.form_variants("Brindle Allston", idx) == [], \
        "the Holding Corp is a distinct registrant, not a form variant"


def test_form_variants_returns_every_equal_core_title_for_the_resolver_to_hold(idx):
    assert a1.form_variants("Vantara", idx) == ["vantara corp", "vantara inc"]


def test_resolve_ids_form_tolerant_retries_only_the_zeros_and_records_the_title(nodes_csv):
    rows = {r["org_id"]: r for r in a1.resolve_ids(
        TICKERS, nodes_csv, ["O90519", "O94428", "O97309", "O90501", "O97317"],
        {"O94428": "Harrow Platforms", "O97309": "Quaycast Corporation",
         "O90501": "Brindle Allston", "O97317": "Vantara"}, form_tolerant=True)}
    assert rows["O90519"]["status"] == "matched" and rows["O90519"]["retry_title"] == ""
    assert rows["O94428"]["status"] == "matched" and rows["O94428"]["cik"] == "9913268"
    assert rows["O94428"]["retry_title"] == "harrow platforms inc"
    assert rows["O97309"]["status"] == "matched" and rows["O97309"]["cik"] == "9911666"
    assert rows["O90501"]["status"] == "no_match" and rows["O90501"]["retry_title"] == ""
    assert rows["O97317"]["status"] == "ambiguous", "two equal-core titles are a HOLD, never a pick"
    assert set(rows["O97317"]["cik"].split(";")) == {"111111", "222222"}


def test_resolve_ids_without_form_tolerance_keeps_the_exact_rule(nodes_csv):
    rows = {r["org_id"]: r for r in a1.resolve_ids(
        TICKERS, nodes_csv, ["O94428"], {"O94428": "Harrow Platforms"})}
    assert rows["O94428"]["status"] == "no_match"
    assert rows["O94428"].get("retry_title", "") == ""
