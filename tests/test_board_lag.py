"""Tests for the board-drift closers: the card parser +
board-touch check in tools/loops/board_lag.py (prevention, consumed by closeout.py).
The lag detector orient surfaced as a PROPOSE-only advisory is retired.

Rationale: a close-out that lands work without touching docs/tasks.md leaves a card
open after its work is done. These checks hold the board-update obligation in code. Loaded by path (tools/loops is not a package)."""
import importlib.util
import pathlib

_BL = pathlib.Path(__file__).resolve().parents[1] / "tools" / "loops" / "board_lag.py"
_spec = importlib.util.spec_from_file_location("board_lag", _BL)
bl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bl)

_CO = pathlib.Path(__file__).resolve().parents[1] / "tools" / "closeout.py"
_spec2 = importlib.util.spec_from_file_location("closeout", _CO)
co = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(co)


FIXTURE = """# Task List: fixture board

Preamble prose that mentions `tools/should_not_count.py` outside any card.

## Section one

- [ ] **Fix the widget projector**
  - WHY: `wt/ftm_export/model_spec.py` mis-projects; found 2026-06-21.
  - NEXT: edit `wt/ftm_export/model_spec.py`, regen via `tests/fixtures/ftm_demo/_build.py`.
  - LINKS: docs/claude-code/SAMPLE-EVAL_2026-06-21.md is bare (not backticked).
  - STATE: Backlog since 2026-07-02. Glob anchors like `data/*.csv` and slash-less
    names like `ops_check.py` are ignored per the anchor contract.

- [ ] **Ship the monitor harness**
  - WHY: three monitors share one shape (2026-07-02).
  - LINKS: `inputs/live_feed/snapshot.json` ; `tools/loops/`
  - STATE: Backlog.

- [ ] **A card with no anchors at all**
  - WHY: pure decision card, the maintainer-blocked (2026-06-30).
  - STATE: BLOCKED.
"""


# ---- parse_cards -------------------------------------------------------------

def test_parse_cards_titles_and_count():
    cards = bl.parse_cards(FIXTURE)
    assert [c["title"] for c in cards] == [
        "Fix the widget projector", "Ship the monitor harness",
        "A card with no anchors at all"]


def test_parse_cards_anchors_backticked_paths_only():
    cards = {c["title"]: c for c in bl.parse_cards(FIXTURE)}
    # backticked, contains "/", no glob chars — the enforcement-map anchor contract
    assert cards["Fix the widget projector"]["anchors"] == [
        "tests/fixtures/ftm_demo/_build.py", "wt/ftm_export/model_spec.py"]
    # bare (unbackticked) paths, globs, and slash-less names never count
    flat = [a for c in bl.parse_cards(FIXTURE) for a in c["anchors"]]
    assert "docs/claude-code/SAMPLE-EVAL_2026-06-21.md" not in flat
    assert "data/*.csv" not in flat
    assert "ops_check.py" not in flat
    # preamble prose outside any card never counts
    assert "tools/should_not_count.py" not in flat


# ---- board-touch (prevention; closeout.py consumes) ---------------------------

def test_scope_hit_exact_and_directory_prefix():
    cards = bl.parse_cards(FIXTURE)
    # exact file anchor
    hits = bl.board_touch_violations(["wt/ftm_export/model_spec.py"], cards)
    assert [t for t, _ in hits] == ["Fix the widget projector"]
    # scope path UNDER a directory anchor (`tools/loops/`)
    hits = bl.board_touch_violations(["tools/loops/loop_mine.py"], cards)
    assert [t for t, _ in hits] == ["Ship the monitor harness"]


def test_scope_miss_and_windows_separators():
    cards = bl.parse_cards(FIXTURE)
    assert bl.board_touch_violations(["docs/leads.md"], cards) == []
    # backslash scope paths normalize before matching
    hits = bl.board_touch_violations(["wt\\ftm_export\\model_spec.py"], cards)
    assert [t for t, _ in hits] == ["Fix the widget projector"]


def test_tasks_md_in_scope_clears_the_violation():
    cards = bl.parse_cards(FIXTURE)
    assert bl.board_touch_violations(
        ["wt/ftm_export/model_spec.py", "docs/tasks.md"], cards) == []


def test_prefix_is_path_aware_not_string_prefix():
    # `wt/ftm_export/model_spec.py2` must NOT match the model_spec.py anchor,
    # and `wt/ftm` must not match `wt/ftm_export/...` (component boundary).
    cards = bl.parse_cards(FIXTURE)
    assert bl.board_touch_violations(["wt/ftm_export/model_spec.py2"], cards) == []


def test_closeout_exposes_the_check():
    # closeout.py loads board_lag and re-exports the violation check it gates on.
    assert co.board_touch_violations(["docs/leads.md"]) == []


# ---- the orient advisory is retired --------------

def test_the_lag_detector_orient_ran_is_gone_and_the_prevention_half_stays():
    # tasks.md is archived as a work queue, so orient stopped running the "possibly landed"
    # advisory; the parser and the board-touch check closeout.py gates on are untouched.
    for name in ("lag_report", "git_commit_date", "main"):
        assert not hasattr(bl, name), name
    assert callable(bl.parse_cards) and callable(bl.board_touch_violations)
    assert "newest_date" not in bl.parse_cards(FIXTURE)[0]
