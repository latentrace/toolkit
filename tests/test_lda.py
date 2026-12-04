"""Contract tests for wt.sources.lda on the frozen fixture cache under tests/fixtures/lda/
(no egress, no live canon, no key). The samples are synthetic
(tests/fixtures/lda/_build.py)."""
import csv
import json
import pathlib
import re

import pytest

from wt.sources._base import searchlog as sl
from wt.sources._base.rawcache import SchemaMismatch, cache_fetch
from wt.sources.lda import lda_parse as lp
from wt.sources.lda import run_lda as rl
from wt.sources.lda.lda_client import LdaClient

FIX = pathlib.Path(__file__).parent / "fixtures" / "lda"
RAW = FIX / "raw"


def _client():
    return LdaClient(use_env=False, fetch=cache_fetch(RAW), min_interval=0, sleep=lambda s: None)


def test_urls_are_pinned_and_unknown_filters_refused():
    c = LdaClient(use_env=False)
    assert c.filings_url({"filing_year": 2025, "client_name": "Skerrowmere"}, 2, 3) == \
        "https://lda.gov/api/v1/filings/?client_name=Skerrowmere&filing_year=2025&page=2&page_size=3"
    assert c.entity_url("registrants", "1694") == "https://lda.gov/api/v1/registrants/1694/"
    with pytest.raises(ValueError, match="unknown filings filter"):
        c.filings_url({"filing_government_entities": "Department of Defense"})
    with pytest.raises(ValueError, match="unknown contributions filter"):
        c.contributions_url({"client_name": "x"})


def test_key_rides_the_token_header_and_sets_the_pace():
    keyed = LdaClient(api_key="sekrit")
    assert keyed.headers["Authorization"] == "Token sekrit" and keyed.min_interval == 0.6
    assert "sekrit" not in repr(keyed)
    anon = LdaClient(use_env=False)
    assert "Authorization" not in anon.headers and anon.min_interval == 4.0


def test_probe_reports_the_known_answer():
    hit, name = _client().probe()
    assert hit and name == "FIXTURE REGISTRANT"


def test_paging_follows_next_and_flattens_three_tables():
    pages = _client().filings({"client_name": "Skerrowmere"}, page_size=3)
    assert len(pages) == 2
    filings, acts, foreign = lp.flatten_filings(pages)
    assert len(filings) == 5 == lp.count(pages)
    assert all("SKERROWMERE" in f["client_name"].upper() for f in filings)
    assert {r["kind"] for r in foreign} == {"foreign_entity", "affiliated_organization"}
    assert all(a["filing_uuid"] in {f["filing_uuid"] for f in filings} for a in acts)
    assert set(filings[0]) == set(lp.FILING_COLUMNS)


def test_duplicate_rows_are_not_truncation(tmp_path):
    rec = json.loads((FIX / "samples" / "filings_p2.json").read_text(encoding="utf-8"))["results"][0]
    page = {"count": 3, "next": None, "previous": None, "results": [rec, rec, rec]}

    class OnePage:
        def filings(self, filters, page_size, max_pages):
            return [page]
    from wt.sources._base.searchlog import SearchLog
    log = SearchLog(tmp_path / "search_log.csv")
    filings, _, _, total, seen = rl.stage_filings(OnePage(), {"client_name": "x"}, tmp_path, log=log)
    assert (len(filings), total, seen) == (1, 3, 3)
    text = (tmp_path / "search_log.csv").read_text(encoding="utf-8")
    assert "distinct filings 1" in text and "TRUNCATED" not in text


def test_contribution_items_keep_the_payee():
    pages = _client().contributions({"filing_year": "2025",
                                     "contribution_payee": "Pennant Hollow Fund"})
    rows = lp.flatten_contributions(pages)
    assert lp.count(pages) == 2
    assert any("PENNANT HOLLOW" in r["payee_name"].upper() for r in rows)
    assert all(r["registrant_id"] for r in rows)


def test_shape_departure_is_a_stop():
    bad = json.loads((FIX / "bad_filings.json").read_text(encoding="utf-8"))
    with pytest.raises(SchemaMismatch, match="lobbying_activities"):
        lp.flatten_filings([bad])
    with pytest.raises(SchemaMismatch, match="count"):
        lp.flatten_contributions([{"results": []}])


def test_an_empty_ld203_report_keeps_a_row():
    rows = lp.flatten_contributions([{"count": 1, "results": [{
        "filing_uuid": "u", "filing_type": "MM", "filing_year": 2025, "registrant": {"id": 1},
        "no_contributions": True, "contribution_items": []}]}])
    assert len(rows) == 1 and rows[0]["no_contributions"] == "True"


def test_bad_filter_is_a_filter_stop(capsys):
    assert rl.main(["--filings", "--f", "filing_government_entities=DoD", "--from-raw",
                    str(RAW)]) == 2
    assert "FILTER-STOP" in capsys.readouterr().out


def test_resolve_demo_stages_filings_activities_foreign_and_items(tmp_path):
    assert rl.main(["--resolve-demo", "--outdir", str(tmp_path)]) == 0
    out = tmp_path / "resolve_demo"
    for name in ("filings.csv", "activities.csv", "foreign_and_affiliated.csv",
                 "contribution_items.csv", "search_log.csv"):
        assert (out / name).exists(), name
    with open(out / "filings.csv", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 5


def test_cache_miss_is_a_stop_never_an_empty_result():
    with pytest.raises(RuntimeError, match="raw cache miss"):
        _client().filings({"client_name": "Nobody"})


def test_conviction_disclosures_are_flattened_and_staged(tmp_path):
    """The LD-2 carries a conviction_disclosures list that the README
    recorded from the live schema and the flattener dropped; the clemency join needs it. ASSUMPTION on
    the item shape (lobbyist, date, description) from the API's filing schema; the fixture rows
    carry empty lists, so the shape is confirmed at the first keyboard pull that returns one."""
    rec = json.loads((FIX / "samples" / "filings_p2.json").read_text(encoding="utf-8"))["results"][0]
    rec = dict(rec, filing_uuid="conv-1")
    rec["conviction_disclosures"] = [{"lobbyist": {"id": 77, "first_name": "Rod", "last_name": "Example"},
                                      "date": "2025-02-10",
                                      "description": "In February 2025 Mr. Example received a full pardon."}]
    page = {"count": 1, "next": None, "previous": None, "results": [rec]}
    filings, _, _ = lp.flatten_filings([page])
    assert "conviction_disclosures" in lp.FILING_COLUMNS
    assert filings[0]["conviction_disclosures"] == \
        "Rod Example (2025-02-10): In February 2025 Mr. Example received a full pardon."
    rows = lp.conviction_rows([page])
    assert len(rows) == 1 and set(rows[0]) == set(lp.CONVICTION_COLUMNS)
    assert rows[0]["filing_uuid"] == "conv-1" and rows[0]["lobbyist_last_name"] == "Example"
    assert rows[0]["description"].startswith("In February 2025") and rows[0]["date"] == "2025-02-10"
    assert rows[0]["registrant_name"] == filings[0]["registrant_name"]
    # the fixture carries empty lists: no row, and an empty column on the filing
    pages = _client().filings({"client_name": "Skerrowmere"}, page_size=3)
    assert lp.conviction_rows(pages) == []
    assert all(f["conviction_disclosures"] == "" for f in lp.flatten_filings(pages)[0])
    # staging writes the table even when it is empty, so a downstream join can tell "none" from "not pulled"
    rl.stage_filings(_client(), {"client_name": "Skerrowmere"}, tmp_path, page_size=3, max_pages=2)
    head = (tmp_path / "convictions.csv").read_text(encoding="utf-8").strip().split("\n")
    assert head == [",".join(lp.CONVICTION_COLUMNS)]


# pages() stopped at max_pages with `next` still set and recorded nothing. The
# client now takes the search log, keeps the API's count beside the rows, and says when it stopped short.
FIRST = "https://lda.gov/api/v1/filings/?page=1"


def _paged_fetch(count=60, size=25, last_page=None):
    """A fake LDA session: `size` rows a page and `next` always set, or none from `last_page` on."""
    def fetch(url, timeout, method="GET", body=None, headers=None):
        n = int(re.search(r"[?&]page=(\d+)", url).group(1))
        nxt = None if last_page and n >= last_page else "https://lda.gov/api/v1/filings/?page=%d" % (n + 1)
        payload = {"count": count, "next": nxt, "previous": None,
                   "results": [{"filing_uuid": "%d-%d" % (n, i)} for i in range(size)]}
        return 200, json.dumps(payload).encode("utf-8")
    return fetch


def _paged_client(log=None, **fake):
    return LdaClient(use_env=False, fetch=_paged_fetch(**fake), min_interval=0, sleep=lambda s: None, search_log=log)


def _log_rows(log):
    with open(log.path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_a3_a_fetch_stopped_at_max_pages_says_so_in_the_log(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    _paged_client(log).pages(FIRST, max_pages=2)
    rows = _log_rows(log)
    assert [(r["source"], r["n_results"], r["n_total"]) for r in rows] == [("lda", "25", "60"), ("lda", "25", "60")]
    assert rows[0]["note"] == "" and sl.is_capped(rows[1]) and "50 returned of 60" in rows[1]["note"]
    assert "50 returned of 60" in sl.render_search_record(log.rows(), today="2026-11-03")


def test_a3_the_caller_can_test_for_the_stop_and_still_reads_a_list(tmp_path):
    pages = _paged_client().pages(FIRST, max_pages=2)
    assert pages.capped is True and pages.n_returned == 50 and pages.n_total == 60
    assert isinstance(pages, list) and len(pages) == 2
    assert pages == [dict(p) for p in pages]


def test_a3_a_fetch_that_ran_out_of_pages_is_not_capped(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    pages = _paged_client(log, count=50, last_page=2).pages(FIRST, max_pages=2)
    assert pages.capped is False and pages.n_returned == 50 and pages.n_total == 50
    assert [r["note"] for r in _log_rows(log)] == ["", ""]


def test_a3_filings_and_contributions_carry_the_stop_through(tmp_path):
    assert _client().filings({"client_name": "Skerrowmere"}, page_size=3).capped is False
    capped = _client().filings({"client_name": "Skerrowmere"}, page_size=3, max_pages=1)
    assert capped.capped is True and capped.n_returned == 3 and capped.n_total == 5
    assert _paged_client().contributions({"filing_year": "2025"}, max_pages=1).capped is True


def test_the_driver_reads_the_same_return_at_the_cap(tmp_path):      # passes before and after: the return did not move
    filings, _, _, total, seen = rl.stage_filings(_client(), {"client_name": "Skerrowmere"}, tmp_path, page_size=3,
                                                  max_pages=1)
    assert (len(filings), total, seen) == (3, 5, 3)


def test_a3_no_log_writes_nothing(tmp_path):
    _paged_client().pages(FIRST, max_pages=2)
    assert not list(tmp_path.iterdir())


# one row per question. The driver reads the stop off the client's return, the rows
# returned go in n_results and the API's count in n_total. TRUNCATED stays: rows short of the count can happen with no
# cap at all (an earlier job's 25-row page).
def test_wire_a_capped_filings_stage_says_so_in_its_one_row(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    rl.stage_filings(_client(), {"client_name": "Skerrowmere"}, tmp_path, page_size=3, max_pages=1, log=log)
    rows = log.rows()
    assert len(rows) == 1 and (rows[0]["n_results"], rows[0]["n_total"]) == ("3", "5")
    assert sl.is_capped(rows[0]) and "3 returned of 5" in rows[0]["note"] and "TRUNCATED" in rows[0]["note"]
    assert "3 returned of 5" in sl.render_search_record(rows, today="2026-11-04")


def test_wire_a_complete_filings_stage_keeps_rows_and_count_apart(tmp_path):
    log = sl.SearchLog(tmp_path / "search_log.csv")
    rl.stage_filings(_client(), {"client_name": "Skerrowmere"}, tmp_path, page_size=3, max_pages=2, log=log)
    rows = log.rows()
    assert len(rows) == 1 and (rows[0]["n_results"], rows[0]["n_total"]) == ("5", "5")
    assert not sl.is_capped(rows[0]) and "TRUNCATED" not in rows[0]["note"]


def test_wire_a_capped_contributions_stage_says_so(tmp_path):
    page = dict(json.loads((FIX / "samples" / "contributions.json").read_text(encoding="utf-8")), count=9)
    got = len(page["results"])

    class Capped:
        def contributions(self, filters, page_size, max_pages):
            return sl.PagedResult([page], capped=True, n_returned=got, n_total=9, max_pages=max_pages)
    log = sl.SearchLog(tmp_path / "search_log.csv")
    rl.stage_contributions(Capped(), {"filing_year": "2025"}, tmp_path, max_pages=1, log=log)
    row = log.rows()[0]
    assert (row["n_results"], row["n_total"]) == (str(got), "9")
    assert sl.is_capped(row) and ("%d returned of 9" % got) in row["note"]


def test_wire_rows_short_of_the_count_with_no_cap_read_truncated_and_not_capped(tmp_path):
    """An earlier job's shape: the API returned fewer rows than its count and offered no next page."""
    rec = json.loads((FIX / "samples" / "filings_p2.json").read_text(encoding="utf-8"))["results"][0]

    class ShortPage:
        def filings(self, filters, page_size, max_pages):
            return [{"count": 9, "next": None, "previous": None, "results": [rec]}]
    log = sl.SearchLog(tmp_path / "search_log.csv")
    rl.stage_filings(ShortPage(), {"client_name": "x"}, tmp_path, log=log)
    row = log.rows()[0]
    assert (row["verdict"], row["n_results"], row["n_total"]) == ("ok", "1", "9")
    assert "TRUNCATED" in row["note"] and not sl.is_capped(row)
