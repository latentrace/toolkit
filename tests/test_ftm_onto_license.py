"""a canon Security typed `license` projects as FtM License, its
issuer folds into License:authority, its holder rides ContractAward, and a dated purchase is
OWNS with a startDate. Every new term is read from docs/ftm_model_reference.md (the offline
gate); 
Fixture: tests/fixtures/ftm_onto_license/, invented nodes and edges. No canon.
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
FIX = Path(__file__).parent / "fixtures" / "ftm_onto_license"
REFERENCE = ROOT / "docs" / "ftm_model_reference.md"
VOCAB = ROOT / "inputs" / "vocab" / "relationship_canonical.csv"


@pytest.fixture(scope="module")
def export():
    src = CanonSource.from_dir(FIX)
    nodes = {n["id"]: n for n in _read(src.nodes)}
    sg = Subgraph(anchor="P99201", subject=nodes["P99201"], nodes=nodes, deals={},
                  documents={x["id"]: x for x in _read(src.documents)},
                  core_edges=_read(src.edges), leaf_edges=_read(src.edges_leaf))
    return project_subgraph(sg, {}, True)


def _ents(export):
    return {e["id"]: e for e in export.entities}


def _ent(export, cid):
    return _ents(export)[f"wt-{cid}"]


def _audit(export, edge_id):
    return {a["edge_id"]: a for a in export.audit}[edge_id]


def _vocab():
    with open(VOCAB, encoding="utf-8", newline="") as f:
        return {r["pref_label"]: r for r in csv.DictReader(f)}


# --- D1: the storage label and the gate ------------------------------------------------------
def test_a_security_typed_license_projects_as_license(export):
    assert _ent(export, "O99203")["schema"] == "License"
    assert _ent(export, "O99204")["schema"] == "License"


def test_a_licensing_company_and_a_name_alone_never_become_license(export):
    """P6: O90111 and O94536 are Organizations typed `licensing`. The gate is schema Security and
    the exact subtype `license`, never a name regex (the Airplane and CryptoWallet rule)."""
    assert _ent(export, "O99206")["schema"] == "Company"     # owned by P99201 (E99207)
    assert _ent(export, "O99207")["schema"] == "Asset"       # "License" in the name only


def test_the_subtype_map_drives_the_security_split():
    assert model_spec.SUBTYPE_SCHEMAS["license"] == "License"
    for subtype, schema in model_spec.SUBTYPE_SCHEMAS.items():
        assert model_spec.security_schema("Anything Account", subtype, False) == (schema, False)


def test_a_license_carries_its_status_and_classification(export):
    p = _ent(export, "O99204")["properties"]
    assert p["status"] == ["revoked"]
    assert p["classification"] == ["specific_license"]


# --- D2 and D4: the issuer and the instrument's term ----------------------------------------
def test_the_issuer_folds_into_license_authority(export):
    assert _ent(export, "O99203")["properties"]["authority"] == ["wt-O99201"]
    assert "wt-E99201" not in _ents(export)
    a = _audit(export, "E99201")
    assert a["ftm_schema"] == "License:authority" and a["flags"] == "FOLDED_INTO_LICENSE_AUTHORITY"


def test_the_issue_date_is_the_contract_date_and_the_end_date_degrades(export):
    p = _ent(export, "O99203")["properties"]
    assert p["contractDate"] == ["2026-01-10"]
    assert "endDate" not in p                       # License carries no endDate in 4.9.2
    assert p["description"] == ["ends 2027-04-15"]
    assert any(f.startswith("LICENSE_END_DEGRADED O99203") for f in export.findings)


def test_an_issuer_edge_into_a_non_license_is_an_unknownlink(export):
    e = _ent(export, "E99204")
    assert e["schema"] == "UnknownLink"
    assert e["properties"]["role"] == ["LICENSOR_OF"]
    assert "LICENSOR_TO_UNKNOWNLINK" in _audit(export, "E99204")["flags"]
    assert "authority" not in _ent(export, "O99205")["properties"]


# --- D3, D4 and D5: the holder, the holder's term and revocation -----------------------------
def test_the_holder_is_a_contract_award_from_licence_to_holder(export):
    e = _ent(export, "E99203")
    assert e["schema"] == "ContractAward"
    p = e["properties"]
    assert p["contract"] == ["wt-O99204"] and p["supplier"] == ["wt-O99202"]
    assert p["startDate"] == ["2025-06-14"] and p["endDate"] == ["2026-03-01"]
    assert p["status"] == ["revoked"] and p["role"] == ["licensee"]
    assert _audit(export, "E99203")["polarity"] == "INVERT"


def test_a_holder_edge_into_a_non_license_falls_to_unknownlink(export):
    e = _ent(export, "E99206")
    assert e["schema"] == "UnknownLink"
    assert "RANGE_TO_UNKNOWNLINK:ContractAward:contract" in _audit(export, "E99206")["flags"]


# --- D6: the purchase route ------------------------------------------------------------------
def test_a_dated_purchase_is_ownership_with_its_start_date(export):
    e = _ent(export, "E99205")
    assert e["schema"] == "Ownership"
    p = e["properties"]
    assert p["owner"] == ["wt-P99201"] and p["asset"] == ["wt-O99205"]
    assert p["startDate"] == ["2026-02-14"] and p["role"] == ["OWNS", "purchase"]


def test_acquired_stays_deprecated_and_names_owns():
    v = _vocab()
    assert (v["ACQUIRED"]["status"], v["ACQUIRED"]["replaced_by"]) == ("deprecated", "OWNS")
    assert "PURCHASED" not in v
    assert "ACQUIRED" in model_spec.OWNERSHIP_VERBS


def test_the_owns_row_names_the_purchase_route():
    note = _vocab()["OWNS"]["scope_note"]
    assert "startDate" in note and "purchase" in note and "FORMERLY_OWNED" in note


# --- the vocabulary rows and the route table -------------------------------------------------
@pytest.mark.parametrize("verb,edge,direction", [
    ("LICENSOR_OF", "License:authority", "as_stored"),
    ("LICENSEE_OF", "ContractAward", "invert"),
])
def test_the_two_verbs_are_active_rows_with_their_routes(verb, edge, direction):
    r = _vocab()[verb]
    assert r["status"] == "active"
    assert (r["ftm_edge"], r["ftm_direction"]) == (edge, direction)
    assert (r["claim_type"], r["code_claim_type"]) == ("relationship", "relationship")


@pytest.mark.parametrize("verb,src,tgt,want", [
    ("LICENSOR_OF", "PublicBody", "License", "License:authority"),
    ("LICENSOR_OF", "PublicBody", "Security", "UnknownLink"),
    ("LICENSOR_OF", "Security", "License", "UnknownLink"),      # an issuer must be a LegalEntity
    ("LICENSEE_OF", "Company", "License", "ContractAward"),
    ("LICENSEE_OF", "Company", "Security", "UnknownLink"),
])
def test_route_returns_the_fold_and_the_award(verb, src, tgt, want):
    assert route(verb, src, tgt) == want


def test_the_dossier_types_the_two_verbs():
    for verb in ("LICENSOR_OF", "LICENSEE_OF"):
        assert classify.VERB_CLAIM_TYPE[verb] == classify.RELATIONSHIP
        assert classify.VERB_PHRASE[verb] and classify.RELATION_NOUN[verb]


# --- the offline gate: every new term is in the installed-model reference --------------------
def _reference():
    """schema -> (set of props, extends, edge source, edge target) from the reference dump."""
    out, cur = {}, None
    for line in REFERENCE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## (\w+)$", line)
        if m:
            cur = m.group(1)
            out[cur] = {"props": set(), "extends": "", "edge": None}
            continue
        if cur is None:
            continue
        m = re.match(r"^- \*\*Extends:\*\* (.+)$", line)
        if m:
            out[cur]["extends"] = m.group(1)
        m = re.match(r"^- \*\*Edge:\*\* source=`(\w+)` target=`(\w+)`$", line)
        if m:
            out[cur]["edge"] = m.groups()
        m = re.match(r"^\| `(\w+)` \|", line)
        if m:
            out[cur]["props"].add(m.group(1))
    return out


NEW_PROPS = (("License", "authority"), ("License", "contractDate"), ("License", "status"),
             ("License", "classification"), ("License", "description"),
             ("ContractAward", "contract"), ("ContractAward", "supplier"),
             ("ContractAward", "status"), ("ContractAward", "role"),
             ("ContractAward", "startDate"), ("ContractAward", "endDate"))


def test_every_new_term_is_in_the_reference_and_the_gate_sets():
    ref = _reference()
    assert "License" in model_spec.GATE_SCHEMATA and "ContractAward" in model_spec.GATE_SCHEMATA
    assert ref["License"]["extends"] == "Contract" and ref["Contract"]["extends"] == "Asset"
    for sch, prop in NEW_PROPS:
        assert prop in ref[sch]["props"], (sch, prop)
    for sch, prop in NEW_PROPS[:9]:
        assert (sch, prop) in model_spec.GATE_PROPS, (sch, prop)
    assert "endDate" not in ref["License"]["props"]           # D4: the degrade is the model's
    assert ref["ContractAward"]["edge"] == ("contract", "supplier")
    assert model_spec.EDGE_ENDPOINTS["ContractAward"] == ("contract", "supplier")
    assert model_spec.GATE_EDGE_ENDPOINTS["ContractAward"] == ("contract", "supplier")


def test_the_new_ranges_are_named_and_contract_takes_a_license():
    r = model_spec.ENDPOINT_RANGES
    assert r[("License", "authority")] == "LegalEntity"
    assert r[("ContractAward", "contract")] == "Contract"
    assert r[("ContractAward", "supplier")] == "LegalEntity"
    assert model_spec.RANGE_MEMBERS["Contract"] == frozenset({"Contract", "License"})
    assert "ContractAward" in model_spec.EDGE_STATUS_SCHEMAS
    assert "ContractAward" in model_spec.EDGE_ROLE_SCHEMAS
