"""Contract tests for wt.ftm_export -- the read-only canon -> FtM projector (BB-5.8).

Frozen fixture only (the frozen-fixture rule -- never live canonical). tests/fixtures/ftm_demo/ is
a curated slice of the P90001 (Lindqvist) subgraph (real rows + a few SYNTHETIC O90xx
rows for branches the live subject does not exercise); regenerate it with
tests/fixtures/ftm_demo/_build.py (a one-time canon-reading generator, NOT part of
the suite -- underscore-prefixed so pytest never collects it). The behavioural tests
are the oracle (node
typing, edge polarity, the security tri-split, the office 4-way, fidelity #8); the
golden test is the regression lock against the inspected expected_entities.json.

The projector is PURE -- these tests need NO followthemoney env (it runs on plain
`py -3.13`). Installed-model validation is exercised separately in the Docker /
host-ICU-degraded env (validate.validate_entities against the live model).
"""
import json
from pathlib import Path

import pytest

from wt.dossier.loader import CanonSource, load_subgraph
from wt.ftm_export import idfields, live_gate, model_spec, validate
from wt.ftm_export.project import build_export, normalize_date, project_subgraph

FIX = Path(__file__).parent / "fixtures" / "ftm_demo"
GOLDEN = FIX / "expected_entities.json"
ANCHOR = "P90001"


@pytest.fixture(scope="module")
def src():
    return CanonSource.from_dir(FIX)


@pytest.fixture(scope="module")
def export(src):
    return build_export(ANCHOR, src)


def _by_id(export):
    return {e["id"]: e for e in export.entities}


# --------------------------------------------------------------------------- #
# regression lock
# --------------------------------------------------------------------------- #
def test_golden_entities_byte_identical(export):
    """Projection matches the inspected golden exactly (the regression contract)."""
    got = sorted(export.entities, key=lambda e: (e["schema"], e["id"]))
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert got == want


# --------------------------------------------------------------------------- #
# node typing (map section 1 / 1a)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("canon_id,ftm_schema", [
    ("wt-O90001", "Company"),          # bare CIK -> Company
    ("wt-O90050", "PublicBody"),       # classification=gov_entity -> PublicBody
    ("wt-O90061", "Organization"),     # name-only org -> Organization
    ("wt-O90034", "Organization"),     # LEI org (id-keyable) -> Organization
    ("wt-O91072", "Asset"),           # equity stored as plain name -> Asset (fallback)
    ("wt-O91118", "BankAccount"),     # "... cash" -> BankAccount
    ("wt-O99002", "Security"),        # ticker present -> Security
    ("wt-O99003", "RealEstate"),      # "... Residence Property" -> RealEstate
    ("wt-P90001", "Person"),
])
def test_node_typing(export, canon_id, ftm_schema):
    assert _by_id(export)[canon_id]["schema"] == ftm_schema


def test_company_carries_cik_and_irscode(export):
    p = _by_id(export)["wt-O90001"]["properties"]
    assert p["cikCode"] == ["9900133"]
    assert p["irsCode"] == ["000000001"]          # 'EIN:' label stripped
    assert "leiCode" in p and "registrationNumber" in p


def test_noncik_ein_is_generic_taxnumber(export):
    """A non-CIK org's EIN rides LegalEntity:taxNumber, not Company:irsCode."""
    p = _by_id(export)["wt-O99001"]["properties"]
    assert p["taxNumber"] == ["990001234"]
    assert "irsCode" not in p


def test_jurisdiction_dropped_on_assetlike_schema(export):
    """jurisdiction is LegalEntity-only; asset-like schemas must not carry it
    (else it is an invalid Schema:property -- fixed, recorded as a finding)."""
    for eid in ("wt-O91072", "wt-O91118"):           # Asset / BankAccount
        assert "jurisdiction" not in _by_id(export)[eid]["properties"]


# --------------------------------------------------------------------------- #
# edge typing + polarity (map section 3) -- a silent inversion passes counts
# --------------------------------------------------------------------------- #
def _edge(export, eid):
    return _by_id(export)[eid]


def test_ownership_forward(export):
    p = _edge(export, "wt-E98402")["properties"]   # FORMER_BENEFICIAL_OWNER
    assert _edge(export, "wt-E98402")["schema"] == "Ownership"
    assert p["owner"] == ["wt-P90001"] and p["asset"] == ["wt-O91072"]


def test_payment_donation_forward_with_amount(export):
    e = _edge(export, "wt-E99304")                 # DONATED_TO
    assert e["schema"] == "Payment"
    assert e["properties"]["payer"] == ["wt-P90001"]        # donor = payer
    assert e["properties"]["beneficiary"] == ["wt-O97119"]
    assert e["properties"]["amount"] == ["36400"]
    assert e["properties"]["currency"] == ["USD"]


def test_payment_compensation_inverts(export):
    e = _edge(export, "wt-E94227")                 # RECEIVED_COMPENSATION
    assert e["schema"] == "Payment"
    assert e["properties"]["beneficiary"] == ["wt-P90001"]  # recipient = beneficiary
    assert e["properties"]["payer"] == ["wt-O91070"]       # INVERT


def test_representation_inverts(export):
    e = _edge(export, "wt-E90007")                 # REPRESENTED_BY
    assert e["schema"] == "Representation"
    assert e["properties"]["client"] == ["wt-P90001"]
    assert e["properties"]["agent"] == ["wt-O99006"]       # counsel = agent (INVERT)


def test_leaf_underlying_asset_inverts(export):
    e = _edge(export, "wt-E92842")                  # UNDERLYING_ASSET_OF (leaf)
    assert e["schema"] == "Ownership"
    assert e["properties"]["asset"] == ["wt-O91072"]       # the underlying asset


def test_office_occupancy_materializes_position(export):
    e = _edge(export, "wt-E90002")                   # HOLDS_POSITION post=O96384
    assert e["schema"] == "Occupancy"
    assert e["properties"]["holder"] == ["wt-P90001"]
    assert e["properties"]["post"] == ["wt-O96384"]
    pos = _by_id(export)["wt-O96384"]
    assert pos["schema"] == "Position"
    assert pos["properties"]["organization"] == ["wt-O90050"]


def test_office_roleless_is_membership_fallback(export):
    e = _edge(export, "wt-E93409")                  # HOLDS_POSITION, no role
    assert e["schema"] == "Membership"
    assert e["properties"]["member"] == ["wt-P90001"]


def test_office_role_director_and_employee(export):
    assert _edge(export, "wt-E90005")["schema"] == "Directorship"   # role=Director
    assert _edge(export, "wt-E90006")["schema"] == "Employment"     # role=CEO


def test_accountability_verb_flattens_to_unknownlink(export):
    e = _edge(export, "wt-E90355")                   # HAS_CONFLICT_WITH
    assert e["schema"] == "UnknownLink"
    assert e["properties"]["role"] == ["HAS_CONFLICT_WITH"]
    assert e["properties"]["subject"] == ["wt-P90001"]


def test_us_date_normalized(export):
    e = _edge(export, "wt-E90008")                 # APPOINTED startDate 3/12/2024
    assert e["properties"]["startDate"] == ["2024-03-12"]


# --------------------------------------------------------------------------- #
# Deal -> Event (map section 1b, decision #7) -- the deal projects to an Event;
# its PARTICIPATED_IN/SIGNED/FACILITATED edges fold into Event:involved (not a
# separate edge entity, not skipped, not dangling).
# --------------------------------------------------------------------------- #
def test_deal_projects_to_event_with_involved(export):
    bid = _by_id(export)
    assert "wt-E92030" not in bid                    # involve edge folded, not an entity
    ev = bid["wt-D90012"]
    assert ev["schema"] == "Event"
    assert ev["properties"]["name"] == ["Lindqvist Quillmere Divestiture to Family Trusts"]
    assert ev["properties"]["involved"] == ["wt-P90001"]   # hub participant folded in
    assert ev["properties"]["category"] == ["gift_or_transfer"]   # deal_type -> category
    assert ev["properties"]["date"] == ["2024-02-18"]
    assert export.stats["edges_folded"] == 1
    assert export.stats["edges_skipped"] == 0
    assert any((a.get("flags") or "") == "FOLDED_INTO_EVENT_INVOLVED"
               for a in export.audit)


def test_deal_type_degrades_to_description_when_no_category(src):
    """When the installed model lacks Event:category, deal_type degrades into the
    description note -- never emitted as an invalid Schema:property (drift recorded)."""
    exp = build_export(ANCHOR, src, event_category_ok=False)
    ev = {e["id"]: e for e in exp.entities}["wt-D90012"]
    assert "category" not in ev["properties"]
    assert any("deal_type=gift_or_transfer" in d for d in ev["properties"]["description"])
    assert any("DEAL_TYPE_DEGRADED" in f for f in exp.findings)


def test_no_dangling_edge_endpoints(export):
    ids = set(_by_id(export))
    edge_schemas = set(model_spec.EDGE_ENDPOINTS)
    for e in export.entities:
        if e["schema"] in edge_schemas:
            for sp, tp in [model_spec.EDGE_ENDPOINTS[e["schema"]]]:
                for endpoint_prop in (sp, tp):
                    for ref in e["properties"].get(endpoint_prop, []):
                        assert ref in ids, f"{e['id']} {endpoint_prop} -> {ref} dangling"


# --------------------------------------------------------------------------- #
# fidelity #8 -- name-only orgs never carry an id-match prop on export
# --------------------------------------------------------------------------- #
def test_fidelity_8_no_idprop_on_name_only(src, export):
    sg = load_subgraph(ANCHOR, src)
    parity = validate.build_parity(sg, export)
    assert parity.rows["fidelity8_pass"] is True
    assert parity.rows["org_reconcile_ok"] is True
    assert parity.rows["edge_reconcile_ok"] is True


# --------------------------------------------------------------------------- #
# unit: classifiers + id parsing + date
# --------------------------------------------------------------------------- #
def test_security_tri_split():
    assert model_spec.security_schema("Northmarch bank cash", "", False)[0] == "BankAccount"
    assert model_spec.security_schema("Acme Common Stock", "", False)[0] == "Security"
    assert model_spec.security_schema("Acme", "", True)[0] == "Security"     # ticker
    assert model_spec.security_schema("Harbor Residence Property", "", False)[0] == "RealEstate"
    sch, review = model_spec.security_schema("Harrow Widgets Inc", "", False)
    assert sch == "Asset" and review is True
    # dotcom name must NOT false-match the uppercase COM share suffix
    assert model_spec.security_schema("Harrow com Inc", "", False)[0] == "Asset"


def test_crypto_wallet_routes_on_the_explicit_subtype_only():
    # the subtype wins over the account regex, and a
    # wallet-looking NAME without the subtype keeps today's routing (never a name regex).
    assert model_spec.security_schema("Harborbase Account", "crypto_wallet", False) == ("CryptoWallet", False)
    assert model_spec.security_schema("Ethereum Wallet (DEMA)", "CRYPTO_WALLET", False)[0] == "CryptoWallet"
    assert model_spec.security_schema("Harborbase Account", "", False)[0] == "BankAccount"
    assert model_spec.security_schema("Ethereum Wallet (DEMA)", "", False)[0] == "Asset"
    assert "CryptoWallet" in model_spec.GATE_SCHEMATA
    assert ("CryptoWallet", "publicKey") in model_spec.GATE_IDENTIFIER_PROPS


def test_wallet_tokens_parse_to_their_namespace():
    ids = idfields.parse_node_ids({
        "id": "O99901", "schema": "Security", "name": "Wallet W",
        "external_ids": "ETH:0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed;SOL:4wBqpZM9xaSheZzJSMawUKKwhdpChKbZ5eu5ky4Vigw"})
    assert ids["wallets"] == [
        {"chain": "EVM", "address": "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"},
        {"chain": "SOL", "address": "4wBqpZM9xaSheZzJSMawUKKwhdpChKbZ5eu5ky4Vigw"}]
    assert ids["idents"] == []            # never the registrationNumber multiplex by default


def test_wallet_address_lands_on_publickey_or_on_an_identification():
    from types import SimpleNamespace
    from wt.ftm_export.project import project_node
    sg = SimpleNamespace(documents={})
    wallet = {"id": "O99901", "schema": "Security", "subtype_legacy": "crypto_wallet",
              "name": "Wallet W", "external_ids": "ARBITRUM:0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"}
    ent, ftm, idents = project_node(wallet, sg, [])
    assert ftm == "CryptoWallet"
    assert ent["properties"]["publicKey"] == ["0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"]
    assert ent["properties"]["blockchain"] == ["EVM"]
    assert "registrationNumber" not in ent["properties"] and idents == []
    org = {"id": "O99902", "schema": "Organization", "name": "Org O",
           "external_ids": "ETH:0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"}
    ent, ftm, idents = project_node(org, sg, [])
    assert ftm == "Organization" and "publicKey" not in ent["properties"]
    assert ent["properties"]["registrationNumber"] == ["0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"]
    assert len(idents) == 1 and idents[0]["properties"]["recordId"] == ["EVM"]


# --------------------------------------------------------------------------- #
# a wallet's holder (map 1a amended 2026-10-04): Ownership:asset excludes CryptoWallet in
# the installed model (live gate), so an ownership edge into a
# wallet folds into CryptoWallet:holder, and any ownership edge that would put a wallet
# where Ownership cannot take it becomes an UnknownLink with its verb and dates.
# --------------------------------------------------------------------------- #
def _wallet_sg(core_edges, leaf_edges=()):
    from types import SimpleNamespace
    nodes = {
        "P99901": {"id": "P99901", "schema": "Person", "name": "Holder H"},
        "P99902": {"id": "P99902", "schema": "Person", "name": "Former F"},
        "O99901": {"id": "O99901", "schema": "Security", "subtype_legacy": "crypto_wallet",
                  "name": "Wallet W",
                  "external_ids": "ETH:0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"},
        "O99903": {"id": "O99903", "schema": "Security", "name": "Coin C"},
        "O99904": {"id": "O99904", "schema": "Security", "name": "Fund Shares"},
    }
    return SimpleNamespace(anchor="P99901", nodes=nodes, documents={}, deals={},
                           core_edges=list(core_edges), leaf_edges=list(leaf_edges))


def _e(eid, src, verb, tgt, **kw):
    row = {"edge_id": eid, "source": src, "target": tgt, "relationship_canonical": verb,
           "tier": "lead", "source_ids": ""}
    row.update(kw)
    return row


def _wallet_export(core_edges, leaf_edges=()):
    res = project_subgraph(_wallet_sg(core_edges, leaf_edges), {})
    return res, {e["id"]: e for e in res.entities}, {a["edge_id"]: a for a in res.audit}


def test_ownership_into_a_wallet_folds_into_holder():
    res, ents, aud = _wallet_export([_e("E99901", "P99901", "HOLDS_ASSET", "O99901")])
    assert ents["wt-O99901"]["schema"] == "CryptoWallet"
    assert ents["wt-O99901"]["properties"]["holder"] == ["wt-P99901"]
    assert "wt-E99901" not in ents                       # no Ownership with a wallet asset
    assert aud["E99901"]["ftm_schema"] == "CryptoWallet:holder"
    assert aud["E99901"]["polarity"] == "FOLDED"
    assert aud["E99901"]["src"] == "wt-P99901" and aud["E99901"]["tgt"] == "wt-O99901"
    assert "FOLDED_INTO_WALLET_HOLDER" in aud["E99901"]["flags"]


def test_former_or_ended_ownership_of_a_wallet_is_not_a_current_holder():
    res, ents, aud = _wallet_export([
        _e("E99902", "P99902", "FORMER_BENEFICIAL_OWNER", "O99901"),
        _e("E99905", "P99901", "OWNS", "O99901", endDate="2024-01-31")])
    assert "holder" not in ents["wt-O99901"]["properties"]
    for eid in ("wt-E99902", "wt-E99905"):
        assert ents[eid]["schema"] == "UnknownLink"
    assert ents["wt-E99902"]["properties"]["subject"] == ["wt-P99902"]
    assert ents["wt-E99902"]["properties"]["object"] == ["wt-O99901"]
    assert ents["wt-E99902"]["properties"]["role"] == ["FORMER_BENEFICIAL_OWNER"]
    assert ents["wt-E99905"]["properties"]["endDate"] == ["2024-01-31"]
    for eid in ("E99902", "E99905"):
        assert "WALLET_OWNERSHIP_TO_UNKNOWNLINK" in aud[eid]["flags"]
        assert "VERB_UNMAPPED" not in aud[eid]["flags"]


def test_a_wallet_on_the_owner_end_becomes_an_unknownlink():
    # leaf "coin UNDERLYING_ASSET_OF wallet" would invert to Ownership(owner=wallet), and
    # "wallet UNDERLYING_ASSET_OF fund shares" to Ownership(asset=wallet): both out of range.
    res, ents, aud = _wallet_export([], [
        _e("E99903", "O99903", "UNDERLYING_ASSET_OF", "O99901"),
        _e("E99904", "O99901", "UNDERLYING_ASSET_OF", "O99904")])
    for eid, s, t in (("E99903", "wt-O99903", "wt-O99901"), ("E99904", "wt-O99901", "wt-O99904")):
        ent = ents["wt-" + eid]
        assert ent["schema"] == "UnknownLink"
        assert ent["properties"]["subject"] == [s] and ent["properties"]["object"] == [t]
        assert ent["properties"]["role"] == ["UNDERLYING_ASSET_OF"]
        assert "WALLET_OWNERSHIP_TO_UNKNOWNLINK" in aud[eid]["flags"]
    assert "holder" not in ents["wt-O99901"]["properties"]   # an asset never becomes a holder


def test_no_ownership_entity_ever_carries_a_wallet():
    res, ents, aud = _wallet_export(
        [_e("E99901", "P99901", "HOLDS_ASSET", "O99901"),
         _e("E99902", "P99902", "FORMER_BENEFICIAL_OWNER", "O99901"),
         _e("E99906", "P99901", "HOLDS_ASSET", "O99903")],
        [_e("E99903", "O99903", "UNDERLYING_ASSET_OF", "O99901")])
    wallets = {i for i, e in ents.items() if e["schema"] == "CryptoWallet"}
    for e in ents.values():
        if e["schema"] == "Ownership":
            assert not (set(e["properties"].get("owner", [])) | set(e["properties"].get("asset", []))) & wallets
    assert ents["wt-E99906"]["schema"] == "Ownership"     # a non-wallet asset is untouched
    assert res.stats["edges_folded_wallet_holder"] == 1


def test_parity_reconciles_wallet_holder_folds():
    # a folded edge emits no edge entity, so the parity count must add it back
    sg = _wallet_sg([_e("E99901", "P99901", "HOLDS_ASSET", "O99901"),
                     _e("E99906", "P99901", "HOLDS_ASSET", "O99903")])
    res = project_subgraph(sg, {})
    rep = validate.build_parity(sg, res)
    assert rep.rows["edge_reconcile_ok"] is True
    assert "1 folded (CryptoWallet:holder)" in rep.text_report


# --------------------------------------------------------------------------- #
# endpoint ranges: every entity reference an
# edge emits lands in the installed model's range for its property. An Organization that is
# owned projects as Company ("Companies are assets, so they can be owned by other legal
# entities", the installed model's own description); any other miss becomes an UnknownLink.
# --------------------------------------------------------------------------- #
def _range_sg(core_edges, leaf_edges=()):
    from types import SimpleNamespace
    nodes = {
        "P99801": {"id": "P99801", "schema": "Person", "name": "Owner A"},
        "P99802": {"id": "P99802", "schema": "Person", "name": "Principal B"},
        "O99801": {"id": "O99801", "schema": "Organization", "name": "Held Fund LP"},
        "O99802": {"id": "O99802", "schema": "Organization", "name": "Unowned Org"},
        "O99803": {"id": "O99803", "schema": "Organization", "classification": "gov_entity",
                  "name": "Agency G"},
        "O99804": {"id": "O99804", "schema": "Security", "name": "Fund Shares"},
        "O99805": {"id": "O99805", "schema": "Organization", "name": "Employer E"},
    }
    return SimpleNamespace(anchor="P99801", nodes=nodes, documents={}, deals={},
                           core_edges=list(core_edges), leaf_edges=list(leaf_edges))


def _range_export(core_edges, leaf_edges=(), position_nodes=None):
    res = project_subgraph(_range_sg(core_edges, leaf_edges), position_nodes or {})
    return res, {e["id"]: e for e in res.entities}, {a["edge_id"]: a for a in res.audit}


def test_an_owned_organization_projects_as_company():
    res, ents, aud = _range_export([
        _e("E99801", "P99801", "HOLDS_ASSET", "O99801"),
        _e("E99802", "P99801", "FORMER_BENEFICIAL_OWNER", "O99805"),
        _e("E99803", "P99801", "ADVISES", "O99802")])
    assert ents["wt-O99801"]["schema"] == "Company"
    assert ents["wt-O99805"]["schema"] == "Company"          # a former tie still shows it ownable
    assert ents["wt-O99802"]["schema"] == "Organization"     # never owned in this export
    assert res.node_types["O99801"] == "Company"
    assert ents["wt-E99801"]["schema"] == "Ownership"
    assert ents["wt-E99801"]["properties"]["asset"] == ["wt-O99801"]
    assert ents["wt-E99802"]["schema"] == "Ownership"
    assert any(f.startswith("OWNED_ORG_AS_COMPANY O99801") for f in res.findings)
    # identity props are untouched: only the schema label changes
    assert ents["wt-O99801"]["properties"] == {"name": ["Held Fund LP"]}


def test_a_nonprofit_is_never_made_a_company_and_its_ownership_edge_becomes_a_link():
    # the installed model names charities and foundations as Organizations that "cannot be
    # owned by another"; canon's nonprofit, political and union classes stay Organization
    sg = _range_sg([_e("E99831", "P99801", "HOLDS_INTEREST_IN", "O99806")])
    sg.nodes["O99806"] = {"id": "O99806", "schema": "Organization", "name": "Charity C",
                         "classification": "nonprofit_501c"}
    res = project_subgraph(sg, {})
    ents = {e["id"]: e for e in res.entities}
    aud = {a["edge_id"]: a for a in res.audit}
    assert ents["wt-O99806"]["schema"] == "Organization"
    assert ents["wt-E99831"]["schema"] == "UnknownLink"
    assert "RANGE_TO_UNKNOWNLINK:Ownership:asset" in aud["E99831"]["flags"]
    assert "nonprofit_501c" in model_spec.UNOWNABLE_CLASSIFICATIONS


def test_ownership_out_of_range_becomes_an_unknownlink():
    res, ents, aud = _range_export(
        [_e("E99811", "P99801", "HOLDS_INTEREST_IN", "O99803", startDate="2019-01-01")],
        [_e("E99812", "O99801", "UNDERLYING_ASSET_OF", "O99804")])
    pb = ents["wt-E99811"]                                   # a PublicBody is not an Asset
    assert pb["schema"] == "UnknownLink"
    assert pb["properties"]["subject"] == ["wt-P99801"] and pb["properties"]["object"] == ["wt-O99803"]
    assert pb["properties"]["role"] == ["HOLDS_INTEREST_IN"]
    assert pb["properties"]["startDate"] == ["2019-01-01"]
    assert "RANGE_TO_UNKNOWNLINK:Ownership:asset" in aud["E99811"]["flags"]
    lf = ents["wt-E99812"]                                   # owner would be a Security
    assert lf["schema"] == "UnknownLink"
    assert lf["properties"]["subject"] == ["wt-O99801"] and lf["properties"]["object"] == ["wt-O99804"]
    assert "RANGE_TO_UNKNOWNLINK:Ownership:owner" in aud["E99812"]["flags"]
    assert ents["wt-O99801"]["schema"] == "Organization"     # an edge that is not Ownership promotes nothing
    assert ents["wt-O99803"]["schema"] == "PublicBody"


def test_an_office_edge_to_a_person_becomes_an_unknownlink():
    posts = {"O99890": {"id": "O99890", "schema": "Position", "name": "reports_to"}}
    res, ents, aud = _range_export([
        _e("E99821", "P99801", "HOLDS_POSITION", "P99802", post="O99890", role="reports_to"),
        _e("E99822", "P99801", "HOLDS_POSITION", "P99802", role="CEO"),
        _e("E99823", "P99801", "HOLDS_POSITION", "O99805", role="CEO")], position_nodes=posts)
    occ = ents["wt-E99821"]
    assert occ["schema"] == "UnknownLink"
    assert occ["properties"]["subject"] == ["wt-P99801"] and occ["properties"]["object"] == ["wt-P99802"]
    assert occ["properties"]["role"] == ["HOLDS_POSITION", "reports_to"]
    assert "wt-O99890" not in ents                           # no Position whose organization is a Person
    assert "RANGE_TO_UNKNOWNLINK:Position:organization" in aud["E99821"]["flags"]
    emp = ents["wt-E99822"]                                  # Employment:employer takes an Organization
    assert emp["schema"] == "UnknownLink"
    assert "RANGE_TO_UNKNOWNLINK:Employment:employer" in aud["E99822"]["flags"]
    assert ents["wt-E99823"]["schema"] == "Employment"       # in range, untouched
    assert ents["wt-E99823"]["properties"]["employer"] == ["wt-O99805"]


def test_every_emitted_edge_reference_is_in_range():
    res, ents, aud = _range_export([
        _e("E99801", "P99801", "HOLDS_ASSET", "O99801"),
        _e("E99811", "P99801", "HOLDS_INTEREST_IN", "O99803"),
        _e("E99822", "P99801", "HOLDS_POSITION", "P99802", role="CEO"),
        _e("E99823", "P99801", "HOLDS_POSITION", "O99805", role="CEO")],
        [_e("E99812", "O99801", "UNDERLYING_ASSET_OF", "O99804")])
    schema_of = {e["id"]: e["schema"] for e in res.entities}
    for e in res.entities:
        for (sch, prop), _rng in model_spec.ENDPOINT_RANGES.items():
            if sch != e["schema"]:
                continue
            for v in e["properties"].get(prop, []):
                assert model_spec.in_range(sch, prop, schema_of.get(v)), (e["id"], prop, v)


def _dump_ancestors():
    """schema -> its is-a closure, parsed from the committed dump of the installed model."""
    import re
    text = (Path(__file__).parents[1] / "docs" / "ftm_model_reference.md").read_text(encoding="utf-8")
    extends, cur = {}, None
    for ln in text.splitlines():
        if ln.startswith("## "):
            cur = ln[3:].strip()
            extends[cur] = []
        m = re.match(r"- \*\*Extends:\*\* (.+)", ln)
        if cur and m and m.group(1) != "(root)":
            extends[cur] = [x.strip().strip("`") for x in m.group(1).split(",")]

    def closure(s, seen=None):
        seen = seen if seen is not None else set()
        if s in seen:
            return seen
        seen.add(s)
        for p in extends.get(s, []):
            closure(p, seen)
        return seen
    return {s: closure(s) for s in extends}


def test_range_member_tables_match_the_committed_model_dump():
    anc = _dump_ancestors()
    names = (set(model_spec.GATE_SCHEMATA) | set(model_spec.ASSET_SCHEMAS)
             | set(model_spec.ORGANIZATION_SCHEMAS) | set(model_spec.LEGALENTITY_SCHEMAS))
    for base, members in model_spec.RANGE_MEMBERS.items():
        for n in names:
            assert n in anc, n
            assert (base in anc[n]) == (n in members), (base, n)
    for (_sch, _prop), rng in model_spec.ENDPOINT_RANGES.items():
        assert rng == "Thing" or rng in model_spec.RANGE_MEMBERS, rng


def test_office_edge_schema():
    assert model_spec.office_edge_schema("", True) == ("Occupancy", False)
    assert model_spec.office_edge_schema("", False) == ("Membership", True)
    assert model_spec.office_edge_schema("Director", False)[0] == "Directorship"
    assert model_spec.office_edge_schema("CEO", False)[0] == "Employment"
    assert model_spec.office_edge_schema("Secretary", False)[0] == "Occupancy"


def test_node_accepts():
    assert model_spec.node_accepts("Company", "cikCode")
    assert not model_spec.node_accepts("Asset", "jurisdiction")
    assert not model_spec.node_accepts("BankAccount", "registrationNumber")
    assert model_spec.node_accepts("Security", "registrationNumber")
    assert model_spec.node_accepts("Asset", "name")     # Thing prop, always
    assert model_spec.node_accepts("CryptoWallet", "publicKey")
    assert not model_spec.node_accepts("Organization", "publicKey")
    assert not model_spec.node_accepts("CryptoWallet", "jurisdiction")


def test_idfields_parse():
    n = {"registrationNumber": "CIK:9900133;CRD:9900001;SEC#:801-000001",
         "taxNumber": "EIN:000000001", "leiCode": "ABC", "external_ids": ""}
    ids = idfields.parse_node_ids(n)
    assert ids["cik"] == "9900133"
    assert ids["ein"] == "000000001"
    assert ids["lei"] == "ABC"
    # authority-issued ids with no dedicated FtM prop -> BARE value + scheme (no KEY: prefix)
    assert {"scheme": "CRD", "value": "9900001"} in ids["idents"]
    assert {"scheme": "SEC#", "value": "801-000001"} in ids["idents"]


def test_idfields_qualified_cik_not_own():
    ids = idfields.parse_node_ids({"registrationNumber": "CIK_GP:9902059"})
    assert ids["cik"] is None                         # qualified CIK is not own
    assert "QUALIFIED_CIK_NOT_OWN" in ids["flags"]
    # a related entity's cik is NEVER emitted as this node's identifier (parent/sub trap):
    # not on registrationNumber, not an Identification -- emitting it would false-match.
    assert ids["idents"] == []


def test_authority_id_emits_bare_regnum_plus_identification(export):
    """CRD/SEC#/FEC (no dedicated FtM prop) -> BARE value on registrationNumber
    (matchable) + a native Identification entity carrying the scheme (decision #5)."""
    bid = _by_id(export)
    # bare values on the holder's registrationNumber (NOT prefixed)
    o001 = bid["wt-O90001"]["properties"]["registrationNumber"]
    assert "9900001" in o001 and "801-000001" in o001
    assert not any(":" in v for v in o001)             # no KEY: prefix survives
    # native Identification entity: bare number + scheme type + authority, holder back-ref
    crd = bid["wt-ident-O90001-CRD-9900001"]
    assert crd["schema"] == "Identification"
    assert crd["properties"]["number"] == ["9900001"]
    assert crd["properties"]["holder"] == ["wt-O90001"]
    assert crd["properties"]["type"] == ["CRD number"]
    assert bid["wt-ident-O97119-FEC-C99000027"]["properties"]["number"] == ["C99000027"]


@pytest.mark.parametrize("raw,iso", [
    ("2021-04", "2021-04"), ("2016-07-11", "2016-07-11"),
    ("3/12/2024", "2024-03-12"), ("2024", "2024"),
])
def test_normalize_date(raw, iso):
    assert normalize_date(raw)[0] == iso


def test_normalize_date_unparseable_flags():
    iso, flag = normalize_date("March 5, 2019")
    assert iso == "" and flag and flag.startswith("UNPARSEABLE_DATE")


# --------------------------------------------------------------------------- #
# validator: host fallback path is graceful (no ftm env required)
# --------------------------------------------------------------------------- #
def test_validator_host_fallback_clean(export):
    """With no followthemoney env, validate falls back to the schema-map spec and
    the projector emits ONLY spec-valid props (0 offenders) -- and records the
    installed-model check as blocked, never a silent pass."""
    mv = validate.validate_entities(export.entities)
    if mv.available:                                  # ran in an FtM env
        assert mv.ok, mv.text()
    else:                                             # plain host: spec fallback
        assert mv.offenders == [], mv.text()
        assert "BLOCKED" in mv.text()


def test_live_gate_runs_without_crash():
    """The gate either validates against the installed model or records BLOCKED;
    it must never raise (graceful when followthemoney is absent)."""
    res = live_gate.run_gate()
    assert isinstance(res.text(), str)
    if res.available:
        assert res.ok, res.text()


# --------------------------------------------------------------------------- #
# descriptive LegalEntity props -- classification /
# legalForm / status, gated to the LegalEntity family; [GAP] sentinels and
# WT-internal status markers (redirect/unknown) are never emitted.
# --------------------------------------------------------------------------- #
def test_node_classification_emitted(export):
    assert _by_id(export)["wt-O90050"]["properties"]["classification"] == ["gov_entity"]


def test_node_legalform_and_status_emitted(export):
    p = _by_id(export)["wt-O90034"]["properties"]
    assert p["legalForm"] == ["limited_partnership"]
    assert p["status"] == ["active"]


def test_node_classification_sentinel_and_redirect_skipped(export):
    p = _by_id(export)["wt-O99050"]["properties"]
    assert "classification" not in p
    assert "status" not in p
    assert p["legalForm"] == ["limited_liability_company"]


# --------------------------------------------------------------------------- #
# typed edge status/role -- gated to the schemas the
# INSTALLED model carries them on. Payment carries neither; Occupancy carries
# status but not role; UnknownLink:role stays the verb (not overwritten).
# --------------------------------------------------------------------------- #
def test_edge_status_and_role_on_interest_edge(export):
    e = _edge(export, "wt-E90005")                 # Directorship, role=Director
    assert e["properties"]["status"] == ["active"]
    assert e["properties"]["role"] == ["HELD_POSITION_AT", "Director"]   # the verb leads


def test_unknownlink_role_stays_verb(export):
    # the edge.role column must NOT overwrite UnknownLink:role (= the verb)
    assert _edge(export, "wt-E90355")["properties"]["role"] == ["HAS_CONFLICT_WITH"]


def test_occupancy_carries_status_not_role(export):
    e = _edge(export, "wt-E90002")                    # Occupancy
    assert e["properties"].get("status") == ["active"]   # Occupancy DOES carry status
    assert "role" not in e["properties"]                  # but NOT role (model lacks it)


def test_payment_carries_no_status(export):
    e = _edge(export, "wt-E99304")                  # Payment (DONATED_TO)
    assert "status" not in e["properties"]          # Payment is Interval/Value -- no status


# --------------------------------------------------------------------------- #
# Tier C -- 4 staged columns -> typed props.
#   C1 country (LegalEntity:country) ; C2 amountUsd (Company/Asset-like money,
#   Organization = recorded loss) ; C3 sharesValue (Ownership edge only) ;
#   C4 contentHash (Document checksum).
# --------------------------------------------------------------------------- #
def test_node_country_emitted(export):
    assert _by_id(export)["wt-O90001"]["properties"]["country"] == ["US"]


def test_node_amountusd_on_company_only(export):
    assert _by_id(export)["wt-O90001"]["properties"]["amountUsd"] == ["1200000"]   # Company emits
    assert "amountUsd" not in _by_id(export)["wt-O90061"]["properties"]              # Organization = loss


def test_ownership_sharesvalue_emitted(export):
    assert _edge(export, "wt-E98402")["properties"]["sharesValue"] == ["250000"]


def test_document_contenthash_emitted(export):
    # contentHash set on doc S90001 (first fixture document row)
    docs = [e for e in export.entities
            if e["schema"] == "Document" and e["properties"].get("contentHash")]
    assert docs and docs[0]["properties"]["contentHash"][0].startswith("779a857")
