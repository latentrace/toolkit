"""GLEIF match gate (pure, network-free, unit-tested).

Name-token gate (same parent/sub trap logic as the EDGAR resolver: LP vs LLC,
roman-numeral siblings, GP/adviser role tokens) PLUS a hard status gate:
a name match whose LEI is RETIRED/MERGED/DUPLICATE or whose entity is INACTIVE is
NOT a clean fill — it is surfaced as `review` (a dedup signal for step 6), with
the LEI captured. A match whose entity category is BRANCH goes to `review` the same way: a branch's
LEI is not the named entity's. Never invents a match: unclean
-> no_match / ambiguous / review.

Token-parse core and reject rules delegate to wt.sources._base.names; the
constant sets, the multiword-form normalizer, and the registration-status gate
are GLEIF policy and stay here.
"""
import re
from dataclasses import dataclass, field
from typing import List

from wt.sources._base.names import (ROMAN, is_numeral as _is_numeral,
                                    parse as _base_parse, reject_rules)

FORM_TOKENS = {"lp", "llc", "ltd", "inc", "ldc", "bv", "sarl", "sa", "kk", "plc",
               "gmbh", "ag", "limited", "liability", "company", "corp", "corporation"}
ROLE_TOKENS = {"gp", "associates", "management", "advisors", "adviser", "manager",
               "issuer", "holdings", "holdco", "aiv", "spv"}
GENERIC = {"the", "of", "a", "fund"}
# registration statuses that still denote a live, fillable entity
FILLABLE_REG = {"ISSUED", "LAPSED", "PENDING_TRANSFER", "PENDING_ARCHIVAL"}
# entity categories whose LEI is never a fill for the named entity: a BRANCH registers a branch
# (VTB Bank's India branch answered a search for the bank, 2026-09-15), so it goes to review
REVIEW_CATEGORY = {"BRANCH"}


def _norm_form(toks):
    # collapse multiword forms to canonical so "limited liability company" == "llc"
    s = set(toks)
    forms = set()
    if {"limited", "liability", "company"} <= s or "llc" in s:
        forms.add("llc")
    if "lp" in s or ({"limited", "partnership"} <= s):
        forms.add("lp")
    forms |= (s & (FORM_TOKENS - {"limited", "liability", "company", "partnership"}))
    return forms


def parse(name):
    return _base_parse(name, form_tokens=FORM_TOKENS, generic=GENERIC,
                       role_tokens=ROLE_TOKENS, drop_tokens=set(),
                       normalize_forms=_norm_form)


def _name_reject(t, cand_name):
    return reject_rules(t, parse(cand_name), role="asymmetric", detailed=True)


@dataclass
class GleifCandidate:
    lei: str
    legal_name: str
    other_names: List[str] = field(default_factory=list)
    legal_form: str = ""
    category: str = ""
    jurisdiction: str = ""
    hq_address: str = ""
    entity_status: str = ""
    registration_status: str = ""


@dataclass
class GleifResolution:
    status: str = "no_match"           # matched | no_match | ambiguous | review
    lei: str = ""
    matched_name: str = ""
    legal_form: str = ""
    jurisdiction: str = ""
    hq_address: str = ""
    category: str = ""
    basis: str = ""
    confidence: float = 0.0
    reject_reasons: List[str] = field(default_factory=list)
    candidate_leis: List[str] = field(default_factory=list)


def _fill(c, basis, conf, status="matched"):
    return GleifResolution(status=status, lei=c.lei, matched_name=c.legal_name,
                           legal_form=c.legal_form, jurisdiction=c.jurisdiction,
                           hq_address=c.hq_address, category=c.category,
                           basis=basis, confidence=conf)


def adjudicate(target_name, candidates):
    t = parse(target_name)
    survivors, review, rejected = [], [], []
    for c in candidates:
        names = [("legal_name", c.legal_name)] + [("other_name", n) for n in c.other_names]
        hit = next(((tag, n) for tag, n in names if not _name_reject(t, n)), None)
        if not hit:
            rejected.append((c, sorted({r for _, n in names for r in _name_reject(t, n)})))
            continue
        basis = f"gleif:{hit[0]}_exact"
        if (c.registration_status in FILLABLE_REG and c.entity_status != "INACTIVE"
                and c.category not in REVIEW_CATEGORY):
            survivors.append((c, basis))
        else:
            review.append((c, basis))

    if len(survivors) == 1:
        c, basis = survivors[0]
        return _fill(c, basis, 0.95)
    if len(survivors) > 1:
        r = GleifResolution(status="ambiguous", basis="multiple_active_matches",
                            confidence=0.5,
                            reject_reasons=[f"{len(survivors)} active matches"],
                            candidate_leis=[c.lei for c, _ in survivors])
        return r
    if review:
        c, basis = review[0]
        r = _fill(c, basis, 0.6, status="review")
        r.reject_reasons = [f"registration_status:{c.registration_status}",
                            f"entity_status:{c.entity_status}"]
        if c.category in REVIEW_CATEGORY:
            r.reject_reasons.append(f"category:{c.category}")
        r.candidate_leis = [c.lei for c, _ in review]
        return r
    reasons = sorted({x for _, rs in rejected for x in rs})
    return GleifResolution(status="no_match", reject_reasons=reasons,
                           candidate_leis=[c.lei for c, _ in rejected])
