"""Canaries for the runtime constraints (KO-008 in code).

Two deterministic checks moved from the lt-editorial-judge prose rule into
the dossier fidelity gate, both grounded in a cut finding: a
2016 LLC agreement and a 2018 bank know-your-customer record narrated
as the subject's *current operating role*, both predating a 2024 appointment
and divestment.

  C1 (recency clamp): a present-tense status / role claim whose only supporting
     record predates a known status-changing event (an appointment / divestment /
     resignation) and which lacks a current confirming record is FLAGGED. A claim
     with a current-enough record passes. The sourcing map carries each record's
     date (documents_v2.date) for the temporal check to run.

  C2 (evidence-required): a present-tense or above-lead claim citing NO record (no
     source_id / structured field) FAILS the gate. The same claim with a citation
     passes.

Frozen, synthetic subgraphs only (never live canonical). The helper is the
oracle (unit canaries); run_fidelity is asserted to wire the fold (integration), and
the demo fixture must stay green (the fold must not over-fire).
"""
from pathlib import Path

from wt.dossier import claims, recency
from wt.dossier.fidelity import run_fidelity
from wt.dossier.loader import CanonSource, Subgraph
from wt.dossier.projector import project

ANCHOR = "P90001"

# The edge columns build_claim_sheet / the loader read (mirrors the section canary).
_EDGE_COLS = ["edge_id", "source", "target", "relationship_canonical",
              "original_verb", "role", "post", "tier", "Q", "R", "F", "C",
              "confidence_score", "source_ids", "startDate", "endDate", "status",
              "extraction_method", "lead_type", "notes"]
_NODE_KEYS = ("leiCode", "registrationNumber", "taxNumber", "external_ids",
              "key_identifier")


def _node(nid, name, classification="", resolved=True):
    n = {"id": nid, "name": name, "classification": classification,
         "jurisdiction": ""}
    # a resolved node carries a key so fidelity #8 (powermap_resolved_id_only) is
    # consistent for any RELATIONSHIP rows; our canary uses holding-type verbs, but
    # keep nodes resolved to avoid entangling unrelated checks.
    n.update({k: ("KEY-" + nid if resolved else "") for k in _NODE_KEYS})
    return n


def _edge(eid, source, target, verb, tier, source_ids="", start=""):
    e = {c: "" for c in _EDGE_COLS}
    e.update({"edge_id": eid, "source": source, "target": target,
              "relationship_canonical": verb, "original_verb": verb,
              "tier": tier, "source_ids": source_ids, "startDate": start})
    return e


def _doc(sid, date, doc_type="official_filing"):
    return {"id": sid, "name": sid, "type": "", "doc_type": doc_type,
            "outlet": "", "sourceUrl": "", "archive_url": "", "date": date,
            "tier": "ground_truth", "notes": ""}


def _sg(nodes, core, documents):
    subj = nodes[ANCHOR]
    return Subgraph(anchor=ANCHOR, subject=subj, nodes=nodes, deals={},
                    documents=documents, core_edges=core, leaf_edges=[])


def _body_md(rows, statements):
    """A minimal content.md carrying ONLY the chosen claim statements as body
    chip-lines (`[[chip]] statement`), the exact surface the claim-tracing fidelity
    checks read. No exec-summary region, no 'So what', no '- ' bullets."""
    want = [r for r in rows if r["statement"] in statements]
    lines = ["## 1. HOLDINGS / AFFILIATIONS", ""]
    lines += [f"{r['chip']} {r['statement']}" for r in want]
    return "\n\n".join(lines) + "\n"


# --------------------------------------------------------------------------- C1
# The stale-record scenario: a present-tense CONTROLS ("controls") role on an LLC, sourced
# ONLY to S90446 (2016) + S90447 (2018), against a March-2024 appointment event. No
# current confirming record -> the claim is stale and must be flagged.

def _stale_subgraph(extra_doc=None, extra_sid_on_claim=False):
    nodes = {
        ANCHOR: _node(ANCHOR, "Avery Lindqvist"),
        "O90901": _node("O90901", "Quillmere-related Operating LLC", "holding_co"),
        "P90051": _node("P90051", "Callum Desrosiers"),
    }
    claim_sids = "S90446;S90447" + (";S90448" if extra_sid_on_claim else "")
    core = [
        # the stale present-tense operating role (2016/2018 records only)
        _edge("E90901", ANCHOR, "O90901", "CONTROLS", "corroborated",
              source_ids=claim_sids, start="2016"),
        # the known status-changing event: the March-2024 appointment (subject = object)
        _edge("E90902", "P90051", ANCHOR, "APPOINTED", "corroborated",
              source_ids="S90186", start="3/12/2024"),
    ]
    documents = {
        "S90446": _doc("S90446", "2016", "official_filing"),       # the LLC agreement
        "S90447": _doc("S90447", "2018", "official_record"),       # the bank KYC record
        "S90186": _doc("S90186", "2024-03-18", "official_record"),  # appointment record
    }
    if extra_doc:
        documents[extra_doc[0]] = _doc(*extra_doc)
    return _sg(nodes, core, documents)


_STALE_STMT = "Avery Lindqvist controls Quillmere-related Operating LLC."


def test_c1_recency_flags_stale_present_tense_role():
    sg = _stale_subgraph()
    rows = claims.build_claim_sheet(sg)
    md = _body_md(rows, {_STALE_STMT})
    # the helper (oracle) flags the stale present-tense role
    viol = recency.recency_violations(rows, md, sg)
    flagged = {v.statement for v in viol}
    assert _STALE_STMT in flagged, f"C1 missed the stale role; got {flagged}"


def test_c1_recency_passes_with_current_confirming_record():
    # add a 2024-04 confirming record on the SAME claim -> not stale anymore
    sg = _stale_subgraph(extra_doc=("S90448", "2024-04-01", "official_filing"),
                        extra_sid_on_claim=True)
    rows = claims.build_claim_sheet(sg)
    md = _body_md(rows, {_STALE_STMT})
    viol = recency.recency_violations(rows, md, sg)
    assert _STALE_STMT not in {v.statement for v in viol}, \
        "C1 wrongly flagged a claim carrying a current confirming record"


def test_c1_recency_trips_the_fidelity_gate():
    # the fold wires into run_fidelity: a stale present-tense role makes the gate red
    sg = _stale_subgraph()
    rows = claims.build_claim_sheet(sg)
    md = _body_md(rows, {_STALE_STMT})
    rep = run_fidelity(rows, md, sg)
    assert not rep.ok, "the gate stayed green on a stale present-tense role"
    assert any("stale_recency" in c.detail for c in rep.checks if not c.ok), \
        "no check reported the stale-recency reason"


def test_c1_recency_gate_clean_with_current_record():
    sg = _stale_subgraph(extra_doc=("S90448", "2024-04-01", "official_filing"),
                        extra_sid_on_claim=True)
    rows = claims.build_claim_sheet(sg)
    md = _body_md(rows, {_STALE_STMT})
    rep = run_fidelity(rows, md, sg)
    assert not any("stale_recency" in c.detail for c in rep.checks), \
        "stale-recency reason present though the claim has a current record"


# --------------------------------------------------------------------------- C2
# Evidence-required: a present-tense / above-lead claim citing NO record fails; the
# same claim with a citation passes.

def _uncited_subgraph(with_citation=False):
    nodes = {
        ANCHOR: _node(ANCHOR, "Avery Lindqvist"),
        "O90902": _node("O90902", "Some Operating Company", "holding_co"),
    }
    sids = "S90500" if with_citation else ""
    core = [_edge("E90910", ANCHOR, "O90902", "CONTROLS", "corroborated",
                  source_ids=sids, start="2025")]
    documents = {"S90500": _doc("S90500", "2025", "official_filing")} if with_citation else {}
    return _sg(nodes, core, documents)


_UNCITED_STMT = "Avery Lindqvist controls Some Operating Company."


def test_c2_evidence_required_flags_uncited_above_lead_claim():
    sg = _uncited_subgraph(with_citation=False)
    rows = claims.build_claim_sheet(sg)
    md = _body_md(rows, {_UNCITED_STMT})
    viol = recency.evidence_required_violations(rows, md, sg)
    assert _UNCITED_STMT in {v.statement for v in viol}, \
        "C2 missed an above-lead present-tense claim citing no record"


def test_c2_evidence_required_passes_with_citation():
    sg = _uncited_subgraph(with_citation=True)
    rows = claims.build_claim_sheet(sg)
    md = _body_md(rows, {_UNCITED_STMT})
    viol = recency.evidence_required_violations(rows, md, sg)
    assert _UNCITED_STMT not in {v.statement for v in viol}, \
        "C2 wrongly flagged a claim that carries a citation"


def test_c2_evidence_required_trips_the_fidelity_gate():
    sg = _uncited_subgraph(with_citation=False)
    rows = claims.build_claim_sheet(sg)
    md = _body_md(rows, {_UNCITED_STMT})
    rep = run_fidelity(rows, md, sg)
    assert not rep.ok, "the gate stayed green on an uncited above-lead claim"
    assert any("evidence_required" in c.detail for c in rep.checks if not c.ok), \
        "no check reported the evidence-required reason"


def test_c2_evidence_required_gate_clean_with_citation():
    sg = _uncited_subgraph(with_citation=True)
    rows = claims.build_claim_sheet(sg)
    md = _body_md(rows, {_UNCITED_STMT})
    rep = run_fidelity(rows, md, sg)
    assert not any("evidence_required" in c.detail for c in rep.checks), \
        "evidence-required reason present though the claim is cited"


# ------------------------------------------------------- the fold must not over-fire
# The demo fixture passes the 8-check gate today; folding C1/C2 must keep it
# green (every present-tense rendered claim carries a current-enough, dated record,
# and no rendered claim is uncited).

_FIX = Path(__file__).parent / "fixtures" / "dossier_demo"


def test_demo_fixture_gate_stays_green_with_the_fold():
    proj = project(ANCHOR, CanonSource.from_dir(_FIX), compiled="2026-06-15")
    assert len(proj.fidelity.checks) == 8, "the gate must stay at 8 checks (fold, not add)"
    failed = [c.name for c in proj.fidelity.checks if not c.ok]
    assert proj.fidelity.ok, f"the fold over-fired on the demo fixture: {failed}"
    assert not recency.recency_violations(proj.claim_rows, proj.content_md, proj.subgraph)
    assert not recency.evidence_required_violations(
        proj.claim_rows, proj.content_md, proj.subgraph)
