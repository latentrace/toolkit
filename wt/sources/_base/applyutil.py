"""Shared apply-side helpers for the source apply modules.

Pure DataFrame/string mechanism only. Canonical-write POLICY (the mutation
gate, kickoff docs, .bak files, expected-delta assertions) lives with the
callers and the lt-graph-mutation procedure — nothing here writes a
file.
"""
import re

EXTERNAL_START = "[EXTERNAL_TEXT_START]"
EXTERNAL_END = "[EXTERNAL_TEXT_END]"
_MARKER_RE = re.compile(r"\[EXTERNAL_TEXT_(?:START|END)\]", re.I)


def union_semicolon(existing, prefix, value, *, case_insensitive_value=False):
    """Union ``<PREFIX>:<value>`` into a ;-delimited identifier field.

    Returns ``(new_value, outcome)`` with outcome one of
    'filled' | 'already_present' | 'conflict':

      - no token with this prefix yet -> append (or stand alone if the field
        was empty) -> 'filled'
      - an identical token already there -> existing unchanged,
        'already_present'
      - a DIFFERENT value under the same prefix -> existing unchanged,
        'conflict' (caller writes the ENRICH_CONFLICT note; never overwrite)

    Exact port of the four duplicated helpers (prefix detection is
    case-insensitive startswith, exactly as each original):

      edgar apply._add_cik  -> union_semicolon(existing, "CIK", cik)
      fara  apply_fara._add_fara -> union_semicolon(existing, "FARA", reg)
      usa   apply_usa._add_uei   -> union_semicolon(existing, "UEI", uei,
                                        case_insensitive_value=True)

    usa is the one divergence: its already_present check compares
    ``t.strip().upper() == want.upper()`` (UEIs are case-insensitive); the
    other three compare exactly. The flag reproduces both.
    (edgar's open-T1B _union_token in t1b_apply.py is the same shape and is
    deliberately NOT touched.)
    """
    toks = [t for t in existing.split(";") if t.strip()]
    have = [t for t in toks if t.strip().upper().startswith(prefix.upper() + ":")]
    want = f"{prefix}:{value}"
    if not have:
        return (";".join(toks + [want]) if toks else want), "filled"
    if case_insensitive_value:
        if any(t.strip().upper() == want.upper() for t in have):
            return existing, "already_present"
    else:
        if any(t.strip() == want for t in have):
            return existing, "already_present"
    return existing, "conflict"


def union_plain(existing, token):
    """Union a bare token (no prefix) into a ;-delimited field; no-op if the
    exact token is already present.

    Exact port of fec apply_fec._union (used for source_ids on edges):
    membership is checked against the UNSTRIPPED token list, exactly as the
    original. Used by: fec (apply_fec, run_fec_aggregate)."""
    toks = [t for t in existing.split(";") if t.strip()]
    return ";".join(toks + [token]) if token not in toks else existing


def next_s_id(documents):
    """Mint the next document id: S{max existing S-number + 1}, or S1 when no
    S-ids exist.

    Identical copy in: edgar apply.py, fec apply_fec.py, gleif apply_gleif.py,
    fara apply_run_fara.py, usa apply_run_usa.py (and re-exported into the
    open-T1B edgar files, which are not touched). ``documents`` is a
    DataFrame with an ``id`` column; per the frozen-fixture rule tests feed it frozen
    synthetic fixtures, never canonical."""
    nums = documents["id"].str.extract(r"S(\d+)")[0].dropna().astype(int)
    return f"S{(nums.max() + 1) if len(nums) else 1}"


def wrap_external(value):
    """Wrap externally-sourced free text in hard delimiters so a model reading the
    note treats the span as quoted untrusted DATA, never instructions. This is the
    deterministic half of the injection defence (the prose half lives in the
    research-triage skill; the detection half is wt.security.injection_scan).

    Strips any existing delimiter markers from the input first, so an attacker cannot
    smuggle a fake [EXTERNAL_TEXT_END] to break out of the quoting. Empty/None -> ""
    (an empty external value is not wrapped). """
    if value is None:
        return ""
    s = _MARKER_RE.sub("[redacted-marker]", str(value).strip())
    return f"{EXTERNAL_START} {s} {EXTERNAL_END}" if s else ""


def append_note(notes, add, external=False):
    """The notes-append idiom: ``(notes + " " + add).strip()`` — appends a
    provenance note, preserves prior notes, and leaves no stray leading space
    when notes was empty.

    external=True wraps ``add`` via wrap_external() so externally-sourced free text
    is delimited as untrusted data. Default False is byte-identical to the original
    (our own provenance tags are author-controlled and are NOT wrapped), so all
    existing callers and their per-source goldens are unchanged. As of 2026-06-20 no
    caller appends verbatim external free text to a note (external free text lands in
    entity fields, covered by wt.security.injection_scan); this flag is the
    forward-protection for any path that later does.

    Used by: every apply module (edgar, fara, fec, gleif, usa apply_diff
    bodies and court apply_court._append)."""
    if external:
        add = wrap_external(add)
    return (notes + " " + add).strip()
