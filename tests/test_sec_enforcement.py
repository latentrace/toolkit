"""Contract tests for wt.sources.edgar.enforcement on the frozen fixture cache under
tests/fixtures/sec_enforcement/ (no egress, no live canon). The samples are
synthetic, written in the listing and feed markup (tests/fixtures/sec_enforcement/_build.py)."""
import csv
import pathlib

import pytest

from wt.sources._base.rawcache import SchemaMismatch, cache_fetch
from wt.sources._base.searchlog import SearchLog
from wt.sources.edgar import enforcement as en
from wt.sources.edgar import run_enforcement as re_

FIX = pathlib.Path(__file__).parent / "fixtures" / "sec_enforcement"
RAW = FIX / "raw"


def _client():
    return en.EnforcementClient(user_agent="t (t@example.org)", fetch=cache_fetch(RAW),
                                min_interval=0, sleep=lambda s: None)


def test_urls_are_pinned():
    c = en.EnforcementClient(user_agent="t (t@example.org)")
    assert c.listing_url("lr", 2024, 1) == \
        "https://www.sec.gov/enforcement-litigation/litigation-releases?year=2024&month=1"
    assert c.listing_url("ap", 2024, 9, 1) == \
        "https://www.sec.gov/enforcement-litigation/administrative-proceedings?year=2024&month=9&page=1"
    assert c.feed_url("ap") == "https://www.sec.gov/enforcement-litigation/administrative-proceedings/rss"
    assert c.headers["User-Agent"] == "t (t@example.org)"


def test_user_agent_without_an_email_is_refused(monkeypatch):
    monkeypatch.delenv("LT_SEC_UA", raising=False)
    import wt.graphdb._env as _e
    monkeypatch.setattr(_e, "env", lambda key, default=None: "no email here")
    with pytest.raises(ValueError, match="LT_SEC_UA"):
        en.sec_user_agent()


FIXTURE_RESPONDENT = "Harrow Mills"


@pytest.fixture
def fixture_probe(monkeypatch):
    """The probe as the fixture cache answers it: the shipped release number with the fixture's respondent."""
    for key in ("respondent_words", "respondents_sha256"):
        monkeypatch.delitem(en.PROBE, key, raising=False)
    monkeypatch.setitem(en.PROBE, "respondents", FIXTURE_RESPONDENT)


def test_probe_reports_the_known_answer(fixture_probe):
    hit, n, sample = _client().probe()
    assert hit and n == 3
    assert sample[0]["date"] == "2024-01-31" and sample[0]["url"].endswith("/lr-25935")


def test_probe_misses_when_the_extracted_respondent_is_empty(fixture_probe, monkeypatch):
    client = _client()
    rows, pages = client.month(en.PROBE["kind"], en.PROBE["year"], en.PROBE["month"])
    assert any(r["release_no"] == en.PROBE["release_no"] for r in rows)
    monkeypatch.setattr(client, "month", lambda *a, **k: ([dict(r, respondents="") for r in rows], pages))
    hit, n, sample = client.probe()
    assert not hit and n == 3 and sample == []


def test_probe_misses_on_a_respondent_it_does_not_expect(fixture_probe, monkeypatch):
    monkeypatch.setitem(en.PROBE, "respondents", "Zed Quorum Partners")
    assert _client().probe()[0] is False


def test_probe_reads_a_digest_in_the_place_of_the_name(fixture_probe, monkeypatch):
    words = en.respondent_words(FIXTURE_RESPONDENT)
    monkeypatch.delitem(en.PROBE, "respondents")
    monkeypatch.setitem(en.PROBE, "respondent_words", len(words))
    monkeypatch.setitem(en.PROBE, "respondents_sha256", en.respondent_digest(words))
    assert _client().probe()[0] is True
    monkeypatch.setitem(en.PROBE, "respondents_sha256", en.respondent_digest(["ZED"] * len(words)))
    assert _client().probe()[0] is False


def test_the_shipped_probe_expects_a_respondent():
    n, digest = en.probe_expectation()
    assert n > 0 and len(digest) == 64 and int(digest, 16) >= 0


def test_a_probe_that_expects_nothing_matches_no_row():
    blank = {"kind": "lr", "year": 2024, "month": 1, "release_no": "LR-25935", "respondents": ""}
    assert en.probe_expectation(blank) == (0, "")
    assert en.respondent_matches("Zed Quorum Partners LLC", blank) is False
    assert en.respondent_matches("", {"respondents": "Zed Quorum"}) is False
    assert en.respondent_matches("In re Zed Quorum, LLC", {"respondents": "Zed Quorum"}) is True
    assert en.respondent_matches("Zedd Quorum LLC", {"respondents": "Zed Quorum"}) is False


def test_month_follows_rel_next_across_pages():
    rows, pages = _client().month("ap", 2024, 9)
    assert pages == 2 and len(rows) == 5
    assert all(r["release_no"] and r["file_no"].startswith("3-") for r in rows)
    assert all(r["date"].startswith("2024-09") for r in rows)


def test_empty_month_is_empty_not_a_stop():
    rows, pages = _client().month("lr", 2026, 12)
    assert rows == [] and pages == 1


def test_listing_markup_change_is_a_stop():
    with pytest.raises(SchemaMismatch, match="pr-list-page-row"):
        en.parse_listing("<html><body><p>redesigned</p></body></html>", "lr")


def test_feeds_parse_and_a_dtd_is_refused():
    rows = _client().feed("lr")
    assert len(rows) == 3 and all(r["release_no"].startswith("LR-") for r in rows)
    assert all(len(r["date"]) == 10 for r in rows)
    with pytest.raises(SchemaMismatch, match="DTD"):
        en.parse_feed('<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "x">]><rss/>', "lr")


def test_screen_is_token_containment_without_legal_forms():
    rows = [{"respondents": "Varga Capital Group, LLC and Ines L. Varga"},
            {"respondents": "Capital Group Holdings"}]
    hits = en.screen([("a", "Varga Capital Group LLC"), ("b", "Ines Varga"), ("c", "Zed")], rows)
    assert [(h[0], h[2]["respondents"][:5]) for h in hits] == [("a", "Varga"), ("b", "Varga")]


def test_month_range():
    assert re_.month_range("2025-11:2026-02") == [(2025, 11), (2025, 12), (2026, 1), (2026, 2)]
    assert re_.month_range("2024-01") == [(2024, 1)]
    with pytest.raises(ValueError):
        re_.month_range("2024-1")


def test_resolve_demo_stages_releases_feed_and_screen(tmp_path):
    assert re_.main(["--resolve-demo", "--outdir", str(tmp_path)]) == 0
    out = tmp_path / "resolve_demo"
    with open(out / "screen_results.csv", encoding="utf-8") as f:
        assert [r["release_no"] for r in csv.DictReader(f)] == ["LR-25935"]
    assert (out / "feed" / "releases.csv").exists() and (out / "search_log.csv").exists()


def test_cache_miss_is_a_stop_never_an_empty_result():
    with pytest.raises(RuntimeError, match="raw cache miss"):
        _client().month("lr", 2019, 5)


# month stopped at max_pages with rel=next still set, and the row said pages=N only.
def test_wire_a_month_stopped_at_its_cap_says_so_and_stays_a_two_tuple():
    rows, pages = _client().month("ap", 2024, 9, max_pages=1)
    assert pages == 1 and isinstance(rows, list) and rows.capped is True
    assert "max_pages=1" in rows.stop_note and ("%d returned, total not reported" % len(rows)) in rows.stop_note


def test_wire_a_complete_month_is_not_capped():
    rows, pages = _client().month("ap", 2024, 9)
    assert pages == 2 and rows.capped is False and rows.stop_note == ""


def test_wire_a_capped_month_says_so_in_its_row(tmp_path):
    class OnePage:
        def month(self, kind, year, month):
            return _client().month(kind, year, month, max_pages=1)
    log = SearchLog(tmp_path / "search_log.csv")
    re_.stage_months(OnePage(), [(2024, 9)], ["ap"], tmp_path, log)
    row = log.rows()[0]
    assert row["verdict"] == "ok" and "pages=1" in row["note"] and "capped:" in row["note"]


def test_wire_a_complete_month_reads_as_it_did(tmp_path):
    log = SearchLog(tmp_path / "search_log.csv")
    re_.stage_months(_client(), [(2024, 9)], ["ap"], tmp_path, log)
    assert log.rows()[0]["note"] == "pages=2"
