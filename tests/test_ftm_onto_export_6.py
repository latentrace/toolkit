"""the canon verb leads `role` on every Employment and Membership the
projector emits, then the edge's own role when it has one ("Employment and
Membership get the verb too"). Both come from the office-holding branch through
model_spec.office_edge_schema, the role-less OFFICE_MEMBERSHIP_FALLBACK included. Directorship
already carried the verb; Occupancy carries `status`, not `role`, and does not
move; the range-guard fallback is unchanged.

Fixture: tests/fixtures/ftm_onto_export_6/, invented nodes and edges. No canon.
"""
from pathlib import Path

import pytest

from wt.dossier.loader import CanonSource, Subgraph, _read
from wt.ftm_export import model_spec
from wt.ftm_export.project import project_subgraph

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "ftm_onto_export_6"
REFERENCE = ROOT / "docs" / "ftm_model_reference.md"


@pytest.fixture(scope="module")
def export():
    src = CanonSource.from_dir(FIX)
    nodes = {n["id"]: n for n in _read(src.nodes)}
    sg = Subgraph(anchor="P99601", subject=nodes["P99601"], nodes=nodes, deals={},
                  documents={x["id"]: x for x in _read(src.documents)},
                  core_edges=_read(src.edges), leaf_edges=_read(src.edges_leaf))
    return project_subgraph(sg, {}, True)


def _ent(export, cid):
    return {e["id"]: e for e in export.entities}[f"wt-{cid}"]


def _audit(export, edge_id):
    return {a["edge_id"]: a for a in export.audit}[edge_id]


# --- Employment: employee = canon source --------------------------------------------------------
@pytest.mark.parametrize("edge,role,employee,employer", [
    ("E99601", ["HOLDS_POSITION", "analyst"], "P99601", "O99601"),
    ("E99602", ["HELD_POSITION_AT", "vice president"], "P99601", "O99602"),
    ("E99603", ["RESIGNED", "CFO"], "P99601", "O99602"),
])
def test_employment_carries_the_verb_first_in_role(export, edge, role, employee, employer):
    e = _ent(export, edge)
    assert e["schema"] == "Employment"
    assert e["properties"]["role"] == role
    assert e["properties"]["employee"] == [f"wt-{employee}"]     # the route did not move
    assert e["properties"]["employer"] == [f"wt-{employer}"]
    assert _audit(export, edge)["polarity"] == "FORWARD"


def test_employment_keeps_its_status_and_dates_beside_the_verb(export):
    current, former = _ent(export, "E99601")["properties"], _ent(export, "E99602")["properties"]
    assert current["status"] == ["active"]
    assert former["startDate"] == ["2019-01-01"] and former["endDate"] == ["2024-06-30"]


def test_a_former_employment_with_no_end_date_is_told_by_its_verb(export):
    assert _ent(export, "E99603")["properties"]["role"][0] == "RESIGNED"
    assert "endDate" not in _ent(export, "E99603")["properties"]
    assert "FORMER_NO_ENDDATE" in _audit(export, "E99603")["flags"]


# --- Membership: member = canon source, the fallback included ----------------------------------
@pytest.mark.parametrize("edge,role,member,org", [
    ("E99604", ["HOLDS_POSITION", "member"], "P99602", "O99603"),
    ("E99605", ["HELD_POSITION_AT"], "P99602", "O99604"),
    ("E99606", ["FIRED", "volunteer"], "P99602", "O99604"),
])
def test_membership_carries_the_verb_first_in_role(export, edge, role, member, org):
    e = _ent(export, edge)
    assert e["schema"] == "Membership"
    assert e["properties"]["role"] == role
    assert e["properties"]["member"] == [f"wt-{member}"]
    assert e["properties"]["organization"] == [f"wt-{org}"]
    assert _audit(export, edge)["polarity"] == "FORWARD"
    assert "OFFICE_MEMBERSHIP_FALLBACK" in _audit(export, edge)["flags"]   # the flag stays


def test_the_roleless_fallback_membership_gains_the_verb_as_its_only_role(export):
    assert _ent(export, "E99605")["properties"]["role"] == ["HELD_POSITION_AT"]


# --- what does not move -----------------------------------------------------------------------
def test_directorship_still_carries_the_verb_once(export):
    e = _ent(export, "E99607")
    assert e["schema"] == "Directorship"
    assert e["properties"]["role"] == ["HOLDS_POSITION", "board director"]


def test_occupancy_carries_status_and_no_role(export):
    e = _ent(export, "E99608")
    assert e["schema"] == "Occupancy"
    assert e["properties"]["status"] == ["active"]
    assert "role" not in e["properties"]


@pytest.mark.parametrize("edge,role,flag", [
    ("E99609", ["HOLDS_POSITION", "analyst"], "RANGE_TO_UNKNOWNLINK:Employment:employer"),
    ("E99610", ["HOLDS_POSITION"], "RANGE_TO_UNKNOWNLINK:Membership:organization"),
])
def test_the_range_guard_fallback_carries_the_verb_once(export, edge, role, flag):
    e = _ent(export, edge)
    assert e["schema"] == "UnknownLink"
    assert e["properties"]["role"] == role
    assert flag in _audit(export, edge)["flags"]


# --- the offline gate -------------------------------------------------------------------------
def test_role_is_gated_on_both_schemata_in_the_installed_model_reference():
    text = REFERENCE.read_text(encoding="utf-8")
    for schema in ("Employment", "Membership"):
        assert (schema, "role") in model_spec.GATE_PROPS
        assert schema in model_spec.EDGE_ROLE_SCHEMAS
        block = text.split(f"\n## {schema}\n", 1)[1].split("\n## ", 1)[0]
        assert "| `role` | string |" in block
