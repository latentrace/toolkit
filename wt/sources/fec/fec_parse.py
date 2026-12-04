"""FEC parsing helpers (pure): dollar-amount extraction from edge notes, committee
name cleaning, and Schedule-A record normalization."""
import math
import re
_MULT = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000,
         "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}


def parse_amount(text):
    t = (text or "").lower()
    # $1.6B / $7M / $250,000 / $10 million
    m = re.search(r"\$\s*([\d,]+(?:\.\d+)?)\s*(k|m|b|thousand|million|billion)?", t)
    if not m:
        return None
    try:
        val = float(m.group(1).replace(",", ""))
    except ValueError:      # commas alone satisfy the [\d,]+ capture ("$,")
        return None
    mult = _MULT.get(m.group(2), 1) if m.group(2) else 1
    val *= mult
    if not math.isfinite(val):   # hundreds of digits overflow float to inf
        return None
    return int(val)


def clean_committee_name(name):
    m = re.search(r"\(([^)]+)\)", name or "")     # prefer parenthetical expansion
    return (m.group(1) if m else (name or "")).strip()


def normalize_contribution(rec):
    g = lambda *ks: next((rec[k] for k in ks if k in rec and rec[k] not in (None, "")), "")
    amt = g("contribution_receipt_amount", "contributor_aggregate_ytd")
    try:
        amt = float(amt)
    except (TypeError, ValueError):
        amt = 0.0
    return {
        "contributor": str(g("contributor_name") or ""),
        "amount": amt,
        "date": str(g("contribution_receipt_date") or "")[:10],
        "sub_id": str(g("sub_id") or ""),
        "image": str(g("image_number") or ""),
        "pdf_url": str(g("pdf_url") or ""),
    }
