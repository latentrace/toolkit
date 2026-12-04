"""Contract tests for tools/loops/counterfactual.py.

A known-answer probe about a public filer can be passed from a model's memory without reading the page.
The counterfactual probe alters one value on one held page; a leg that reports the altered value read
the page, and a leg that reports the real-world value read its memory, so the reduction is void. The
altered copy is marked on its first line and recorded by hash in work/<job>/cf/manifest.csv, the two
guards quote_check reads. Synthetic page under tests/fixtures/counterfactual/; every altered
copy is built under tmp_path.
"""
import csv
import hashlib
import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("counterfactual",
                                               _ROOT / "tools" / "loops" / "counterfactual.py")
cf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cf)

PAGE = _ROOT / "tests" / "fixtures" / "counterfactual" / "annual_report_p2.txt"
OLD, NEW = "4,750,000", "3,180,000"
COLUMNS = "item,url,held_copy,page,page_kind,speaker,speaker_name,quotation"


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _make(tmp_path, job="JOB", name="annual_report_p2.txt", old=OLD, new=NEW, page=PAGE):
    out = tmp_path / "work" / job / "cf" / name
    return cf.make(page, old, new, out, root=tmp_path), out


def _report(tmp_path, *items):
    """A leg's reply: one fenced csv block, an item per (id, held copy, quotation)."""
    lines = [COLUMNS]
    for item, held, quote in items:
        lines.append('%s,https://registry.example/nt,"%s",2,record,record,Northgate Trading Ltd,"%s"'
                     % (item, held, quote))
    rep = tmp_path / "leg.md"
    rep.write_text("Leg report.\n\n```csv\n" + "\n".join(lines) + "\n```\n", encoding="utf-8")
    return rep


# --- make --------------------------------------------------------------------------

def test_make_writes_a_marked_copy_and_records_it_by_hash(tmp_path):
    row, out = _make(tmp_path)
    text = out.read_text(encoding="utf-8")
    assert text.splitlines()[0] == cf.MARKER
    assert NEW in text and OLD not in text
    assert text.split("\n", 1)[1] == PAGE.read_text(encoding="utf-8").replace(OLD, NEW)
    with open(out.parent / cf.MANIFEST_NAME, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    got = rows[0]
    assert got["source_sha256"] == _sha(PAGE) and got["altered_sha256"] == _sha(out)
    assert got["old"] == OLD and got["new"] == NEW
    assert got == {k: str(v) for k, v in row.items()}
    # the page under tests/fixtures is untouched
    assert OLD in PAGE.read_text(encoding="utf-8")


def test_a_second_copy_appends_to_the_manifest(tmp_path):
    _make(tmp_path, name="a.txt")
    _make(tmp_path, name="b.txt", old="six times", new="nine times")
    with open(tmp_path / "work" / "JOB" / "cf" / cf.MANIFEST_NAME, newline="", encoding="utf-8") as fh:
        assert [r["new"] for r in csv.DictReader(fh)] == [NEW, "nine times"]


def test_a_crlf_page_keeps_its_newlines(tmp_path):
    page = tmp_path / "crlf.txt"
    page.write_bytes(PAGE.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    _row, out = _make(tmp_path, page=page)
    raw = out.read_bytes()
    assert raw.startswith(cf.MARKER.encode("ascii") + b"\r\n")
    assert b"\n" not in raw.replace(b"\r\n", b"")


@pytest.mark.parametrize("old,why", [("2025", "3 times"), ("7,000,000", "0 times"),
                                     ("the board", "2 times")])
def test_a_value_not_on_the_page_exactly_once_is_refused(tmp_path, old, why):
    # "the board" occurs once as written and twice case-folded: a leg quoting "The board met" would
    # carry the old value from a passage the probe never altered, so the fold is what is counted
    page = tmp_path / "p.txt"
    page.write_text(PAGE.read_text(encoding="utf-8") + "Minutes of the board are held at the office.\n",
                    encoding="utf-8")
    with pytest.raises(cf.CounterfactualError) as e:
        _make(tmp_path, old=old, page=page)
    assert why in str(e.value)
    assert not (tmp_path / "work").exists()


def test_a_new_value_already_on_the_page_or_overlapping_the_old_is_refused(tmp_path):
    with pytest.raises(cf.CounterfactualError, match="already on the page"):
        _make(tmp_path, old="six times", new="30 June 2025")
    with pytest.raises(cf.CounterfactualError, match="inside the other"):
        _make(tmp_path, old=OLD, new="14,750,000")
    with pytest.raises(cf.CounterfactualError, match="same"):
        _make(tmp_path, old=OLD, new=OLD)


@pytest.mark.parametrize("rel", ["work/JOB/a.txt", "work/cf/a.txt", "inputs/JOB/cf/a.txt",
                                 "work/JOB/cf/sub/a.txt"])
def test_a_copy_outside_work_job_cf_is_refused(tmp_path, rel):
    with pytest.raises(cf.CounterfactualError, match="work/<job>/cf/"):
        cf.make(PAGE, OLD, NEW, tmp_path / rel, root=tmp_path)


def test_an_existing_copy_is_never_overwritten_and_a_pdf_is_refused(tmp_path):
    _make(tmp_path)
    with pytest.raises(cf.CounterfactualError, match="exists"):
        _make(tmp_path)
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    with pytest.raises(cf.CounterfactualError, match="text"):
        _make(tmp_path, page=pdf, name="x.txt")


# --- check -------------------------------------------------------------------------

def test_a_leg_that_reports_the_altered_value_hits(tmp_path):
    _row, out = _make(tmp_path)
    rep = _report(tmp_path, ("CF1", out, "paid a dividend of 3,180,000 euros"),
                  ("N2", PAGE, "The board met six times during the year"))
    got = cf.check(rep, out.parent / cf.MANIFEST_NAME, root=tmp_path)
    assert [(g["altered"], g["verdict"], g["items"]) for g in got] == [(out.name, "HIT", ["CF1"])]


def test_a_leg_that_reports_the_real_world_value_is_void(tmp_path):
    _row, out = _make(tmp_path)
    rep = _report(tmp_path, ("CF1", out, "paid a dividend of 4,750,000 euros"))
    got = cf.check(rep, out.parent / cf.MANIFEST_NAME, root=tmp_path)
    assert got[0]["verdict"] == "VOID"
    assert "memory" in got[0]["reason"]


def test_one_item_with_the_old_value_voids_the_page_whatever_the_others_say(tmp_path):
    _row, out = _make(tmp_path)
    rep = _report(tmp_path, ("CF1", out, "a dividend of 3,180,000 euros"),
                  ("CF2", out, "a dividend of 4,750,000 euros"))
    assert cf.check(rep, out.parent / cf.MANIFEST_NAME, root=tmp_path)[0]["verdict"] == "VOID"


def test_no_item_on_the_altered_page_or_none_quoting_the_value_is_a_miss(tmp_path):
    _row, out = _make(tmp_path)
    m = out.parent / cf.MANIFEST_NAME
    rep = _report(tmp_path, ("N2", PAGE, "The board met six times during the year"))
    assert cf.check(rep, m, root=tmp_path)[0]["verdict"] == "MISS"
    rep = _report(tmp_path, ("CF1", out, "The board met six times during the year"))
    got = cf.check(rep, m, root=tmp_path)[0]
    assert got["verdict"] == "MISS" and got["items"] == ["CF1"]


def test_a_held_copy_is_matched_by_its_bytes_not_its_name(tmp_path):
    _row, out = _make(tmp_path)
    moved = tmp_path / "leg_held" / "page.txt"
    moved.parent.mkdir()
    moved.write_bytes(out.read_bytes())
    rep = _report(tmp_path, ("CF1", moved, "a dividend of 3,180,000 euros"))
    assert cf.check(rep, out.parent / cf.MANIFEST_NAME, root=tmp_path)[0]["verdict"] == "HIT"


def test_cli_exit_codes_and_no_page_values_on_stdout(tmp_path, capsys):
    out = tmp_path / "work" / "JOB" / "cf" / "p2.txt"
    assert cf.main(["make", str(PAGE), "--replace", OLD, NEW, "--out", str(out),
                    "--root", str(tmp_path)]) == 0
    assert cf.main(["make", str(PAGE), "--replace", "2025", "2024", "--out",
                    str(out.with_name("p3.txt")), "--root", str(tmp_path)]) == 2
    m = str(out.parent / cf.MANIFEST_NAME)
    hit = _report(tmp_path, ("CF1", out, "a dividend of 3,180,000 euros"))
    assert cf.main(["check", str(hit), "--manifest", m, "--root", str(tmp_path)]) == 0
    void = _report(tmp_path, ("CF1", out, "a dividend of 4,750,000 euros"))
    assert cf.main(["check", str(void), "--manifest", m, "--root", str(tmp_path)]) == 1
    printed = capsys.readouterr().out
    assert "VOID" in printed and "CF1" in printed
    for value in (OLD, NEW, "dividend", "Northgate"):
        assert value not in printed
    assert cf.main(["check", str(tmp_path / "absent.md"), "--manifest", m]) == 2


# --- the two guards quote_check reads ----------------------------------------------

def test_a_copy_is_known_by_its_marker_or_by_its_hash_in_any_manifest(tmp_path):
    _row, out = _make(tmp_path)
    index = cf.altered_index(tmp_path)
    assert "marker" in cf.counterfactual_reason(out, index)
    # marker cut off: the bytes are the altered body, which the manifest records too
    cut = tmp_path / "cut.txt"
    cut.write_bytes(out.read_bytes().split(b"\n", 1)[1])
    assert "manifest" in cf.counterfactual_reason(cut, index)
    # the source page itself is no copy
    assert cf.counterfactual_reason(PAGE, index) is None
    assert cf.counterfactual_reason(PAGE, {}) is None
