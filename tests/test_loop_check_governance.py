"""The governance-vs-output ratio. Pure-function
tests on frozen subject lists -- no git, no live logs. A later change took the
ratio's WARN out of orient, where it prompted no action.
The classifier stays importable from loop_check, and cycle_report prints the ratio by calendar month;
these pin the classification, the month arithmetic, and that no WARN wording is left behind."""
import inspect
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "loops"))
import cycle_report  # noqa
import loop_check  # noqa

GOV = [
    "ALPHA-ONE: complete the cost instrument, eval record + OCR watchlist",
    "BRAVO-TWO: mutation-proven gate canaries + terminal-jobs sweep",
    "CHARLIE-THREE: ADR near-miss pre-annotation advisory lane",
    "Session 07-18: chat-approval store-verification rule wired",
    "DELTA-FOUR step 3: terminal-jobs skill split",
]
OUT = [
    "ECHO-FIVE: irrigation-lane ingest, 41 nodes minted lead-tier",
    "FOXTROT-SIX: enrichment pass over a docket",
    "GOLF-SEVEN: opinions hydrate to documents_v2",
    "Cayman recon: 9 edges retiered lead->corroborated",
]


def test_classify_governance_and_output():
    assert all(loop_check.classify_subject(s) == "governance" for s in GOV)
    assert all(loop_check.classify_subject(s) == "output" for s in OUT)


def test_output_markers_win_ties():
    # graph work that also names its process is graph work paid for
    assert loop_check.classify_subject(
        "GLEIF hydrate: kickoff gate + 200 edges staged") == "output"


def test_unknown_subjects_classify_unknown():
    assert loop_check.classify_subject("misc housekeeping x") == "unknown"
    assert loop_check.classify_subject("Merge branch 'main' of origin") == "unknown"


def test_the_classifier_is_one_function_shared_by_loop_check_and_the_cycle_report():
    assert loop_check.classify_subject is cycle_report.classify_subject
    assert loop_check.classify_subject(GOV[0]) == cycle_report.classify_subject(GOV[0])


# --- the ratio leaves orient --------------------------------------------------

def test_loop_check_prints_no_governance_ratio_and_carries_no_warn_text():
    for gone in ("governance_line", "GOV_WARN_RATIO", "GOV_MIN_CLASSIFIED"):
        assert not hasattr(loop_check, gone), gone
    main_src = inspect.getsource(loop_check.main)
    assert "governance" not in main_src.lower() and "classify_subject" not in main_src
    assert "WARN" not in Path(loop_check.__file__).read_text(encoding="utf-8")


def test_cycle_report_carries_no_warn_wording_for_the_ratio():
    src = Path(cycle_report.__file__).read_text(encoding="utf-8")
    assert not hasattr(cycle_report, "GOV_WARN_RATIO")
    assert "WARN" not in src and "outrunning" not in src


TODAY = date(2026, 10, 5)


def _commit(day, subject):
    return (day, subject)


def test_governance_months_counts_the_last_three_calendar_months():
    commits = (
        [_commit("2026-10-04", s) for s in GOV[:2]] + [_commit("2026-10-05", OUT[0])]
        + [_commit("2026-09-30", s) for s in GOV] + [_commit("2026-09-01", s) for s in OUT[:2]]
        + [_commit("2026-08-31", "misc housekeeping x"), _commit("2026-08-01", OUT[1])]
        + [_commit("2026-07-31", s) for s in GOV]                      # four months back: outside the window
    )
    rows = cycle_report.governance_months(commits, today=TODAY)
    assert [r["month"] for r in rows] == ["2026-08", "2026-09", "2026-10"]
    aug, sep, octo = rows
    assert (aug["governance"], aug["output"], aug["unclassified"]) == (0, 1, 1)
    assert (sep["governance"], sep["output"], sep["unclassified"]) == (5, 2, 0)
    assert (octo["governance"], octo["output"], octo["unclassified"]) == (2, 1, 0)
    assert aug["ratio"] == 0.0
    assert abs(sep["ratio"] - 5 / 7) < 1e-9
    assert abs(octo["ratio"] - 2 / 3) < 1e-9


def test_governance_months_shows_a_month_with_nothing_classified_and_no_ratio():
    rows = cycle_report.governance_months([_commit("2026-10-02", "misc housekeeping x")], today=TODAY)
    assert [r["month"] for r in rows] == ["2026-08", "2026-09", "2026-10"]
    assert rows[0]["ratio"] is None and rows[1]["ratio"] is None and rows[2]["ratio"] is None
    assert rows[2]["unclassified"] == 1


def test_governance_months_reads_dates_and_skips_the_unreadable_ones():
    rows = cycle_report.governance_months(
        [(date(2026, 10, 1), GOV[0]), ("not a date", GOV[1]), (None, GOV[2]), ("2026-10-03", OUT[0])],
        today=TODAY)
    assert (rows[2]["governance"], rows[2]["output"]) == (1, 1)


def test_governance_months_rolls_over_a_year_boundary():
    rows = cycle_report.governance_months([_commit("2025-12-20", GOV[0]), _commit("2026-01-05", OUT[0])],
                                          today=date(2026, 1, 15))
    assert [r["month"] for r in rows] == ["2025-11", "2025-12", "2026-01"]
    assert (rows[1]["governance"], rows[2]["output"]) == (1, 1)


def test_the_governance_block_prints_counts_and_a_ratio_with_no_warn_wording(capsys):
    rows = cycle_report.governance_months(
        [_commit("2026-09-30", s) for s in GOV] + [_commit("2026-09-01", s) for s in OUT[:2]]
        + [_commit("2026-10-02", "misc housekeeping x")], today=TODAY)
    cycle_report.print_governance_block(rows)
    out = capsys.readouterr().out
    assert "2026-09" in out and "5 governance / 2 output" in out and "71%" in out
    assert "no classified commits" in out                               # 2026-08 and 2026-10
    assert "WARN" not in out and "warn" not in out.lower()
    assert out.isascii()


def test_the_governance_block_fails_soft_when_git_is_unavailable(monkeypatch, capsys):
    def no_git(*a, **k):
        raise FileNotFoundError("git")
    monkeypatch.setattr(cycle_report, "recent_commits", no_git)
    cycle_report.governance_block(today=TODAY)
    out = capsys.readouterr().out
    assert "unavailable" in out and "FileNotFoundError" in out


def test_the_governance_block_reads_the_commits_it_is_given(monkeypatch, capsys):
    seen = {}

    def fake(since, root=None):
        seen["since"] = since
        return [("2026-10-04", GOV[0]), ("2026-10-04", OUT[0])]
    monkeypatch.setattr(cycle_report, "recent_commits", fake)
    cycle_report.governance_block(today=TODAY)
    assert seen["since"] == "2026-07-31"                                # a day before the window opens
    assert "2026-10: 1 governance / 1 output" in capsys.readouterr().out


def test_the_report_main_prints_the_governance_block():
    assert "governance_block" in inspect.getsource(cycle_report.main)


FOUNDER_OUT = [
    "one-pager judged and aligned; follow-up note drafted and sent",
    "Funder pitch cuts folded; partner outreach lessons loop",
    "L3 masthead mark evolution: broken-ring dial regenerated",
]


def test_founder_track_deliverables_classify_output():
    # The ratified strategy makes founder deliverables the priority output lane
    # and they classify as output.
    assert all(loop_check.classify_subject(s) == "output" for s in FOUNDER_OUT)


def test_governance_subjects_still_classify_governance_after_recalibration():
    assert all(loop_check.classify_subject(s) == "governance" for s in GOV)


# --- irrigation payoff line ---

def test_irrigation_line_counts_above_lead_edges_on_tagged_nodes():
    tagged = ["O1", "O2"]
    edges = [
        {"source": "O1", "target": "O9", "tier": "corroborated"},   # hit
        {"source": "O9", "target": "O2", "tier": "tentative"},      # hit
        {"source": "O1", "target": "O9", "tier": "lead"},           # lead: not a tie-in
        {"source": "O8", "target": "O9", "tier": "ground_truth"},   # untagged: no hit
    ]
    line = loop_check.irrigation_line(tagged, edges)
    assert "2 above-lead core edge(s)" in line and "(2 tagged)" in line


def test_irrigation_line_zero_is_reported_not_hidden():
    line = loop_check.irrigation_line(["O1"], [{"source": "O1", "target": "O2",
                                                "tier": "lead"}])
    assert line.startswith("irrigation payoff: 0 ")
    assert "surfaces the lane" in line
