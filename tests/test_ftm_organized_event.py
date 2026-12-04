"""an organizer of an event folds into FtM's own Event:organizer.

ORGANIZER_OF names the organizer on a formation filing. Organizing an event is another sense, and FtM's Event carries
it as a property, `organizer` (range LegalEntity, docs/ftm_model_reference.md `## Event`), so the verb ORGANIZED_EVENT
exports as that property and never as an edge entity. 
Fixture: tests/fixtures/ftm_organized_event/, invented nodes and edges. No canon.
"""
import csv
import re
from pathlib import Path

import pytest

from wt.dossier import classify
from wt.dossier.loader import CanonSource, Subgraph, _read
from wt.ftm_export import model_spec, validate
from wt.ftm_export.project import project_subgraph, route

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "ftm_organized_event"
REFERENCE = ROOT / "docs" / "ftm_model_reference.md"
VOCAB = ROOT / "inputs" / "vocab" / "relationship_canonical.csv"


def _sg():
    src = CanonSource.from_dir(FIX)
    nodes = {n["id"]: n for n in _read(src.nodes)}
    return Subgraph(anchor="P99301", subject=nodes["P99301"], nodes=nodes, deals={},
                    documents={x["id"]: x for x in _read(src.documents)},
                    core_edges=_read(src.edges), leaf_edges=_read(src.edges_leaf))


@pytest.fixture(scope="module")
def export():
    return project_subgraph(_sg(), {}, True)


def _ents(export):
    return {e["id"]: e for e in export.entities}


def _audit(export, edge_id):
    return {a["edge_id"]: a for a in export.audit}[edge_id]


def _vocab():
    with open(VOCAB, encoding="utf-8", newline="") as f:
        return {r["pref_label"]: r for r in csv.DictReader(f)}


def test_both_organizers_fold_into_the_event_organizer(export):
    event = _ents(export)["wt-O99302"]
    assert event["schema"] == "Event"
    assert event["properties"]["organizer"] == ["wt-O99301", "wt-P99301"]
    for eid in ("E99301", "E99302"):
        assert f"wt-{eid}" not in _ents(export)
        a = _audit(export, eid)
        assert (a["ftm_schema"], a["polarity"], a["flags"]) == (
            "Event:organizer", "FOLDED", "FOLDED_INTO_EVENT_ORGANIZER")
        assert a["ftm_id"] == "wt-O99302"
    assert export.stats["edges_folded_event_organizer"] == 2


def test_an_organizer_outside_legalentity_stays_a_flagged_unknownlink(export):
    e = _ents(export)["wt-E99303"]
    assert e["schema"] == "UnknownLink"
    assert e["properties"]["role"][0] == "ORGANIZED_EVENT"
    assert "RANGE_TO_UNKNOWNLINK:Event:organizer" in _audit(export, "E99303")["flags"]
    assert "wt-O99303" not in _ents(export)["wt-O99302"]["properties"]["organizer"]


def test_an_organizer_edge_into_a_non_event_or_a_court_case_is_a_plain_unknownlink(export):
    assert _ents(export)["wt-O99305"]["schema"] == "CourtCase"
    for eid in ("E99304", "E99305"):
        e = _ents(export)[f"wt-{eid}"]
        assert e["schema"] == "UnknownLink"
        flags = _audit(export, eid)["flags"]
        assert "VERB_UNMAPPED" not in flags and "RANGE_TO_UNKNOWNLINK" not in flags, (eid, flags)


@pytest.mark.parametrize("src", ["Person", "Organization", "Company", "PublicBody"])
def test_route_names_the_event_organizer_for_a_legal_entity(src):
    assert route("ORGANIZED_EVENT", src, "Event") == "Event:organizer"


def test_route_keeps_the_unknownlink_off_the_event():
    assert route("ORGANIZED_EVENT", "Asset", "Event") == "UnknownLink"
    assert route("ORGANIZED_EVENT", "Person", "Organization") == "UnknownLink"
    assert route("ORGANIZED_EVENT", "Person", "CourtCase") == "UnknownLink"
    assert route("ORGANIZER_OF", "Person", "Event") == "UnknownLink"     # the formation sense is unchanged


def test_the_parity_reconcile_counts_the_organizer_and_licence_folds():
    """F2: a folded edge emits no edge entity, so the reconcile adds each fold back, the licence fold among them."""
    sg = _sg()
    res = project_subgraph(sg, {}, True)
    assert res.stats["edges_folded_license_authority"] == 1
    rep = validate.build_parity(sg, res)
    assert rep.rows["edge_reconcile_ok"] is True, rep.text_report
    assert "2 folded (Event:organizer)" in rep.text_report
    assert "1 folded (License:authority)" in rep.text_report
    assert rep.rows["edges_folded_event_organizer"] == 2
    assert rep.rows["edges_folded_license_authority"] == 1


def test_the_vocabulary_row_is_active_and_kept_apart_from_the_formation_sense():
    v = _vocab()
    row = v["ORGANIZED_EVENT"]
    assert row["status"] == "active"
    assert (row["ftm_edge"], row["ftm_direction"]) == ("Event:organizer", "as_stored")
    assert (row["claim_type"], row["code_claim_type"]) == ("relationship", "relationship")
    assert set(row["alt_labels"].split("|")) == {"organiser", "event_organizer", "event_organiser"}
    assert "formation" in row["scope_note"] and "ORGANIZER_OF" in row["scope_note"]
    others = {a for k, r in v.items() if k != "ORGANIZED_EVENT" for a in r["alt_labels"].split("|") if a}
    assert not others & set(row["alt_labels"].split("|"))


def test_the_spec_gates_the_property_with_its_range():
    assert ("Event", "organizer") in model_spec.GATE_PROPS
    assert model_spec.ENDPOINT_RANGES[("Event", "organizer")] == "LegalEntity"
    assert "ORGANIZED_EVENT" in model_spec.EVENT_ORGANIZER_VERBS
    assert "ORGANIZED_EVENT" in model_spec.UNKNOWNLINK_VERBS


def test_the_property_is_in_the_installed_model_reference():
    """The offline gate: `organizer` is a property of Event in the reference, with an entity type."""
    text = REFERENCE.read_text(encoding="utf-8")
    event = text.split("\n## Event\n", 1)[1].split("\n## ", 1)[0]
    assert re.search(r"^\| `organizer` \| entity \|", event, re.M), "Event:organizer is not in the reference"


def test_the_dossier_types_the_verb():
    assert classify.VERB_CLAIM_TYPE["ORGANIZED_EVENT"] == classify.RELATIONSHIP
