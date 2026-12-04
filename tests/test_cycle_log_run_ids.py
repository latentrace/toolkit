"""Cycle-log run ids are unique (two sessions that append the same id
on two branches would both survive a merge silently).

the frozen-fixture rule: the frozen fixture and inline rows; never the live inputs/cycle_log.csv.
"""
import csv
import importlib.util
import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "cycle_report_ids", _ROOT / "tools" / "loops" / "cycle_report.py")
cr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cr)


def _row(**over):
    base = {"run_id": "R001", "job": "J", "capability": "", "lane": "remote",
            "date": "2026-09-09", "start_ts": "", "end_ts": "", "touches": "", "retries": "",
            "stall_reason": "none", "outcome": "succeeded", "stage": "delivered",
            "success_signal": "5", "failure_signal": "NONE", "note": "",
            "brief_quality": "", "rounds": "", "tokens": "", "model_id": "", "tier": "",
            "prompt_sha": ""}
    base.update(over)
    return base


def test_duplicate_run_ids_names_each_id_once_with_its_count():
    rows = [_row(run_id="R046"), _row(run_id="R047", job="A"), _row(run_id="R047", job="B"),
            _row(run_id="R048")]
    assert cr.duplicate_run_ids(rows) == [("R047", 2)]


def test_unique_run_ids_report_nothing():
    assert cr.duplicate_run_ids([_row(run_id="R1"), _row(run_id="R2")]) == []


def test_fixture_run_ids_are_unique():
    with open(_ROOT / "tests" / "fixtures" / "cycle_log_sample.csv", newline="",
              encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert cr.duplicate_run_ids(rows) == []


def test_guard_fails_closed_on_a_duplicate_run_id(capsys):
    with pytest.raises(SystemExit) as ex:
        cr.guard([_row(run_id="R047", job="A"), _row(run_id="R047", job="B")])
    assert ex.value.code == 2
    assert "RUN_ID DUP FAIL" in capsys.readouterr().out


def test_guard_passes_unique_valid_rows():
    cr.guard([_row(run_id="R1"), _row(run_id="R2")])   # no exit
