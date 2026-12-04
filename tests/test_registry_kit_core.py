"""the site-agnostic core, tools/registry_kit/core.py.

Synthetic data only. The TTSG adapter's own tests (tests/test_ttsg_kit.py) stay unchanged and must
still pass on top of this core.
"""
import hashlib
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "tools" / "registry_kit" / "core.py"


@pytest.fixture(scope="module")
def core():
    spec = importlib.util.spec_from_file_location("registry_kit_core", CORE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PDF = b"%PDF-1.7\n% synthetic\n%%EOF\n"


def test_hold_bytes_states(core, tmp_path):
    assert core.hold_bytes(tmp_path, "lbr/a.pdf", PDF)["status"] == "HELD"
    assert core.hold_bytes(tmp_path, "lbr/a.pdf", PDF)["status"] == "ALREADY"
    out = core.hold_bytes(tmp_path, "lbr/a.pdf", PDF + b"%x\n")
    assert out["status"] == "DIFFERS" and (tmp_path / "lbr" / "a.pdf").read_bytes() == PDF
    lines = (tmp_path / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines()
    assert lines == ["%s  lbr/a.pdf" % hashlib.sha256(PDF).hexdigest()]


@pytest.mark.parametrize("rel", ["../x.pdf", "/abs.pdf", "lbr/../../x.pdf", "C:" "/x.pdf", ""])
def test_hold_bytes_refuses_paths_outside_held(core, tmp_path, rel):
    with pytest.raises(ValueError):
        core.hold_bytes(tmp_path, rel, PDF)


def test_ingest_moves_nothing_and_checks_pdf(core, tmp_path):
    src = tmp_path / "Downloads"
    src.mkdir()
    (src / "L250012345.pdf").write_bytes(PDF)
    (src / "page.pdf").write_bytes(b"<!doctype html>")
    held = tmp_path / "held"
    out = core.ingest(src, {"L250012345.pdf": "lbr/LBR_B1_2025-01-02_L250012345.pdf",
                            "page.pdf": "lbr/LBR_B1_2025-01-03_L250000001.pdf",
                            "missing.pdf": "lbr/LBR_B1_2025-01-04_L250000002.pdf"}, held)
    assert [o["status"] for o in out] == ["HELD", "NOT-PDF", "MISSING"]
    assert (src / "L250012345.pdf").exists(), "ingest never moves or deletes the source"
    assert (held / "lbr" / "LBR_B1_2025-01-02_L250012345.pdf").read_bytes() == PDF


@pytest.mark.parametrize("a,b,verdict,n", [
    ("10000000146", "10000000146", "same", 11),
    ("1234567890123", "1234567890123", "same", 13),
    ("1234567890123", "1234567890124", "different", 13),
    ("10000000146", "100*****46", "same on printed digits", 5),
    ("ABC", "10000000146", "not comparable", 0),
])
def test_compare_ids_generic_lengths(core, a, b, verdict, n):
    assert core.compare_ids(a, b) == (verdict, n)


def test_checksum_registry(core):
    assert core.CHECKSUMS["tr_tc"]("10000000146") is True
    assert core.CHECKSUMS["none"]("anything") is None


def test_skeleton_generic_columns(core):
    searches = [{"label": "number B1", "count": 1, "rows": [{"a": "1", "b": "x|y", "key": "k1"}]},
                {"label": "name ZZ", "count": 0, "rows": []}]
    md = core.skeleton(searches, columns=[("A", "a"), ("B", "b")], key="key",
                       files={"k1": "LBR_x.pdf"}, manifest={})
    assert "| A | B | File |" in md
    assert "| 1 | x/y | `LBR_x.pdf` |" in md  # a pipe inside a cell cannot break the table
    assert "- name ZZ" in md


def test_digest_and_read_json(core, tmp_path):
    p = tmp_path / "j.json"
    p.write_text('{"a": "İ"}', encoding="utf-8")
    assert core.read_json(p, core.digest({"a": "İ"})) == {"a": "İ"}
    with pytest.raises(SystemExit):
        core.read_json(p, "0" * 64)
