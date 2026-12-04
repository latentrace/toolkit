"""Tests for wt.security.stops_budget: the stops-budget lint over a signed kickoff.

The rule (Velocity Rebalance D1): ONE approval - a signed
kickoff or one in-session "go" - covers apply AND the scoped commit for every batch under an
unchanged contract. A batch re-stops ONLY for a new unsettled adjudication, an expected-delta
MISMATCH or a hazard, or a contract change.

The hydration-kickoff skill states that rule in prose. This module is the CODE-TRUE gate for the
half of it that leaves an artifact: an AUTHORIZED kickoff that still tells its operator to stop
and ask.

Pure logic only: every test passes text, none reads the live repo.
"""
from wt.security import stops_budget as sb


# --- authorized(): is the run actually approved? ---------------------------------

def test_a_signed_kickoff_is_authorized():
    assert sb.authorized("## Sign-off\n\n- Signed: the maintainer, 2026-09-22, in-session: \"hydrate it\".")


def test_an_in_session_go_is_authorized_without_the_word_signed():
    assert sb.authorized("## Sign-off\n\n- [x] the maintainer - approved 2026-09-09 in-session (remote lane)")


def test_an_unsigned_draft_is_not_authorized():
    assert not sb.authorized("## Sign-off\n\n- Signed: ____ (awaiting the maintainer)")


def test_a_kickoff_with_no_signoff_section_is_not_authorized():
    assert not sb.authorized("## 6. Batch plan\n\nbatch 1 then batch 2.")


# --- unrequired_stops(): the lint itself -----------------------------------------

BATCH = "## 6. Batch plan\n\n%s\n\n## 7. Expected-delta assertions\n"


def test_flags_a_per_batch_stop_and_wait_line():
    hits = sb.unrequired_stops(BATCH % "Batch 1 applies, then stop and wait for approval.")
    assert len(hits) == 1
    assert "stop and wait for approval" in hits[0].lower()


def test_flags_await_approval_and_pause_for_approval():
    assert sb.unrequired_stops(BATCH % "Await approval before batch 2.")
    assert sb.unrequired_stops(BATCH % "Pause for approval between batches.")
    assert sb.unrequired_stops(BATCH % "Ask the maintainer before applying each batch.")


def test_does_not_flag_the_adr012_re_stop_clause():
    """The legitimate re-stop must not trip the lint - it is the rule, not a breach."""
    text = BATCH % ("One approval covers the run. Re-stop ONLY for a new "
                    "unsettled adjudication, an expected-delta MISMATCH or hazard, or a "
                    "contract change.")
    assert sb.unrequired_stops(text) == []


def test_does_not_flag_a_stop_qualified_by_mismatch_or_hazard():
    text = BATCH % "On a MISMATCH the batch stops and waits for approval."
    assert sb.unrequired_stops(text) == []


def test_only_reads_the_batch_plan_section():
    """A stop line in section 8's rollback prose is not a batch-plan stop."""
    text = ("## 6. Batch plan\n\nOne approval covers the run.\n\n"
            "## 8. Verification\n\nIf the gate is red, stop and wait for approval.\n")
    assert sb.unrequired_stops(text) == []


def test_clean_kickoff_has_no_hits():
    assert sb.unrequired_stops(BATCH % "b0 documents, b1 nodes, b2 edges, then the bind.") == []


# --- check(): the two combined ---------------------------------------------------

def test_check_flags_an_authorized_kickoff_that_still_says_stop_and_ask():
    text = (BATCH % "Stage batch 1, then stop and wait for approval."
            + "\n## Sign-off\n\n- Signed: the maintainer, 2026-09-22, in-session go.\n")
    problems = sb.check(text)
    assert len(problems) == 1
    assert "stop and wait for approval" in problems[0].lower()


def test_check_is_silent_on_an_unsigned_draft():
    """An unsigned draft may say anything: nothing is authorized yet, so nothing is a breach."""
    text = (BATCH % "Stage batch 1, then stop and wait for approval."
            + "\n## Sign-off\n\n- Signed: ____\n")
    assert sb.check(text) == []


def test_check_is_silent_on_a_signed_kickoff_with_only_the_re_stop_clause():
    text = (BATCH % "One approval covers the run; re-stop only for a MISMATCH or a hazard."
            + "\n## Sign-off\n\n- Signed: the maintainer, 2026-09-22, in-session go.\n")
    assert sb.check(text) == []
