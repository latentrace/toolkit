"""Canaries for wt.graph.path_grade: a chain of hops is graded by
its weakest hop, and a hop that rests on a name alone, or on a vendor's possibly-same-as link,
caps the whole chain at lead. The edges here are fictional dicts in canon's column names; the CLI
test reads the frozen small canary (no live canon)."""
import pathlib

import pytest

from wt.graph import path_grade as pg

CANARY = pathlib.Path(__file__).parent / "fixtures" / "canary_small"


def _edge(eid, a, b, tier, method="manual", lead_type="NONE", sources="S1"):
    return {"edge_id": eid, "source": a, "target": b, "relationship_canonical": "OWNS",
            "tier": tier, "extraction_method": method, "lead_type": lead_type,
            "source_ids": sources}


def test_the_floor_is_the_weakest_hop():
    g = pg.grade_path([pg.edge_hop(_edge("E1", "P1", "O1", "ground_truth")),
                       pg.edge_hop(_edge("E2", "O1", "O2", "lead"))])
    assert g["floor"] == "lead" and g["weakest"] == ["E2"]


def test_a_name_only_identity_hop_caps_the_path_at_lead():
    g = pg.grade_path([pg.edge_hop(_edge("E1", "P1", "O1", "ground_truth")),
                       pg.identity_hop("P1", "P9", "name"),
                       pg.edge_hop(_edge("E3", "P9", "O7", "ground_truth"))])
    assert g["floor"] == "lead"
    assert g["weakest"] == ["same:P1=P9:name"]
    assert any("name" in n for n in g["notes"])


def test_a_vendor_possibly_same_as_hop_caps_the_path_at_lead():
    hop = pg.staged_hop({"hop_id": "V1", "source": "O1", "target": "O5", "relationship": "possibly_same_as",
                         "tier": "corroborated", "basis": "vendor_psa"})
    g = pg.grade_path([pg.edge_hop(_edge("E1", "P1", "O1", "ground_truth")), hop])
    assert g["floor"] == "lead" and g["weakest"] == ["V1"]


def test_a_derived_edge_caps_at_corroborated():
    g = pg.grade_path([pg.edge_hop(_edge("E1", "P1", "O1", "ground_truth", method="derived_from_deal"))])
    assert g["floor"] == "corroborated" and g["hops"][0]["basis"] == "derived"


def test_an_edge_that_cites_no_record_caps_at_lead():
    g = pg.grade_path([pg.edge_hop(_edge("E1", "P1", "O1", "corroborated", lead_type="MISSING_SOURCE",
                                         sources=""))])
    assert g["floor"] == "lead" and g["hops"][0]["basis"] == "unsourced"


def test_a_missing_source_flag_on_an_edge_that_cites_a_document_does_not_cap_it():
    # canon's lead_type flag outlived the citations added after it (925 of 938 cite one)
    g = pg.grade_path([pg.edge_hop(_edge("E1", "P1", "O1", "tentative", lead_type="MISSING_SOURCE",
                                         sources="S90279"))])
    assert g["floor"] == "tentative" and g["hops"][0]["basis"] == "record"


def test_an_identity_hop_by_identifier_keeps_its_tier():
    g = pg.grade_path([pg.edge_hop(_edge("E1", "P1", "O1", "ground_truth")),
                       pg.identity_hop("O1", "O8", "identifier")])
    assert g["floor"] == "corroborated" and g["hops"][1]["basis"] == "identity_identifier"


def test_a_chain_whose_hops_do_not_meet_is_refused():
    with pytest.raises(ValueError, match="breaks"):
        pg.grade_path([pg.edge_hop(_edge("E1", "P1", "O1", "ground_truth")),
                       pg.edge_hop(_edge("E2", "O7", "O8", "ground_truth"))])


def test_hop_tokens_parse_and_a_bad_token_is_refused():
    assert pg.parse_identity("same:P1=P2:name") == ("P1", "P2", "identity_name_only")
    assert pg.parse_identity("same:O1=O2:identifier") == ("O1", "O2", "identity_identifier")
    for bad in ("same:P1:name", "same:P1=P2:vibes", "P1=P2"):
        with pytest.raises(ValueError):
            pg.parse_identity(bad)


def test_an_unknown_tier_is_refused():
    with pytest.raises(ValueError, match="tier"):
        pg.grade_path([pg.edge_hop(_edge("E1", "P1", "O1", "confirmed"))])


def test_the_cli_grades_a_canon_path_over_a_directory(capsys):
    rc = pg.main(["--dir", str(CANARY), "E90002", "E90032"])
    out = capsys.readouterr().out
    out.encode("ascii")
    assert rc == 0 and "floor lead" in out and "E90032" in out
