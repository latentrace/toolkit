"""Canaries for harness economics (PHOENIX Stint C): cycle header widening +
atomic legacy migration, the economics lint validator, cost-per-landed-outcome,
loop_mine fix-binding split, family-qualified tiers, closeout economics flags.
Frozen fixtures / tmp_path only.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "loops"))

import cycle_report  # noqa
import loop_mine  # noqa
import loop_runtime as lr  # noqa


def _load(relpath, name):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(name, root / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


closeout = _load("tools/closeout.py", "closeout")

LEGACY_HEADER = ",".join(cycle_report.CYCLE_HEADER[:18])
NEW_ROW = {
    "run_id": "R900", "job": "J", "capability": "cap", "lane": "terminal-claude-code",
    "date": "2026-07-23", "start_ts": "2026-07-23T01:00", "end_ts": "2026-07-23T02:00",
    "outcome": "succeeded", "stage": "delivered", "success_signal": "4",
    "failure_signal": "NONE", "tokens": "1000", "model_id": "claude-fable-5",
    "tier": "frontier", "prompt_sha": "abcdef012345",
}


# --- header widening + migration ---

def test_header_is_twenty_one_cols_ending_prompt_sha():
    assert len(cycle_report.CYCLE_HEADER) == 21
    assert cycle_report.CYCLE_HEADER[-3:] == ["model_id", "tier", "prompt_sha"]


def test_append_widens_a_legacy_18_col_file(tmp_path):
    p = tmp_path / "cycle_log.csv"
    p.write_text(LEGACY_HEADER + "\nR001,J,c,l,2026-06-01,,,,,none,succeeded,"
                 "delivered,NONE,NONE,old,,,\n", encoding="utf-8")
    cycle_report.append_row(NEW_ROW, path=p)
    lines = p.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(cycle_report.CYCLE_HEADER)
    assert len(lines[1].split(",")) == 21     # legacy row padded to current width
    assert lines[2].endswith("claude-fable-5,frontier,")   # prompt_sha is retired: written blank


def test_append_widens_a_legacy_20_col_file(tmp_path):
    p = tmp_path / "cycle_log.csv"
    legacy20 = ",".join(cycle_report.CYCLE_HEADER[:20])
    p.write_text(legacy20 + "\nR001,J,c,l,2026-06-01,,,,,none,succeeded,"
                 "delivered,NONE,NONE,old,,,,m,frontier\n", encoding="utf-8")
    cycle_report.append_row(NEW_ROW, path=p)
    lines = p.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(cycle_report.CYCLE_HEADER)
    assert len(lines[1].split(",")) == 21 and lines[1].endswith("m,frontier,")
    assert lines[2].endswith("frontier,")


def test_prompt_sha_vocab_blank_tolerant_and_fail_closed():
    ok = dict(NEW_ROW, retries="", touches="", stall_reason="none", note="")
    assert cycle_report.validate_rows([dict(ok, prompt_sha="")]) == []
    assert cycle_report.validate_rows([dict(ok, prompt_sha="0123456789ab")]) == []
    bad = cycle_report.validate_rows([dict(ok, prompt_sha="NOT-A-SHA")])
    assert ("R900", "prompt_sha", "NOT-A-SHA") in bad


def test_widen_refuses_an_unrecognized_header(tmp_path):
    p = tmp_path / "weird.csv"
    p.write_text("a,b,c\n1,2,3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="refusing to widen"):
        cycle_report._widen_legacy(p)


def test_widen_is_idempotent(tmp_path):
    p = tmp_path / "cycle_log.csv"
    p.write_text(LEGACY_HEADER + "\n", encoding="utf-8")
    cycle_report._widen_legacy(p)
    once = p.read_bytes()
    cycle_report._widen_legacy(p)
    assert p.read_bytes() == once


def test_off_vocab_tier_refused_at_append(tmp_path):
    with pytest.raises(ValueError, match="tier"):
        cycle_report.append_row(dict(NEW_ROW, tier="gigantic"),
                                path=tmp_path / "c.csv")


# --- economics lint validator ---

def test_economics_validator_flags_new_rows_only():
    old = {"run_id": "R1", "date": "2026-07-20"}
    new_blank = {"run_id": "R2", "date": "2026-07-23", "tokens": "5"}
    viol = cycle_report.validate_cycle_economics([old, new_blank, NEW_ROW])
    assert {v[0] for v in viol} == {"R2"}
    assert {v[1] for v in viol} == {"start_ts", "end_ts", "model_id", "tier"}


# --- cost per landed outcome ---

def test_cost_metric_prices_review_debt_and_lands_only_delivered():
    rows = [
        dict(NEW_ROW, run_id="R1", job="A", retries="1", rounds="2"),
        dict(NEW_ROW, run_id="R2", job="B", outcome="partial", tokens="500"),
    ]
    econ = cycle_report.cost_per_landed_outcome(rows)["cap"]
    assert econ["landed"] == 1 and econ["rows"] == 2
    assert econ["tokens_per_landed"] == 1500          # both rows' spend / one landing
    assert econ["minutes_per_landed"] == 120.0
    # attention is the rounds alone: retries and the kickout log are retired inputs
    assert econ["attention_per_landed"] == 2.0


def test_cost_metric_refuses_a_number_when_nothing_landed():
    econ = cycle_report.cost_per_landed_outcome(
        [dict(NEW_ROW, outcome="failed", stage="")])["cap"]
    assert econ["tokens_per_landed"] is None


# --- loop_mine fix-binding split ---

def _lesson(date, typ="count-not-content"):
    return {"date": date, "lesson_type": typ}


def test_fix_binding_splits_on_the_landed_date():
    deltas = [_lesson("2026-06-01"), _lesson("2026-06-18"), _lesson("2026-07-01"),
              _lesson("2026-07-10")]
    assert loop_mine.fix_binding(deltas, "count-not-content", "2026-06-18") == (2, 2)


def test_fix_dates_are_only_for_recorded_landings():
    assert set(loop_mine.LESSON_FIX_DATE) <= set(loop_mine.LESSON_FIX)


# --- family-qualified tiers ---

def test_family_qualified_alias_resolves():
    assert lr.tier_of("claude:haiku") == "cheap"
    assert lr.tier_of("claude:fable") == "frontier"


def test_unknown_family_fails_closed_with_pointer():
    with pytest.raises(ValueError, match="unknown model family.*MODEL_FAMILIES"):
        lr.tier_of("openrouter:qwen")


def test_unknown_alias_within_known_family_fails_closed():
    with pytest.raises(ValueError, match="unknown alias"):
        lr.tier_of("claude:gpt4")


def test_bare_legacy_aliases_still_work():
    assert lr.tier_of("sonnet") == "mid"


# --- closeout economics flags ---

def test_build_cycle_row_derives_timestamps_from_wall_minutes():
    row = closeout.build_cycle_row(run_id="R901", job="J", capability="c",
                                   outcome="succeeded", tokens="1234",
                                   wall_minutes="90", model_id="claude-fable-5",
                                   tier="frontier")
    assert row["tokens"] == "1234" and row["tier"] == "frontier"
    mins = cycle_report._minutes_between(row["start_ts"], row["end_ts"])
    assert mins == 90.0
    assert cycle_report.validate_cycle_economics([dict(row, date="2026-07-23")]) == []


def test_build_cycle_row_without_economics_stays_blank_and_lintable():
    row = closeout.build_cycle_row(run_id="R902", job="J", capability="c",
                                   outcome="succeeded")
    assert row["start_ts"] == "" and row["model_id"] == ""
    assert cycle_report.validate_cycle_economics([dict(row, date="2026-07-23")]) != []


# --- hardening canaries ---

def test_widen_preserves_quoted_multiline_cells(tmp_path):
    # csv-safe migration: a quoted cell with an embedded newline is ONE record; the
    # line-based pad injected ',,' inside the cell (review HIGH, probe-confirmed).
    p = tmp_path / "cycle_log.csv"
    p.write_bytes((LEGACY_HEADER + '\nR001,J,c,l,2026-06-01,,,,,none,succeeded,'
                   'delivered,NONE,NONE,"line1\nline2",,,\n').encode("utf-8"))
    cycle_report._widen_legacy(p)
    import csv as _csv
    with open(p, newline="", encoding="utf-8") as fh:
        rows = list(_csv.DictReader(fh))
    assert rows[0]["note"] == "line1\nline2"          # cell content intact
    assert rows[0]["tier"] == ""                       # padded, not corrupted


def test_append_on_truncated_legacy_file_migrates_and_heals(tmp_path):
    p = tmp_path / "cycle_log.csv"
    p.write_bytes((LEGACY_HEADER + "\nR001,J,c,l,2026-06-01,,,,,none,succeeded,"
                   "delivered,NONE,NONE,frozen,,,").encode("utf-8"))  # no trailing \n
    cycle_report.append_row(NEW_ROW, path=p)
    lines = p.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(cycle_report.CYCLE_HEADER)
    assert lines[1].startswith("R001,") and "R900" not in lines[1]   # no gluing
    assert lines[2].startswith("R900,")


def test_blank_or_noniso_date_fails_closed_everywhere():
    # An undatable row must never classify as grandfathered (fail-open back door).
    assert ("?", "date", "") in [
        (v[0], v[1], v[2]) for v in cycle_report.validate_cycle_economics(
            [{"run_id": "?", "date": ""}])]
    assert [v[1] for v in cycle_report.validate_deltas_acceptance(
        [{"date": "07/25/2026", "job": "X"}])] == ["date"]
    _load_rw = _load("tools/loops/receipt_writers.py", "receipt_writers2")
    with pytest.raises(_load_rw.ReceiptError, match="ISO"):
        _load_rw.deltas_row("J", "other", "l", "s", "")


def test_unparseable_timestamps_flagged_not_silently_dropped():
    row = dict(NEW_ROW, start_ts="yesterday", end_ts="today")
    viol = cycle_report.validate_cycle_economics([row])
    assert ("R900", "start_ts/end_ts", "present but unparseable/negative") in viol


def test_the_cost_metric_takes_no_kickout_rows_and_has_no_unmatched_bucket():
    # The kickout log is retired history: nothing counts a job's
    # kickouts toward attention, so there is no "(unmatched-kickouts)" key to surface.
    rows = [dict(NEW_ROW, run_id="R1", job="A", rounds="1"),
            dict(NEW_ROW, run_id="R2", job="A", rounds="1")]
    econ = cycle_report.cost_per_landed_outcome(rows)
    assert list(econ) == ["cap"] and econ["cap"]["attention"] == 2
    with pytest.raises(TypeError):
        cycle_report.cost_per_landed_outcome(rows, [{"job": "A"}])


def test_cost_fn_edge_inputs_pinned():
    rows = [dict(NEW_ROW, capability="", tokens="1,000")]
    econ = cycle_report.cost_per_landed_outcome(rows)
    assert econ["?"]["tokens"] == 0                    # non-digit counts 0 (lint owns it)


def test_grandfather_and_tier_constants_stay_in_parity():
    _rw = _load("tools/loops/receipt_writers.py", "receipt_writers3")
    assert _rw.ACCEPT_GRANDFATHER == cycle_report.DELTAS_ACCEPT_GRANDFATHER
    assert cycle_report.TIER_VOCAB == {""} | set(lr.TIER_RANK)


# --- preannotate verifier family (P8) ---

def test_agreement_row_carries_verifier_family_additively():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from wt.graph import preannotate as pa
    with_family = pa.agreement_row("C1", "SAME", "same", "v2", "B1",
                                   verifier_family="claude")
    legacy = pa.agreement_row("C1", "SAME", "same", "v2", "B1")
    assert with_family["verifier_family"] == "claude"
    assert legacy["verifier_family"] == ""
    assert with_family["agree"] == "1"
