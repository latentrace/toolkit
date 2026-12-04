"""FEC gates (pure): committee name match + Schedule-A contribution pinning.

A contribution is pinned by donor surname AND amount (the edge's stated amount).
Same amount twice -> ambiguous; amount stated but no receipt matches -> review;
wrong donor -> no_match. Never invents a provenance match.

Tokenization delegates to wt.sources._base.names.tokenize(strip_dots=False)
(fec's mode: no dot-strip, None tolerated). The FORM constant set and the
adjudication gates (amount-pinning) stay local by design."""
import re
from dataclasses import dataclass, field
from typing import List

from wt.sources._base.names import tokenize

FORM = {"inc", "llc", "corp", "co", "committee", "the", "for", "of", "a", "and", "pac"}


def _core(name):
    return {t for t in tokenize(name, strip_dots=False) if t not in FORM}


def _surname(person):
    if "," in person:
        return re.findall(r"[a-z]+", person.split(",")[0].lower())[-1:]
    toks = re.findall(r"[a-z]+", person.lower())
    return toks[-1:] if toks else []


@dataclass
class Committee:
    committee_id: str
    name: str


@dataclass
class Contribution:
    contributor: str
    amount: float
    date: str = ""
    sub_id: str = ""
    image: str = ""
    pdf_url: str = ""


@dataclass
class CommitteeMatch:
    status: str = "no_match"
    committee_id: str = ""
    name: str = ""
    candidate_ids: List[str] = field(default_factory=list)


@dataclass
class ContribMatch:
    status: str = "no_match"      # matched | ambiguous | review | no_match
    sub_id: str = ""
    image: str = ""
    pdf_url: str = ""
    amount: float = 0.0
    date: str = ""
    contributor: str = ""
    candidate_subs: List[str] = field(default_factory=list)


def match_committee(our_name, candidates):
    c = _core(our_name)
    hits = [k for k in candidates if _core(k.name) == c]
    if len(hits) == 1:
        return CommitteeMatch("matched", hits[0].committee_id, hits[0].name)
    if len(hits) > 1:
        return CommitteeMatch("ambiguous", candidate_ids=[k.committee_id for k in hits])
    # fall back to subset (acronyms/extra tokens): our tokens subset of candidate
    sub = [k for k in candidates if c and c <= _core(k.name)]
    if len(sub) == 1:
        return CommitteeMatch("matched", sub[0].committee_id, sub[0].name)
    return CommitteeMatch("no_match", candidate_ids=[k.committee_id for k in candidates])


def match_contribution(donor_name, amount, candidates):
    sn = _surname(donor_name)
    same_donor = [c for c in candidates if _surname(c.contributor) == sn and sn]
    if not same_donor:
        return ContribMatch("no_match")
    if amount:
        amt_hits = [c for c in same_donor if round(c.amount) == round(amount)]
        if len(amt_hits) == 1:
            c = amt_hits[0]
            return ContribMatch("matched", c.sub_id, c.image, c.pdf_url, c.amount,
                                c.date, c.contributor)
        if len(amt_hits) > 1:
            return ContribMatch("ambiguous", candidate_subs=[c.sub_id for c in amt_hits])
        return ContribMatch("review", candidate_subs=[c.sub_id for c in same_donor])
    if len(same_donor) == 1:
        c = same_donor[0]
        return ContribMatch("matched", c.sub_id, c.image, c.pdf_url, c.amount, c.date, c.contributor)
    return ContribMatch("ambiguous", candidate_subs=[c.sub_id for c in same_donor])
