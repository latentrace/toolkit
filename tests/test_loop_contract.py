"""Canaries for the Loop Contract helper (Hermes super-hermes / drawio / execplan-inspired
build, 2026-06-28). Pure functions only. The bounded-run loop itself is a skill template
(lt-terminal-jobs); this helper renders the agent-drafted goal-spec and runs the
locked Loop-Honesty Part-B score with its soft override-gate.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "loops"))

import loop_contract as lc  # noqa


def test_brief_signals_are_the_loop_honesty_part_b_three():
    assert lc.BRIEF_SIGNALS == (
        "setup_specificity", "verification_targeting", "preempts_correction",
    )


def _all(level):
    return {s: level for s in lc.BRIEF_SIGNALS}


def test_held_for_sharpening_soft_gate():
    assert lc.held_for_sharpening(_all("pass")) is False
    weak = {**_all("pass"), "verification_targeting": "weak"}
    assert lc.held_for_sharpening(weak) is True
    failing = {**_all("pass"), "preempts_correction": "fail"}
    assert lc.held_for_sharpening(failing) is True
    # the soft gate: an explicit override-with-reason releases the hold
    assert lc.held_for_sharpening(weak, override=True) is False


def test_held_for_sharpening_rejects_bad_level():
    with pytest.raises(ValueError):
        lc.held_for_sharpening({**_all("pass"), "setup_specificity": "great"})
    with pytest.raises(ValueError):
        lc.held_for_sharpening({"setup_specificity": "pass"})  # missing signals


def test_round_cap_defaults():
    assert lc.round_cap("evidence") == 5        # pure assembly -> the drawio max-5
    assert lc.round_cap("canon-adjacent") == 3  # near a write -> the 2-3 retry instinct
    assert lc.round_cap("anything-else") == 3   # conservative default


def test_render_contract_carries_every_field_and_the_budget():
    block = lc.render_contract(
        goal="stage Cayman evidence",
        exit_criteria="refuter clear; 0 canon",
        expected_delta="0 canon -- stage and stop",
        invariants="all-Quillmere distinct; parent/sub",
        stop_line="any adjudication or canon write",
        kind="evidence",
    )
    for label in ("GOAL", "EXIT CRITERIA", "EXPECTED-DELTA", "INVARIANTS", "STOP-LINE", "BUDGET"):
        assert label in block
    assert "stage Cayman evidence" in block
    assert "BUDGET:         5 rounds (evidence)\n" in block    # the evidence round cap, and nothing after it


# --- D3 (P1): the cycle_log instrumentation bridge ---------------------------

def test_brief_quality_cell_encodes_the_part_b_triad():
    # lossless triad in BRIEF_SIGNALS order; a '+' suffix marks an override-with-reason
    assert lc.brief_quality_cell(_all("pass")) == "p/p/p"
    assert lc.brief_quality_cell({**_all("pass"), "verification_targeting": "weak"}) == "p/w/p"
    assert lc.brief_quality_cell(_all("fail"), override=True) == "f/f/f+"
    # fail-closed: a bad/missing level raises (same contract as held_for_sharpening)
    with pytest.raises(ValueError):
        lc.brief_quality_cell({**_all("pass"), "setup_specificity": "great"})
    with pytest.raises(ValueError):
        lc.brief_quality_cell({"setup_specificity": "pass"})


def test_cycle_fields_carries_score_rounds_tokens():
    f = lc.cycle_fields({**_all("pass"), "preempts_correction": "weak"}, rounds=3, tokens=18000)
    assert f["brief_quality"] == "p/p/w"
    assert f["rounds"] == "3"
    assert f["tokens"] == "18000"


def test_the_rendered_contract_has_no_token_ceiling_and_the_parameter_is_gone():
    # the 200_000 ceiling was advisory, enforced nowhere, and fired
    # in no run; BUDGET carries the round cap only.
    block = lc.render_contract(goal="g", exit_criteria="e", expected_delta="d",
                               invariants="i", stop_line="s", kind="canon-adjacent")
    budget = [ln for ln in block.splitlines() if ln.startswith("BUDGET")]
    assert budget == ["BUDGET:         3 rounds (canon-adjacent)"]
    assert "token" not in block.lower() and "200000" not in block and "ceiling" not in block.lower()
    with pytest.raises(TypeError):
        lc.render_contract(goal="g", exit_criteria="e", expected_delta="d",
                           invariants="i", stop_line="s", token_ceiling=200_000)
    with pytest.raises(TypeError):
        lc.render_contract(goal="g", exit_criteria="e", expected_delta="d",
                           invariants="i", stop_line="s", token_ceiling=None)


def test_the_script_example_renders_a_budget_of_the_round_cap_only():
    import subprocess
    r = subprocess.run([sys.executable, str(Path(lc.__file__))], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "BUDGET:         5 rounds (evidence)\n" in r.stdout and "token" not in r.stdout.lower()
