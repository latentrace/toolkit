"""EDGAR match-adjudication gate (pure, network-free, unit-tested).

Given a target fund name and EDGAR candidates already fetched by the client,
decide match / no_match / ambiguous / review. Encodes the parent/subsidiary trap
and the evidence standard: a CIK is never invented from a name-substring; if the
evidence is not clean, return no_match or ambiguous and let a human decide.

Token-parse core and reject-rule mechanism delegate to wt.sources._base.names;
the constant sets and the form-D adjudication gate are EDGAR policy and stay
here.
"""
from dataclasses import dataclass, field
from typing import List

from wt.sources._base.names import (ROMAN, is_numeral as _is_numeral,
                                    parse as _base_parse, reject_rules)

# A single-letter-segmented legal form ("L.P." -> "lp") survives dot removal.
FORM_TOKENS = {"lp", "llc", "ltd", "inc", "ldc", "bv", "sarl", "sa", "kk", "plc"}
# Tokens that mark a *related vehicle* (GP / adviser / sub-vehicle), not the fund.
ROLE_TOKENS = {"gp", "associates", "management", "advisors", "adviser", "manager",
               "issuer", "employees", "agency", "holdings", "holdco", "aiv", "spv"}
GENERIC = {"fund", "the", "of", "a"}


def parse(name):
    return _base_parse(name, form_tokens=FORM_TOKENS, generic=GENERIC,
                       role_tokens=ROLE_TOKENS)


def _filed_fund_form(forms):
    # Form D / D/A is the private-fund offering filing. NT/CORRESP/13F (manager
    # forms) do not establish the entity is the fund itself.
    return any(f.upper().startswith("D") for f in forms)


@dataclass
class Candidate:
    cik: str
    name: str
    forms: List[str] = field(default_factory=list)
    state: str = ""


@dataclass
class Resolution:
    status: str = "no_match"          # matched | no_match | ambiguous | review
    cik: str = ""
    matched_name: str = ""
    basis: str = ""
    confidence: float = 0.0
    reject_reasons: List[str] = field(default_factory=list)
    candidate_ciks: List[str] = field(default_factory=list)


def adjudicate(target_name, candidates):
    t = parse(target_name)
    survivors, rejected = [], []
    for c in candidates:
        p = parse(c.name)
        rr = reject_rules(t, p, role="asymmetric", detailed=True)
        # EDGAR-specific gate: the candidate must actually have filed a fund
        # form (stays local; not a _base mechanism).
        if not _filed_fund_form(c.forms):
            rr.append(f"form_type:{c.forms}")
        (survivors if not rr else rejected).append((c, rr))

    if len(survivors) == 1:
        c = survivors[0][0]
        return Resolution("matched", c.cik, c.name,
                          "fts+submissions: exact core + form-D + legal-form",
                          0.95, [], [c.cik])
    if len(survivors) > 1:
        return Resolution("ambiguous", "", "", "multiple equally-plausible", 0.5,
                          [f"{len(survivors)} candidates survived the gate"],
                          [c.cik for c, _ in survivors])
    reasons = sorted({r for _, rs in rejected for r in rs})
    return Resolution("no_match", "", "", "", 0.0, reasons,
                      [c.cik for c, _ in rejected])
