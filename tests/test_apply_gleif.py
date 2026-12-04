"""TDD for GLEIF append-only apply (multi-field) + single batch Document node.

Fills leiCode/jurisdiction/legalForm/address on EMPTY only; never overwrites a
curated value; an leiCode that conflicts with an existing one is flagged, not
overwritten; one shared GLEIF Document node is minted and referenced by every
enriched row.
"""
import pandas as pd
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
import pytest
from wt.sources.gleif.apply_gleif import apply_diff, mint_batch_doc

TODAY = "2026-06-03"
GURL = "https://api.gleif.org/api/v1/lei-records (batch 2026-06-03)"


# Frozen fixtures (not the live, mutating canonical CSVs) so the suite stays stable
# across enrichment/dedup passes. test_fixture_nodes.csv pins the preconditions these
# tests rely on: O90011 all-empty, O90001 has curated jurisdiction US-DE + empty leiCode,
# O90230 has the known leiCode for the conflict test.
@pytest.fixture
def nodes():
    return pd.read_csv(FIXTURES / "test_fixture_nodes.csv", dtype=str).fillna("")


@pytest.fixture
def docs():
    return pd.read_csv(FIXTURES / "test_fixture_documents.csv", dtype=str).fillna("")


def _row(df, oid):
    return df[df["id"] == oid].iloc[0]


def _match(oid, lei, jur="US-DE", form="LIMITED PARTNERSHIP", hq="1 Wall St, NY, US"):
    return {"org_id": oid, "status": "matched", "lei": lei, "jurisdiction": jur,
            "legalForm": form, "hq_address": hq}


def test_mint_batch_doc_adds_one_row_and_returns_sid(docs):
    out, sid = mint_batch_doc(docs, TODAY, GURL)
    assert len(out) == len(docs) + 1
    assert sid.startswith("S")
    assert _row(out, sid)["doc_type"] == "gleif_lei"


def test_matched_fills_all_empty_identity_fields(nodes):
    # O90011 Harrow Aero: lei/jur/form/address all empty
    out = apply_diff(nodes, [_match("O90011", "LEI0000000000000011")], TODAY, "S90900")
    r = _row(out, "O90011")
    assert r["leiCode"] == "LEI0000000000000011"
    assert r["jurisdiction"] == "US-DE"
    assert r["legalForm"] == "LIMITED PARTNERSHIP"
    assert r["address"] == "1 Wall St, NY, US"
    assert "[ENRICHED 2026-06-03:" in r["notes"] and "S90900" in r["notes"]


def test_does_not_overwrite_a_populated_field_but_fills_empty_siblings(nodes):
    # O90001 already has jurisdiction US-DE but empty leiCode
    assert _row(nodes, "O90001")["jurisdiction"] == "US-DE"
    out = apply_diff(nodes, [_match("O90001", "LEINEW", jur="US-NY")], TODAY, "S90900")
    r = _row(out, "O90001")
    assert r["jurisdiction"] == "US-DE"          # curated value preserved
    assert r["leiCode"] == "LEINEW"               # empty sibling filled


def test_conflicting_leicode_is_flagged_not_overwritten(nodes):
    before = _row(nodes, "O90230")["leiCode"]
    assert before == "DEMO00GRAPH000012543"
    out = apply_diff(nodes, [_match("O90230", "DIFFERENTLEI00000000")], TODAY, "S90900")
    r = _row(out, "O90230")
    assert r["leiCode"] == before                 # unchanged
    assert "ENRICH_CONFLICT" in r["notes"]


def test_review_and_no_match_record_attempt_and_fill_nothing(nodes):
    out = apply_diff(nodes, [
        {"org_id": "O90011", "status": "review", "lei": "LEIX",
         "reject_reasons": ["registration_status:RETIRED"]},
    ], TODAY, "S90900")
    r = _row(out, "O90011")
    assert r["leiCode"] == ""                      # nothing filled
    assert "[ENRICH_ATTEMPT 2026-06-03:" in r["notes"]
    assert "RETIRED" in r["notes"]


def test_touches_only_diff_rows_and_preserves_row_count(nodes):
    out = apply_diff(nodes, [_match("O90011", "LEI0000000000000011")], TODAY, "S90900")
    changed = set(out[(out != nodes).any(axis=1)]["id"])
    assert changed == {"O90011"}
    assert len(out) == len(nodes)
