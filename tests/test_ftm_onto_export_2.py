"""the Documentation verb survives in `role`, the three held routes
(Debt, FARA Representation, inverted SUBSIDIARY_OF Ownership) are wired, a canon case node
projects as FtM CourtCase with its parties on CourtCaseParty, and the dossier types the three
the verbs of an earlier job. Every new term is read from docs/ftm_model_reference.md (the offline gate).

Fixture: tests/fixtures/ftm_onto_export_2/, invented nodes and edges. No canon.
"""
import csv
import re
from pathlib import Path

import pytest

from wt.dossier import classify
from wt.dossier.loader import CanonSource, Subgraph, _read
from wt.ftm_export import model_spec
from wt.ftm_export.project import project_subgraph, route

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "ftm_onto_export_2"
REFERENCE = ROOT / "docs" / "ftm_model_reference.md"
VOCAB = ROOT / "inputs" / "vocab" / "relationship_canonical.csv"
NEW_SCHEMATA = ("Debt", "CourtCase", "CourtCaseParty")


@pytest.fixture(scope="module")
def export():
    src = CanonSource.from_dir(FIX)
    nodes = {n["id"]: n for n in _read(src.nodes)}
    sg = Subgraph(anchor="P99101", subject=nodes["P99101"], nodes=nodes, deals={},
                  documents={x["id"]: x for x in _read(src.documents)},
                  core_edges=_read(src.edges), leaf_edges=_read(src.edges_leaf))
    return project_subgraph(sg, {}, True)


def _ent(export, cid):
    return {e["id"]: e for e in export.entities}[f"wt-{cid}"]


def _flags(export, edge_id):
    return {a["edge_id"]: a["flags"] for a in export.audit}[edge_id]


# --- 1. the Documentation verb rides `role` ---------------------------
def test_authored_and_named_in_stay_apart_with_an_empty_role(export):
    a, n = _ent(export, "E99101"), _ent(export, "E99102")
    assert a["schema"] == n["schema"] == "Documentation"
    assert a["properties"]["role"] == ["AUTHORED"]
    assert n["properties"]["role"] == ["NAMED_IN"]
    assert a["properties"]["document"] == ["wt-S99101"] and a["properties"]["entity"] == ["wt-P99101"]


def test_documentation_keeps_the_edge_role_after_the_verb(export):
    assert _ent(export, "E99103")["properties"]["role"] == ["CONTRIBUTING_AUTHOR", "lead author"]


# --- 2. F-canary: the three held routes ------------------------------------------------------
def test_has_liability_with_is_debt_debtor_to_creditor(export):
    e = _ent(export, "E99104")
    assert e["schema"] == "Debt"
    assert e["properties"]["debtor"] == ["wt-O99101"]
    assert e["properties"]["creditor"] == ["wt-O99102"]
    assert "role" not in e["properties"]            # Debt carries no role in the model


def test_registered_fara_for_is_representation_agent_to_client(export):
    e = _ent(export, "E99105")
    assert e["schema"] == "Representation"
    assert e["properties"]["agent"] == ["wt-O99103"]
    assert e["properties"]["client"] == ["wt-P99103"]
    assert e["properties"]["role"] == ["REGISTERED_FARA_FOR", "fara_agent"]


def test_subsidiary_of_is_ownership_parent_owns_child(export):
    e = _ent(export, "E99106")
    assert e["schema"] == "Ownership"
    assert e["properties"]["owner"] == ["wt-O99105"]
    assert e["properties"]["asset"] == ["wt-O99104"]
    assert _ent(export, "O99104")["schema"] == "Company"   # an owned Organization is a Company


# --- 4. F-court: case nodes are CourtCase, parties ride CourtCaseParty ---------------------
def test_a_court_party_target_is_a_courtcase(export):
    assert _ent(export, "O99106")["schema"] == "CourtCase"
    assert _ent(export, "O99106")["properties"]["name"] == ["Doe v. Example Debtor LLC"]


def test_a_litigation_event_with_no_party_edge_is_a_courtcase(export):
    assert _ent(export, "O99107")["schema"] == "CourtCase"


def test_any_other_event_stays_event(export):
    assert _ent(export, "O99108")["schema"] == "Event"
    assert _ent(export, "E99110")["schema"] == "UnknownLink"


def test_defendant_is_courtcaseparty_with_the_verb_in_role(export):
    e = _ent(export, "E99107")
    assert e["schema"] == "CourtCaseParty"
    assert e["properties"]["party"] == ["wt-O99101"]
    assert e["properties"]["case"] == ["wt-O99106"]
    assert e["properties"]["role"] == ["DEFENDANT"]


def test_plaintiff_keeps_the_edge_role_after_the_verb(export):
    e = _ent(export, "E99108")
    assert e["schema"] == "CourtCaseParty"
    assert e["properties"]["role"] == ["PLAINTIFF", "lead plaintiff"]


def test_case_to_party_edge_falls_to_unknownlink_by_the_range_guard(export):
    e = _ent(export, "E99109")
    assert e["schema"] == "UnknownLink"
    assert e["properties"]["role"] == ["PLAINTIFF"]
    assert "RANGE_TO_UNKNOWNLINK:CourtCaseParty:case" in _flags(export, "E99109")


def test_route_reaches_courtcaseparty_on_a_courtcase_target():
    for verb in ("DEFENDANT", "PLAINTIFF", "PARTY_TO", "ARGUED_IN"):
        assert route(verb, "Person", "CourtCase") == "CourtCaseParty", verb
        assert route(verb, "Organization", "Event") == "UnknownLink", verb


# --- 3. dossier typing ----------------------------------------------------------------------
@pytest.mark.parametrize("verb", ["FAMILY_OF", "ASSOCIATE_OF", "ORGANIZER_OF"])
def test_new_verbs_are_typed_relationship_in_code_and_vocabulary(verb):
    assert classify.claim_type_for_edge(verb, "") == ("relationship", None)
    assert classify.verb_phrase(verb)[1] is False
    with open(VOCAB, encoding="utf-8", newline="") as f:
        row = {r["pref_label"]: r for r in csv.DictReader(f)}[verb]
    assert row["claim_type"] == "relationship"
    assert row["code_claim_type"] == "relationship"


# --- the offline gate -----------------------------------------------------------------------
def _reference_props():
    out, cur = {}, None
    for line in REFERENCE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## (\w+)$", line)
        if m:
            cur = m.group(1)
            out[cur] = [set(), None]
            continue
        if cur is None:
            continue
        m = re.match(r"^- \*\*Edge:\*\* source=`(\w+)` target=`(\w+)`", line)
        if m:
            out[cur][1] = (m.group(1), m.group(2))
        m = re.match(r"^\| `(\w+)` \|", line)
        if m:
            out[cur][0].add(m.group(1))
    return out


def test_new_terms_are_in_the_installed_model_reference(export):
    ref = _reference_props()
    for schema in NEW_SCHEMATA:
        assert schema in ref and schema in model_spec.GATE_SCHEMATA, schema
        props, edge = ref[schema]
        if edge:
            assert model_spec.EDGE_ENDPOINTS[schema] == edge, schema
            assert model_spec.GATE_EDGE_ENDPOINTS[schema] == edge, schema
        for sch, prop in model_spec.GATE_PROPS:
            if sch == schema:
                assert prop in props, (schema, prop)
    assert ("CourtCaseParty", "role") in model_spec.GATE_PROPS
    for e in export.entities:
        if e["schema"] in NEW_SCHEMATA:
            for prop in e["properties"]:
                assert prop in ref[e["schema"]][0], (e["schema"], prop)
