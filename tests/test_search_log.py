"""Pins for wt.sources._base.searchlog -- the per-job search log and the search record
rendered from it (recon 2.1a, the workshop kit's
search-log.csv / search-record.md as the target shape).

the frozen-fixture rule: tmp_path only, no canon, no network. The transport hook is exercised with the
same fake session the base tests use.
"""
import csv
from pathlib import Path

import pytest

from wt.sources._base import searchlog as sl
from wt.sources._base.client import BaseClient


def _rows(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


# ---------------------------------------------------------------- the log

def test_columns_are_the_fixed_eleven_and_n_total_is_last():
    assert sl.SEARCH_LOG_COLUMNS == ["ts", "source", "query", "variant_of", "n_results",
                                     "reviewed_ids", "verdict", "note", "match_rule", "pdf_coverage", "n_total"]
    assert sl.SEARCH_LOG_COLUMNS[-1] == "n_total"


def test_record_derives_empty_and_ok_from_the_count(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    a = log.record("EDGAR", "Acme Holdings", n_results=0)
    b = log.record("EDGAR", "Acme Holdings LLC", n_results=3, variant_of="Acme Holdings")
    assert a["verdict"] == "empty" and b["verdict"] == "ok"
    rows = _rows(log.path)
    assert [r["verdict"] for r in rows] == ["empty", "ok"]
    assert rows[1]["variant_of"] == "Acme Holdings"
    assert rows[0]["ts"]  # ISO timestamp, never blank


def test_verdict_vocabulary_is_closed(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    with pytest.raises(ValueError):
        log.record("EDGAR", "x", verdict="nothing")
    for v in sl.VERDICTS:
        log.record("EDGAR", "q-" + v, verdict=v)


def test_rate_limit_is_never_written_as_empty(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    with pytest.raises(ValueError):
        log.record("CourtListener", "x", verdict="empty", note="HTTP 429")
    r = log.record("CourtListener", "x", verdict="rate-limited", note="HTTP 429 twice")
    assert r["verdict"] == "rate-limited"


def test_repeat_of_the_same_question_is_marked(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("GLEIF", "Acme", n_results=1)
    r = log.record("GLEIF", "Acme", n_results=1)
    assert "REPEAT" in r["note"]
    assert "REPEAT" not in _rows(log.path)[0]["note"]


def test_reviewed_ids_carry_the_read_level(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    r = log.record("CourtListener", "Acme", n_results=2,
                   reviewed=[("D1", "the index entry"), ("D2", "the full document")])
    assert r["reviewed_ids"] == "D1:the index entry;D2:the full document"
    with pytest.raises(ValueError):
        log.record("CourtListener", "Acme", n_results=1, reviewed=[("D3", "glanced at")])
    assert "the full document" in sl.READ_LEVELS and "the citation only" in sl.READ_LEVELS


# ---------------------------------------------------------------- the matching rule
# South Dakota's eCourts portal matches a business name EXACTLY: "Harbor Street Homes"
# returned no results while "Harbor Street Homes Inc" returned case 49CIV00-000000, where
# the party appears. A zero recorded without the portal's rule reads as an absence when it is
# only a zero for one exact string.

_LEGACY_HEADER = "ts,source,query,variant_of,n_results,reviewed_ids,verdict,note\n"


def _empty_section(text):
    return text.split("Searched, and nothing came back", 1)[1].split("Searched, and something", 1)[0]


def test_match_rule_vocabulary_is_closed_and_defaults_to_na(tmp_path):
    assert sl.MATCH_RULES == ("exact", "starts-with", "contains", "token", "fuzzy", "unknown", "n/a")
    log = sl.SearchLog(tmp_path / "search_log.csv")
    assert log.record("EDGAR", "Acme", n_results=1)["match_rule"] == "n/a"      # the frozen drivers pass none
    with pytest.raises(ValueError):
        log.record("SD eCourts", "refused", n_results=0, match_rule="sort of")
    for rule in sl.MATCH_RULES:
        assert log.record("SD eCourts", "q-" + rule, n_results=0, match_rule=rule)["match_rule"] == rule
    rows = _rows(log.path)
    assert [r["match_rule"] for r in rows] == ["n/a"] + list(sl.MATCH_RULES)
    assert "refused" not in log.path.read_text(encoding="utf-8")                # the refused row wrote nothing


def test_empty_row_with_no_rule_renders_as_before(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street Homes", n_results=0)
    empty = _empty_section(sl.render_search_record(log.rows(), today="2026-10-01"))
    assert "Harbor Street Homes" in empty
    assert "exact string" not in empty and "matching rule unknown" not in empty


def test_empty_under_unknown_is_a_zero_and_not_an_absence(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street Homes", n_results=0, match_rule="unknown")
    log.record("SD eCourts", "Harbor Street Homes Inc", n_results=1, match_rule="unknown",
               variant_of="Harbor Street Homes", reviewed=[("49CIV00-000000", "the index entry")])
    text = sl.render_search_record(log.rows(), entity="Harbor Street Homes", today="2026-10-01")
    empty = _empty_section(text)
    assert "zero, matching rule unknown; not an absence" in empty
    assert "Harbor Street Homes Inc" not in empty
    ok = text.split("Searched, and something came back", 1)[1].split("## What each name variant added", 1)[0]
    assert "Harbor Street Homes Inc" in ok and "not an absence" not in ok     # the ok row stays ok


def test_empty_under_exact_is_a_zero_for_that_exact_string(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street Homes", n_results=0, match_rule="exact")
    log.record("SD eCourts", "Harbor Street Homes Inc", n_results=1, match_rule="exact",
               variant_of="Harbor Street Homes", reviewed=[("49CIV00-000000", "the index entry")])
    text = sl.render_search_record(log.rows(), entity="Harbor Street Homes", today="2026-10-01")
    empty = _empty_section(text)
    assert 'zero for the exact string "Harbor Street Homes"' in empty
    assert "not an absence" not in empty
    assert "Harbor Street Homes Inc" not in empty
    ok = text.split("Searched, and something came back", 1)[1].split("## What each name variant added", 1)[0]
    assert "Harbor Street Homes Inc" in ok and "exact string" not in ok


def test_a_legacy_log_without_the_column_reads_as_na_and_takes_a_new_row(tmp_path):
    path = tmp_path / "search_log.csv"
    path.write_text(_LEGACY_HEADER + "2026-09-26T00:00:00+00:00,EDGAR,Acme Holdings,,0,,empty,full-text\n",
                    encoding="utf-8", newline="")
    log = sl.SearchLog(path)
    assert [r["match_rule"] for r in log.rows()] == ["n/a"]          # absent column reads as n/a
    assert "Acme Holdings" in _empty_section(sl.render_search_record(log.rows(), today="2026-10-01"))
    log.record("SD eCourts", "Harbor Street Homes", n_results=0, match_rule="exact")
    rows = _rows(path)                                              # the header was brought current, not mis-columned
    assert list(rows[0].keys()) == sl.SEARCH_LOG_COLUMNS
    assert [(r["query"], r["match_rule"]) for r in rows] == [("Acme Holdings", "n/a"),
                                                              ("Harbor Street Homes", "exact")]
    assert rows[0]["note"] == "full-text"


def test_a_value_outside_the_vocabulary_in_a_hand_edited_log_reads_as_unknown(tmp_path):
    path = tmp_path / "search_log.csv"
    path.write_text(_LEGACY_HEADER.rstrip("\n") + ",match_rule\n"
                    "2026-10-01T00:00:00+00:00,SD eCourts,Acme,,0,,empty,,roughly\n", encoding="utf-8", newline="")
    rows = sl.SearchLog(path).rows()
    assert rows[0]["match_rule"] == "unknown"
    assert "matching rule unknown; not an absence" in _empty_section(sl.render_search_record(rows, today="2026-10-01"))


def test_absences_table_states_the_rule_for_a_zero_under_a_known_rule(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street Homes", n_results=0, match_rule="exact")
    log.record("SD eCourts", "Other Co", n_results=0, match_rule="unknown")
    log.record("EDGAR", "Acme Holdings", n_results=0)
    lines = sl.absences_table(log.path, today="2026-10-01").splitlines()[2:]
    assert lines[0].startswith('| Zero for the exact string "Harbor Street Homes" in SD eCourts |')
    assert "matching rule: exact" in lines[0] and "No record" not in lines[0]
    assert "matching rule unknown, not an absence" in lines[1] and "No record" not in lines[1]
    assert lines[2].startswith("| No record for Acme Holdings in EDGAR |") and "matching rule" not in lines[2]


def test_log_path_lives_under_work_job(tmp_path, monkeypatch):
    monkeypatch.setattr(sl, "WORK", tmp_path)
    assert sl.search_log_path("JOB-X") == tmp_path / "JOB-X" / "search_log.csv"


# ---------------------------------------------------------------- the record

def _seed(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("EDGAR", "Acme Holdings", n_results=0, note="full-text, 2001 onward")
    log.record("CourtListener", "Acme Holdings", verdict="rate-limited", note="HTTP 429 twice")
    log.record("GLEIF", "Acme Holdings", n_results=2, reviewed=[("LEI1", "summary fields only")])
    log.record("FARA", "Acme Holdings", verdict="skipped", note="a company, not a foreign agent")
    log.record("OpenCorporates", "Acme Holdings", verdict="error", note="HTTP 500")
    return log


def test_search_record_is_written_from_the_log_with_every_status_section(tmp_path):
    log = _seed(tmp_path)
    out = sl.write_search_record(log.path, entity="Acme Holdings", today="2026-09-26")
    text = Path(out).read_text(encoding="utf-8")
    assert out.name == "search_record.md" and out.parent == log.path.parent
    assert "not by a model" in text
    for heading in ("Searches that failed", "Searches that hit a rate limit", "Not asked, by design",
                    "Searched, and nothing came back", "Searched, and something came back"):
        assert heading in text
    # a rate limit sits under its own heading, never under the empty one
    empty = text.split("Searched, and nothing came back", 1)[1].split("Searched, and something", 1)[0]
    assert "CourtListener" not in empty and "EDGAR" in empty


def test_absences_table_has_the_skerrowmere_columns_and_only_empty_rows(tmp_path):
    log = _seed(tmp_path)
    table = sl.absences_table(log.path, today="2026-09-26")
    head = table.splitlines()[0]
    for col in ("Negative finding", "Database or source searched", "Query or review", "Date; basis"):
        assert col in head
    body = "\n".join(table.splitlines()[2:])
    assert "EDGAR" in body and "CourtListener" not in body and "GLEIF" not in body


def test_record_is_rewritten_whole_and_idempotent(tmp_path):
    log = _seed(tmp_path)
    a = Path(sl.write_search_record(log.path, entity="Acme", today="2026-09-26")).read_bytes()
    b = Path(sl.write_search_record(log.path, entity="Acme", today="2026-09-26")).read_bytes()
    assert a == b


def test_search_record_shows_what_each_name_variant_added(tmp_path):
    """The AP's exclusivity count (a conference session, 2026-09-29), over the records
    read: a variant that surfaced nothing of its own is dropped next run, and a record only a variant
    found is where a namesake is likeliest, so it is read before it counts."""
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("EDGAR", "Acme Holdings", n_results=2,
               reviewed=[("A1", "the index entry"), ("A2", "the index entry")])
    log.record("EDGAR", "Acme Holdings LP", variant_of="Acme Holdings", n_results=1,
               reviewed=[("A2", "the index entry")])
    log.record("EDGAR", "Acme Hldgs", variant_of="Acme Holdings", n_results=2,
               reviewed=[("A2", "the index entry"), ("X9", "the full document")])
    log.record("GLEIF", "Acme Holdings", n_results=1, reviewed=[("A2", "summary fields only")])
    rows = {(r["source"], r["query"]): r for r in sl.variant_exclusivity(log.rows())}
    assert rows[("EDGAR", "Acme Holdings")]["only"] == ["A1"]
    assert rows[("EDGAR", "Acme Holdings LP")]["only"] == []
    assert rows[("EDGAR", "Acme Hldgs")]["only"] == ["X9"]
    assert rows[("EDGAR", "Acme Hldgs")]["read"] == 2
    assert ("GLEIF", "Acme Holdings") not in rows          # no variant on that source: nothing to compare
    text = sl.render_search_record(log.rows(), entity="Acme Holdings", today="2026-09-29")
    section = text.split("## What each name variant added", 1)[1].split("\n---\n", 1)[0]
    lp = [ln for ln in section.splitlines() if ln.startswith("| EDGAR | Acme Holdings LP |")]
    assert lp and "drop it next run" in lp[0]
    assert "X9" in section and "A2" not in section


def test_variant_exclusivity_keeps_an_id_that_holds_a_colon(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("GLEIF", "Acme Holdings", n_results=1, reviewed=[("urn:lei:A1", "the index entry")])
    log.record("GLEIF", "Acme Hldgs", variant_of="Acme Holdings", n_results=1,
               reviewed=[("urn:lei:B2", "the index entry")])
    rows = {r["query"]: r for r in sl.variant_exclusivity(log.rows())}
    assert rows["Acme Holdings"]["only"] == ["urn:lei:A1"] and rows["Acme Hldgs"]["only"] == ["urn:lei:B2"]


def test_search_record_without_variants_has_no_variant_section(tmp_path):
    text = sl.render_search_record(_seed(tmp_path).rows(), entity="Acme Holdings", today="2026-09-26")
    assert "What each name variant added" not in text


# ---------------------------------------------------------------- the transport hook

class _Resp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self._p, self.headers = status, payload, headers or {}

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http %d" % self.status_code)


class _Session:
    def __init__(self, responses):
        self.responses, self.headers, self.calls = list(responses), {}, []

    def get(self, url, **kw):
        self.calls.append(url)
        return self.responses.pop(0)


def _client(responses, log):
    clock = {"t": 100.0}
    return BaseClient(session=_Session(responses), sleep=lambda s: None,
                      clock=lambda: clock["t"], search_log=log, source="EDGAR")


def test_client_logs_ok_with_a_derived_count(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    c = _client([_Resp(200, {"results": [1, 2, 3]})], log)
    c._get("http://x/search?q=acme")
    row = _rows(log.path)[-1]
    assert row["source"] == "EDGAR" and row["verdict"] == "ok" and row["n_results"] == "3"
    assert "http://x/search?q=acme" in row["query"]


def test_client_logs_empty_on_a_zero_count(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    _client([_Resp(200, {"results": []})], log)._get("http://x/u")
    assert _rows(log.path)[-1]["verdict"] == "empty"


def test_client_logs_rate_limited_when_the_loop_exhausts_on_429(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    c = _client([_Resp(429), _Resp(429)], log)
    with pytest.raises(RuntimeError):
        c._get("http://x/u", tries=2)
    assert _rows(log.path)[-1]["verdict"] == "rate-limited"


def test_client_logs_error_on_a_non_retryable_failure(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    c = _client([_Resp(404)], log)
    with pytest.raises(RuntimeError):
        c._get("http://x/u")
    assert _rows(log.path)[-1]["verdict"] == "error"


def test_client_without_a_log_writes_nothing(tmp_path):
    clock = {"t": 100.0}
    c = BaseClient(session=_Session([_Resp(200, {"results": []})]), sleep=lambda s: None,
                   clock=lambda: clock["t"])
    assert c._get("http://x/u") == {"results": []}
    assert not list(tmp_path.iterdir())


# ---------------------------------------------------------------- pdf coverage on a zero (H5)

def test_columns_hold_pdf_coverage_and_the_vocabulary_is_closed(tmp_path):
    """a zero that rests on a held PDF names how much of the PDF a
    text search could read, so a scan with no text layer is never written as an absence."""
    assert "pdf_coverage" in sl.SEARCH_LOG_COLUMNS
    assert sl.PDF_COVERAGE == ("native", "sparse", "image_only", "mixed", "n/a")
    log = sl.SearchLog(tmp_path / "search_log.csv")
    row = log.record("held-pdf", "Harbor Street", n_results=0, match_rule="token", pdf_coverage="sparse")
    assert row["pdf_coverage"] == "sparse"
    assert log.record("held-pdf", "other", n_results=1)["pdf_coverage"] == "n/a"
    with pytest.raises(ValueError, match="pdf_coverage"):
        log.record("held-pdf", "x", n_results=0, pdf_coverage="scanned")


def test_an_empty_over_an_image_only_pdf_is_refused_as_unread(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    with pytest.raises(ValueError, match="unread"):
        log.record("held-pdf", "Harbor Street", n_results=0, pdf_coverage="image_only")
    row = log.record("held-pdf", "Harbor Street", verdict="skipped", pdf_coverage="image_only",
                     note="no text layer; render and read the pages first")
    assert row["verdict"] == "skipped" and row["pdf_coverage"] == "image_only"


def test_a_zero_under_sparse_coverage_renders_the_coverage_clause(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("held-pdf", "Harbor Street", n_results=0, match_rule="token", pdf_coverage="sparse")
    text = sl.render_search_record(log.rows())
    assert "sparse" in text and "text layer" in text
    table = sl.absences_table(log.path)
    assert "sparse" in table


def test_a_legacy_nine_column_log_reads_as_na_and_gains_the_column_on_the_next_row(tmp_path):
    p = tmp_path / "search_log.csv"
    p.write_text("ts,source,query,variant_of,n_results,reviewed_ids,verdict,note,match_rule\n"
                 "2026-10-01T00:00:00+00:00,fec,alpha,,0,,empty,,exact\n", encoding="utf-8")
    log = sl.SearchLog(p)
    assert log.rows()[0]["pdf_coverage"] == "n/a"
    log.record("fec", "beta", n_results=2)
    rows = _rows(p)
    assert list(rows[0]) == sl.SEARCH_LOG_COLUMNS and rows[0]["pdf_coverage"] == "n/a" and rows[1]["query"] == "beta"

def test_the_record_shows_what_came_back_and_how_much_of_it_was_read(tmp_path):
    """the record listed what each search returned and never what the
    run opened of it, so a search that came back with forty and was read for two looked the same as
    one read through. Hagar's FieldGuide lost broad leads by reading selectively; his remedy is to
    make coverage visible. The Read column states it from the log, by read level. An ok row whose
    source gave no count printed 0, which contradicted its own heading; it now says so."""
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("CourtListener", "Acme Holdings", n_results=40,
               reviewed=[("D1", "the full document"), ("D2", "the headline and snippet")])
    log.record("EDGAR", "Acme Holdings", n_results=5)
    log.record("Exa", "Acme Holdings board", verdict="ok", reviewed=[("u1", "the full document")])
    log.record("GLEIF", "Acme Holdings", n_results=1, reviewed=[("LEI1", "summary fields only")])
    text = sl.render_search_record(log.rows(), today="2026-10-03")
    ok = text.split("Searched, and something came back", 1)[1]
    assert "| Source | What was asked | Results | Read |" in ok
    assert "| CourtListener | Acme Holdings | 40 | 2 of 40 (1 in full) |" in ok
    assert "| EDGAR | Acme Holdings | 5 | none of 5 |" in ok
    assert "| Exa | Acme Holdings board | not reported | 1 (1 in full) |" in ok
    assert "| GLEIF | Acme Holdings | 1 | 1 of 1 (0 in full) |" in ok
    assert "came back and was not opened" in ok
    empty = _empty_section(sl.render_search_record(_seed(tmp_path / "seed").rows(), today="2026-10-03"))
    assert "| Source | What was asked | Note |" in empty and "Read |" not in empty


# ---------------------------------------------------------------- the total beside the rows (A3)
# 100 rows returned of 340 cannot prove a list, a ranking or a total
# (auto-ontology's query-eval-013). The red case is an earlier job, 2026-09-10: the Senate LDA API returned 25 rows to a
# page_size=100 request, and only count against returned exposed it.

def test_a3_the_log_keeps_the_sources_total_beside_the_rows_returned(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    assert log.record("lda", "q", n_results=25, n_total=60)["n_total"] == "60"
    assert log.record("lda", "r", n_results=25)["n_total"] == ""
    assert [(r["n_results"], r["n_total"]) for r in _rows(log.path)] == [("25", "60"), ("25", "")]


def test_a3_a_log_begun_before_the_column_reads_blank_and_gains_it_on_the_next_row(tmp_path):
    p = tmp_path / "search_log.csv"
    p.write_text("ts,source,query,variant_of,n_results,reviewed_ids,verdict,note,match_rule,pdf_coverage\n"
                 "2026-10-01T00:00:00+00:00,fec,alpha,,0,,empty,,exact,n/a\n", encoding="utf-8")
    log = sl.SearchLog(p)
    assert log.rows()[0]["n_total"] == ""
    log.record("fec", "beta", n_results=2, n_total=9)
    rows = _rows(p)
    assert list(rows[0]) == sl.SEARCH_LOG_COLUMNS
    assert [(r["query"], r["n_total"]) for r in rows] == [("alpha", ""), ("beta", "9")]


@pytest.mark.parametrize("payload,total", [
    ({"count": 60, "results": [1]}, 60),
    ({"total": 7, "data": []}, 7),
    ({"totalCount": 9, "items": [1]}, 9),
    ({"total_count": 4, "items": []}, 4),
    ({"hits": {"total": 12, "hits": [1]}}, 12),
    ({"hits": {"total": {"value": 13, "relation": "eq"}, "hits": [1]}}, 13),
    ({"results": [1, 2]}, None),
    ({"count": True, "results": []}, None),
    ({"hits": [1]}, None),
    ({"hits": {"total": {"relation": "eq"}}}, None),
    ([1, 2], None),
    (None, None),
])
def test_a3_the_total_comes_from_the_envelopes_own_field(payload, total):
    assert sl.total_results(payload) == total


def test_the_count_stays_the_rows_returned():                         # passes before and after: count_results did not move
    assert sl.count_results({"count": 60, "next": "u", "results": [1] * 25}) == 25


def test_a3_the_transport_fills_the_total(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    _client([_Resp(200, {"count": 60, "results": [1, 2, 3]})], log)._get("http://x/a")
    _client([_Resp(200, {"hits": {"total": {"value": 13}, "hits": [1]}})], log)._get("http://x/b")
    _client([_Resp(200, {"results": [1]})], log)._get("http://x/c")
    assert [(r["n_results"], r["n_total"]) for r in _rows(log.path)] == [("3", "60"), ("1", "13"), ("1", "")]


@pytest.mark.parametrize("row,cell", [
    ({"n_results": "25", "n_total": "60"}, "none of 25; 25 returned of 60"),
    ({"n_results": "25", "n_total": "60", "reviewed_ids": "D1:the full document"}, "1 of 25 (1 in full); 25 returned of 60"),
])
def test_a3_the_read_cell_says_how_much_of_the_total_came_back(row, cell):
    assert sl.read_cell(row) == cell


@pytest.mark.parametrize("row,cell", [
    ({"n_results": "25", "n_total": "25"}, "none of 25"),
    ({"n_results": "25", "n_total": "10"}, "none of 25"),
    ({"n_results": "25", "n_total": ""}, "none of 25"),
    ({"n_results": "25"}, "none of 25"),
    ({"n_results": "", "n_total": "60"}, "none"),
])
def test_the_read_cell_stays_as_it_was_with_no_larger_total(row, cell):   # passes before and after
    assert sl.read_cell(row) == cell


def test_a3_the_record_prints_the_rows_against_the_total(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("lda", "q", n_results=25, n_total=60)
    log.record("lda", "whole", n_results=25, n_total=25)
    ok = sl.render_search_record(log.rows(), today="2026-11-03").split("Searched, and something came back", 1)[1]
    assert "| lda | q | 25 | none of 25; 25 returned of 60 |" in ok
    assert "| lda | whole | 25 | none of 25 |" in ok
    assert "cannot prove a list, a ranking or a total" in ok


def test_a3_an_empty_page_with_a_total_says_so(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("lda", "page past the end", n_results=0, n_total=60)
    assert "0 returned of 60" in _empty_section(sl.render_search_record(log.rows(), today="2026-11-03"))


def test_a3_the_capped_note_states_the_stop_and_what_came_back():
    note = sl.capped_note(2, 50, 60)
    assert "max_pages=2" in note and "50 returned of 60" in note and sl.is_capped({"note": note})
    assert "50 returned, total not reported" in sl.capped_note(2, 50, None)
    assert not sl.is_capped({"note": "pages=2"}) and not sl.is_capped({})


def test_a3_the_record_names_a_capped_row(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("lda", "q", n_results=25, n_total=60, note=sl.capped_note(2, 50, 60))
    log.record("lda", "whole", n_results=10, n_total=10)
    ok = sl.render_search_record(log.rows(), today="2026-11-03").split("Searched, and something came back", 1)[1]
    capped = [ln for ln in ok.splitlines() if ln.startswith("| lda | q |")][0]
    assert "capped" in capped and "50 returned of 60" in capped
    assert "capped" not in [ln for ln in ok.splitlines() if ln.startswith("| lda | whole |")][0]


def test_a3_a_repeated_capped_row_stays_capped(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("lda", "q", n_results=25, n_total=60, note=sl.capped_note(2, 50, 60))
    assert sl.is_capped(log.record("lda", "q", n_results=25, n_total=60, note=sl.capped_note(2, 50, 60)))


def test_a3_a_capped_row_is_never_an_absence(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    sl.log_page(log, "lda", "http://x/empty", {"count": 60, "next": "u", "results": []}, sl.capped_note(1, 0, 60))
    assert log.rows()[0]["verdict"] == "ok"
    assert "http://x/empty" not in sl.absences_table(log.path)


def test_a3_log_page_does_nothing_without_a_log():
    assert sl.log_page(None, "lda", "http://x", {"results": []}) is None


def test_a3_a_paged_result_is_a_plain_list_that_says_where_it_stopped():
    got = sl.PagedResult([1, 2], capped=True, n_returned=50, n_total=60)
    assert got == [1, 2] and isinstance(got, list) and len(got) == 2
    assert (got.capped, got.n_returned, got.n_total) == (True, 50, 60)
    assert sl.PagedResult([]).capped is False


# a driver reads the stop off the client's return.
def test_wire_a_paged_result_states_its_own_stop():
    got = sl.PagedResult([1, 2], capped=True, n_returned=50, n_total=60)
    assert got.stop_note == sl.capped_note(2, 50, 60)                  # max_pages defaults to the pages it holds
    assert sl.PagedResult([1], capped=True, n_returned=4, max_pages=2).stop_note == sl.capped_note(2, 4, None)
    assert sl.PagedResult([1], n_returned=1, n_total=1).stop_note == ""


def test_wire_stop_of_is_blank_for_a_plain_list_from_a_callers_fake():
    assert sl.stop_of([1, 2]) == ""
    assert sl.stop_of(sl.PagedResult([1, 2], capped=True, n_returned=50, n_total=60)) == sl.capped_note(2, 50, 60)


# ---------------------------------------------------------------- a zero's variants (A4)
# a zero for an exact string shows whether its spelling variants were tried. The
# red case is the Harbor Street Homes pair behind the hard rules.

def test_a4_a_lone_exact_zero_says_its_variants_were_not_tried(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street Homes", n_results=0, match_rule="exact")
    empty = _empty_section(sl.render_search_record(log.rows(), today="2026-11-03"))
    assert 'zero for the exact string "Harbor Street Homes"; variants not tried' in empty
    row = sl.absences_table(log.path, today="2026-11-03").splitlines()[2]
    assert row.startswith('| Zero for the exact string "Harbor Street Homes" in SD eCourts |')
    assert "variants not tried" in row


def test_a4_a_starts_with_zero_says_so_too(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street", n_results=0, match_rule="starts-with")
    assert "variants not tried" in _empty_section(sl.render_search_record(log.rows(), today="2026-11-03"))
    assert "variants not tried" in sl.absences_table(log.path, today="2026-11-03")


def test_a4_logging_the_variant_clears_the_clause_and_the_record_lists_it(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street Homes", n_results=0, match_rule="exact")
    assert "variants not tried" in sl.absences_table(log.path, today="2026-11-03")
    log.record("SD eCourts", "Harbor Street Homes Inc", n_results=1, match_rule="exact",
               variant_of="Harbor Street Homes", reviewed=[("49CIV00-000000", "the index entry")])
    text = sl.render_search_record(log.rows(), today="2026-11-03")
    assert "variants not tried" not in text
    assert "variants not tried" not in sl.absences_table(log.path, today="2026-11-03")
    assert "Harbor Street Homes Inc" in text.split("## What each name variant added", 1)[1]


def test_a4_a_variant_on_another_source_does_not_clear_the_clause(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street Homes", n_results=0, match_rule="exact")
    log.record("GLEIF", "Harbor Street Homes Inc", n_results=1, variant_of="Harbor Street Homes")
    empty = _empty_section(sl.render_search_record(log.rows(), today="2026-11-03"))
    assert 'zero for the exact string "Harbor Street Homes"; variants not tried' in empty


# Canaries that pass before and after: the clause reaches only the two rules, and never a row that is itself a variant.
@pytest.mark.parametrize("rule", ["contains", "token", "fuzzy", "unknown", "n/a"])
def test_a_zero_under_a_wider_rule_owes_no_variants(tmp_path, rule):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street Homes", n_results=0, match_rule=rule)
    assert "variants not tried" not in sl.render_search_record(log.rows(), today="2026-11-03")
    assert "variants not tried" not in sl.absences_table(log.path, today="2026-11-03")


def test_a_zero_on_a_variant_itself_owes_no_variants(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    log.record("SD eCourts", "Harbor Street Homes", n_results=1, match_rule="exact")
    log.record("SD eCourts", "Harbor Street Homes LLC", n_results=0, match_rule="exact",
               variant_of="Harbor Street Homes")
    assert "variants not tried" not in sl.render_search_record(log.rows(), today="2026-11-03")
