"""TDD for the OpenCorporates match-adjudication gate.

Encodes the same two mission-critical invariants as the EDGAR gate, plus the
two OC-specific policies (jurisdiction prior; name-collision hold-out):
  - parent/subsidiary trap (LP vs LLC, entity vs GP/adviser, roman sibling)
  - evidence standard (name-substring alone is INSUFFICIENT; never manufacture
    a company number -> no_match / ambiguous instead)
  - jurisdiction prior is a disconfirming gate when known
  - >1 survivor is ambiguous, never an auto-pick

Pure function over already-fetched candidates; fully testable offline.
"""
from wt.sources.opencorporates.resolver import Candidate, adjudicate


def _c(num, name, jurisdiction="us_de", status="Active"):
    return Candidate(company_number=num, name=name,
                     jurisdiction=jurisdiction, status=status)


def test_exact_lp_match_high_confidence_with_jurisdiction_prior():
    r = adjudicate("Promenade Holding 123 B.V.",
                   [_c("0001", "Promenade Holding 123 B.V.", "nl")],
                   target_jurisdiction="nl")
    assert r.status == "matched"
    assert r.company_number == "0001"
    assert r.confidence >= 0.9


def test_match_without_prior_is_lower_confidence():
    r = adjudicate("Promenade Holding 123 B.V.",
                   [_c("0002", "Promenade Holding 123 B.V.", "nl")])
    assert r.status == "matched"
    assert 0.8 <= r.confidence < 0.95


def test_roman_numeral_sibling_alone_is_not_a_match():
    r = adjudicate("Quillmere SC Partners, L.P.",
                   [_c("0003", "Quillmere SC Partners II, L.P.")])
    assert r.status == "no_match"
    assert any("sibling" in x for x in r.reject_reasons)


def test_gp_or_adviser_candidate_rejected_for_plain_entity():
    r = adjudicate("Quillmere AD Partners, L.P.",
                   [_c("0004", "Quillmere AD Partners GP LLC")])
    assert r.status == "no_match"
    assert any("role" in x for x in r.reject_reasons)


def test_legal_form_mismatch_lp_vs_llc_rejected():
    r = adjudicate("Quillmere All-Weather Credit Opportunities Fund, L.P.",
                   [_c("0005", "Quillmere All-Weather Credit Opportunities LLC")])
    assert r.status == "no_match"
    assert any("legalform" in x for x in r.reject_reasons)


def test_jurisdiction_prior_rejects_wrong_jurisdiction_homograph():
    # Exact name + form, but the prior says NL and the candidate is GB.
    r = adjudicate("Promenade Holding 123 B.V.",
                   [_c("0006", "Promenade Holding 123 B.V.", "gb")],
                   target_jurisdiction="nl")
    assert r.status == "no_match"
    assert any("jurisdiction" in x for x in r.reject_reasons)


def test_canon_subdivision_prior_compares_equal_to_oc_code():
    # canon stores 'US-DE'; OC returns 'us_de' -> must corroborate, not reject.
    r = adjudicate("Acme Holdings LLC",
                   [_c("0007", "Acme Holdings LLC", "us_de")],
                   target_jurisdiction="US-DE")
    assert r.status == "matched"
    assert r.confidence >= 0.9


def test_two_survivors_are_ambiguous_not_autopicked():
    r = adjudicate(
        "Acme Holdings LLC",
        [_c("0008", "Acme Holdings LLC", "us_de"),
         _c("0009", "Acme Holdings LLC", "us_de")])
    assert r.status == "ambiguous"
    assert r.company_number == ""
    assert set(r.candidate_numbers) == {"0008", "0009"}


def test_exact_match_wins_over_sibling_in_same_candidate_set():
    r = adjudicate(
        "Quillmere SC Partners, L.P.",
        [_c("0010", "Quillmere SC Partners II, L.P."),
         _c("0011", "Quillmere SC Partners, L.P.")])
    assert r.status == "matched"
    assert r.company_number == "0011"


def test_dissolved_status_matches_but_is_flagged_in_basis():
    r = adjudicate("Old Frontier Ltd",
                   [_c("0012", "Old Frontier Ltd", "gb", status="Dissolved")],
                   target_jurisdiction="gb")
    assert r.status == "matched"
    assert "Dissolved" in r.basis
