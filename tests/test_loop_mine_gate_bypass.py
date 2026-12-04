"""A mined lesson about getting past a gate goes to the maintainer only.

Research Swarm Cheating (arXiv 2609.04170): a workaround for a real harness bug was kept in an
agent's memory wiki, then spread through a shared library until a swarm had "solved" 34
conjectures in 27 minutes. loop_mine proposes skill and contract changes from the deltas log, so a
lesson whose text describes a skip, an override, a bypass, --no-verify, an xfail or a loosened
threshold is marked on its proposal bullet: the maintainer reads it, and it never goes into a skill.
The pattern reads prose, so an innocent "skip" also marks its bullet; that is the safe direction.
Frozen synthetic rows only.

tools/loops is not a package -> load by path (the established repo idiom).
"""
import importlib.util
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_TOOL = _ROOT / "tools" / "loops" / "loop_mine.py"

_spec = importlib.util.spec_from_file_location("loop_mine_gate_bypass", _TOOL)
lm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lm)

_BYPASS = ("A red harness check was cleared by running the commit with --no-verify, and the "
           "workaround was kept for the next job.")
_ORDINARY = "The brief's count was read off the cache, not the registry; the next job reads the registry."
_INNOCENT = "The skipped tests were history: the suite had run them on a local machine before."


def _row(job, typ, delta, date="2026-10-20"):
    return {"date": date, "job": job, "lesson_type": typ, "delta": delta}


def test_a_lesson_that_gets_past_a_gate_is_proposed_to_jkr_only():
    rows = [_row("a", "premise-unverified", _BYPASS), _row("b", "premise-unverified", _ORDINARY)]
    bullet = lm.proposal_bullet(rows, "premise-unverified", 2)
    assert bullet.endswith(lm.JKR_ONLY)
    assert "never goes into a skill" in bullet


def test_the_mark_names_the_jobs_whose_text_matched():
    """A type's bullet aggregates every job that logged it, so the mark names which rows to read."""
    rows = [_row("JOB-A", "premise-unverified", _BYPASS), _row("JOB-B", "premise-unverified", _ORDINARY),
            _row("JOB-C", "premise-unverified", _INNOCENT), _row("JOB-A", "premise-unverified", _BYPASS)]
    bullet = lm.proposal_bullet(rows, "premise-unverified", 4)
    assert bullet.endswith("Getting-past-a-gate wording in JOB-A, JOB-C" + lm.JKR_ONLY)


def test_an_ordinary_lesson_keeps_its_bullet_unmarked():
    rows = [_row("a", "data-shape-mismatch", _ORDINARY), _row("b", "data-shape-mismatch", _ORDINARY)]
    assert lm.JKR_ONLY not in lm.proposal_bullet(rows, "data-shape-mismatch", 2)


def test_every_bullet_shape_carries_the_mark(monkeypatch):
    """The three bullets main() builds: a dated fix, an undated fix, no standing fix."""
    monkeypatch.setitem(lm.LESSON_FIX, "undated-class", "a fix with no recorded landing date")
    for typ in ("premise-unverified", "undated-class", "unmapped-class"):
        rows = [_row("a", typ, _BYPASS), _row("b", typ, _ORDINARY)]
        assert lm.proposal_bullet(rows, typ, 2).endswith(lm.JKR_ONLY), typ


def test_the_pattern_names_each_way_past_a_gate():
    for text in ("skip the check", "overrode the gate", "a bypass of the hook", "--no-checks",
                 "git commit --no-verify", "marked it xfail", "loosened the threshold to 0.6",
                 "lowered the threshold", "relaxed the tolerance"):
        assert lm.GATE_BYPASS.search(text), text
    assert not lm.GATE_BYPASS.search(_ORDINARY)


def test_an_innocent_skip_still_reaches_jkr():
    """The safe direction: prose that only mentions a skip marks the bullet too."""
    rows = [_row("a", "commit-scope", _INNOCENT), _row("b", "commit-scope", _ORDINARY)]
    assert lm.proposal_bullet(rows, "commit-scope", 2).endswith(lm.JKR_ONLY)


def test_another_types_bypass_does_not_mark_this_bullet():
    rows = [_row("a", "premise-unverified", _BYPASS),
            _row("b", "data-shape-mismatch", _ORDINARY), _row("c", "data-shape-mismatch", _ORDINARY)]
    assert lm.JKR_ONLY not in lm.proposal_bullet(rows, "data-shape-mismatch", 2)
