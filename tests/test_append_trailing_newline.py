"""Regression: the append-to-shared-log writers must not glue a new row onto a last
line that lost its trailing newline: cycle_report.append_row and its mirror
verdict_log.append_row heal the last line, then append.

the frozen-fixture rule: the truncated log ships as a FROZEN fixture
(tests/fixtures/cycle_log_no_trailing_newline.csv, last byte deliberately NOT \\n --
never "fix" that file); tests copy it to tmp_path and append there, never the live
inputs/ logs. receipt_writers.append_deltas already carried its own guard (the
`joiner` term) and is untouched. Modules loaded by path (tools/loops is not a
package), the established repo idiom (cf. test_cycle_outcome).
"""
import csv
import importlib.util
import pathlib
import shutil

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_FIXTURE = _ROOT / "tests" / "fixtures" / "cycle_log_no_trailing_newline.csv"


def _load(name):
    spec = importlib.util.spec_from_file_location(
        name, _ROOT / "tools" / "loops" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cr = _load("cycle_report")
vl = _load("verdict_log")


def _cycle_row(run_id):
    return {"run_id": run_id, "job": "GLUE-GUARD", "capability": "",
            "lane": "terminal-claude-code", "date": "2026-07-02", "start_ts": "",
            "end_ts": "", "touches": "1", "retries": "0", "stall_reason": "none",
            "outcome": "succeeded", "stage": "delivered", "success_signal": "4",
            "failure_signal": "NONE", "note": "regression row",
            "brief_quality": "", "rounds": "", "tokens": ""}


def _verdict_row(gate_id):
    return {"ts": "2026-07-02T10:00:00", "gate_id": gate_id, "gate_type": "canon-write",
            "run_id": "R022", "claim": "regression row", "evidence_ref": "",
            "verifier": "suite", "verdict": "approved", "reversal_ref": "",
            "commit_sha": "", "note": ""}


def test_fixture_is_frozen_without_trailing_newline():
    # The precondition the regression exists to exercise: if someone "repairs" the
    # fixture, the glue test below silently stops testing the defect.
    assert not _FIXTURE.read_bytes().endswith(b"\n")


def test_cycle_append_on_truncated_log_lands_on_its_own_line(tmp_path):
    p = tmp_path / "cycle_log.csv"
    shutil.copyfile(_FIXTURE, p)
    before = p.read_bytes()
    cr.append_row(_cycle_row("R022"), path=p)
    after = p.read_bytes()
    # header + prior rows byte-unchanged; the heal adds exactly one \n, then the row
    assert after.startswith(before + b"\n")
    lines = after.decode("utf-8").splitlines()
    assert len(lines) == 4  # header + R020 + R021 + R022, one row per line
    assert lines[2].startswith("R021,") and "R022" not in lines[2]  # R022 is not glued onto R021
    assert lines[3].startswith("R022,")
    with open(p, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["run_id"] for r in rows] == ["R020", "R021", "R022"]
    assert cr.validate_rows(rows) == []


def test_cycle_append_on_healthy_log_inserts_no_blank_line(tmp_path):
    # the heal must be conditional: a well-terminated log gains exactly one line
    p = tmp_path / "cycle_log.csv"
    cr.append_row(_cycle_row("R900"), path=p)
    cr.append_row(_cycle_row("R901"), path=p)
    raw = p.read_bytes()
    assert b"\n\n" not in raw
    assert raw.endswith(b"\n")
    with open(p, newline="", encoding="utf-8") as fh:
        assert [r["run_id"] for r in csv.DictReader(fh)] == ["R900", "R901"]


def test_verdict_append_on_truncated_log_lands_on_its_own_line(tmp_path):
    # same defect class in the mirror writer; truncation staged in-test (the frozen
    # fixture covers the cycle_log shape)
    p = tmp_path / "verdict_log.csv"
    vl.append_row(_verdict_row("G1"), path=p)
    p.write_bytes(p.read_bytes()[:-1])  # drop the trailing \n
    before = p.read_bytes()
    vl.append_row(_verdict_row("G2"), path=p)
    after = p.read_bytes()
    assert after.startswith(before + b"\n")
    with open(p, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["gate_id"] for r in rows] == ["G1", "G2"]
    assert vl.validate_rows(rows) == []
