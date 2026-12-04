"""the parity report counts every node schema the projector emits.

A hand-written set of node schemata can lag the projector: one that lists Event and not
CourtCase drops a relabelled case node out of the count, and the report reads as node loss.
The count is derived from the gated schemata, less the edge schemata, Document and Identification.

Fixtures: tests/fixtures/ftm_onto_export_2/ (invented, 11 nodes, two exported as CourtCase), and
an inline invented subgraph for Airplane and CryptoWallet, since no committed fixture file
carries either. No canon.
"""
from pathlib import Path
from types import SimpleNamespace

import pytest

from wt.dossier.loader import CanonSource, Subgraph, _read
from wt.ftm_export import model_spec, validate
from wt.ftm_export.project import project_node, project_subgraph

FIX = Path(__file__).parent / "fixtures" / "ftm_onto_export_2"


def _fixture_sg():
    src = CanonSource.from_dir(FIX)
    nodes = {n["id"]: n for n in _read(src.nodes)}
    return Subgraph(anchor="P99101", subject=nodes["P99101"], nodes=nodes, deals={},
                    documents={x["id"]: x for x in _read(src.documents)},
                    core_edges=_read(src.edges), leaf_edges=_read(src.edges_leaf))


@pytest.fixture(scope="module")
def fixture_parity():
    sg = _fixture_sg()
    export = project_subgraph(sg, {}, True)
    return sg, export, validate.build_parity(sg, export)


def test_court_case_nodes_count_as_ftm_nodes(fixture_parity):
    sg, export, rep = fixture_parity
    assert sum(1 for e in export.entities if e["schema"] == "CourtCase") == 2
    assert rep.rows["ftm_nodes"] == rep.rows["canon_nodes"] == len(sg.nodes) == 11
    assert "FtM node entities                : 11\n" in rep.text_report


def test_every_entity_falls_in_exactly_one_parity_bucket(fixture_parity):
    _, export, rep = fixture_parity
    r = rep.rows
    assert r["ftm_nodes"] + r["ftm_edges"] + r["ftm_docs"] + r["identifications"] == r["ftm_entities"]


def _asset_sg():
    nodes = {
        "P99301": {"id": "P99301", "schema": "Person", "name": "Owner O"},
        "O99301": {"id": "O99301", "schema": "Security", "subtype_legacy": "aircraft",
                  "name": "Jet J"},
        "O99302": {"id": "O99302", "schema": "Security", "subtype_legacy": "crypto_wallet",
                  "name": "Wallet W",
                  "external_ids": "ETH:0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"},
    }
    return SimpleNamespace(anchor="P99301", nodes=nodes, documents={}, deals={},
                           core_edges=[], leaf_edges=[])


def test_airplane_and_crypto_wallet_count_as_ftm_nodes():
    sg = _asset_sg()
    export = project_subgraph(sg, {})
    schemas = {e["id"]: e["schema"] for e in export.entities}
    assert schemas["wt-O99301"] == "Airplane" and schemas["wt-O99302"] == "CryptoWallet"
    rep = validate.build_parity(sg, export)
    assert rep.rows["ftm_nodes"] == rep.rows["canon_nodes"] == 3


def test_every_node_schema_the_projector_returns_is_counted():
    # drift guard: a node schema the projector can return must be in the counted set
    counted = validate.ftm_node_schemas()
    returned = {model_spec.security_schema(n, s, t)[0]
                for n, s, t in [("x", "aircraft", False), ("x", "crypto_wallet", False),
                                ("U S bank cash", "", False), ("Acme Common Stock", "", False),
                                ("Ranch land parcel", "", False), ("Thing", "", False)]}
    for sch, extra in [("Person", {}), ("Event", {}),
                       ("Organization", {"external_ids": "CIK:0000000001"}),
                       ("Organization", {"classification": next(iter(model_spec.GOV_CLASSIFICATIONS))}),
                       ("Organization", {})]:
        node = {"id": "O99399", "schema": sch, "name": "N", **extra}
        returned.add(project_node(node, SimpleNamespace(nodes={}), [])[1])
    returned |= {"CourtCase", "Position"}
    assert {"Airplane", "CryptoWallet", "Company", "PublicBody", "BankAccount",
            "Security", "RealEstate", "Asset"} <= returned
    assert returned <= counted
    assert not counted & (set(model_spec.EDGE_ENDPOINTS) | {"Document", "Identification"})
