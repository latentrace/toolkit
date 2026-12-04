"""Canaries for orient's compact default: every line that asks for
action survives the fold (a FAIL whole, WARNs up to the cap, an unfinished job whole, every open loop
as a line, every rising lesson class), and what is folded away is counted and pointed at. Inline text
only, never the live registry or Open_Loops."""
import importlib.util
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("orient", _ROOT / "orient.py")
orient = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(orient)

OPS = "\n".join([
    "ops_check 2026-10-28",
    "-- Canonical CSV presence ----------------------------",
    "  OK    data/nodes_v2.csv present",
    "-- Git hygiene -----------------------------------------",
    "  FAIL  data/edges_v2.csv modified outside the gate: " + "x" * 300,
    "  WARN  one",
    "-- Handback discipline ---------------------------------",
    "  WARN  a", "  WARN  b", "  WARN  c", "  WARN  d " + "y" * 400, "  WARN  e",
    "-- Root hygiene ----------------------------------------",
    "  OK    clean",
    "",
    "========================================================",
    "  1 FAIL, 6 WARN: resolve before session end.",
])


def test_a_fail_line_survives_whole_and_passing_sections_fold_to_a_count():
    out = orient.compact_checker(OPS)
    assert "x" * 300 in out                                  # never clipped
    assert "-- Git hygiene" in out and "  WARN  one" in out
    assert "Canonical CSV presence" not in out and "Root hygiene" not in out
    assert "2 section(s) OK, not shown" in out
    assert out.rstrip().endswith("1 FAIL, 6 WARN: resolve before session end.")
    assert out.startswith("ops_check 2026-10-28")


def test_warns_are_capped_per_section_and_clipped():
    out = orient.compact_checker(OPS, per_section=3)
    assert "  WARN  a" in out and "  WARN  c" in out
    assert "  WARN  d" not in out and "  WARN  e" not in out
    assert "(+2 more WARN in this section; orient.py --full)" in out
    assert all(len(line) <= orient.LINE_WIDTH or "FAIL" in line for line in out.splitlines())


RUNNING = "\n\n---\n\n".join([
    "<!-- work/" "running/A.md -->\n| field | value |\n|---|---|\n| job | A |\n| status | DONE -- landed |",
    "<!-- work/" "running/B.md -->\n| field | value |\n|---|---|\n| job | B |\n| status | RUNNING |",
    "<!-- work/" "running/C.md -->\n| field | value |\n|---|---|\n| job | C |\n| status | BLOCKED -- key |",
    "a note with no status row",
])


def test_finished_jobs_fold_to_a_count_and_every_other_record_prints_whole():
    out = orient.compact_running(RUNNING)
    assert "| job | A |" not in out
    assert "| status | RUNNING |" in out and "| status | BLOCKED -- key |" in out
    assert "a note with no status row" in out
    assert "1 finished job record(s) not shown" in out


LOOPS = "\n".join([
    "# Open Loops register", "", "intro", "", "## Open", "",
    "| Loop | Stage | Owner | Next step |",
    "|---|---|---|---|",
    "| ALPHA: a long loop name, `docs/x.md` | action (2026-10-01: built) | the maintainer | OPEN: decide " + "z" * 500 + " |",
    "| BETA: second | rec (2026-10-02) | terminal | run it |",
    "| GAMMA | **DEFERRED by decision (the maintainer)** | the maintainer | none |",
    "", "## Ruled out", "", "- a killed lead", "", "## Closed", "", "- CLOSED-ONE: OUTCOME", "",
])


def test_every_open_loop_is_one_line_and_the_history_sections_stay_in_the_file():
    out = orient.compact_loops(LOOPS)
    lines = out.splitlines()
    assert lines[0].startswith("  3 open loop(s) (action 1, deferred 1, rec 1)")
    assert "  - ALPHA | action | the maintainer" in lines
    assert "  - BETA | rec | terminal" in lines
    assert "  - GAMMA | deferred | the maintainer" in lines
    assert "z" * 50 not in out                               # the next step stays in the file
    assert "killed lead" not in out and "CLOSED-ONE" not in out


def test_a_register_with_no_open_section_says_so():
    assert "no '## Open' section" in orient.compact_loops("# Open Loops register\n\nnothing")


MINE = "\n".join([
    "# loop_mine proposals (PROPOSE-only; human-gated)", "",
    "- **Lesson `gate-blind-spot`: rising** -- share " + "r" * 400,
    "- **Lesson `commit-scope`: falling** -- share of logging jobs",
    "- **Lesson `count-not-content`: flat** -- share",
    "- **Reversal `4` <-> `5`** (2 one way)",
    "-> /repo/work/loop_mine/proposals.md",
])


def test_loop_mine_keeps_the_rising_classes_and_the_pointer_to_the_whole_report():
    out = orient.compact_loopmine(MINE)
    assert "gate-blind-spot" in out and "commit-scope" not in out and "Reversal" not in out
    assert "1 rising lesson class(es) below; 3 other proposal line(s) not shown" in out
    assert out.rstrip().endswith("-> /repo/work/loop_mine/proposals.md")
    assert all(len(line) <= orient.LINE_WIDTH for line in out.splitlines())
