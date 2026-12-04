"""A decision-model second look at the near-miss check.

Phase 0 (wt.graph.near_miss) blocks on shared name tokens and identifiers, so a duplicate whose
name shares no core token with canon's spelling comes back CLEAR: "Meridian Harbour Logistic"
against "Meridian Harbor Logistics Co" is two token substitutions apart. This pass asks the model,
for each finding, whether the candidate and a neighbour are the same entity.

The one rule, from the amendment of 2026-10-05: the model may raise a disposition and
never lower one.
  * a CLEAR whose best neighbour scores at or above ESCALATE becomes REVIEW, basis
    `jev_neighbour:p=<p>`, with that neighbour as near_id;
  * LINK, HOLD and REVIEW keep their disposition, near_id and basis whatever the model says, and
    gain `jev_p` (and `jev_near`) to order the review queue by;
  * a low probability clears nothing. Identity stays with adjudication
    (lt-entity-resolution); this pass decides what a person looks at first.

Neighbours for a finding with no near_id: the NEIGHBOURS same-schema names closest to the
candidate by difflib ratio over the folded tokens (wt.sources._base.names), aliases included, at
or above CUTOFF. The state sent is the two records' non-empty fields, no node id and no graph.
"""
from __future__ import annotations

import difflib

from wt.decide.client import noul
from wt.graph import near_miss as nm
from wt.sources._base import names

ESCALATE = 0.5
NEIGHBOURS = 5
CUTOFF = 0.6
QID = "same_entity"
RECORD_FIELDS = ("name", "alias", "schema", "legalForm", "jurisdiction", "country",
                 "incorporationDate", "address", "leiCode", "taxNumber", "registrationNumber",
                 "cikCode", "uniqueEntityId", "innCode", "ogrnCode")
CAND_KEYS = ("cik", "lei", "ein", "ticker", "pfid", "uei")
INSTRUCTIONS = ("Do `candidate_record` and `existing_record` describe the same real-world "
                "organization or person? Related entities are different entities: a parent and its "
                "subsidiary, a fund and its general partner or manager, numbered funds of one family, "
                "an LP and an LLC of the same name, and two people who share a name.")
YES = "One entity described twice: a spelling, abbreviation, transliteration or legal-form variant."
NO = "Two different entities, including related ones or namesakes."


def _record(row, fields):
    return {f: str(row.get(f, "") or "").strip() for f in fields if str(row.get(f, "") or "").strip()}


def candidate_record(cand):
    return _record(cand, RECORD_FIELDS + CAND_KEYS)


def existing_record(row):
    return _record(row, RECORD_FIELDS)


def question():
    return {QID: noul(INSTRUCTIONS, yes=YES, no=NO)}


def _folded(name):
    return " ".join(names.tokenize(name or ""))


class _NeighbourIndex:
    """Folded name (and each alias) -> node ids, per schema key."""

    def __init__(self, nodes):
        self.rows = {}
        self.by_schema = {}
        for _, row in nodes.iterrows():
            nid = str(row.get("id", "") or "").strip()
            if not nid:
                continue
            self.rows[nid] = row
            key = nm._schema_key(row.get("schema"))
            bucket = self.by_schema.setdefault(key, {})
            for n in [row.get("name", "")] + nm._aliases(row):
                f = _folded(n)
                if f:
                    bucket.setdefault(f, set()).add(nid)

    def near(self, cand, k=NEIGHBOURS, cutoff=CUTOFF):
        folded = _folded(cand.get("name", ""))
        if not folded:
            return []
        schema = nm._schema_key(cand.get("schema"))
        buckets = [self.by_schema.get(schema, {})] if schema else list(self.by_schema.values())
        out = []
        for bucket in buckets:
            for hit in difflib.get_close_matches(folded, list(bucket), n=k, cutoff=cutoff):
                for nid in sorted(bucket[hit]):
                    if nid not in out:
                        out.append(nid)
        return out[:k]


def annotate(findings, candidates, nodes, decider, escalate=ESCALATE, stats=None,
             purpose="near_miss"):
    """Return `findings` with `jev_p` and `jev_near` set; CLEAR may rise to REVIEW, nothing falls."""
    cands = {str(c.get("cand_id", "") or ""): c for c in candidates}
    index = _NeighbourIndex(nodes)
    q = question()
    stats = stats if stats is not None else {}

    def ask(cand, nid):
        d = decider.decide({"candidate_record": candidate_record(cand),
                            "existing_record": existing_record(index.rows[nid])}, q, purpose=purpose)
        stats["calls"] = stats.get("calls", 0) + 1
        stats["input_tokens"] = stats.get("input_tokens", 0) + d.input_tokens
        stats["cost_usd"] = stats.get("cost_usd", 0.0) + d.cost_usd
        return d.noul(QID)

    for f in findings:
        cand = cands.get(f.cand_id) or {"name": f.cand_name}
        f.jev_p, f.jev_near = None, ""
        if f.near_id and f.near_id in index.rows:
            f.jev_p, f.jev_near = ask(cand, f.near_id), f.near_id
            continue
        best = None
        for nid in index.near(cand):
            p = ask(cand, nid)
            if best is None or p > best[0]:
                best = (p, nid)
        if best is None:
            continue
        f.jev_p, f.jev_near = best
        if f.disposition == "CLEAR" and best[0] >= escalate:
            row = index.rows[best[1]]
            f.disposition, f.near_id = "REVIEW", best[1]
            f.near_name = str(row.get("name", "") or "")
            f.basis = f"jev_neighbour:p={best[0]:.2f}"
    return findings


def to_report_df(findings):
    """near_miss.to_report_df plus `jev_p` and `jev_near`."""
    df = nm.to_report_df(findings)
    df["jev_p"] = [("" if getattr(f, "jev_p", None) is None else round(f.jev_p, 4)) for f in findings]
    df["jev_near"] = [getattr(f, "jev_near", "") or "" for f in findings]
    return df
