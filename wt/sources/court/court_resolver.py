"""CourtListener gate (pure).

match_docket: descriptive labels vs formal captions -> score on distinctive
proper-noun overlap; auto-match only on a unique best, else surface candidates.
match_graph_node: tie a docket party to an existing graph node by core-token
equality (works for orgs and full-name persons). Never invents a match.

Token-parse core (ROMAN / tokenizer / numeral test) delegates to
wt.sources._base.names; the constant sets below are court policy and stay here.
The distinctive-overlap scoring gate is court-specific and stays local."""
from dataclasses import dataclass, field
from typing import List

from wt.sources._base.names import ROMAN, is_numeral, tokenize

FORM_TOKENS = {"inc", "incorporated", "corp", "corporation", "co", "llc", "llp",
               "ltd", "lp", "company", "llp", "plc"}
GENERIC = {"the", "of", "a", "and", "for"}
# tokens that carry no entity signal in a case caption
LITIG_STOP = {"v", "vs", "et", "al", "lawsuit", "case", "suit", "litigation",
              "matter", "dispute", "sec", "doj", "dod", "dow", "united", "states",
              "securities", "exchange", "commission", "department"}


def _toks(s):
    return tokenize(s)


def _core(name):
    return {t for t in _toks(name) if t not in FORM_TOKENS and t not in GENERIC
            and not is_numeral(t)}


def _distinctive(label):
    return {t for t in _core(label) if t not in LITIG_STOP and len(t) > 2}


@dataclass
class Docket:
    docket_id: str
    case_name: str
    court: str = ""
    docket_number: str = ""
    date_filed: str = ""


@dataclass
class DocketMatch:
    status: str = "no_match"      # matched | review | ambiguous | no_match
    docket_id: str = ""
    case_name: str = ""
    court: str = ""
    docket_number: str = ""
    confidence: float = 0.0
    candidate_ids: List[str] = field(default_factory=list)


@dataclass
class NodeMatch:
    status: str = "no_match"
    node_id: str = ""
    name: str = ""
    schema: str = ""
    candidate_ids: List[str] = field(default_factory=list)


def match_docket(our_label, candidates):
    d = _distinctive(our_label)
    if not d or not candidates:
        return DocketMatch("no_match", candidate_ids=[c.docket_id for c in candidates])
    scored = [(len(d & _core(c.case_name)), c) for c in candidates]
    best = max(s for s, _ in scored)
    if best == 0:
        return DocketMatch("no_match", candidate_ids=[c.docket_id for c in candidates])
    top = [c for s, c in scored if s == best]
    if len(top) == 1:
        c = top[0]
        return DocketMatch("matched", c.docket_id, c.case_name, c.court,
                           c.docket_number, round(best / max(len(d), 1), 2))
    return DocketMatch("ambiguous", confidence=0.5,
                       candidate_ids=[c.docket_id for c in top])


def build_node_index(nodes):
    idx = {}
    cand = nodes[nodes["schema"].isin(["Person", "Organization"])]
    for _, r in cand.iterrows():
        idx.setdefault(frozenset(_core(r["name"])), []).append((r["id"], r["name"], r["schema"]))
    return idx


def match_graph_node(party_name, nodes):
    """nodes may be a DataFrame (built once) or a prebuilt index dict from
    build_node_index (fast path for the driver)."""
    pc = frozenset(_core(party_name))
    if not pc:
        return NodeMatch("no_match")
    idx = nodes if isinstance(nodes, dict) else build_node_index(nodes)
    hits = idx.get(pc, [])
    if len(hits) == 1:
        return NodeMatch("matched", hits[0][0], hits[0][1], hits[0][2])
    if len(hits) > 1:
        return NodeMatch("ambiguous", candidate_ids=[h[0] for h in hits])
    return NodeMatch("no_match")
