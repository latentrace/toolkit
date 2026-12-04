"""The vocabulary and the projector agree on every active verb's FtM route.

`inputs/vocab/relationship_canonical.csv` names each verb's FtM edge in `ftm_edge`;
`wt.ftm_export.project.route` returns the schema the projector really emits, built from the
projector's own branches. This test holds the two equal for each active verb, on the endpoint
schemas the verb's definition allows (the table below, in projected FtM schemas: an
Organization a LegalEntity owns is already a Company there). A row whose `ftm_edge` lists
alternatives agrees when the route is one of them.

A verb the projector cannot route without a model change sits on EXCEPTIONS with the finding
line from the job brief section 9, never silently.
"""
import csv
from pathlib import Path

import pytest

from wt.ftm_export.project import route

VOCAB = Path(__file__).resolve().parents[1] / "inputs" / "vocab" / "relationship_canonical.csv"

# verb -> (source schema, target schema, route keywords). A verb not named takes DEFAULT.
DEFAULT = ("Person", "Organization", {})
ENDPOINTS = {
    # ownership: the owned end is an Asset, so an owned Organization is a Company
    "HOLDS_ASSET": ("Person", "Security", {}),
    "SPOUSE_HOLDS_ASSET": ("Person", "Security", {}),
    "HOLDS_INTEREST_IN": ("Person", "Company", {}),
    "FORMER_BENEFICIAL_OWNER": ("Person", "Company", {}),
    "BENEFICIAL_OWNER": ("Person", "Company", {}),
    "OWNS": ("Organization", "Company", {}),
    "FORMERLY_OWNED": ("Organization", "Company", {}),
    "CONTROLS": ("Person", "Company", {}),
    "SUBSIDIARY_OF": ("Company", "Company", {}),           # child -> parent
    "PORTFOLIO_COMPANY_OF": ("Company", "Organization", {}),  # company -> fund
    "LIMITED_PARTNER_OF": ("Organization", "Company", {}),
    "UNDERLYING_ASSET_OF": ("Security", "Company", {"is_leaf": True}),
    "DIVESTED_TO": ("Person", "Company", {}),
    "BENEFICIARY_OF": ("Person", "Organization", {}),
    "MERGED_WITH": ("Company", "Company", {}),
    "VEHICLE_FOR": ("Organization", "Organization", {}),
    "AIV_OF": ("Organization", "Organization", {}),
    # governance and office
    "GENERAL_PARTNER_OF": ("Organization", "Organization", {}),
    "MANAGED_BY": ("Organization", "Organization", {}),      # fund -> manager
    "TRUSTEE_OF": ("Person", "Organization", {}),
    "APPOINTED": ("Person", "Person", {}),                   # authority -> appointee
    "NOMINATED_TO": ("Person", "Person", {}),
    # money
    "HAS_LIABILITY_WITH": ("Person", "Company", {}),         # debtor -> creditor
    # representation
    "REPRESENTED_BY": ("Organization", "Organization", {}),
    "REGISTERED_FARA_FOR": ("Organization", "PublicBody", {}),
    "LOBBIED_FOR": ("Organization", "Company", {}),
    "REGISTERED_AGENT": ("Person", "Company", {}),
    # deals, cases and documents
    "PARTICIPATED_IN": ("Organization", "Event", {"deal_end": True}),
    "DEFENDANT": ("Organization", "CourtCase", {}),   # a case node
    "PLAINTIFF": ("Organization", "CourtCase", {}),   # a case node
    "PARTY_TO": ("Person", "CourtCase", {}),
    "ARGUED_IN": ("Person", "CourtCase", {}),
    "NAMED_IN": ("Person", "Document", {}),
    "REFERENCED_IN": ("Organization", "Document", {}),
    "AUTHORED": ("Person", "Document", {}),
    "CONTRIBUTING_AUTHOR": ("Person", "Document", {}),
    "INCLUDED_IN": ("Person", "Document", {}),
    "RULED_ON": ("Person", "Event", {}),
    "ENTERED_DPA": ("Organization", "Event", {}),
    # person to person
    "FAMILY_OF": ("Person", "Person", {}),
    "ASSOCIATE_OF": ("Person", "Person", {}),
    "ORGANIZER_OF": ("Person", "Company", {}),
    # licences: issuer -> licence folds into License:authority,
    # holder -> licence is a ContractAward
    "LICENSOR_OF": ("PublicBody", "License", {}),
    "ORGANIZED_EVENT": ("Organization", "Event", {}),        # organizer -> event
    "LICENSEE_OF": ("Company", "License", {}),
}

# (c) findings: verbs the projector cannot route as the vocabulary says without a model change.
# F-court and F-canary came off on an earlier job, which wired their routes.
EXCEPTIONS = {
    "INCORPORATED_IN": "the vocabulary says jurisdiction property; the projector emits UnknownLink",
    "NODE_REDIRECT_OF": "the vocabulary excludes it from the export; the projector emits UnknownLink",
}


def _active():
    with open(VOCAB, encoding="utf-8", newline="") as f:
        return [r for r in csv.DictReader(f) if r["status"] == "active"]


def _route_of(verb):
    s, t, kw = ENDPOINTS.get(verb, DEFAULT)
    return route(verb, s, t, **kw)


def test_every_active_verb_agrees_with_the_projector():
    off = []
    for r in _active():
        verb = r["pref_label"]
        if verb in EXCEPTIONS:
            continue
        got = _route_of(verb)
        if got not in r["ftm_edge"].split("|"):
            off.append(f"{verb}: vocabulary {r['ftm_edge']}, projector {got}")
    assert not off, "vocabulary and projector disagree:\n" + "\n".join(off)


def test_funded_is_the_named_case():
    """The brief's red case: FUNDED was Payment in the vocabulary and UnknownLink in the projector."""
    row = {r["pref_label"]: r for r in _active()}["FUNDED"]
    assert _route_of("FUNDED") == row["ftm_edge"]


def test_exceptions_still_disagree_and_are_active():
    """An exception that has come to agree, or names no active verb, is stale and comes off."""
    rows = {r["pref_label"]: r for r in _active()}
    for verb, why in EXCEPTIONS.items():
        assert verb in rows, (verb, "not an active verb")
        assert _route_of(verb) not in rows[verb]["ftm_edge"].split("|"), (verb, why)


def test_endpoint_table_names_only_active_verbs():
    names = {r["pref_label"] for r in _active()}
    assert set(ENDPOINTS) <= names, sorted(set(ENDPOINTS) - names)


@pytest.mark.parametrize("verb,src,tgt,kw,want", [
    ("PARTICIPATED_IN", "Person", "Event", {"deal_end": True}, "Event"),
    ("RELATED_TO", "Person", "Event", {"deal_end": True}, None),       # the deal fold skips it
    ("PARTICIPATED_IN", "Person", "Event", {}, "UnknownLink"),          # a canon Event node
    ("HOLDS_ASSET", "Person", "CryptoWallet", {}, "CryptoWallet:holder"),
    ("HOLDS_ASSET", "Person", "Organization", {}, "UnknownLink"),       # range guard
    ("HELD_POSITION_AT", "Person", "Organization", {"role": "director"}, "Directorship"),
    ("HELD_POSITION_AT", "Person", "Organization", {"has_post": True}, "Occupancy"),
])
def test_route_follows_the_projector_branches(verb, src, tgt, kw, want):
    assert route(verb, src, tgt, **kw) == want
