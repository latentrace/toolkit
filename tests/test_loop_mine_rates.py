"""Canaries for loop_mine's rate-based fix-binding verdict (LESSON-RATES, 2026-09-30).

Raw recurrence counts before and after a fix's landing date mislead: the windows differ in
length and in logging volume, and a count does not say which lessons already have a code
gate. These tests pin the verdict: per-epoch job rates split on every dated fix, no verdict
from a thin window, and a registry of code gates checked against the files that hold
them. Frozen synthetic rows only.

tools/loops is not a package -> load by path (the established repo idiom).
"""
import importlib.util
import pathlib
import re

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_TOOL = _ROOT / "tools" / "loops" / "loop_mine.py"
_SKILL = _ROOT / "skills" / "lt-terminal-jobs" / "SKILL.md"

_spec = importlib.util.spec_from_file_location("loop_mine_rates", _TOOL)
lm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lm)


def _row(date, job, typ="other"):
    return {"date": date, "job": job, "lesson_type": typ}


def _jobs(date, n, hits, typ, prefix):
    """n jobs logging on one date, the first `hits` of them recording `typ`."""
    return [_row(date, f"{prefix}{i}", typ if i < hits else "other") for i in range(n)]


# --- epoch_rates -------------------------------------------------------------

def test_epoch_rates_split_on_every_fix_date_and_count_distinct_jobs():
    rows = (_jobs("2026-06-10", 4, 2, "premise-unverified", "a")
            + [_row("2026-06-10", "a0", "premise-unverified")]      # same job twice
            + _jobs("2026-07-10", 5, 1, "premise-unverified", "b")
            + _jobs("2026-08-10", 3, 0, "premise-unverified", "c"))
    eps = lm.epoch_rates(rows, "premise-unverified", ["2026-07-01", "2026-08-01"])
    assert [(e["from"], e["to"]) for e in eps] == [
        ("", "2026-07-01"), ("2026-07-01", "2026-08-01"), ("2026-08-01", "")]
    assert [(e["jobs"], e["hits"], e["rows"]) for e in eps] == [(4, 2, 3), (5, 1, 1), (3, 0, 0)]


def test_a_row_on_the_fix_date_is_before_it_and_a_blank_date_is_historic():
    rows = [_row("2026-07-01", "j1", "count-not-content"), _row("", "j2", "count-not-content"),
            _row("2026-07-02", "j3", "count-not-content")]
    eps = lm.epoch_rates(rows, "count-not-content", ["2026-07-01"])
    assert (eps[0]["jobs"], eps[0]["hits"]) == (2, 2)
    assert (eps[1]["jobs"], eps[1]["hits"]) == (1, 1)


# --- binding_verdict ---------------------------------------------------------

def test_a_thin_baseline_is_unmeasured_not_a_not_binding_verdict():
    # the count-not-content shape the old miner reported as "x33 after (x2 before)":
    # one day and six jobs before the prose fix, 191 jobs after it
    rows = (_jobs("2026-06-18", 6, 2, "count-not-content", "a")
            + _jobs("2026-08-01", 191, 29, "count-not-content", "b"))
    eps = lm.epoch_rates(rows, "count-not-content", ["2026-06-18"])
    verdict, base, last = lm.binding_verdict(eps)
    assert verdict == "unmeasured"
    assert base is None


def test_raw_growth_with_a_flat_rate_is_flat():
    # 29 of 76 jobs before, 61 rows from 50 of 121 jobs after: more rows, same share
    rows = (_jobs("2026-06-20", 76, 29, "premise-unverified", "a")
            + _jobs("2026-08-20", 121, 50, "premise-unverified", "b"))
    eps = lm.epoch_rates(rows, "premise-unverified", ["2026-07-01"])
    assert lm.binding_verdict(eps)[0] == "flat"


def test_verdict_reads_falling_and_rising_against_the_earliest_measurable_epoch():
    falling = (_jobs("2026-06-20", 40, 20, "commit-scope", "a")
               + _jobs("2026-08-20", 40, 4, "commit-scope", "b"))
    rising = (_jobs("2026-06-20", 40, 4, "commit-scope", "a")
              + _jobs("2026-08-20", 40, 20, "commit-scope", "b"))
    for rows, want in ((falling, "falling"), (rising, "rising")):
        eps = lm.epoch_rates(rows, "commit-scope", ["2026-07-01"])
        assert lm.binding_verdict(eps)[0] == want


def test_a_thin_newest_epoch_is_skipped_for_the_last_measurable_one():
    rows = (_jobs("2026-06-20", 40, 20, "count-not-content", "a")
            + _jobs("2026-08-20", 40, 4, "count-not-content", "b")
            + _jobs("2026-09-29", 3, 3, "count-not-content", "c"))   # 3 jobs: too thin
    eps = lm.epoch_rates(rows, "count-not-content", ["2026-07-01", "2026-09-28"])
    verdict, base, last = lm.binding_verdict(eps)
    assert verdict == "falling"
    assert (last["from"], last["to"]) == ("2026-07-01", "2026-09-28")


def test_no_measurable_epoch_after_a_fix_is_unmeasured():
    rows = _jobs("2026-06-20", 40, 20, "count-not-content", "a") + _jobs("2026-08-20", 5, 5,
                                                                         "count-not-content", "b")
    eps = lm.epoch_rates(rows, "count-not-content", ["2026-07-01"])
    assert lm.binding_verdict(eps)[0] == "unmeasured"


# --- the proposal line -------------------------------------------------------

def test_a_lesson_with_a_code_gate_is_never_told_to_escalate_to_one():
    rows = (_jobs("2026-06-20", 40, 4, "count-not-content", "a")
            + _jobs("2026-08-20", 40, 20, "count-not-content", "b"))
    line = lm.lesson_line(rows, "count-not-content")
    assert "failure-first pair" in line          # the gate is named
    assert "escalate" not in line.lower()
    assert "20 of 40" in line and "4 of 40" in line


def test_an_unaudited_lesson_that_is_not_falling_checks_the_map_before_a_gate():
    rows = (_jobs("2026-06-20", 40, 4, "connector-hazard", "a")
            + _jobs("2026-08-20", 40, 20, "connector-hazard", "b"))
    line = lm.lesson_line(rows, "connector-hazard")
    assert "rising" in line
    # the registry lists audited gates only, so the line never claims none exists
    assert "no code gate" not in line
    assert "not audited" in line and "the hard rules" in line


def test_a_single_recurrence_is_not_told_to_build_anything():
    rows = (_jobs("2026-06-20", 40, 1, "handback-bundled", "a")
            + _jobs("2026-08-20", 40, 1, "handback-bundled", "b"))
    line = lm.lesson_line(rows, "handback-bundled")
    assert "nothing to act on" in line
    assert "code gate" not in line.split("). ")[-1]


# --- the gate registry is checked against the files that hold it --------------

def test_every_gate_names_a_symbol_present_in_its_file():
    assert lm.LESSON_GATES, "the registry is empty"
    for lesson, gates in lm.LESSON_GATES.items():
        assert lesson in lm.LESSON_FIX
        for g in gates:
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", g["date"])
            path = _ROOT / g["file"]
            assert path.is_file(), f"{lesson}: {g['file']} is missing"
            assert g["symbol"] in path.read_text(encoding="utf-8"), (
                f"{lesson}: {g['symbol']!r} not in {g['file']}")


def test_compensation_pointers_name_a_tag_the_skill_carries():
    skill = _SKILL.read_text(encoding="utf-8")
    tagged = {k: v for k, v in lm.LESSON_FIX.items() if "[compensation:" in v}
    assert {"premise-unverified", "count-not-content"} <= set(tagged)
    for key, fix in tagged.items():
        tag = re.search(r"\[compensation:([a-z-]+)\]", fix).group(1)
        assert tag == key
        assert f"[compensation:{key}]" in skill
