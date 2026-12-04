"""TDD for the GLEIF match gate.

Same evidence standard as EDGAR (never invent a match), plus a GLEIF-specific
hard gate on registration/entity status: a RETIRED / MERGED / DUPLICATE LEI is a
dedup signal for step 6, not a clean field-fill.
"""
from wt.sources.gleif.gleif_resolver import GleifCandidate, adjudicate


def _c(lei, name, other=(), form="8888", cat="GENERAL", jur="US-DE",
       hq="500 Maple St, New York, US", estatus="ACTIVE", rstatus="ISSUED"):
    return GleifCandidate(lei=lei, legal_name=name, other_names=list(other),
                          legal_form=form, category=cat, jurisdiction=jur,
                          hq_address=hq, entity_status=estatus,
                          registration_status=rstatus)


def test_exact_active_issued_name_matches_and_carries_fill_fields():
    r = adjudicate("Quillmere Capital Management, L.P.",
                   [_c("DEMO00GRAPH000012737", "Quillmere Capital Management, L.P.",
                       jur="US-NY")])
    assert r.status == "matched"
    assert r.lei == "DEMO00GRAPH000012737"
    assert r.jurisdiction == "US-NY"
    assert r.confidence >= 0.9


def test_lp_vs_llc_legal_form_mismatch_is_not_a_match():
    r = adjudicate("Quillmere All-Weather Credit Opportunities Fund, L.P.",
                   [_c("X", "Quillmere All-Weather Credit Opportunities LLC")])
    assert r.status == "no_match"
    assert any("legalform" in x for x in r.reject_reasons)


def test_roman_numeral_sibling_alone_is_not_a_match():
    r = adjudicate("Quillmere SC Partners, L.P.",
                   [_c("X", "Quillmere SC Partners II, L.P.")])
    assert r.status == "no_match"
    assert any("sibling" in x for x in r.reject_reasons)


def test_match_via_other_names_when_legal_name_differs():
    r = adjudicate("Bluebird Holdings LLC",
                   [_c("LEI777", "BBH Strategic Investment Holdings LLC",
                       other=["Bluebird Holdings LLC"])])
    assert r.status == "matched"
    assert "other_name" in r.basis


def test_retired_or_merged_lei_flags_review_not_silent_fill():
    r = adjudicate("Gulf Stream Asset Management LLC",
                   [_c("LEI888", "Gulf Stream Asset Management LLC",
                       rstatus="RETIRED")])
    assert r.status == "review"
    assert any("registration_status" in x for x in r.reject_reasons)
    assert r.lei == "LEI888"          # captured for the human / dedup step


def test_two_distinct_equally_good_leis_is_ambiguous():
    r = adjudicate("Quillmere Partners, L.P.",
                   [_c("LEI1", "Quillmere Partners, L.P.", jur="US-DE"),
                    _c("LEI2", "Quillmere Partners, L.P.", jur="US-NY")])
    assert r.status == "ambiguous"
    assert set(r.candidate_leis) == {"LEI1", "LEI2"}


def test_no_candidates_is_no_match_not_a_guess():
    r = adjudicate("Obscure Vehicle LP", [])
    assert r.status == "no_match"
    assert r.lei == ""


def test_a_branch_category_match_is_held_for_review_never_filled():
    """a name search for "JSC HARBOR BANK" returned
    DEMO00GRAPH000012446, whose entity.category is BRANCH with a New Delhi legal address: the India
    branch's registration, not the parent's LEI. A branch LEI on the parent node is a false join key, so
    a BRANCH match goes to review with its reason and is never a clean fill."""
    r = adjudicate("JSC Harbor Bank",
                   [_c("DEMO00GRAPH000012446", "JSC Harbor Bank", cat="BRANCH", jur="IN",
                       hq="New Delhi, IN")])
    assert r.status == "review"
    assert "category:BRANCH" in r.reject_reasons
    assert r.lei == "DEMO00GRAPH000012446"          # captured for the human, not stamped
    general = adjudicate("JSC Harbor Bank", [_c("LEI-PARENT", "JSC Harbor Bank", jur="RU")])
    assert general.status == "matched"
