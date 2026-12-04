"""TDD for the EDGAR match-adjudication gate.

These tests encode the two mission-critical invariants:
  - the parent/subsidiary trap (LP vs LLC, fund vs GP/adviser, roman-numeral sibling)
  - the evidence standard (name-substring alone is INSUFFICIENT; never manufacture
    a CIK — return no_match / ambiguous instead).

The gate is a pure function over already-fetched candidates, so it is fully
testable without the network.
"""
from wt.sources.edgar.resolver import Candidate, adjudicate


def _c(cik, name, forms=("D",), state="DE"):
    return Candidate(cik=cik, name=name, forms=list(forms), state=state)


def test_exact_lp_form_d_filer_matches_high_confidence():
    r = adjudicate("Quillmere AD Partners, L.P.",
                   [_c("0001700000", "Quillmere AD Partners, L.P.")])
    assert r.status == "matched"
    assert r.cik == "0001700000"
    assert r.confidence >= 0.9


def test_roman_numeral_sibling_alone_is_not_a_match():
    # target has no 'II'; only candidate is the 'II' sibling -> must NOT match
    r = adjudicate("Quillmere SC Partners, L.P.",
                   [_c("0001700001", "Quillmere SC Partners II, L.P.")])
    assert r.status == "no_match"
    assert any("sibling" in x for x in r.reject_reasons)


def test_gp_or_adviser_candidate_is_rejected_for_a_plain_fund():
    r = adjudicate("Quillmere AD Partners, L.P.",
                   [_c("0001700002", "Quillmere AD Partners GP LLC")])
    assert r.status == "no_match"
    assert any("role" in x for x in r.reject_reasons)


def test_legal_form_mismatch_lp_vs_llc_is_rejected():
    r = adjudicate("Quillmere All-Weather Credit Opportunities Fund, L.P.",
                   [_c("0001700003", "Quillmere All-Weather Credit Opportunities LLC")])
    assert r.status == "no_match"
    assert any("legalform" in x for x in r.reject_reasons)


def test_exact_match_wins_over_sibling_in_same_candidate_set():
    r = adjudicate(
        "Quillmere SC Partners, L.P.",
        [_c("0001700004", "Quillmere SC Partners II, L.P."),
         _c("0001700005", "Quillmere SC Partners, L.P.")])
    assert r.status == "matched"
    assert r.cik == "0001700005"


def test_no_candidates_yields_no_match_not_a_guess():
    r = adjudicate("Quillmere RM Fund, L.P.", [])
    assert r.status == "no_match"
    assert r.cik == ""


def test_two_equally_plausible_exact_matches_is_ambiguous_not_silent_pick():
    # generic name; two distinct CIKs both look exact -> human must decide
    r = adjudicate(
        "Quillmere Partners, L.P.",
        [_c("0001700006", "Quillmere Partners, L.P."),
         _c("0001700007", "Quillmere Partners, L.P.")])
    assert r.status == "ambiguous"
    assert set(r.candidate_ciks) == {"0001700006", "0001700007"}


def test_match_requires_a_form_d_or_fund_filing_not_just_any_filer():
    # a name match that only ever filed, say, a 13F as a manager is suspect
    r = adjudicate("Quillmere RM Fund, L.P.",
                   [_c("0001700008", "Quillmere RM Fund, L.P.", forms=["13F-HR"])])
    assert r.status in ("no_match", "review")
    assert any("form" in x for x in r.reject_reasons)
