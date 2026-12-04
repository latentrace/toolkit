"""Tests for the deltas-log lesson_type controlled vocabulary.

A CLOSED LESSON_TYPE_VOCAB + a NEW, separately-named validate_deltas_rows /
guard_deltas, mirroring the STALL_VOCAB / validate_rows / guard fail-closed pattern
already in cycle_report.py. The existing cycle-log guard (validate_rows / guard) and
its callers stay byte-identical and never touch lesson_type -- asserted here in both
directions (no cross-contamination), because the deltas guard runs ONLY from the
opt-in tools/loops/deltas_lint.py CLI, never at orient / loop_check / cycle_report.

tools/loops is not a package -> load by path (the established repo idiom).
"""
import importlib.util
import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_REPORT = _ROOT / "tools" / "loops" / "cycle_report.py"
_MINE = _ROOT / "tools" / "loops" / "loop_mine.py"

_spec = importlib.util.spec_from_file_location("cycle_report", _REPORT)
cr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cr)

_spec_lm = importlib.util.spec_from_file_location("loop_mine", _MINE)
lm = importlib.util.module_from_spec(_spec_lm)
_spec_lm.loader.exec_module(lm)


# --- the closed set ---------------------------------------------------------
def test_vocab_is_the_pinned_closed_set():
    assert cr.LESSON_TYPE_VOCAB == {
        "premise-unverified", "encoding-incomplete", "source-unstructured",
        "handback-bundled", "commit-scope", "env-path-unpinned",
        "precondition-unmet", "count-not-content", "connector-hazard",
        "stop-not-required", "other",
        # the ten adopted from the relabel of the `other` rows.
        "claim-contradicts-record", "editorial-judgment-miss", "gate-blind-spot",
        "layout-or-budget-fault", "qualifier-misapplied", "convention-not-mechanized",
        "data-shape-mismatch", "runtime-behavior-assumed", "concurrent-lane-collision",
        "instance-fixed-not-class",
        # routing bugs counted, not only narrated.
        "routing-bug",
    }


def test_every_lesson_fix_key_is_in_vocab():
    # the forcing function: each controlled lesson_type lines up with its standing
    # fix, so a >=2x recurrence maps to its fix instead of fragmenting.
    assert set(lm.LESSON_FIX) <= cr.LESSON_TYPE_VOCAB


def test_commit_scope_token_reused_not_reminted():
    # commit-scope is the single token that collapses the fragmented family; it is
    # 1:1 with the existing LESSON_FIX entry (no new commit-scope-sweep token).
    assert "commit-scope" in cr.LESSON_TYPE_VOCAB
    assert "commit-scope-sweep" not in cr.LESSON_TYPE_VOCAB
    assert lm.LESSON_FIX["commit-scope"]  # the standing fix exists, unchanged


# --- validate_deltas_rows (pure) --------------------------------------------
def _drow(lt, job="J1"):
    return {"date": "2026-06-25", "job": job, "lesson_type": lt,
            "delta": "d", "source": "s"}


def test_in_vocab_rows_have_no_violations():
    rows = [_drow("commit-scope"), _drow("count-not-content"), _drow("other")]
    assert cr.validate_deltas_rows(rows) == []


def test_off_vocab_row_is_a_violation_tuple():
    rows = [_drow("commit-scope"), _drow("totally-made-up", job="J9")]
    viol = cr.validate_deltas_rows(rows)
    assert viol == [("J9", "lesson_type", "totally-made-up")]


def test_blank_lesson_type_is_a_violation():
    # a blank lesson_type carries no class -> flagged (forces a real token or `other`)
    assert cr.validate_deltas_rows([_drow("")]) == [("J1", "lesson_type", "")]


# --- guard_deltas (fail-closed) ---------------------------------------------
def test_guard_deltas_passes_on_clean_rows():
    cr.guard_deltas([_drow("commit-scope"), _drow("premise-unverified")])  # no raise


def test_guard_deltas_exits_nonzero_on_violation():
    with pytest.raises(SystemExit) as ei:
        cr.guard_deltas([_drow("nope")])
    assert ei.value.code != 0


# --- no cross-contamination with the cycle-log guard ------------------------
def _crow(**over):
    base = {"run_id": "X", "job": "J", "capability": "", "lane": "terminal-claude-code",
            "date": "2026-06-20", "start_ts": "", "end_ts": "", "touches": "1", "retries": "0",
            "stall_reason": "none", "outcome": "succeeded", "stage": "delivered",
            "success_signal": "4", "failure_signal": "NONE", "note": ""}
    base.update(over)
    return base


def test_cycle_validate_rows_ignores_lesson_type():
    # a valid cycle row carrying a junk lesson_type stays green under validate_rows.
    row = _crow()
    row["lesson_type"] = "totally-made-up"
    assert cr.validate_rows([row]) == []


def test_deltas_validate_ignores_cycle_fields():
    # a deltas row whose (cycle-only) outcome is junk but lesson_type is valid is
    # clean under validate_deltas_rows -- it only checks lesson_type.
    row = _drow("commit-scope")
    row["outcome"] = "garbage"
    assert cr.validate_deltas_rows([row]) == []
