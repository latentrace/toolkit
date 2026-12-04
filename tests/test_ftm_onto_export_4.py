"""the canon verb leads `role` on every Representation and every
Directorship the projector emits, then the edge's own role when it has one ("put
the verb in role on Representation and Directorship too"). That covers the four verb buckets and
the Directorship the office-holding classifier picks; Employment and Membership from the same
classifier do not move.

Fixture: tests/fixtures/ftm_onto_export_4/, invented nodes and edges. No canon.
"""
from pathlib import Path

import pytest

from wt.dossier.loader import CanonSource, Subgraph, _read
from wt.ftm_export import model_spec
from wt.ftm_export.project import project_subgraph

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "ftm_onto_export_4"
REFERENCE = ROOT / "docs" / "ftm_model_reference.md"


@pytest.fixture(scope="module")
def export():
    src = CanonSource.from_dir(FIX)
    nodes = {n["id"]: n for n in _read(src.nodes)}
    sg = Subgraph(anchor="P99401", subject=nodes["P99401"], nodes=nodes, deals={},
                  documents={x["id"]: x for x in _read(src.documents)},
                  core_edges=_read(src.edges), leaf_edges=_read(src.edges_leaf))
    return project_subgraph(sg, {}, True)


def _ent(export, cid):
    return {e["id"]: e for e in export.entities}[f"wt-{cid}"]


def _flags(export, edge_id):
    return {a["edge_id"]: a["flags"] for a in export.audit}[edge_id]


# --- Representation: forward (agent = canon source) and inverted (REPRESENTED_BY) -----------
@pytest.mark.parametrize("edge,role,agent,client", [
    ("E99401", ["LOBBIED_FOR"], "O99401", "O99402"),
    ("E99402", ["LOBBIED_FOR", "registrant"], "O99401", "O99403"),
    ("E99403", ["REGISTERED_FARA_FOR"], "O99404", "P99401"),
    ("E99404", ["REGISTERED_FARA_FOR", "fara_agent"], "O99404", "P99402"),
    ("E99405", ["REPRESENTED_BY"], "O99405", "P99401"),
    ("E99406", ["REPRESENTED_BY", "counsel"], "O99405", "P99402"),
    ("E99407", ["REGISTERED_AGENT"], "O99412", "O99402"),
])
def test_representation_carries_the_verb_first_in_role(export, edge, role, agent, client):
    e = _ent(export, edge)
    assert e["schema"] == "Representation"
    assert e["properties"]["role"] == role
    assert e["properties"]["agent"] == [f"wt-{agent}"]       # the route did not move
    assert e["properties"]["client"] == [f"wt-{client}"]


def test_lobbying_fara_and_counsel_no_longer_export_alike(export):
    roles = {_ent(export, x)["properties"]["role"][0] for x in ("E99401", "E99403", "E99405", "E99407")}
    assert roles == {"LOBBIED_FOR", "REGISTERED_FARA_FOR", "REPRESENTED_BY", "REGISTERED_AGENT"}


# --- Directorship: the verb buckets ---------------------------------------------------------
@pytest.mark.parametrize("edge,role,director,org", [
    ("E99408", ["GENERAL_PARTNER_OF"], "O99406", "O99407"),
    ("E99409", ["GENERAL_PARTNER_OF", "managing general partner"], "O99406", "O99408"),
    ("E99410", ["MANAGED_BY"], "O99409", "O99407"),
    ("E99411", ["MANAGED_BY", "investment manager"], "O99409", "O99408"),
    ("E99412", ["TRUSTEE_OF", "trustee"], "P99404", "O99411"),
])
def test_directorship_carries_the_verb_first_in_role(export, edge, role, director, org):
    e = _ent(export, edge)
    assert e["schema"] == "Directorship"
    assert e["properties"]["role"] == role
    assert e["properties"]["director"] == [f"wt-{director}"]
    assert e["properties"]["organization"] == [f"wt-{org}"]


# --- Directorship: the office-holding classifier ---------------------------------------------
def test_former_office_directorship_says_former_by_its_verb(export):
    e = _ent(export, "E99413")
    assert e["schema"] == "Directorship"
    assert e["properties"]["role"] == ["HELD_POSITION_AT", "Director"]
    assert "endDate" not in e["properties"]
    assert "FORMER_NO_ENDDATE" in _flags(export, "E99413")


def test_current_office_directorship_says_current_by_its_verb(export):
    e = _ent(export, "E99414")
    assert e["schema"] == "Directorship"
    assert e["properties"]["role"] == ["HOLDS_POSITION", "board director"]


def test_employment_and_membership_from_the_classifier_carry_the_verb(export):
    # moved by an earlier job ("Employment and Membership get the verb too")
    emp, mem = _ent(export, "E99415"), _ent(export, "E99416")
    assert emp["schema"] == "Employment" and emp["properties"]["role"] == ["HOLDS_POSITION", "analyst"]
    assert mem["schema"] == "Membership" and mem["properties"]["role"] == ["HELD_POSITION_AT"]


# --- the offline gate ------------------------------------------------------------------------
def test_role_is_gated_on_both_schemata_in_the_installed_model_reference():
    text = REFERENCE.read_text(encoding="utf-8")
    for schema in ("Representation", "Directorship"):
        assert (schema, "role") in model_spec.GATE_PROPS
        assert schema in model_spec.EDGE_ROLE_SCHEMAS
        block = text.split(f"\n## {schema}\n", 1)[1].split("\n## ", 1)[0]
        assert "| `role` | string |" in block
