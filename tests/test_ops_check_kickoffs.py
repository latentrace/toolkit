"""ops_check's open-kickoffs check finds the completion block by its heading's prefix.
A completion block may be headed `## Completion (2026-11-29, ...)`.
An exact split on `## Completion block` would read an empty block and list an applied run as open.
Kickoff text is built here and under tmp_path; the live docs/kickoffs/ is never read."""
import contextlib
import importlib.util
import io
import pathlib

import pytest

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)

SIGNED = "# Kickoff X\n\n- Signed: the maintainer, in-session go, 2026-11-29\n\n## 7. Expected-delta\n\nrows\n\n"

CASES = {
    "a_exact_heading": SIGNED + "## Completion block\n\n**RUN CLOSED 2026-11-29.**\n",
    "b_parenthetical_heading": SIGNED + "## Completion (2026-11-29, X-APPLY)\n\n**RUN CLOSED 2026-11-29.**\n",
    "c_closed_in_heading": SIGNED + "## Completion block (2028-09-22) - RUN CLOSED 2028-09-22\n\nDelta: none.\n",
    "d_no_heading": SIGNED + "## 8. Notes\n\nnothing yet\n",
    "e_interim": SIGNED + "## Completion (2026-11-29, X-APPLY)\n\nLeg 1 INTERIM 2026-11-29: 40 rows.\n",
}


def run_check(tmp_path, monkeypatch, name):
    kdir = tmp_path / "docs" / "kickoffs"
    kdir.mkdir(parents=True)
    (kdir / f"Kickoff_X_{oc.TODAY.isoformat()}.md").write_text(CASES[name], encoding="utf-8")
    monkeypatch.setattr(oc, "ROOT", tmp_path)
    monkeypatch.setattr(oc, "warnings", [])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        oc.check_open_kickoffs()
    return buf.getvalue(), oc.warnings


@pytest.mark.parametrize("name", ["a_exact_heading", "b_parenthetical_heading", "c_closed_in_heading"])
def test_a_closed_block_reads_closed(tmp_path, monkeypatch, name):
    out, warns = run_check(tmp_path, monkeypatch, name)
    assert warns == []
    assert "all closed or fresh drafts" in out


@pytest.mark.parametrize("name", ["a_exact_heading", "b_parenthetical_heading", "c_closed_in_heading"])
def test_the_helper_holds_the_closed_marker(name):
    assert "CLOSED" in oc.kickoff_block(CASES[name])


def test_the_helper_keeps_the_rest_of_the_heading_line():
    assert oc.kickoff_block(CASES["c_closed_in_heading"]).startswith("block (2028-09-22) - RUN CLOSED")


def test_a_kickoff_with_no_heading_has_an_empty_block():
    assert oc.kickoff_block(CASES["d_no_heading"]) == ""


def test_a_heading_mid_line_is_not_a_heading():
    text = SIGNED + "see the ## Completion block below\n\nRUN CLOSED\n"
    assert oc.kickoff_block(text) == ""


def test_a_signed_kickoff_with_no_heading_is_an_open_run(tmp_path, monkeypatch):
    out, warns = run_check(tmp_path, monkeypatch, "d_no_heading")
    assert len(warns) == 1
    assert "SIGNED, no CLOSED marker -- open run" in warns[0]


def test_interim_under_a_parenthetical_heading_reads_interim(tmp_path, monkeypatch):
    out, warns = run_check(tmp_path, monkeypatch, "e_interim")
    assert warns == []
    assert "open multi-leg run, interim leg(s) recorded" in out
