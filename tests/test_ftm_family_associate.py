"""FAMILY_OF, ASSOCIATE_OF and ORGANIZER_OF project to the FtM schemata their vocabulary rows
name, and every term the new routes emit is in the installed-model
reference (the offline gate; live_gate.py re-checks it on a local machine).

Fixture: tests/fixtures/ftm_family_associate/, four invented nodes and four edges. No canon.
"""
import re
from pathlib import Path

import pytest

from wt.dossier.loader import CanonSource, load_subgraph
from wt.ftm_export import model_spec
from wt.ftm_export.project import build_export

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "ftm_family_associate"
REFERENCE = ROOT / "docs" / "ftm_model_reference.md"
# the edge schemata this job wired (section 4 rule (a) routes and the two new verbs)
NEW_SCHEMATA = ("Family", "Associate", "Documentation")


@pytest.fixture(scope="module")
def export():
    return build_export("P99001", CanonSource.from_dir(FIX))


def _edge(export, edge_id):
    return {e["id"]: e for e in export.entities}[f"wt-{edge_id}"]


def _audit(export, edge_id):
    return {a["edge_id"]: a for a in export.audit}[edge_id]


def _flags(export, edge_id):
    return {a["edge_id"]: a["flags"] for a in export.audit}[edge_id]


def test_family_of_is_family_with_the_kin_term(export):
    e = _edge(export, "E99001")
    assert e["schema"] == "Family"
    p = e["properties"]
    # canon stores subject -> target with the kin term naming what the subject is to the
    # target, so E99001 says P99001 is P99002's brother. FtM's Family reads `relationship` from
    # the primary person's side, so the canon target is the person and the canon source the
    # relative (it was forward before).
    assert p["person"] == ["wt-P99002"] and p["relative"] == ["wt-P99001"]
    assert p["relationship"] == ["brother"]
    assert _audit(export, "E99001")["polarity"] == "INVERT"
    assert p["startDate"] == ["1990"] and p["proof"] == ["wt-S99001"]
    assert "role" not in p                      # Family carries no role in the model


def test_associate_of_is_associate_with_the_association_word(export):
    e = _edge(export, "E99002")
    assert e["schema"] == "Associate"
    p = e["properties"]
    assert p["person"] == ["wt-P99001"] and p["associate"] == ["wt-P99003"]
    assert p["relationship"] == ["business partner"]
    assert _audit(export, "E99002")["polarity"] == "FORWARD"    # symmetric terms stay forward


def test_organizer_of_is_a_mapped_unknownlink(export):
    e = _edge(export, "E99003")
    assert e["schema"] == "UnknownLink"
    p = e["properties"]
    assert p["subject"] == ["wt-P99001"] and p["object"] == ["wt-O99001"]
    assert p["role"] == ["ORGANIZER_OF"]           # the UnknownLink path carries the verb
    assert p["startDate"] == ["2021-03-05"]
    assert "VERB_UNMAPPED" not in _flags(export, "E99003")


def test_family_of_into_an_organization_falls_to_unknownlink(export):
    """Family takes Person at both ends; the range guard keeps the verb and the kin word."""
    e = _edge(export, "E99004")
    assert e["schema"] == "UnknownLink"
    assert e["properties"]["role"] == ["FAMILY_OF", "family business"]
    # inverted, the organization (canon target) is the end that would be Family:person
    assert "RANGE_TO_UNKNOWNLINK:Family:person" in _flags(export, "E99004")


def _reference_props():
    """schema -> (set of property names, (edge source prop, edge target prop) or None)."""
    out, cur, edge = {}, None, None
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
        assert schema in ref, schema
        assert schema in model_spec.GATE_SCHEMATA, schema
        props, edge = ref[schema]
        assert model_spec.EDGE_ENDPOINTS[schema] == edge, schema
        assert model_spec.GATE_EDGE_ENDPOINTS[schema] == edge, schema
        for sch, prop in model_spec.GATE_PROPS:
            if sch == schema:
                assert prop in props, (schema, prop)
    # every property the fixture's new-schema entities carry is in the reference
    for e in export.entities:
        if e["schema"] in NEW_SCHEMATA:
            for prop in e["properties"]:
                assert prop in ref[e["schema"]][0], (e["schema"], prop)


def test_vocabulary_row_states_the_family_polarity():
    """C1: the FAMILY_OF row says the kin term names what the subject is to the target and
    exports inverted; ASSOCIATE_OF stays as stored."""
    import csv
    vocab = ROOT / "inputs" / "vocab" / "relationship_canonical.csv"
    with open(vocab, encoding="utf-8", newline="") as f:
        rows = {r["pref_label"]: r for r in csv.DictReader(f)}
    fam = rows["FAMILY_OF"]
    assert fam["ftm_direction"] == "invert"
    assert "names what the subject is to the target" in fam["scope_note"]
    assert "this note read" in fam["scope_note"]
    assert fam["polarity_note"].startswith("relative -> person")
    assert rows["ASSOCIATE_OF"]["ftm_direction"] == "as_stored"
