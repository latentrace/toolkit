"""Canaries for the PROPOSE-only skill-library loops (Hermes-inspired build,
2026-06-28). Pure functions only -- no work/ writes, no git, no live skills/ read
(no live data: fixtures in, verdicts out). Mirrors the loop_mine/cycle_report
test discipline.

skill_mine  -- mint a DRAFT skill from a recurring capability with no covering skill.
skill_defrag -- flag overlap / staleness / bloat in the skill library.
"""
from datetime import date

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "loops"))

import skill_mine  # noqa
import skill_defrag  # noqa


# --- skill_mine -------------------------------------------------------------

SKILLS_META = [
    {"name": "lt-entity-resolution",
     "description": "merge same/distinct adjudication for canonical nodes"},
    {"name": "lt-companies-house-fetch",
     "description": "fetch filings from Companies House"},
]


def test_parse_skill_meta_reads_front_matter():
    text = ('---\n'
            'name: lt-terminal-jobs\n'
            'description: "Use when teeing up a job. Triggered by: tee up a job."\n'
            '---\n\n# body\n')
    meta = skill_mine.parse_skill_meta(text)
    assert meta["name"] == "lt-terminal-jobs"
    assert meta["description"].startswith("Use when teeing up")


def test_covered_is_substring_token_match():
    assert skill_mine.covered("companies-house", SKILLS_META) is True
    assert skill_mine.covered("litig-hydrate", SKILLS_META) is False


def test_mint_candidates_threshold_and_coverage():
    rows = (
        [{"capability": "companies-house"}] * 3   # covered -> not a candidate
        + [{"capability": "litig-hydrate"}] * 3   # >=3 and uncovered -> candidate
        + [{"capability": "lindqvist"}] * 2        # uncovered but <3 -> not a candidate
        + [{"capability": ""}] * 4                # untagged -> never a candidate
    )
    cands = skill_mine.mint_candidates(rows, SKILLS_META, n=3)
    keys = {c["capability"] for c in cands}
    assert keys == {"litig-hydrate"}
    assert cands[0]["count"] == 3


def test_skill_stub_is_valid_front_matter_naming_the_capability():
    cand = {"capability": "litig-hydrate", "count": 3, "reason": "x3, no covering skill"}
    stub = skill_mine.skill_stub(cand)
    meta = skill_mine.parse_skill_meta(stub)
    assert "litig-hydrate" in meta["name"]
    assert "litig-hydrate" in stub
    assert "DRAFT" in stub  # never mistaken for a finished skill


# --- skill_defrag -----------------------------------------------------------

def test_tokenize_drops_short_words_and_stopwords():
    toks = skill_defrag.tokenize("Fetch the filings from a source")
    assert "filings" in toks and "fetch" in toks and "source" in toks
    assert "the" not in toks and "a" not in toks and "from" not in toks  # stop/short


def test_jaccard_bounds():
    assert skill_defrag.jaccard(set(), set()) == 0.0
    assert skill_defrag.jaccard({"a", "b"}, {"a", "b"}) == 1.0
    assert skill_defrag.jaccard({"a", "b"}, {"b", "c"}) == 1 / 3


def test_overlap_pairs_flags_near_duplicates_only():
    meta = [
        {"name": "alpha", "description": "fetch filings registry source companies house records"},
        {"name": "beta", "description": "fetch filings registry source edgar sec records"},
        {"name": "gamma", "description": "merge same distinct entity resolution adjudication"},
    ]
    pairs = skill_defrag.overlap_pairs(meta, threshold=0.4)
    flagged = {tuple(sorted((p["a"], p["b"]))) for p in pairs}
    assert ("alpha", "beta") in flagged
    assert ("alpha", "gamma") not in flagged


def test_staleness_tier_review_then_kill_with_no_kill_on_first_sight():
    # D2 debounce: a stateless review->kill tier, so nothing is a kill candidate on
    # first sight. review at >=21d, kill only at >=42d (2x window); the youngest
    # activity on EITHER axis governs.
    today = date(2026, 6, 30)
    # recent on either axis -> keep (a just-touched skill is never killed)
    assert skill_defrag.staleness_label(date(2026, 6, 20), None, today) == "keep"
    # newly quiet (21d..41d) on both axes -> review, NOT kill on first sight
    assert skill_defrag.staleness_label(date(2026, 6, 1), date(2026, 6, 1), today) == "review"
    # long dead (>=42d on both) or never seen -> kill
    assert skill_defrag.staleness_label(date(2026, 5, 1), date(2026, 5, 1), today) == "kill"
    assert skill_defrag.staleness_label(None, None, today) == "kill"
    # youngest activity governs: recent on one axis keeps it even if the other is ancient
    assert skill_defrag.staleness_label(date(2026, 1, 1), date(2026, 6, 25), today) == "keep"


def test_bloat_label():
    assert skill_defrag.bloat_label(250, 200) == "review"
    assert skill_defrag.bloat_label(150, 200) == "keep"
