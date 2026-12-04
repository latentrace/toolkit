"""Tests for the Loop-Honesty three-axis outcome schema (Part A).

Covers the fail-closed outcome/signal vocab guard and the four derived measures
(Verified Success / Hits Trouble / Abandoned / Clean Handback) in
tools/loops/cycle_report.py. The report is a standalone script (tools/loops is not
a package) -> load it by path, the established repo idiom (cf. test_pretooluse_guard).

the frozen-fixture rule: tests read the FROZEN fixture (tests/fixtures/cycle_log_sample.csv), never
the live inputs/cycle_log.csv. Invalid-row cases use inline synthetic dicts.
"""
import csv
import importlib.util
import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_REPORT = _ROOT / "tools" / "loops" / "cycle_report.py"
_FIXTURE = _ROOT / "tests" / "fixtures" / "cycle_log_sample.csv"

_spec = importlib.util.spec_from_file_location("cycle_report", _REPORT)
cr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cr)


def _fixture_rows():
    with open(_FIXTURE, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _row(**over):
    base = {"run_id": "X", "job": "J", "capability": "", "lane": "terminal-claude-code",
            "date": "2026-06-20", "start_ts": "", "end_ts": "", "touches": "1", "retries": "0",
            "stall_reason": "none", "outcome": "succeeded", "stage": "delivered",
            "success_signal": "4", "failure_signal": "NONE", "note": "",
            "brief_quality": "", "rounds": "", "tokens": ""}
    base.update(over)
    return base


# --- vocab constants exist and are exactly the spec set ---

def test_outcome_vocab_is_the_spec_set():
    assert cr.OUTCOME_VOCAB == {"succeeded", "partial", "failed", "no-goal"}


def test_signal_vocab_is_the_spec_set():
    assert cr.SIGNAL_VOCAB == {"NONE", "1", "2", "3", "4", "5"}


# --- fail-closed guard (mirrors STALL_VOCAB -> sys.exit(2)) ---

def test_validate_clean_fixture_has_no_violations():
    assert cr.validate_rows(_fixture_rows()) == []


def test_unknown_outcome_is_a_violation():
    viol = cr.validate_rows([_row(run_id="BAD", outcome="delivered")])
    assert any(v[0] == "BAD" and v[1] == "outcome" and v[2] == "delivered" for v in viol)


def test_blank_outcome_is_a_violation_fail_closed():
    viol = cr.validate_rows([_row(run_id="BLANK", outcome="")])
    assert any(v[0] == "BLANK" and v[1] == "outcome" for v in viol)


def test_out_of_range_success_signal_is_a_violation():
    viol = cr.validate_rows([_row(run_id="HI", success_signal="6")])
    assert any(v[0] == "HI" and v[1] == "success_signal" and v[2] == "6" for v in viol)


def test_out_of_range_failure_signal_is_a_violation():
    viol = cr.validate_rows([_row(run_id="LO", failure_signal="0")])
    assert any(v[0] == "LO" and v[1] == "failure_signal" and v[2] == "0" for v in viol)


def test_guard_exits_nonzero_on_unknown_outcome():
    with pytest.raises(SystemExit) as exc:
        cr.guard([_row(outcome="bogus")])
    assert exc.value.code == 2


def test_guard_exits_nonzero_on_out_of_range_signal():
    with pytest.raises(SystemExit) as exc:
        cr.guard([_row(success_signal="9")])
    assert exc.value.code == 2


def test_guard_passes_clean_fixture():
    # returns normally (no SystemExit) on a valid log
    assert cr.guard(_fixture_rows()) is None


# --- per-row classification ---

def test_verified_success_requires_succeeded_and_signal_4plus():
    assert cr.classify_row(_row(outcome="succeeded", success_signal="4"))["verified_success"] is True
    assert cr.classify_row(_row(outcome="succeeded", success_signal="3"))["verified_success"] is False
    assert cr.classify_row(_row(outcome="partial", success_signal="5"))["verified_success"] is False


def test_hits_trouble_is_failure_signal_3plus():
    assert cr.classify_row(_row(failure_signal="3"))["hits_trouble"] is True
    assert cr.classify_row(_row(failure_signal="2"))["hits_trouble"] is False
    assert cr.classify_row(_row(failure_signal="NONE"))["hits_trouble"] is False


def test_abandoned_and_clean_handback_are_gone_with_the_columns_they_read():
    # Both measures read touches and stall_reason, which are retired:
    # new rows write them blank, so on a new row "abandoned" would be every failure and "clean
    # handback" never. The measure goes rather than turn into a wrong number.
    for row in (_row(outcome="failed", touches="0", stall_reason="budget-exhausted"),
                _row(outcome="partial", touches="1", stall_reason="api-timeout")):
        assert set(cr.classify_row(row)) == {"verified_success", "hits_trouble"}
    assert not hasattr(cr, "_touches")


# --- aggregate derived measures over the frozen fixture ---

def test_compute_measures_over_fixture():
    m = cr.compute_measures(_fixture_rows())
    assert m["n"] == 5
    assert m["verified_success"] == 1          # T001 only
    assert m["hits_trouble"] == 3              # T002, T003, T004
    assert "abandoned" not in m and "clean_handback" not in m
    assert m["verified_success_rate"] == pytest.approx(1 / 5)
    assert m["hits_trouble_rate"] == pytest.approx(3 / 5)


# --- the report prints nothing computed from the five retired columns ---------------
# touches, retries, stall_reason, brief_quality and prompt_sha were recorded as unfilled or unread
# (0 of the last 12 rows). They stay in the file and legacy rows still
# parse; new rows write them blank and the report stops reading them.

_RETIRED = ("touches", "retries", "stall_reason", "brief_quality", "prompt_sha")


def _legacy_rows():
    """Rows that still carry the retired columns' old values, as the live log's early rows do."""
    return [_row(run_id="L1", touches="3", retries="2", stall_reason="api-timeout",
                 brief_quality="p/w/f", prompt_sha="abcdef012345", outcome="failed",
                 success_signal="NONE", failure_signal="5"),
            _row(run_id="L2", touches="1", retries="1", stall_reason="env-preflight",
                 outcome="partial", success_signal="2", failure_signal="3")]


def test_the_retired_columns_are_named_and_stay_in_the_header():
    assert cr.RETIRED_COLUMNS == _RETIRED
    assert set(_RETIRED) <= set(cr.CYCLE_HEADER)


def test_legacy_rows_with_old_values_still_pass_the_guard():
    assert cr.validate_rows(_legacy_rows()) == []
    assert cr.guard(_legacy_rows()) is None


def test_the_outcome_and_velocity_blocks_print_no_metric_from_the_retired_columns(capsys):
    rows = _legacy_rows() + _fixture_rows()
    cr.print_outcome_block(rows)
    cr.print_velocity_block(rows)
    out = capsys.readouterr().out.lower()
    for gone in ("touch", "retries", "stall", "abandoned", "clean-handback", "brief", "prompt",
                 "api-timeout", "env-preflight"):
        assert gone not in out, gone
    assert "verified-success" in out and "hits-trouble" in out     # the rest still prints
    assert "lanes" in out and "duration" in out


def test_the_report_main_no_longer_reads_the_kickout_log_or_the_retired_columns():
    import inspect
    src = inspect.getsource(cr.main)
    for gone in ("kickout", "touches", "retries", "stall_reason"):
        assert gone not in src, gone


def test_new_rows_write_the_retired_columns_blank_and_keep_the_rest(tmp_path):
    p = tmp_path / "cycle_log.csv"
    cr.append_row(_row(run_id="R950", touches="3", retries="2", stall_reason="api-timeout",
                       brief_quality="p/p/p", prompt_sha="abcdef012345", rounds="2",
                       tokens="9000", model_id="claude:fable", tier="frontier", note="kept"),
                  path=p)
    row = _read(p)[0]
    for col in _RETIRED:
        assert row[col] == "", col
    assert (row["rounds"], row["tokens"], row["tier"], row["note"]) == ("2", "9000", "frontier", "kept")
    assert list(row) == cr.CYCLE_HEADER                  # the columns are all still in the file


def test_cost_per_landed_outcome_counts_rounds_not_retries_or_kickouts():
    import inspect
    assert list(inspect.signature(cr.cost_per_landed_outcome).parameters) == ["rows"]
    rows = [_row(run_id="A", capability="cap", retries="5", rounds="2", tokens="100",
                 stage="delivered")]
    assert cr.cost_per_landed_outcome(rows)["cap"]["attention_per_landed"] == 2.0


# --- ramp-up time: the solo-founder onboarding metric -------
# Spec (brief Job 3 §4): calendar days from a capability's first cycle_log row to
# that capability's first row marked Verified Success (the existing three-axis
# outcome). None when no dated row or no Verified-Success row yet (still ramping);
# 0 when the first row is itself a Verified Success.

_LOOPCHK = _ROOT / "tools" / "loops" / "loop_check.py"
_SKILL = _ROOT / "skills" / "lt-task-cards" / "SKILL.md"


def _load_loop_check():
    spec = importlib.util.spec_from_file_location("loop_check", _LOOPCHK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_ramp_up_days_on_seeded_onboarding_sequence():
    # demo-source onboarding: first row 2026-06-15 (T004 abandoned) -> first
    # Verified Success 2026-06-20 (T001) = 5 calendar days.
    assert cr.ramp_up_days(_fixture_rows(), "demo-source") == 5


def test_ramp_up_days_unknown_capability_is_none():
    assert cr.ramp_up_days(_fixture_rows(), "no-such-capability") is None


def test_ramp_up_days_blank_capability_is_none():
    assert cr.ramp_up_days(_fixture_rows(), "") is None


def test_ramp_up_days_still_ramping_is_none():
    # rows exist for the capability but none is a Verified Success yet -> None,
    # an honest "not onboarded" rather than a fabricated 0.
    rows = [
        _row(capability="newsrc", date="2026-06-10", outcome="failed",
             touches="0", stall_reason="budget-exhausted",
             success_signal="NONE", failure_signal="5"),
        _row(capability="newsrc", date="2026-06-12", outcome="partial",
             touches="1", stall_reason="api-timeout",
             success_signal="2", failure_signal="3"),
    ]
    assert cr.ramp_up_days(rows, "newsrc") is None


def test_ramp_up_days_zero_when_first_row_is_verified_success():
    rows = [_row(capability="fast", date="2026-06-10",
                 outcome="succeeded", success_signal="5", failure_signal="NONE")]
    assert cr.ramp_up_days(rows, "fast") == 0


def test_ramp_up_days_counts_to_first_success_not_a_later_one():
    rows = [
        _row(capability="src", date="2026-06-01", outcome="partial",
             touches="1", stall_reason="api-timeout",
             success_signal="2", failure_signal="3"),
        _row(capability="src", date="2026-06-04",
             outcome="succeeded", success_signal="4", failure_signal="NONE"),
        _row(capability="src", date="2026-06-09",
             outcome="succeeded", success_signal="5", failure_signal="1"),
    ]
    # first row 06-01, first VS 06-04 -> 3 days (the later 06-09 VS is ignored)
    assert cr.ramp_up_days(rows, "src") == 3


def test_ramp_up_by_capability_groups_and_skips_untagged():
    rows = _fixture_rows() + [
        _row(run_id="U1", capability="", date="2026-06-01"),  # untagged -> not a capability
        _row(run_id="N1", capability="newsrc", date="2026-06-10", outcome="partial",
             touches="1", stall_reason="api-timeout",
             success_signal="2", failure_signal="3"),
    ]
    ramps = cr.ramp_up_by_capability(rows)
    assert ramps["demo-source"] == 5
    assert ramps["newsrc"] is None       # still ramping
    assert "" not in ramps               # blank capability is not a capability


# --- the kill-a-process prompt in loop_check ----------------

def test_loop_check_critical_eye_has_kill_a_process_prompt():
    lc = _load_loop_check()
    text = "\n".join(lc.CRITICAL_EYE)
    assert "noisiest/most-dreaded" in text
    assert "kill it" in text


def test_loop_check_reads_no_kickout_log_and_prints_no_metric_from_the_retired_columns():
    import inspect
    lc = _load_loop_check()
    assert not hasattr(lc, "KICK")
    assert "kickout" not in inspect.getsource(lc.main).lower()
    assert not any("kickout" in q.lower() for q in lc.CRITICAL_EYE)
    rows = _legacy_rows() + _fixture_rows()
    text = "\n".join(lc.outcome_lines(rows) + lc.velocity_lines(rows)).lower()
    for gone in ("touch", "retries", "stall", "abandoned", "clean-handback", "kickout",
                 "api-timeout", "env-preflight"):
        assert gone not in text, gone
    assert "verified-success" in text and "hits-trouble" in text
    assert f"runs={len(rows)}" in text and "duration coverage" in text


def test_loop_check_surfaces_skill_library_health_read_only():
    # D2 fold: loop_check surfaces skill_mine mint candidates + skill_defrag library
    # health as DISPLAY-only blocks (PROPOSE-only, never a gate). The helpers are
    # read-only over the repo and FAIL-SOFT, so calling them never raises and never
    # writes skills/.
    lc = _load_loop_check()
    assert hasattr(lc, "_print_skill_mint")
    assert hasattr(lc, "_print_skill_health")
    lc._print_skill_mint()
    lc._print_skill_health()


# --- the four job-description fields in the task-cards standard ---------------


# --- D3: cycle_log gains the three loop-contract instrumentation columns -------

def test_cycle_log_header_carries_the_three_loop_contract_columns():
    # D3 trio, the PHOENIX Stint C harness-economics pair, then the
    # An earlier job versioned-prompt stamp at the tail.
    assert cr.CYCLE_HEADER[-6:] == ["brief_quality", "rounds", "tokens",
                                    "model_id", "tier", "prompt_sha"]
    # the migrated frozen fixture matches the pinned schema exactly
    with open(_FIXTURE, newline="", encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    assert header == cr.CYCLE_HEADER


def test_blank_loop_contract_columns_are_valid_fail_open_for_backfill():
    # historical rows backfilled with blank brief_quality/rounds/tokens must pass clean
    assert cr.validate_rows([_row(brief_quality="", rounds="", tokens="")]) == []
    # and the migrated frozen fixture (blank in all 3 new cols) stays violation-free
    assert cr.validate_rows(_fixture_rows()) == []


def test_bad_brief_quality_and_nonint_rounds_are_violations():
    bad_bq = cr.validate_rows([_row(run_id="BQ", brief_quality="excellent")])
    assert any(v[0] == "BQ" and v[1] == "brief_quality" for v in bad_bq)
    bad_rounds = cr.validate_rows([_row(run_id="RD", rounds="three")])
    assert any(v[0] == "RD" and v[1] == "rounds" for v in bad_rounds)
    bad_tokens = cr.validate_rows([_row(run_id="TK", tokens="-5")])
    assert any(v[0] == "TK" and v[1] == "tokens" for v in bad_tokens)


def test_valid_brief_quality_triad_and_ints_pass():
    assert cr.validate_rows([_row(brief_quality="p/w/f", rounds="3", tokens="18000")]) == []
    assert cr.validate_rows([_row(brief_quality="p/p/p+")]) == []


def test_append_row_writes_a_full_instrumented_row(tmp_path):
    p = tmp_path / "cycle_log.csv"
    cr.append_row(_row(run_id="R900", brief_quality="p/p/w", rounds="2", tokens="9000"), path=p)
    rows = _read(p)
    assert [r["run_id"] for r in rows] == ["R900"]
    # brief_quality is retired (written blank); rounds and tokens still land
    assert rows[0]["brief_quality"] == "" and rows[0]["rounds"] == "2"
    # refuse-closed: an off-vocab row raises and writes nothing more
    with pytest.raises(ValueError):
        cr.append_row(_row(run_id="BAD", outcome="bogus"), path=p)
    assert [r["run_id"] for r in _read(p)] == ["R900"]


def _read(p):
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# --- cost-column vocab tolerance + the in-place legacy
# --- widening, pinned through the public append_row surface. The economics lint
# --- itself is pinned in test_cycle_economics.py -- not re-pinned here. ---

def test_blank_cost_columns_are_valid_fail_open_for_history():
    assert cr.validate_rows([_row(model_id="", tier="")]) == []
    assert cr.validate_rows([_row()]) == []  # keys absent entirely (pre-widening rows)


def test_off_vocab_tier_is_a_violation():
    viol = cr.validate_rows([_row(run_id="TR", tier="gigantic")])
    assert any(v[0] == "TR" and v[1] == "tier" for v in viol)


def test_populated_cost_columns_pass():
    assert cr.validate_rows([_row(model_id="claude:fable", tier="frontier")]) == []
    for t in ("script", "cheap", "mid", "frontier"):
        assert cr.validate_rows([_row(tier=t)]) == []


def test_append_row_widens_a_legacy_18col_file(tmp_path):
    p = tmp_path / "cycle_log.csv"
    legacy = ",".join(cr.CYCLE_HEADER[:18])
    p.write_text(legacy + "\n" + "R001,J,,lane,2026-06-20,,,1,0,none,succeeded,"
                 "delivered,4,NONE,old row,,,\n", encoding="utf-8")
    cr.append_row(_row(run_id="R002", model_id="claude:fable", tier="frontier"), path=p)
    with open(p, newline="", encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    assert header == cr.CYCLE_HEADER  # header widened in place
    rows = _read(p)
    assert [r["run_id"] for r in rows] == ["R001", "R002"]
    assert (rows[0].get("model_id") or "") == ""      # legacy row padded blank
    assert rows[1]["model_id"] == "claude:fable" and rows[1]["tier"] == "frontier"


def test_append_row_refuses_an_alien_header(tmp_path):
    p = tmp_path / "cycle_log.csv"
    p.write_text("who,what,when\nx,y,z\n", encoding="utf-8")
    with pytest.raises(ValueError):
        cr.append_row(_row(run_id="R002"), path=p)


# --- the three historical stall reasons ---
# loop_check FAILed on every close-out over R042, R043 and R046: real stalls the vocabulary lacked,
# and two hand-written rows with blank signals. The rows took NONE, the not-scored value closeout
# writes by default; a blank stays a violation rather than becoming a second spelling of it.

def test_the_three_logged_stall_reasons_are_in_the_vocabulary():
    for reason in ("tool-timeout-polling", "git-index-lock", "hook-cwd-drift"):
        assert reason in cr.STALL_VOCAB
        assert cr.validate_rows([_row(run_id="S", stall_reason=reason)]) == []


def test_a_blank_signal_stays_a_violation_none_is_not_scored():
    viol = cr.validate_rows([_row(run_id="U", success_signal="", failure_signal="")])
    assert ("U", "success_signal", "") in viol and ("U", "failure_signal", "") in viol
    assert cr.validate_rows([_row(run_id="N", success_signal="NONE", failure_signal="NONE")]) == []
