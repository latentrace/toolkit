"""TDD for FEC provenance backfill core: amount parsing, committee name gate,
and pinning the specific Schedule-A contribution by donor surname + amount."""
from wt.sources.fec.fec_parse import parse_amount, clean_committee_name
from wt.sources.fec.fec_resolver import Committee, Contribution, match_committee, match_contribution


def test_parse_amount_handles_shorthand_and_words():
    assert parse_amount("Micah donated $1M to Harbor Action Inc") == 1_000_000
    assert parse_amount("gave $7M to Justice for Democracy") == 7_000_000
    assert parse_amount("$1.6B transfer") == 1_600_000_000
    assert parse_amount("contributed $250,000") == 250_000
    assert parse_amount("$10 million") == 10_000_000
    assert parse_amount("no dollar figure here") is None


def test_clean_committee_name_prefers_parenthetical_expansion():
    assert clean_committee_name("Harbor Action Inc (Northmarch Forward Inc)") == "Northmarch Forward Inc"
    assert clean_committee_name("Pennant Hollow PAC") == "Pennant Hollow PAC"


def test_match_committee_by_name():
    m = match_committee("Northmarch Forward Inc",
                        [Committee("C99000580", "NORTHMARCH FORWARD INC")])
    assert m.status == "matched" and m.committee_id == "C99000580"


def test_match_contribution_pins_by_surname_and_amount():
    cands = [Contribution("SANGER, PIERS", 1_000_000, "2024-06-01", "SUBA", "IMG1", "u1"),
             Contribution("SANGER, PIERS E", 5_000, "2024-03-01", "SUBB", "IMG2", "u2")]
    m = match_contribution("Piers Sanger", 1_000_000, cands)
    assert m.status == "matched" and m.sub_id == "SUBA" and m.amount == 1_000_000


def test_match_contribution_same_amount_twice_is_ambiguous():
    cands = [Contribution("SANGER, PIERS", 1_000_000, "2024-06-01", "A", "I1", "u1"),
             Contribution("SANGER, PIERS", 1_000_000, "2024-09-01", "B", "I2", "u2")]
    m = match_contribution("Piers Sanger", 1_000_000, cands)
    assert m.status == "ambiguous" and set(m.candidate_subs) == {"A", "B"}


def test_match_contribution_no_amount_match_is_review():
    cands = [Contribution("SANGER, PIERS", 5_000, "2024-03-01", "B", "I2", "u2")]
    m = match_contribution("Piers Sanger", 1_000_000, cands)
    assert m.status == "review"


def test_match_contribution_wrong_donor_is_no_match():
    cands = [Contribution("ADLAM, MINA", 1_000_000, "2024-06-01", "X", "I", "u")]
    m = match_contribution("Piers Sanger", 1_000_000, cands)
    assert m.status == "no_match"
