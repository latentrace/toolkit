"""A3 driver helpers: fetch raw submissions JSON per CIK.

Thin network layer over the frozen EdgarClient (rate limit + retry + UA live
there). Pure parsing lives in t1b_apply.parse_submission. Resumability and
checkpointing belong to the run driver, which writes checkpoints to work/
throwaway paths on dry-runs (GLEIF lesson). All file I/O explicit UTF-8.
"""
from wt.sources.edgar.edgar_client import EdgarClient, SUBMISSIONS_URL

PROBE_KEYS = {"cik", "name", "stateOfIncorporation", "ein", "formerNames"}


def fetch_raw(client, cik):
    """Raw submissions JSON for one CIK (client handles 5xx retry + limiter)."""
    return client._get(SUBMISSIONS_URL.format(cik10=str(cik).zfill(10)))


def probe_schema(raw):
    """Kickoff §3: first-5-fetch schema probe. Missing key = stop, re-plan."""
    missing = PROBE_KEYS - set(raw)
    return (False, f"missing keys: {sorted(missing)}") if missing else (True, "ok")
