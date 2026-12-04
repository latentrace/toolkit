"""the Turkish Trade Registry Gazette kit, tools/ttsg/.

Frozen synthetic fixtures under tests/fixtures/ttsg/ (no real identity numbers; 10000000146 is the
public test TC number). Nothing here touches the network or canon.
"""
import hashlib
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "ttsg"
KIT = ROOT / "tools" / "ttsg" / "ttsg_kit.py"
PANE = ROOT / "tools" / "ttsg" / "pane.js"


def _load():
    spec = importlib.util.spec_from_file_location("ttsg_kit", KIT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def kit():
    return _load()


@pytest.fixture()
def searches():
    return json.loads((FIX / "searches.json").read_text(encoding="utf-8"))


ELEVEN = re.compile(r"(?<!\d)\d{11}(?!\d)")


# --- identity numbers -------------------------------------------------------------------------

def test_tc_checksum(kit):
    assert kit.tc_valid("10000000146") is True
    assert kit.tc_valid("10000000148") is False
    assert kit.tc_valid("100*****46") is None
    assert kit.tc_valid("01234567890") is False  # a TC number never starts with 0


@pytest.mark.parametrize("a,b,verdict,n", [
    ("10000000146", "10000000146", "same", 11),
    ("10000000146", "10000000148", "different", 11),
    ("10000000146", "100*****46", "same on printed digits", 5),
    ("10000000146", "100******46", "same on printed digits", 5),
    ("10000000146", "123*****46", "different on printed digits", 5),
    ("100*****46", "123*****46", "different on printed digits", 5),
    ("10000000146", "***********", "not comparable", 0),
])
def test_compare_ids(kit, a, b, verdict, n):
    assert kit.compare_ids(a, b) == (verdict, n)
    assert kit.compare_ids(b, a) == (verdict, n)


def test_idcheck_reports_pairs_and_never_prints_a_number(kit):
    lines = kit.idcheck(FIX / "id_keys.csv", "Test Person")
    text = "\n".join(lines)
    assert not ELEVEN.search(text), "idcheck must never print an identity number"
    assert "2017.9402.534" in text and "2019.9812.313" in text
    assert "checksum FAILS" in text and "checksum passes" in text
    assert "same on printed digits (5 of 11)" in text
    assert "different on printed digits (5 of 11)" in text
    assert "Other Person" not in text


# --- the viewer page --------------------------------------------------------------------------

def test_parse_viewer(kit):
    ok = kit.parse_viewer((FIX / "viewer_ok.html").read_text(encoding="utf-8"))
    assert ok == {"tmp": "tmp_gazete/0a1b2c3d-4e5f-11e9-9262-48df373f5970.pdf"}
    cap = kit.parse_viewer((FIX / "viewer_captcha.html").read_text(encoding="utf-8"))
    assert cap == {"captcha": True}
    assert "error" in kit.parse_viewer("<html><body>nothing</body></html>")


@pytest.mark.parametrize("bad", [
    "tmp_gazete/../index.php",
    "/etc/passwd",
    "tmp_gazete/0a1b2c3d-4e5f-11e9-9262-48df373f5970.pdf?x=1",
    "https://evil.example/tmp_gazete/0a1b2c3d-4e5f-11e9-9262-48df373f5970.pdf",
])
def test_tmp_url_refuses_anything_but_a_tmp_pdf(kit, bad):
    with pytest.raises(ValueError):
        kit.tmp_url(bad)


def test_tmp_url_builds_the_custodian_url(kit):
    assert kit.tmp_url("/tmp_gazete/0a1b2c3d-4e5f-11e9-9262-48df373f5970.pdf") == \
        "https://www.ticaretsicil.gov.tr/tmp_gazete/0a1b2c3d-4e5f-11e9-9262-48df373f5970.pdf"


# --- plan: rows to named notices --------------------------------------------------------------

def test_plan_names_matches_and_excludes(kit, searches):
    notices = kit.plan(searches, {"ÖRNEK PETROL": "ORNEK", "DENEME ENERJİ": "DENEME"})
    names = [n["name"] for n in notices]
    assert names == [
        "TTSG_DENEME_2014-03-17_8501_417.pdf",
        "TTSG_ORNEK_2022-11-14_10701_722.pdf",
        "TTSG_ORNEK_2024-02-09_11101_512.pdf",
    ]
    assert all("BAŞKA" not in n["title"] for n in notices)  # another company under a near number
    assert notices[0]["guid"] == "aaaaaaaa-0000-11f1-0000-000000000003"


def test_iso_date(kit):
    assert kit.iso_date("09.01.2019") == "2019-01-09"
    with pytest.raises(ValueError):
        kit.iso_date("2019-01-09")


# --- fetch: tmp_gazete to held/ + MANIFEST ----------------------------------------------------

def _pdf():
    return b"%PDF-1.6\n% synthetic\n%%EOF\n"


def test_fetch_holds_files_and_manifest(kit, searches, tmp_path):
    notices = kit.plan(searches, {"ÖRNEK PETROL": "ORNEK"})
    resolved = [{"guid": n["guid"], "tmp": "tmp_gazete/%s.pdf" % n["guid"]} for n in notices]
    seen = []

    def get(url):
        seen.append(url)
        return 200, "application/pdf", _pdf()

    out = kit.fetch(notices, resolved, tmp_path, get=get)
    assert [o["status"] for o in out] == ["HELD", "HELD"]
    assert all(u.startswith("https://www.ticaretsicil.gov.tr/tmp_gazete/") for u in seen)
    f = tmp_path / "ttsg" / "TTSG_ORNEK_2022-11-14_10701_722.pdf"
    assert f.read_bytes() == _pdf()
    manifest = (tmp_path / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines()
    digest = hashlib.sha256(_pdf()).hexdigest()
    assert manifest[0] == "%s  ttsg/TTSG_ORNEK_2022-11-14_10701_722.pdf" % digest
    # a second run is idempotent: same bytes, no new manifest line
    again = kit.fetch(notices, resolved, tmp_path, get=get)
    assert [o["status"] for o in again] == ["ALREADY", "ALREADY"]
    assert len((tmp_path / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines()) == 2


def test_fetch_refuses_non_pdf_and_skips_unresolved(kit, searches, tmp_path):
    notices = kit.plan(searches, {"ÖRNEK PETROL": "ORNEK"})
    resolved = [{"guid": notices[0]["guid"], "tmp": "tmp_gazete/%s.pdf" % notices[0]["guid"]},
                {"guid": notices[1]["guid"], "captcha": True}]

    def get(url):
        return 200, "text/html", b"<!DOCTYPE html><html>sign in</html>"

    out = kit.fetch(notices, resolved, tmp_path, get=get)
    assert out[0]["status"] == "NOT-PDF"
    assert out[1]["status"] == "UNRESOLVED"
    assert not (tmp_path / "ttsg").exists() or not any((tmp_path / "ttsg").iterdir())


def test_fetch_never_overwrites_a_different_held_copy(kit, searches, tmp_path):
    notices = kit.plan(searches, {"ÖRNEK PETROL": "ORNEK"})[:1]
    resolved = [{"guid": notices[0]["guid"], "tmp": "tmp_gazete/%s.pdf" % notices[0]["guid"]}]
    kit.fetch(notices, resolved, tmp_path, get=lambda u: (200, "application/pdf", _pdf()))
    out = kit.fetch(notices, resolved, tmp_path,
                    get=lambda u: (200, "application/pdf", _pdf() + b"% re-rendered\n"))
    assert out[0]["status"] == "DIFFERS"
    assert (tmp_path / "ttsg" / notices[0]["name"]).read_bytes() == _pdf()


# --- skeleton: the findings tables ------------------------------------------------------------

def test_skeleton_tables(kit, searches, tmp_path):
    notices = kit.plan(searches, {"ÖRNEK PETROL": "ORNEK"})
    resolved = [{"guid": n["guid"], "tmp": "tmp_gazete/%s.pdf" % n["guid"]} for n in notices]
    kit.fetch(notices, resolved, tmp_path, get=lambda u: (200, "application/pdf", _pdf()))
    md = kit.skeleton(searches, notices, tmp_path / "MANIFEST.sha256")
    assert "| Registry no. | Title as printed | Date | Issue | Page | Type |" in md
    assert "| 900001-0 | ÖRNEK PETROL ENERJİ LİMİTED ŞİRKETİ | 2024-02-09 | 11101 | 512 |" in md
    assert "TTSG_ORNEK_2022-11-14_10701_722.pdf" in md
    assert hashlib.sha256(_pdf()).hexdigest() in md
    assert "title ORNEK TRADING (dotless)" in md and "**0**" in md  # the zero is recorded


def test_log_searches_records_every_search_including_zeros(kit, searches, tmp_path):
    log = tmp_path / "search_log.csv"
    kit.log_searches(searches, log)
    text = log.read_text(encoding="utf-8")
    assert text.count("ttsg.custodian") == 2
    assert ",empty," in text and ",ok," in text


# --- render: PyMuPDF crops -------------------------------------------------------------------

def test_render_tiles(kit, tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    pdf = tmp_path / "one.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Kimlik No: [synthetic]")
    doc.save(pdf)
    out = kit.render(pdf, tmp_path / "png", zoom=2, rows=2, cols=2)
    assert len(out) == 4 and all(p.suffix == ".png" and p.stat().st_size > 0 for p in out)


# --- transcription digest (pane.js TTSG.digest == JSON.stringify + SHA-256) -------------------

def test_digest_matches_compact_json_sha256(kit):
    obj = [{"title": "DENEME ENERJİ", "rows": [{"guid": "a-b", "page": "417"}], "count": 1}]
    compact = '[{"title":"DENEME ENERJİ","rows":[{"guid":"a-b","page":"417"}],"count":1}]'
    assert kit.digest(obj) == hashlib.sha256(compact.encode("utf-8")).hexdigest()


def test_read_json_refuses_a_digest_mismatch(kit, tmp_path):
    p = tmp_path / "s.json"
    p.write_text('[{"guid": "aaaa"}]', encoding="utf-8")
    good = kit.digest([{"guid": "aaaa"}])
    assert kit.read_json(p, good) == [{"guid": "aaaa"}]
    with pytest.raises(SystemExit):
        kit.read_json(p, kit.digest([{"guid": "aaab"}]))


# --- the in-page helper stays read-only ------------------------------------------------------

def test_pane_js_is_read_only():
    js = PANE.read_text(encoding="utf-8")
    for banned in ("SepeteEkle", "sepet", "CaptchaIlan').val(", "#CaptchaIlan').val(", ".download",
                   "FormGuvenlikKodu').submit", "LoginSifre", "GeriBildirim"):
        assert banned not in js, banned
    assert "window.TTSG" in js and "resolveAll" in js and "search" in js
