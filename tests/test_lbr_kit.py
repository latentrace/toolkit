"""the Luxembourg Business Registers adapter, tools/lbr/.

Synthetic fixtures (tests/fixtures/lbr/) shaped like the app's cached API responses
({status, headers, data}) read on 2026-10-09; synthetic PDFs built with PyMuPDF in tmp_path.
"""
import importlib.util
import json
import os
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "lbr"
KIT = ROOT / "tools" / "lbr" / "lbr_kit.py"
PANE = ROOT / "tools" / "lbr" / "pane.js"


@pytest.fixture(scope="module")
def kit():
    spec = importlib.util.spec_from_file_location("lbr_kit", KIT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def filings(kit):
    return kit.filings_rows(json.loads((FIX / "deposits.json").read_text(encoding="utf-8")))


def test_filings_rows_normalize_the_cached_response(filings):
    assert [f["deposit"] for f in filings] == ["L180000001", "L250000002", "L250000003", "L260000004"]
    first = filings[0]
    assert first["iso_date"] == "2017-03-14" and first["rcs"] == "B900001"
    assert first["label"] == "Registration" and first["category"] == "IMM" and first["type"] == "IMMSA"


def test_plan_selects_by_deposit_category_or_year(kit, filings):
    names = [p["name"] for p in kit.plan(filings, deposits=["L250000003"])]
    assert names == ["LBR_B900001_2025-06-09_L250000003.pdf"]
    acc = kit.plan(filings, categories=["DEP"])
    assert [p["name"] for p in acc] == ["LBR_B900001_accounts_2025_L250000002.pdf"]
    since = kit.plan(filings, since="2025-01-01")
    assert [p["deposit"] for p in since] == ["L250000002", "L250000003", "L260000004"]
    assert kit.plan(filings) == kit.plan(filings, deposits=[f["deposit"] for f in filings])


def test_plan_refuses_an_unknown_deposit(kit, filings):
    with pytest.raises(ValueError):
        kit.plan(filings, deposits=["L999999999"])


def _pdf(path, text):
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text)
    doc.save(str(path))


def test_ingest_matches_by_the_printed_deposit_number(kit, filings, tmp_path):
    dl = tmp_path / "Downloads"
    dl.mkdir()
    planned = kit.plan(filings, deposits=["L250000003", "L260000004"])
    # the app names every download after the company: B900001.pdf, B900001 (1).pdf ...
    _pdf(dl / "B900001.pdf", "Concerne: EXEMPLE HOLDING S.A. B900001 Depot L260000004")
    _pdf(dl / "B900001 (1).pdf", "B900001 L250000003 Modification")
    out = kit.ingest(dl, planned, tmp_path / "held", rcs="B900001")
    got = {o["deposit"]: (o["status"], o["how"]) for o in out}
    assert got == {"L250000003": ("HELD", "printed deposit number"),
                   "L260000004": ("HELD", "printed deposit number")}
    assert (tmp_path / "held" / "lbr" / "LBR_B900001_2026-08-15_L260000004.pdf").exists()
    assert (dl / "B900001.pdf").exists(), "ingest never moves or deletes the download"


def test_ingest_falls_back_to_download_order_for_scans(kit, filings, tmp_path):
    dl = tmp_path / "Downloads"
    dl.mkdir()
    planned = kit.plan(filings, deposits=["L250000002", "L250000003"])
    _pdf(dl / "B900001.pdf", "")          # a scan: no text layer
    _pdf(dl / "B900001 (1).pdf", "")
    t = time.time()
    os.utime(dl / "B900001.pdf", (t - 20, t - 20))
    os.utime(dl / "B900001 (1).pdf", (t - 10, t - 10))
    clicked = ["L250000003", "L250000002"]  # pane.js LBR.download() order
    out = kit.ingest(dl, planned, tmp_path / "held", rcs="B900001", clicked=clicked, since=t - 60)
    got = {o["deposit"]: (o["status"], o["how"], o.get("src")) for o in out}
    assert got["L250000003"] == ("HELD", "download order", "B900001.pdf")
    assert got["L250000002"] == ("HELD", "download order", "B900001 (1).pdf")


def test_ingest_refuses_a_conflict_between_text_and_plan(kit, filings, tmp_path):
    dl = tmp_path / "Downloads"
    dl.mkdir()
    planned = kit.plan(filings, deposits=["L250000003"])
    _pdf(dl / "B900001.pdf", "B900001 L180000001")  # prints a deposit outside the plan
    out = kit.ingest(dl, planned, tmp_path / "held", rcs="B900001", clicked=["L250000003"])
    assert out[0]["status"] == "UNMATCHED"
    assert not (tmp_path / "held" / "lbr").exists()


def test_skeleton_lists_filings_and_files(kit, filings, tmp_path):
    planned = kit.plan(filings, deposits=["L250000003"])
    searches = [kit.search_entry("number B900001", filings, company=json.loads(
        (FIX / "company.json").read_text(encoding="utf-8")))]
    md = kit.skeleton(searches, planned, tmp_path / "held")
    assert "| Deposit | Date | Category | Type | Filing |" in md
    assert "| L250000003 | 2025-06-09 | MOD | MODADM | Amendment directors | `LBR_B900001_2025-06-09_L250000003.pdf` |" in md
    assert "EXEMPLE HOLDING S.A." in md


def test_idcheck_compares_13_digit_numbers_without_printing_them(kit, tmp_path):
    keys = tmp_path / "id_keys.csv"
    keys.write_text("name,gazette,id_number,tie,source,check\n"
                    "Test Person,LBR.L250000003,1990010112345,deed,synthetic,\n"
                    "Test Person,LBR.L260000004,1990010112345,MMT,synthetic,\n"
                    "Test Person,LBR.L260000005,1990010112346,MMT,synthetic,\n", encoding="utf-8")
    text = "\n".join(kit.idcheck(keys, "Test Person"))
    assert "1990010112345" not in text and "1990010112346" not in text
    assert "#1 LBR.L250000003 ~ #2 LBR.L260000004: same" in text
    assert "#1 LBR.L250000003 ~ #3 LBR.L260000005: different" in text
    assert "whole (no checksum for this scheme)" in text


