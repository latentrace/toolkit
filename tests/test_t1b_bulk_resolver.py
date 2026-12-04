"""TDD for the A1 bulk ticker join (pure, network-free).

Evidence standard: >1 CIK per normalized name, or a single-token name, is
ambiguous (held out) — never auto-matched. No-hit is no_match, the expected
default. CIKs are unpadded strings (kickoff §5, signed 2026-06-11).
Fixtures are frozen/synthetic; no live file reads.
"""
from wt.sources.edgar.t1b_bulk_resolver import (
    validate_schema, norm, build_index, resolve_cohort)

TICKERS = {
    "0": {"cik_str": 1750, "ticker": "AIR", "title": "AAR Corp"},
    "1": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA Corp"},
    # two share classes, same issuer: same title, same CIK -> still unique
    "2": {"cik_str": 9900320, "ticker": "AAPL", "title": "Ashgrove Kiln Inc."},
    "3": {"cik_str": 9900320, "ticker": "AAPL-B", "title": "Ashgrove Kiln Inc."},
    # genuine collision: same normalized title, two CIKs
    "4": {"cik_str": 1111, "ticker": "ACM1", "title": "Acme Holdings Inc"},
    "5": {"cik_str": 2222, "ticker": "ACM2", "title": "Acme Holdings, Inc."},
    # single-token issuer
    "6": {"cik_str": 3333, "ticker": "ZZZ", "title": "Zentropy"},
}
# pad to pass the order-of-magnitude gate in schema tests only
BULK = dict(TICKERS, **{str(100 + i): {"cik_str": 9000000 + i, "ticker": f"T{i}",
                                       "title": f"Filler Co {i}"} for i in range(1000)})


def test_schema_gate_accepts_real_shape():
    ok, msg = validate_schema(BULK)
    assert ok, msg


def test_schema_gate_rejects_missing_keys_and_empty():
    bad = dict(BULK); bad["x"] = {"cik_str": 1, "title": "No Ticker Key"}
    assert validate_schema(bad)[0] is False
    assert validate_schema({})[0] is False
    assert validate_schema([1, 2])[0] is False


def test_schema_gate_rejects_wrong_magnitude():
    assert validate_schema(TICKERS)[0] is False  # 7 rows is not ~10^4


def test_norm_strips_punctuation_and_case():
    assert norm("Ashgrove Kiln Inc.") == norm("ASHGROVE KILN INC") == "ashgrove kiln inc"
    assert norm("Acme Holdings, Inc.") == "acme holdings inc"


def test_unique_exact_match():
    idx = build_index(TICKERS)
    rows = resolve_cohort([("O90100", "NVIDIA Corp")], idx, source_id="S90900")
    assert rows[0]["status"] == "matched"
    assert rows[0]["cik"] == "1045810"  # unpadded string
    assert rows[0]["source_id"] == "S90900"


def test_same_cik_two_share_classes_is_still_unique():
    idx = build_index(TICKERS)
    rows = resolve_cohort([("O90101", "Ashgrove Kiln Inc.")], idx)
    assert rows[0]["status"] == "matched"
    assert rows[0]["cik"] == "9900320"


def test_collision_two_ciks_is_ambiguous_not_matched():
    idx = build_index(TICKERS)
    rows = resolve_cohort([("O90102", "Acme Holdings Inc.")], idx)
    assert rows[0]["status"] == "ambiguous"
    assert "1111" in rows[0]["cik"] and "2222" in rows[0]["cik"]


def test_single_token_name_is_ambiguous_even_when_unique():
    idx = build_index(TICKERS)
    rows = resolve_cohort([("O90103", "Zentropy")], idx)
    assert rows[0]["status"] == "ambiguous"


def test_no_hit_is_no_match():
    idx = build_index(TICKERS)
    rows = resolve_cohort([("O90104", "Quillmere Frontier Fund LP")], idx)
    assert rows[0]["status"] == "no_match"
    assert rows[0]["cik"] == ""
