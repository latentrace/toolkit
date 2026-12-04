"""Canaries for tools/identifier_receipt.py, the resolver that writes a deliverable's identifier receipt. no live data: fake clients stand in for the four drivers, so no network is
touched; the known-answer gate is pinned in both directions.
"""
import csv
import importlib.util
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("identifier_receipt", ROOT / "tools" / "identifier_receipt.py")
ir = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ir)

ir.PROBES = {"fec": ("C99" "000879", "PENNANT HOLLOW"), "cik": ("99" "00320", "Ashgrove"), "lei": ("213800DEMO0000000153", "Ashgrove")}

TEXT = ("# Annex\n\nTrust for the Harbor Green, EIN 00-0000021.\n"
        "Tamsin Broadcast Group (CIK 9910506).\nPENNANT HOLLOW PAC, C99000879.\nA dead one, C00000001.\n")

NAMES = {
    ("ein", "00-0000021"): "Trust For The Harbor Green",
    ("cik", "9900320"): "Ashgrove Kiln Inc.",
    ("cik", "9910506"): "TAMSIN BROADCAST GROUP, INC. /DE/",
    ("fec", "C99000879"): "PENNANT HOLLOW PAC",
    ("lei", "HWUPKR0MPOU8FGXBT394"): "Ashgrove Kiln Inc.",
}


def _resolver(names, boom=()):
    def resolve(kind, value):
        if (kind, value) in boom:
            raise RuntimeError("GET failed: %s" % value)
        name = names.get((kind, value))
        return (True, name) if name else (False, "")
    return resolve


def _rows(md):
    with io.open(md.with_name(md.stem + ".identifiers.csv"), encoding="utf-8", newline="") as f:
        return {(r["kind"], r["identifier"]): r for r in csv.DictReader(f)}


def test_a_clean_run_probes_each_kind_then_writes_the_receipt(tmp_path, capsys):
    md = tmp_path / "doc.md"
    md.write_text(TEXT, encoding="utf-8")
    rc = ir.run(md, resolve=_resolver(NAMES), write=True, today="2026-10-30")
    rows = _rows(md)
    assert rc == 1  # C00000001 is not found
    assert rows[("fec", "C00000001")]["status"] == "not_found"
    assert rows[("cik", "9910506")]["custodian_name"] == "TAMSIN BROADCAST GROUP, INC. /DE/"
    out = capsys.readouterr().out
    assert "PROBE fec C99000879 -> PENNANT HOLLOW PAC: PASS" in out


def test_a_wrong_known_answer_stops_with_nothing_written(tmp_path, capsys):
    md = tmp_path / "doc.md"
    md.write_text(TEXT, encoding="utf-8")
    wrong = {**NAMES, ("cik", "9900320"): "Pear Computers Ltd"}
    rc = ir.run(md, resolve=_resolver(wrong), write=True, today="2026-10-30")
    assert rc == 3
    assert not md.with_name("doc.identifiers.csv").exists()
    assert "STOP" in capsys.readouterr().out


def test_an_error_on_one_id_is_recorded_not_raised(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(TEXT, encoding="utf-8")
    rc = ir.run(md, resolve=_resolver(NAMES, boom=[("cik", "9910506")]), write=True, today="2026-10-30")
    row = _rows(md)[("cik", "9910506")]
    assert rc == 1 and row["status"] == "error" and "GET failed" in row["note"]


def test_a_rerun_keeps_a_recorded_override(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(TEXT, encoding="utf-8")
    ir.run(md, resolve=_resolver(NAMES), write=True, today="2026-10-30")
    path = md.with_name("doc.identifiers.csv")
    rows = list(csv.DictReader(io.open(path, encoding="utf-8", newline="")))
    for r in rows:
        if r["identifier"] == "C00000001":
            r.update(override="yes", decided_by="the maintainer", reason="terminated committee, cited from a 2019 filing")
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    rc = ir.run(md, resolve=_resolver(NAMES), write=True, today="2026-10-31")
    row = _rows(md)[("fec", "C00000001")]
    assert rc == 0 and row["override"] == "yes" and row["decided_by"] == "the maintainer" and row["as_of"] == "2026-10-31"


def test_a_dry_run_writes_nothing(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(TEXT, encoding="utf-8")
    ir.run(md, resolve=_resolver(NAMES), write=False, today="2026-10-30")
    assert not md.with_name("doc.identifiers.csv").exists()
