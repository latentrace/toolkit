"""USASpending recipient gate (pure). UEI authoritative when held; else name gate
with the LP/LLC/role/numeral parent-vs-subsidiary trap. Never invents a match."""
from dataclasses import dataclass, field
from typing import List

from wt.sources._base.names import (  # noqa: F401 — ROMAN/_num re-exported
    ROMAN,
    _num,
    parse as _base_parse,
    reject_rules,
)

# Constant sets stay local — they are usa policy, not shared mechanism.
FORM_TOKENS = {"lp", "llc", "llp", "ltd", "inc", "incorporated", "plc", "pllc",
               "limited", "liability", "company", "partnership", "corp", "corporation"}
GENERIC = {"the", "of", "a", "and"}


def parse(name):
    # Distinctive descriptors (Holdings, Group, Government, Services, Systems) stay
    # in core — they are what separates a parent/holding co from an operating sub.
    return _base_parse(name, form_tokens=FORM_TOKENS, generic=GENERIC)


def _name_reject(t, name):
    # usa checks numerals + core only (no legal-form gate): check_forms=False.
    return reject_rules(t, parse(name), check_forms=False)


@dataclass
class Recipient:
    uei: str
    name: str
    recipient_id: str = ""
    parent_uei: str = ""
    parent_name: str = ""


@dataclass
class RecipientMatch:
    status: str = "no_match"      # matched | no_match | ambiguous
    uei: str = ""
    name: str = ""
    recipient_id: str = ""
    parent_uei: str = ""
    basis: str = ""
    confidence: float = 0.0
    reject_reasons: List[str] = field(default_factory=list)
    candidate_ueis: List[str] = field(default_factory=list)


def _hit(c, basis, conf):
    return RecipientMatch("matched", c.uei, c.name, c.recipient_id, c.parent_uei,
                          basis, conf)


def match_recipient(our_name, our_uei, candidates):
    if our_uei:                       # UEI is authoritative — trust it over name
        for c in candidates:
            if c.uei and c.uei.upper() == our_uei.upper():
                return _hit(c, "uei", 1.0)
        return RecipientMatch("no_match", reject_reasons=[f"uei_no_candidate_match:{our_uei}"],
                              candidate_ueis=[c.uei for c in candidates])
    t = parse(our_name)
    hits = [c for c in candidates if not _name_reject(t, c.name)]
    if len(hits) == 1:
        return _hit(hits[0], "name", 0.9)
    if len(hits) > 1:
        return RecipientMatch("ambiguous", confidence=0.5,
                              reject_reasons=[f"{len(hits)} name matches"],
                              candidate_ueis=[c.uei for c in hits])
    return RecipientMatch("no_match",
                          reject_reasons=sorted({x for c in candidates
                                                 for x in _name_reject(t, c.name)}),
                          candidate_ueis=[c.uei for c in candidates])
