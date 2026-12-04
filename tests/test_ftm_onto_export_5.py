"""the canon verb leads `role` on every Ownership the projector emits,
then the edge's own role when it has one ("put the verb in role on Ownership too").
That covers the forward OWNERSHIP_VERBS branch, the inverted OWNERSHIP_INVERT_VERBS branch
(PORTFOLIO_COMPANY_OF, SUBSIDIARY_OF) and the leaf UNDERLYING_ASSET_OF inversion. Employment and
Membership are not part of the decision and do not move; the range-guard fallback is unchanged.

Fixture: tests/fixtures/ftm_onto_export_5/, invented nodes and edges. No canon.
"""
from pathlib import Path

import pytest

from wt.dossier.loader import CanonSource, Subgraph, _read
from wt.ftm_export import model_spec
from wt.ftm_export.project import project_subgraph

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "ftm_onto_export_5"
REFERENCE = ROOT / "docs" / "ftm_model_reference.md"


@pytest.fixture(scope="module")
def export():
    src = CanonSource.from_dir(FIX)
    nodes = {n["id"]: n for n in _read(src.nodes)}
    sg = Subgraph(anchor="P99501", subject=nodes["P99501"], nodes=nodes, deals={},
                  documents={x["id"]: x for x in _read(src.documents)},
                  core_edges=_read(src.edges), leaf_edges=_read(src.edges_leaf))
    return project_subgraph(sg, {}, True)


def _ent(export, cid):
    return {e["id"]: e for e in export.entities}[f"wt-{cid}"]


def _audit(export, edge_id):
    return {a["edge_id"]: a for a in export.audit}[edge_id]


# --- forward: owner = canon source ------------------------------------------------------------
@pytest.mark.parametrize("edge,role,owner,asset", [
    ("E99501", ["OWNS"], "P99501", "O99502"),
    ("E99502", ["OWNS", "sole member"], "P99501", "O99501"),
    ("E99503", ["FORMERLY_OWNED"], "P99501", "O99503"),
    ("E99504", ["FORMERLY_OWNED", "founder"], "P99501", "O99503"),
    ("E99505", ["HOLDS_ASSET"], "P99501", "X9501"),
    ("E99506", ["HOLDS_ASSET", "account_holder"], "P99501", "X9502"),
    ("E99507", ["SPOUSE_HOLDS_ASSET"], "P99502", "X9501"),
])
def test_forward_ownership_carries_the_verb_first_in_role(export, edge, role, owner, asset):
    e = _ent(export, edge)
    assert e["schema"] == "Ownership"
    assert e["properties"]["role"] == role
    assert e["properties"]["owner"] == [f"wt-{owner}"]       # the route did not move
    assert e["properties"]["asset"] == [f"wt-{asset}"]
    assert _audit(export, edge)["polarity"] == "FORWARD"


def test_former_ownership_is_told_by_its_verb_with_or_without_an_end_date(export):
    undated, dated = _ent(export, "E99503")["properties"], _ent(export, "E99504")["properties"]
    assert "endDate" not in undated and undated["role"][0] == "FORMERLY_OWNED"
    assert dated["endDate"] == ["2024-06-30"] and dated["startDate"] == ["2019-01-01"]
    assert "FORMER_OWNERSHIP" in _audit(export, "E99503")["flags"]


def test_owns_and_formerly_owned_and_spouse_holdings_no_longer_export_alike(export):
    roles = {_ent(export, x)["properties"]["role"][0] for x in ("E99501", "E99503", "E99505", "E99507")}
    assert roles == {"OWNS", "FORMERLY_OWNED", "HOLDS_ASSET", "SPOUSE_HOLDS_ASSET"}


# --- inverted: owner = canon target -----------------------------------------------------------
@pytest.mark.parametrize("edge,role,owner,asset", [
    ("E99508", ["PORTFOLIO_COMPANY_OF"], "O99504", "O99505"),
    ("E99509", ["PORTFOLIO_COMPANY_OF", "minority_investor"], "O99504", "O99502"),
    ("E99510", ["SUBSIDIARY_OF"], "O99506", "O99507"),
    ("E99511", ["SUBSIDIARY_OF", "wholly owned"], "O99506", "O99501"),
])
def test_inverted_ownership_carries_the_verb_first_in_role(export, edge, role, owner, asset):
    e = _ent(export, edge)
    assert e["schema"] == "Ownership"
    assert e["properties"]["role"] == role
    assert e["properties"]["owner"] == [f"wt-{owner}"]
    assert e["properties"]["asset"] == [f"wt-{asset}"]
    assert _audit(export, edge)["polarity"] == "INVERT"


# --- leaf: UNDERLYING_ASSET_OF inverts --------------------------------------------------------
@pytest.mark.parametrize("edge,role,owner,asset", [
    ("E99515", ["UNDERLYING_ASSET_OF"], "P99501", "X9503"),
    ("E99516", ["UNDERLYING_ASSET_OF", "indirect_through_fund"], "O99504", "X9502"),
])
def test_leaf_underlying_asset_carries_the_verb_first_in_role(export, edge, role, owner, asset):
    e = _ent(export, edge)
    assert e["schema"] == "Ownership"
    assert e["properties"]["role"] == role
    assert e["properties"]["owner"] == [f"wt-{owner}"]
    assert e["properties"]["asset"] == [f"wt-{asset}"]
    assert "LEAF_INVERT" in _audit(export, edge)["flags"]


# --- what does not move -----------------------------------------------------------------------
def test_the_range_guard_fallback_carries_the_verb_once(export):
    e = _ent(export, "E99512")                       # OWNS with a Person as the asset
    assert e["schema"] == "UnknownLink"
    assert e["properties"]["role"] == ["OWNS", "nominee"]
    assert "RANGE_TO_UNKNOWNLINK:Ownership:asset" in _audit(export, "E99512")["flags"]


def test_employment_and_membership_from_the_classifier_carry_the_verb(export):
    # moved by an earlier job ("Employment and Membership get the verb too")
    emp, mem = _ent(export, "E99513"), _ent(export, "E99514")
    assert emp["schema"] == "Employment" and emp["properties"]["role"] == ["HOLDS_POSITION", "analyst"]
    assert mem["schema"] == "Membership" and mem["properties"]["role"] == ["HELD_POSITION_AT"]


# --- the offline gate -------------------------------------------------------------------------
def test_ownership_role_is_gated_in_the_installed_model_reference():
    assert ("Ownership", "role") in model_spec.GATE_PROPS
    assert "Ownership" in model_spec.EDGE_ROLE_SCHEMAS
    text = REFERENCE.read_text(encoding="utf-8")
    block = text.split("\n## Ownership\n", 1)[1].split("\n## ", 1)[0]
    assert "| `role` | string |" in block
