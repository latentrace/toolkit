"""Lead-radar derive (Lead_Radar_v2_Spec P0; built 2026-08-05). Pins the selector
language, the records-held semantics, the composition sort key (the spec's own
signal-dark fallback), and the spec hard-nos as code: no hand-set numbers, the
held-off exception, redirects never count as evidence, an off-ladder tier is
counted rather than hidden. Frozen synthetic frames only; never reads
live canonical. ASCII-only.
"""
import importlib.util
import pathlib

_DR = pathlib.Path(__file__).resolve().parents[1] / "tools" / "board" / "derive_lead_radar.py"
_spec = importlib.util.spec_from_file_location("derive_lead_radar", _DR)
dr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dr)


EDGES = [
    {"edge_id": "E1", "source": "P1", "target": "O9", "relationship_canonical": "DONATED_TO",
     "tier": "ground_truth", "source_ids": "S1"},
    {"edge_id": "E2", "source": "P1", "target": "O8", "relationship_canonical": "DONATED_TO",
     "tier": "corroborated", "source_ids": "S2"},
    {"edge_id": "E3", "source": "P1", "target": "O7", "relationship_canonical": "OWNS",
     "tier": "tentative", "source_ids": ""},
    {"edge_id": "E4", "source": "O5", "target": "O6", "relationship_canonical": "SUBSIDIARY_OF",
     "tier": "tentative", "source_ids": "S9;S2"},
    {"edge_id": "E5", "source": "P1", "target": "O9", "relationship_canonical": "NODE_REDIRECT_OF",
     "tier": "ground_truth", "source_ids": "S1"},
    {"edge_id": "E6", "source": "O5", "target": "O4", "relationship_canonical": "PARTY_TO",
     "tier": "tentative", "source_ids": "CL:1234"},
]
DOCS = [
    {"id": "S1", "name": "Senate roll call", "doc_type": "official_record"},
    {"id": "S2", "name": "News writeup", "doc_type": "news_article"},
]


# --- selector language -------------------------------------------------------

def test_selector_nodes_and_verbs():
    got = dr.select_edges(EDGES, [{"nodes": ["P1"], "verbs": ["DONATED_TO"]}])
    assert [e["edge_id"] for e in got] == ["E1", "E2"]


def test_selector_nodes_all_verbs_excludes_redirects():
    got = dr.select_edges(EDGES, [{"nodes": ["P1"], "verbs": []}])
    # E5 is NODE_REDIRECT_OF: a redirect is bookkeeping, never evidence.
    assert [e["edge_id"] for e in got] == ["E1", "E2", "E3"]


def test_selector_cites():
    got = dr.select_edges(EDGES, [{"cites": ["S2"]}])
    assert [e["edge_id"] for e in got] == ["E2", "E4"]


def test_selector_clauses_union_and_dedupe():
    got = dr.select_edges(EDGES, [{"nodes": ["P1"], "verbs": ["DONATED_TO"]},
                                  {"cites": ["S2"]}])
    assert [e["edge_id"] for e in got] == ["E1", "E2", "E4"]


# --- record semantics --------------------------------------------------------

def test_record_status_resolves_primary_and_secondary():
    held, recs = dr.record_status(EDGES[0], {d["id"]: d for d in DOCS})
    assert held is True and recs == [("Senate roll call (S1)", "Primary")]
    held2, recs2 = dr.record_status(EDGES[1], {d["id"]: d for d in DOCS})
    assert held2 is True and recs2[0][1] == "Secondary"


def test_record_status_courtlistener_docket_named_and_secondary():
    # named form, but STILL Secondary: the claims.py rule (a docket reference is
    # resolvable, not a primary record we hold) governs here too.
    held, recs = dr.record_status(EDGES[5], {})
    assert held is True and recs == [("Federal court docket 1234 (CourtListener)", "Secondary")]


def test_record_status_placeholder_and_derived_reference_hold_nothing():
    docs = {"S7": {"id": "S7", "name": "bundle", "doc_type": "derived_reference"},
            "S8": {"id": "S8", "name": "PLACEHOLDER pending pull", "doc_type": "official_record"}}
    held, recs = dr.record_status({"source_ids": "S7;S8"}, docs)
    assert held is False and recs == []


def test_selector_nodes_and_cites_intersect():
    # AND within a clause: S2 is cited by E2 (P1-incident) and E4 (not P1-incident);
    # the intersection keeps a widely-cited document from dragging foreign edges in.
    got = dr.select_edges(EDGES, [{"nodes": ["P1"], "cites": ["S2"]}])
    assert [e["edge_id"] for e in got] == ["E2"]


def test_record_status_unresolvable_holds_nothing():
    # a bare/unknown source_id is an internal pointer, not a held record.
    held, recs = dr.record_status({"source_ids": "S90404"}, {d["id"]: d for d in DOCS})
    assert held is False and recs == []


# --- per-lead derive ---------------------------------------------------------

def _lead(**over):
    base = {"id": "t", "title": "T", "short": "T", "pkg": "P",
            "rung": {"label": "open q", "class": "open"}, "high_stakes": True,
            "selector": [{"nodes": ["P1"], "verbs": []}],
            "so_what": "sw", "verify_via": "vv"}
    base.update(over)
    return base


def test_derive_lead_histogram_ratio_and_sort_key():
    docs = {d["id"]: d for d in DOCS}
    got = dr.derive_lead(_lead(), EDGES, docs)
    # E1 gt, E2 corr, E3 tentative-unsourced
    assert got["hist"] == {"ground_truth": 1, "corroborated": 1, "tentative": 1, "lead": 0}
    assert got["total"] == 3 and got["held"] == 2
    assert got["verified_pct"] == 67 and got["sort_key"] == 33
    assert got["held_primary"] == 1
    # the unsourced edge surfaces as an internal pointer in the drawer
    assert any("internal pointer" in r[0] for r in got["records"])


def test_high_stakes_flag_suppressed_on_settled_rung():
    docs = {d["id"]: d for d in DOCS}
    open_lead = dr.derive_lead(_lead(), EDGES, docs)
    settled = dr.derive_lead(_lead(rung={"label": "done", "class": "settled"}),
                             EDGES, docs)
    assert open_lead["high_stakes_flag"] is True
    assert settled["high_stakes_flag"] is False


def test_off_ladder_tier_counted_not_hidden():
    edges = [{"edge_id": "E9", "source": "P1", "target": "O2",
              "relationship_canonical": "OWNS", "tier": "verified", "source_ids": ""}]
    got = dr.derive_lead(_lead(), edges, {})
    assert got["off_ladder"] == 1
    assert sum(got["hist"].values()) == 0


# --- full derive -------------------------------------------------------------

def test_derive_excludes_held_off_and_ranks_by_sort_key():
    registry = {"leads": [
        _lead(id="a", selector=[{"nodes": ["P1"], "verbs": ["DONATED_TO"]}]),  # all verified
        _lead(id="b", selector=[{"cites": ["S9"]}]),                            # all tentative
        _lead(id="held", held_off=True, selector=[]),
    ]}
    got = dr.derive(registry, EDGES, DOCS)
    assert got["held_off"] == ["held"]
    assert [ld["id"] for ld in got["leads"]] == ["b", "a"]   # unverified share ranks first
    assert got["signal"]["dark"] is True
