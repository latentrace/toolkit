"""Contract tests for wt.dossier, the read-only dossier projector, on the demo graph.

Frozen fixture only: tests/fixtures/dossier_demo/ is demo/data/ under the names CanonSource.from_dir reads, with a
hand-written coverage matrix, and tests/fixtures/dossier_demo/_build.py regenerates it. The behavioural tests are the
oracle (chip rule, spot rows, line syntax, the 8 fidelity checks). The two byte-identity tests are the regression
lock against inspected goldens.
"""
import csv
from pathlib import Path

import pytest

from wt.dossier import claims, classify, counts
from wt.dossier.loader import CanonSource, Subgraph, load_subgraph
from wt.dossier.projector import project

FIX = Path(__file__).parent / "fixtures" / "dossier_demo"
CANARY = Path(__file__).parent / "fixtures" / "dossier_section_canary.csv"
COMPILED = "2026-06-15"          # fixed, so the goldens are byte-stable
ANCHOR = "P90001"
SUBJECT = "Avery Lindqvist"

# Spot rows read off the demo graph. The chip is source-type driven, never tier-driven:
#   E90002  P90001->O90002 HOLDS_POSITION  ground_truth  S90001=official_record   -> [[Primary]]
#   E90008  P90001->O90003 HOLDS_INTEREST_IN corroborated S90002, a primary filing -> [[Primary]]
#   E90019  P90004->P90001 RELATED_TO      lead, no source                         -> [[Inferred]], suppressed
#   E90006  P90005->P90001 APPOINTED       ground_truth  (the subject is the OBJECT) -> appointment
#   E90015  P90001->O90206 DONATED_TO      ground_truth  S90013=campaign filing    -> [[Primary]] donation
EXPECT_CLAIM_ROWS = 19 + 3


@pytest.fixture(scope="module")
def src():
    return CanonSource.from_dir(FIX)


@pytest.fixture(scope="module")
def proj(src):
    return project(ANCHOR, src, compiled=COMPILED)


@pytest.fixture(scope="module")
def by_edge(proj):
    out = {}
    for r in proj.claim_rows:
        for eid in r["edge_ids"].split(";"):
            out[eid] = r
    return out


# ---------- subgraph load (an empty subgraph is a join bug, a stop) ----------

def test_subgraph_non_empty(src):
    sg = load_subgraph(ANCHOR, src)
    assert sg.subject["id"] == ANCHOR
    assert sg.subject["name"] == SUBJECT
    assert len(sg.core_edges) == 19
    assert len(sg.leaf_edges) == 3


def test_claim_sheet_non_empty(proj):
    assert len(proj.claim_rows) == EXPECT_CLAIM_ROWS
    cols = ["claim_id", "subject_anchor", "statement", "claim_type", "node_ids",
            "edge_ids", "source_ids", "tier", "has_primary_source", "chip",
            "section", "evidence_note"]
    assert list(proj.claim_rows[0].keys()) == cols


# ---------- chip rule: source-type driven (pure function, all branches) ----------
# has_primary -> [[Primary]]; else a resolvable secondary -> [[Secondary]]; else
# [[Inferred]]; a legal hold overrides everything. Tier does not map to the chip.

def test_chip_primary():
    assert claims.chip_for(has_primary=True, has_secondary=False, held=False) == "[[Primary]]"

def test_chip_primary_wins_over_secondary():
    assert claims.chip_for(has_primary=True, has_secondary=True, held=False) == "[[Primary]]"

def test_chip_secondary():
    assert claims.chip_for(has_primary=False, has_secondary=True, held=False) == "[[Secondary]]"

def test_chip_inferred_when_no_source():
    assert claims.chip_for(has_primary=False, has_secondary=False, held=False) == "[[Inferred]]"

def test_chip_held_overrides_everything():
    assert claims.chip_for(has_primary=True, has_secondary=True, held=True) == "[[Do Not Publish]]"

def test_retired_chips_never_emitted(proj):
    for retired in ("[[Confirmed]]", "[[Inference]]", "[[Alleged]]"):
        assert retired not in proj.content_md, retired
        assert all(r["chip"] != retired for r in proj.claim_rows), retired


# ---------- source-type helpers: a docket token resolves as a secondary source ----------

def test_has_secondary_source_recognizes_courtlistener_docket():
    assert claims.has_secondary_source(["CL:12345"], {}) is True
    assert claims.has_primary_source(["CL:12345"], {}) is False
    # a bare unresolved source id is neither primary nor a resolvable secondary
    assert claims.has_secondary_source(["S90999"], {}) is False


# ---------- chip spot rows on the fixture ----------

def test_spot_primary_row(by_edge):
    r = by_edge["E90002"]
    assert r["tier"] == "ground_truth"
    assert r["has_primary_source"] == "True"
    assert r["chip"] == "[[Primary]]"

def test_spot_corroborated_primary_is_primary_not_queued(proj, by_edge):
    # corroborated with a primary source is [[Primary]] directly, and it is not in the
    # research queue, which lists only [[Inferred]] (unsourced) edges.
    r = by_edge["E90008"]
    assert r["tier"] == "corroborated"
    assert r["has_primary_source"] == "True"
    assert r["chip"] == "[[Primary]]"
    rq_edges = {e for w in proj.research_queue for e in w["edge_ids"].split(";")}
    assert "E90008" not in rq_edges

def test_spot_lead_row_suppressed_from_body(proj, by_edge):
    # E90019 is a lead edge: it keeps a source-type chip in the full sheet but does not
    # render as a body claim (lead and tentative are suppressed).
    r = by_edge["E90019"]
    assert r["tier"] == "lead"
    assert r["chip"] in ("[[Primary]]", "[[Secondary]]", "[[Inferred]]")
    assert r["statement"] not in claims.rendered_statements(proj.content_md)


# ---------- research queue: every [[Inferred]] edge ----------

def test_research_queue_lists_only_inferred_edges(proj):
    q = proj.research_queue
    assert q, "the demo graph holds one unsourced edge"
    for r in q:
        assert r["chip"] == "[[Inferred]]"
        assert set(r.keys()) == set(claims.RESEARCH_QUEUE_COLUMNS)
    assert {r["statement"] for r in q} == {"Ines Varga is related to Avery Lindqvist."}
    assert claims.research_queue_csv(q).startswith(",".join(claims.RESEARCH_QUEUE_COLUMNS))


# ---------- canon edge direction preserved (polarity is an invariant) ----------

def test_direction_preserved_when_subject_is_object(by_edge):
    # E90006: P90005 --APPOINTED--> P90001. The subject renders as the object, not reordered.
    r = by_edge["E90006"]
    assert not r["statement"].startswith(SUBJECT)
    assert SUBJECT in r["statement"]


# ---------- content.md in the dossier's line syntax ----------

def test_content_md_line_syntax(proj):
    md = proj.content_md
    assert md.startswith("---\n")                       # frontmatter block
    assert "\nsubject: %s\n" % SUBJECT in md
    assert "\n# %s" % SUBJECT in md                     # cover title (one #)
    assert "This document synthesizes" in md            # methodology lead-in (required)
    assert "\n## 1. " in md                             # first numbered section
    assert "[[" in md and "]]" in md                    # confidence chips present

def test_content_md_every_rendered_statement_traces_to_a_row(proj):
    statements = {r["statement"] for r in proj.claim_rows}
    rendered = claims.rendered_statements(proj.content_md)
    assert rendered, "no rendered claims found"
    assert rendered <= statements


# ---------- the 8-check fidelity gate (hard red) ----------

def test_fidelity_gate_all_green(proj):
    rep = proj.fidelity
    assert len(rep.checks) == 8
    failed = [c.name for c in rep.checks if not c.ok]
    assert rep.ok, f"fidelity checks failed: {failed}"


# ---------- regression lock: byte-identical claim sheet and content.md ----------

def _read_golden(name):
    with open(FIX / name, encoding="utf-8", newline="") as f:
        return f.read()

def test_claim_sheet_byte_identical(proj):
    assert claims.claim_sheet_csv(proj.claim_rows) == _read_golden("golden_claim_sheet.csv")

def test_content_md_byte_identical(proj):
    assert proj.content_md == _read_golden("golden_content.md")


# ---------- section-routing canary: office-holding routes by TARGET class ----------
# Synthetic frozen rows (tests/fixtures/dossier_section_canary.csv) drive the real
# build_claim_sheet path through a hand-built Subgraph, locking (claim_type, section)
# and the [SECTION_UNKNOWN] flag for every routing branch.

_EDGE_COLS = ["edge_id", "source", "target", "relationship_canonical",
              "original_verb", "role", "post", "tier", "Q", "R", "F", "C",
              "confidence_score", "source_ids", "startDate", "endDate", "status",
              "extraction_method", "lead_type", "notes"]
_NODE_RESOLUTION_KEYS = ("leiCode", "registrationNumber", "taxNumber",
                         "external_ids", "key_identifier")


def _canary_rows():
    with open(CANARY, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


_ROUTING_FLAGS = ("[SECTION_UNKNOWN]", "[ER_REVIEW]")


def _synthetic_subgraph(canary):
    """One subject and one neighbour node and one edge per canary row. A 'source' row wires the subject to the
    neighbour, which carries the classification under test. A 'target' row wires the neighbour to the subject, so
    the office-holding edge points at the subject."""
    subject = {"id": ANCHOR, "name": "Subject", "classification": ""}
    subject.update({k: "" for k in _NODE_RESOLUTION_KEYS})
    nodes = {ANCHOR: subject}
    core = []
    for row in canary:
        cid = row["case_id"]
        nid = f"N{cid}"
        nnode = {"id": nid, "name": f"Node{cid}",
                 "classification": row["target_classification"]}
        nnode.update({k: "" for k in _NODE_RESOLUTION_KEYS})
        nodes[nid] = nnode
        edge = {c: "" for c in _EDGE_COLS}
        if row["subject_role"] == "target":
            src, tgt = nid, ANCHOR
        else:
            src, tgt = ANCHOR, nid
        edge.update({"edge_id": f"CAN{cid}", "source": src, "target": tgt,
                     "relationship_canonical": row["relationship_canonical"],
                     "original_verb": row["relationship_canonical"],
                     "tier": "ground_truth"})
        core.append(edge)
    return Subgraph(anchor=ANCHOR, subject=subject, nodes=nodes, deals={},
                    documents={}, core_edges=core, leaf_edges=[])


def test_section_canary_routes_claim_type_and_section():
    canary = _canary_rows()
    assert len(canary) == 12, "canary fixture must hold the 12 contract rows"
    sg = _synthetic_subgraph(canary)
    rows = {r["edge_ids"]: r for r in claims.build_claim_sheet(sg)}
    for c in canary:
        r = rows[f"CAN{c['case_id']}"]
        ctx = (f"case {c['case_id']} ({c['subject_role']} "
               f"{c['relationship_canonical']} -> "
               f"{c['target_classification'] or '<empty>'})")
        assert r["claim_type"] == c["expect_claim_type"], f"{ctx} claim_type"
        assert r["section"] == c["expect_section"], f"{ctx} section"
        for flag in _ROUTING_FLAGS:
            assert (flag in r["evidence_note"]) == (c["expect_flag"] == flag), (
                f"{ctx} flag {flag}")


# ---------- office-holding edges pointing at the subject ----------

def test_subject_as_target_appointed_routes_to_appointment(by_edge):
    r = by_edge["E90006"]
    assert r["claim_type"] == "appointment"
    assert r["section"] == "REVOLVING DOOR / CONFLICTS"
    assert "[SECTION_UNKNOWN]" not in r["evidence_note"]
    assert "[ER_REVIEW]" not in r["evidence_note"]


# ---------- donation amounts: parse the FEC tag, never synthesize ----------

def test_parse_fec_amount_pure():
    note = "[FEC ...: ... -> A Committee (C00000000); total=$36,400 across 2 receipts ...]"
    assert classify.parse_fec_amount(note) == 36400
    assert classify.parse_fec_amount("no tag here") is None  # tag-less -> count-only
    assert classify.parse_fec_amount("") is None

def test_donation_amount_baked_into_statement(by_edge):
    r = by_edge["E90015"]
    assert r["claim_type"] == "donation"
    assert r["statement"].endswith("($2,500).")
    assert r["source_ids"]

def test_donation_total_traces_and_renders(proj):
    total, sourced, n = counts.donation_amounts(proj.subgraph)
    assert (total, sourced, n) == (2500, 1, 1)
    assert "$2,500 total across 1 sourced" in proj.content_md


# ---------- personal litigation: the subject named individually ----------

def test_personal_litigation_overlay_and_render(proj):
    sg = proj.subgraph
    assert {e["edge_id"] for e in sg.lit_personal_edges} == {"E90012"}
    assert all(e["source"] == ANCHOR for e in sg.lit_personal_edges)
    row = {r["edge_id"]: r for r in claims.personal_litigation_rows(sg)}["E90012"]
    assert row["chip"] == "[[Primary]]"
    assert row["case"] == "Harrow Mills Corp v. Northmarch Harbor Commission"
    assert row["disposition"] == "dismissed for lack of standing"
    md = proj.content_md
    assert "**Personally named:**" in md
    assert ("- [[Primary]] Harrow Mills Corp v. Northmarch Harbor Commission "
            "(src: S90009; S90010; NAMED_IN; dismissed for lack of standing)") in md


def test_a_subject_with_no_firm_level_case_gets_no_firm_level_summary(proj):
    s = counts.litigation_summary(proj.subgraph)
    assert s.cases == 0 and s.via == ""
    md = proj.content_md
    assert "### Litigation\n" in md
    assert "cases on record" not in md
    assert "(src: CL:" not in md


# ---------- coverage: the summary box, recomputed from the matrix ----------

def test_source_coverage_section_rendered(proj):
    md = proj.content_md
    assert "## 6. COVERAGE AND GAPS" in md
    assert "### Coverage and gaps" in md
    assert "Records found and held" in md
    assert "Searched and proven zero" in md
    assert "internal QA artifact (coverage_matrix.csv)" in md

def test_coverage_verdicts_equal_matrix(proj):
    sg = proj.subgraph
    assert sg.coverage_rows, "coverage matrix not loaded"
    for line in counts.format_coverage_summary(sg.coverage_rows):
        assert line in proj.content_md
    assert counts.format_coverage_sowhat(sg.coverage_rows) in proj.content_md
    held, absent = counts.coverage_split(sg.coverage_rows)
    assert len(held) == 3 and len(absent) == 3
    assert {r["verdict"] for r in sg.coverage_rows} == {"PRESENT", "ABSENT"}


# ---------- section and prose design ----------

def test_revolving_door_section_merged(proj):
    md = proj.content_md
    assert "## 3. REVOLVING DOOR / CONFLICTS" in md
    assert "NETWORK & APPOINTMENTS" not in md
    assert "ORGANIZATIONAL & NONPROFIT AFFILIATIONS" not in md
    assert "Avery Lindqvist holds a position at [Northmarch Harbor Commission" in md

def test_every_numbered_section_opens_with_a_sowhat(proj):
    from wt.checkers import prose
    assert prose.sowhat_violations(proj.content_md) == []

def test_power_map_ranked_with_why_lines(proj):
    md = proj.content_md
    pm = md.split("## 5. POWER MAP", 1)[1].split("## 6.", 1)[0]
    assert "Why this edge:" in pm
    # the litigation neighbour does not double-render in the power map
    assert "Harrow Mills Corp v. Northmarch Harbor Commission" not in pm

def test_count_lines_use_plain_english_relations(proj):
    md = proj.content_md
    assert "positions held" in md and "contributions" in md
    assert "HELD_POSITION_AT" not in md
    assert "DONATED_TO" not in md


# ---------- the gate stays at 8 checks, green ----------

def test_fidelity_still_eight_checks_green(proj):
    assert len(proj.fidelity.checks) == 8
    assert proj.fidelity.ok
