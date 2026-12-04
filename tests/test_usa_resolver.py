"""TDD for the USASpending recipient gate. UEI is authoritative when present;
otherwise the name gate applies the same LP/LLC/role/numeral trap logic and never
invents a match (parent-vs-subsidiary in the recipient hierarchy is the trap)."""
from wt.sources.usa.usa_resolver import Recipient, match_recipient


def _r(uei, name, parent=""):
    return Recipient(uei=uei, name=name, recipient_id=uei + "-C", parent_uei=parent)


def test_uei_match_is_authoritative():
    m = match_recipient("Ashgrove Holdings LLC", "DEMOUEI00009",
                        [_r("DEMOUEI00009", "ASHGROVE HOLDINGS LLC")])
    assert m.status == "matched" and m.basis == "uei" and m.confidence >= 0.99


def test_uei_present_but_no_candidate_matches_it_is_no_match():
    # we hold a UEI; a name-only hit with a different UEI must NOT be accepted
    m = match_recipient("Ashgrove Holdings LLC", "DEMOUEI00009",
                        [_r("ZZZZZ9999999", "ASHGROVE HOLDINGS LLC")])
    assert m.status == "no_match" and any("uei" in x for x in m.reject_reasons)


def test_name_match_when_no_uei_held():
    m = match_recipient("Harrow Aero", "", [_r("AAA111", "HARROW AERO LLC")])
    assert m.status == "matched" and m.basis == "name" and m.uei == "AAA111"


def test_parent_subsidiary_name_trap_is_not_a_match():
    m = match_recipient("Corvane Holdings", "",
                        [_r("BBB222", "CORVANE GOVERNMENT SERVICES INC")])
    assert m.status == "no_match"


def test_two_name_candidates_is_ambiguous():
    m = match_recipient("Harrow Aero", "",
                        [_r("AAA111", "HARROW AERO LLC"),
                         _r("CCC333", "HARROW AERO LLC")])
    assert m.status == "ambiguous"
    assert set(m.candidate_ueis) == {"AAA111", "CCC333"}


def test_no_candidates_is_no_match():
    m = match_recipient("Obscure Vendor LLC", "", [])
    assert m.status == "no_match" and m.uei == ""
