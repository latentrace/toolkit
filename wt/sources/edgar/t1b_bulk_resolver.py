"""A1 bulk ticker join (pure, network-free, unit-tested).

Joins active orgs lacking a CIK against SEC company_tickers.json by exact
normalized name. Evidence standard: a name mapping to more than one CIK, or a
single-token name, is `ambiguous` and held for adjudication — never
auto-matched. No-hit is `no_match`, the expected default (rows stay
byte-identical at apply). CIKs are UNPADDED strings (kickoff §5, signed
2026-06-11). Frozen resolver.py/apply.py untouched.
"""
import re

REQUIRED_KEYS = {"cik_str", "ticker", "title"}


def validate_schema(data):
    """Kickoff §3 gate: dict of {idx: {cik_str,ticker,title}}, row count ~10^4.
    Mismatch = stop and re-plan, never adapt silently."""
    if not isinstance(data, dict) or not data:
        return False, "not a non-empty dict"
    for k, v in data.items():
        if not isinstance(v, dict) or not REQUIRED_KEYS <= set(v):
            missing = REQUIRED_KEYS - set(v if isinstance(v, dict) else [])
            return False, f"row {k} missing {sorted(missing)}"
    n = len(data)
    if not (1000 <= n <= 100000):
        return False, f"row count {n} outside expected order 10^4"
    return True, f"{n} rows"


def norm(name):
    return " ".join(re.findall(r"[a-z0-9]+", str(name).replace(".", "").lower()))


def build_index(data):
    """normalized title -> set of unpadded CIK strings."""
    idx = {}
    for v in data.values():
        idx.setdefault(norm(v["title"]), set()).add(str(int(v["cik_str"])))
    return idx


def resolve_cohort(cohort, idx, source_id=""):
    """cohort: iterable of (org_id, name) -> diff rows. Pure; caller stages CSV."""
    out = []
    for org_id, name in cohort:
        n = norm(name)
        ciks = idx.get(n)
        if not ciks:
            row = {"status": "no_match", "cik": "",
                   "basis": "no exact normalized-title hit"}
        elif len(ciks) > 1:
            row = {"status": "ambiguous", "cik": ";".join(sorted(ciks, key=int)),
                   "basis": f"name maps to {len(ciks)} CIKs"}
        elif len(n.split()) <= 1:
            row = {"status": "ambiguous", "cik": next(iter(ciks)),
                   "basis": "single-token name too generic for exact-match evidence"}
        else:
            row = {"status": "matched", "cik": next(iter(ciks)),
                   "basis": "exact normalized-title match, unique CIK"}
        row.update({"org_id": org_id, "name": name, "source_id": source_id})
        out.append(row)
    return out
