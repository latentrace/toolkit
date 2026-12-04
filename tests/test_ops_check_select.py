"""Tests for ops_check's named-check registry / --skip selection and the
arch-currency future-date filter (2026-07-01 process-hardening plan, Tasks 1+4).

Pure logic only: loading the module executes no checks (they run under __main__
or when called), and no test here invokes a check — the checks read the live
repo, which tests never do. Loaded by path (root-level script),
mirroring tests/test_closeout.py."""
import datetime
import importlib.util
import pathlib

import pytest

_OC = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OC)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)


# --- named-check registry + --skip selection (Task 1) ------------------------

def test_registry_names_unique_and_complete():
    names = [n for n, _ in oc.CHECKS]
    assert len(names) == len(set(names))
    assert "uncommitted_canon" in names     # the canon check is in the list
    # An earlier job removed three checks nobody read: the two doc-currency dates
    # (the context brief, COWORK_INSTRUCTIONS) and the stops budget (wt/security/stops_budget.py
    # stays; only its orient lint went).
    for gone in ("brief_currency", "instructions_currency", "stops_budget"):
        assert gone not in names, gone
    assert "instruction_audit" in names
    assert "main_provenance" in names
    # #290 and #297 each moved this canary from 32 to 33 and landed the same
    # day, leaving two asserts of 33 on main against a registry of 34.
    assert "settings_loaded" in names
    # An earlier job removed three checks whose warnings nobody resolved: the
    # handback lint (75 standing warnings), the canary lint (23) and the word-budget note. The count
    # canary that stood here went with them: it was edited at every added check and caught nothing
    # the names above do not.
    for gone in ("handback_discipline", "blind_spot_canaries", "governance_budget"):
        assert gone not in names, gone


def test_registry_functions_are_callables():
    assert all(callable(fn) for _n, fn in oc.CHECKS)


def test_selected_checks_removes_skipped():
    names = [n for n, _ in oc.selected_checks(skip=("work_size",))]
    assert "work_size" not in names
    assert "uncommitted_canon" in names
    assert len(names) == len(oc.CHECKS) - 1


def test_selected_checks_default_is_everything():
    assert oc.selected_checks() == oc.CHECKS


def test_never_skip_is_guarded():
    for guarded in sorted(oc.NEVER_SKIP):
        with pytest.raises(SystemExit):
            oc.selected_checks(skip=(guarded,))


def test_unknown_name_rejected():
    with pytest.raises(SystemExit):
        oc.selected_checks(skip=("not_a_check",))


# --- arch-currency future-date filter (Task 4) --------------------------------

def test_newest_past_date_filters_future_and_junk():
    today = datetime.date(2026, 7, 1)
    got = oc.newest_past_date(
        ["2026-06-30", "2026-07-02", "2026-13-45", "2026-06-22"], today)
    assert got == datetime.date(2026, 6, 30)
    assert oc.newest_past_date(["2027-01-01"], today) is None
    assert oc.newest_past_date([], today) is None


# --- work-size sweep counts untracked scratch only (2026-08-31 calibration) --

def test_untracked_scratch_excludes_committed_receipts():
    # A fresh clone carries committed receipts under work/ (codex_wiring, staged
    # diffs cited by stanzas); counting them against the disposable-scratch
    # threshold made every compliant session trip the WARN.
    rel = ["work/some_receipts/REPORT.md", "work/skill_defrag/report.md"]
    tracked = {"work/some_receipts/REPORT.md"}
    assert oc.untracked_scratch(rel, tracked) == ["work/skill_defrag/report.md"]


def test_untracked_scratch_counts_everything_when_tracking_unknown():
    # Fail-soft: if git can't be read, nothing is silently excluded.
    rel = ["work/a", "work/b"]
    assert oc.untracked_scratch(rel, set()) == ["work/a", "work/b"]
