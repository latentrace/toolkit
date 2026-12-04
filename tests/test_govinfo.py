"""Contract tests for wt.sources.govinfo on the frozen fixture cache under
tests/fixtures/govinfo/ (no egress, no live canon, no key). The payloads are
API-SHAPED from prior knowledge of GPO's GovInfo API, not carved from live responses; the
kickoff probe verifies the live shape and a departure is a SchemaMismatch STOP, pinned here."""
import csv
import json
import pathlib

import pytest

from wt.sources._base.rawcache import SchemaMismatch, cache_fetch
from wt.sources._base.searchlog import SearchLog
from wt.sources.govinfo import govinfo_parse as gp
from wt.sources.govinfo import run_govinfo as rg
from wt.sources.govinfo.govinfo_client import DEFAULT_PAGE, ENV_NAMES, PROBE_QUERY, GovInfoClient

FIX = pathlib.Path(__file__).parent / "fixtures" / "govinfo"
RAW = FIX / "raw"
PID = "FR-2025-08-26"


def _client():
    return GovInfoClient(api_key="fixture", fetch=cache_fetch(RAW), min_interval=0,
                         sleep=lambda s: None)


# ---------- client: urls, key handling, secrets ----------

def test_url_builders_are_pinned():
    c = GovInfoClient(api_key="k")
    assert c.collections_url() == "https://api.govinfo.gov/collections"
    assert c.collection_url("FR", "2025-08-01T00:00:00Z") == \
        "https://api.govinfo.gov/collections/FR/2025-08-01T00:00:00Z?pageSize=100&offsetMark=%2A"
    assert c.published_url("2025-08-26", "2025-08-27", ["FR", "CPD"]) == \
        "https://api.govinfo.gov/published/2025-08-26/2025-08-27?collection=FR%2CCPD&pageSize=100&offsetMark=%2A"
    assert c.summary_url(PID) == "https://api.govinfo.gov/packages/FR-2025-08-26/summary"
    assert c.rendition_url(PID, "pdf") == "https://api.govinfo.gov/packages/FR-2025-08-26/pdf"
    assert c.related_url("FR-2025-08-26", "BILLS") == "https://api.govinfo.gov/related/FR-2025-08-26/BILLS"
    with pytest.raises(ValueError):
        c.rendition_url(PID, "docx")


def test_key_rides_in_the_header_and_never_in_repr():
    c = GovInfoClient(api_key="sekrit")
    assert c.headers["X-Api-Key"] == "sekrit"
    assert "sekrit" not in repr(c) and "key=set" in repr(c)


def _fake_env(monkeypatch, mapping):
    import wt.graphdb._env as _e
    monkeypatch.setattr(_e, "env", lambda key, default=None: mapping.get(key, default))


def test_key_env_names_in_order(monkeypatch):
    _fake_env(monkeypatch, {"DATA_GOV_API_KEY": "shared"})
    c = GovInfoClient()
    assert c.api_key == "shared" and c.key_env_name == "DATA_GOV_API_KEY"
    _fake_env(monkeypatch, {"GOVINFO_API_KEY": "own", "DATA_GOV_API_KEY": "shared"})
    assert GovInfoClient().key_env_name == ENV_NAMES[0]
    _fake_env(monkeypatch, {})
    with pytest.raises(ValueError, match="GOVINFO_API_KEY"):
        GovInfoClient().require_key()


def test_search_body_shape():
    b = GovInfoClient.search_body("collection:FR \"term\"", 25, "mark")
    assert b == {"query": "collection:FR \"term\"", "pageSize": 25, "offsetMark": "mark",
                 "sorts": [{"field": "score", "sortOrder": "DESC"}], "historical": True,
                 "resultLevel": "default"}


# ---------- paging and parsing over the fixture cache ----------

def test_search_all_pages_on_offset_mark_and_stops_on_an_empty_page():
    pages = _client().search_all(PROBE_QUERY, page_size=3, max_pages=5)
    assert len(pages) == 2 and pages[1]["results"] == []
    # a short first page means no second request
    assert len(_client().search_all(PROBE_QUERY, page_size=100, max_pages=5)) == 1


def test_normalize_search_results_dedups_and_flattens():
    rows = gp.normalize_search_results(_client().search_all(PROBE_QUERY))
    assert [r["package_id"] for r in rows] == [PID, "FR-2025-08-27"]      # duplicate hit dropped
    assert rows[0]["granule_id"] == "2025-16453" and rows[0]["collection"] == "FR"
    assert rows[0]["pdf_url"].endswith("/2025-16453/pdf")
    assert rows[0]["government_author"] == "Office of the Regional Executive"


def test_search_shape_departure_is_a_stop():
    bad = json.loads((FIX / "bad_search.json").read_text(encoding="utf-8"))
    with pytest.raises(SchemaMismatch):
        gp.normalize_search_results([bad])
    with pytest.raises(SchemaMismatch):
        gp.normalize_search_results([{"results": [{"title": "no id"}]}])


def test_package_summary_granules_and_published():
    c = _client()
    s = gp.normalize_package_summary(c.package_summary(PID))
    assert s["package_id"] == PID and s["collection"] == "FR" and s["pdf_url"].endswith("/pdf")
    g = gp.normalize_granules([c.granules(PID)])
    assert [x["granule_id"] for x in g] == ["2025-16453", "2025-16454"]
    p = gp.normalize_published(c.published_all("2025-08-26", "2025-08-26", ["FR"]))
    assert p == [{"package_id": PID, "title": "Federal Register Vol. 90, No. 163 (fixture)",
                  "collection": "FR", "date_issued": "2025-08-26",
                  "last_modified": "2025-08-26T12:00:00Z",
                  "package_link": "https://api.govinfo.gov/packages/FR-2025-08-26/summary"}]
    cols = gp.normalize_collections(c.collections())
    assert [x["code"] for x in cols] == ["FR", "CPD", "PLUMBOOK"]
    with pytest.raises(SchemaMismatch):
        gp.normalize_package_summary({"title": "no id"})


def test_document_candidate_is_documents_v2_shaped_and_tier_a():
    rows = gp.normalize_search_results(_client().search_all(PROBE_QUERY))
    row = gp.document_candidate(rows[0], "2026-09-30")
    for c in gp.DOC_COLUMNS:
        assert c in row
    assert row["id"] == "" and row["type"] == "Document" and row["tier"] == "A"
    assert row["doc_type"] == "regulatory" and row["outlet"] == gp.CUSTODIAN
    assert row["sourceUrl"].endswith("/2025-16453/pdf")
    assert row["notes"].startswith("[GOVINFO 2026-09-30: src=package FR-2025-08-26 granule 2025-16453; URL=")
    assert "[EXTERNAL_TEXT_START]" in row["notes"]
    assert gp.doc_type_for("CPD") == "executive_order" and gp.doc_type_for("ZZZ") == "official_record"


def test_probe_reports_the_known_answer():
    n, titles, hit = _client().probe()
    assert n == 3 and hit and titles[0].startswith("Executive Order 14338")


# ---------- driver over the fixture cache ----------

def test_resolve_demo_stages_results_candidates_package_and_search_log(tmp_path):
    rc = rg.main(["--resolve-demo", "--outdir", str(tmp_path)])
    assert rc == 0
    out = tmp_path / "resolve_demo"
    with open(out / "results.csv", newline="", encoding="utf-8") as f:
        assert [r["package_id"] for r in csv.DictReader(f)] == [PID, "FR-2025-08-27"]
    with open(out / "documents_candidates.csv", newline="", encoding="utf-8") as f:
        cands = list(csv.DictReader(f))
    assert len(cands) == 1 and cands[0]["package_id"] == PID and cands[0]["tier"] == "A"
    assert json.loads((out / "package.json").read_text(encoding="utf-8"))["package_id"] == PID
    with open(out / "search_log.csv", newline="", encoding="utf-8") as f:
        log = list(csv.DictReader(f))
    assert [r["verdict"] for r in log] == ["ok", "ok"] and log[0]["source"] == "govinfo"
    assert (out / "stage_manifest.sha256.json").exists() and (out / "RUN_DIGEST.md").exists()


def test_package_with_rendition_writes_the_file_and_a_listing_row(tmp_path):
    c = _client()
    summary, granules, listing = rg.stage_package(c, PID, tmp_path, "2026-09-30", rendition="pdf")
    assert (tmp_path / (PID + ".pdf")).read_bytes().startswith(b"%PDF")
    assert listing[0]["sha256"] and listing[0]["type"] == "pdf"
    assert (tmp_path / "listing_2026-09-30.csv").exists()
    with open(tmp_path / "documents_candidates.csv", newline="", encoding="utf-8") as f:
        assert next(csv.DictReader(f))["contentHash"] == listing[0]["sha256"]


def test_missing_key_is_a_key_stop_not_a_fetch(monkeypatch):
    _fake_env(monkeypatch, {})
    assert rg.main(["--probe"]) == 4


def test_refused_key_is_a_key_stop_not_a_traceback(monkeypatch, capsys):
    # A SAM.gov key draws HTTP 401 from api.govinfo.gov.
    monkeypatch.setattr(rg, "GovInfoClient", lambda: GovInfoClient(
        api_key="refused-key", fetch=lambda *a, **k: (401, b""), min_interval=0,
        sleep=lambda s: None))
    assert rg.main(["--probe"]) == 4
    out = capsys.readouterr().out
    assert "KEY-STOP" in out and "HTTP 401" in out and "refused-key" not in out


def test_cache_miss_is_a_stop_never_an_empty_result():
    c = _client()
    with pytest.raises(RuntimeError, match="raw cache miss"):
        c.package_summary("FR-1999-01-01")


# ---------- catalogue presets ----------

def _capture(monkeypatch):
    seen = {}
    monkeypatch.setattr(rg, "GovInfoClient", lambda: GovInfoClient(api_key="k", fetch=lambda *a, **k: (
        500, b""), min_interval=0, sleep=lambda s: None))
    monkeypatch.setattr(rg, "stage_search", lambda c, q, out, today, *a, **k: (
        seen.update(search=q, out=out) or ([], 0, False)))
    monkeypatch.setattr(rg, "stage_package", lambda c, pid, out, today, *a, **k: (
        seen.update(package=pid, out=out) or ({"package_id": pid, "title": "t"}, [], [])))
    monkeypatch.setattr(rg, "_manifest", lambda out: None)
    monkeypatch.setattr(rg, "_digest", lambda out, lines: None)
    return seen


def test_foreign_gifts_preset_is_the_protocol_search(monkeypatch, tmp_path):
    seen = _capture(monkeypatch)
    assert rg.main(["--preset", "foreign-gifts", "--outdir", str(tmp_path)]) == 0
    assert seen["search"] == ('collection:FR "Gifts to Federal Employees From Foreign '
                              'Government Sources"')
    assert seen["out"].name == "preset_foreign_gifts"


def test_plum_book_preset_is_a_package_by_edition(monkeypatch, tmp_path):
    seen = _capture(monkeypatch)
    assert rg.main(["--preset", "plum-book", "--edition", "2020", "--outdir", str(tmp_path)]) == 0
    assert seen["package"] == "GPO-PLUMBOOK-2020" and seen["out"].name == "preset_plum_book_2020"


# published_all stopped at max_pages with nextPage set, and the row said pages=N only.
def _published_client(total=9999):
    def fetch(url, timeout, method="GET", body=None, headers=None):
        rows = [{"packageId": "FR-%d" % i, "title": "Package %d" % i} for i in range(DEFAULT_PAGE)]
        nxt = "https://api.govinfo.gov/published/2025-01-01/2025-01-02?offsetMark=NEXT"
        return 200, json.dumps({"count": total, "nextPage": nxt, "previousPage": None, "packages": rows}).encode("utf-8")
    return GovInfoClient(api_key="fixture", fetch=fetch, min_interval=0, sleep=lambda s: None)


def test_wire_published_all_stopped_at_its_cap_says_so_on_its_return():
    pages = _published_client().published_all("2025-01-01", "2025-01-02", ["FR"], max_pages=2)
    assert pages.capped is True and pages.n_returned == 2 * DEFAULT_PAGE and pages.n_total == 9999
    assert len(pages) == 2


def test_wire_a_capped_published_stage_says_so_in_its_row(tmp_path):
    log = SearchLog(tmp_path / "search_log.csv")
    rg.stage_published(_published_client(), "2025-01-01", "2025-01-02", ["FR"], tmp_path, "2026-11-04", log, max_pages=2)
    row = log.rows()[0]
    assert row["n_total"] == "9999" and "pages=2" in row["note"]
    assert "capped:" in row["note"] and ("%d returned of 9999" % (2 * DEFAULT_PAGE)) in row["note"]


def test_wire_a_complete_published_stage_says_nothing_of_a_cap(tmp_path):
    log = SearchLog(tmp_path / "search_log.csv")
    rg.stage_published(_client(), "2025-08-26", "2025-08-26", ["FR"], tmp_path, "2026-11-04", log)
    row = log.rows()[0]
    assert row["note"] == "pages=1" and row["n_results"] == "1" and row["n_total"] != ""
