"""Sec-hardening #4: the Wayback availability sweep's Gate 1 must reject any
documents `sourceUrl` whose scheme is not http(s), so a non-HTTP cell (file:, ftp:,
data:, javascript:) can never reach the availability API as a query param.

the frozen-fixture rule: frozen synthetic documents fixture in tmp; DOCUMENTS/WORK monkeypatched;
zero network (the gate fails before any sweep)."""
import sys

import pandas as pd
import pytest

from wt.sources.wayback import run_availability as ra


def test_is_http_url_unit():
    assert ra._is_http_url("https://web.archive.org/x")
    assert ra._is_http_url("http://example.test/a")
    assert not ra._is_http_url("ftp://example.test/a")
    assert not ra._is_http_url("file:///etc/passwd")
    assert not ra._is_http_url("javascript:alert(1)")
    assert not ra._is_http_url("data:text/html,evil")


def test_gate1_rejects_nonhttp_scheme(tmp_path, monkeypatch):
    docs = tmp_path / "documents.csv"
    pd.DataFrame([
        {"id": "S1", "sourceUrl": "https://example.test/a"},
        {"id": "S2", "sourceUrl": "file:///etc/passwd"},
    ]).to_csv(docs, index=False, encoding="utf-8")
    monkeypatch.setattr(ra, "DOCUMENTS", docs)
    monkeypatch.setattr(ra, "WORK", tmp_path)
    monkeypatch.setattr(ra, "EXPECTED_ROWS", 2)
    monkeypatch.setattr(ra, "POST_SIGNING_IDS", set())
    monkeypatch.setattr(sys, "argv", ["run_availability.py"])

    with pytest.raises(SystemExit) as ei:
        ra.main()
    assert "INPUT GATE" in str(ei.value)
    assert not (tmp_path / "wayback_diff.csv").exists()        # nothing staged


def test_gate1_passes_all_http(tmp_path, monkeypatch):
    # all-http rows clear Gate 1; pre-seed the checkpoint with both ids so there
    # are zero pending rows -> the sweep loop never fetches -> a clean PASS stages
    # the diff straight from the checkpoint, with no network.
    docs = tmp_path / "documents.csv"
    pd.DataFrame([
        {"id": "S1", "sourceUrl": "https://example.test/a"},
        {"id": "S2", "sourceUrl": "http://example.test/b"},
    ]).to_csv(docs, index=False, encoding="utf-8")
    seeded = pd.DataFrame(
        [{"doc_id": "S1", "url": "https://example.test/a", "outcome": "none"},
         {"doc_id": "S2", "url": "http://example.test/b", "outcome": "none"}],
        columns=ra.CKPT_COLS).fillna("")
    seeded.to_csv(tmp_path / "wayback_checkpoint.csv", index=False, encoding="utf-8")
    monkeypatch.setattr(ra, "DOCUMENTS", docs)
    monkeypatch.setattr(ra, "WORK", tmp_path)
    monkeypatch.setattr(ra, "EXPECTED_ROWS", 2)
    monkeypatch.setattr(ra, "POST_SIGNING_IDS", set())
    monkeypatch.setattr(sys, "argv", ["run_availability.py"])

    ra.main()                                                  # no SystemExit
    diff = pd.read_csv(tmp_path / "wayback_diff.csv")
    assert set(diff["doc_id"]) == {"S1", "S2"}                 # gate passed, staged
