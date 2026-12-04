"""Canaries for ops_check.terms_ledger_drift: each kind of
terms-ledger drift becomes one WARN line, and a clean ledger yields none. Pure function, inline
inputs; no live data."""
import ops_check as oc


def test_a_clean_ledger_yields_no_problems():
    assert oc.terms_ledger_drift([], [], [], []) == []


def test_each_drift_kind_is_one_line():
    problems = oc.terms_ledger_drift(
        ["line 2 (LEGAL-21): handoff 'maybe' not in [...]"],
        ["LEGAL-22 https://researchnm.tylerhost.net/terms.pdf"],
        ["LEGAL-19 https://courts.delaware.gov/terms.aspx last read 2026-01-01 (273 days)"],
        ["LEGAL-23"])
    assert len(problems) == 4
    assert problems[0].startswith("rule: ")
    assert "court-access card" in problems[1]
    assert "stale" in problems[2]
    assert "LEGAL-23 names a court-access card" in problems[3]


def test_the_checks_are_registered():
    names = [n for n, _ in oc.CHECKS]
    assert "terms_ledger" in names and "paste_prompts" in names
