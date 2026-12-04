"""TDD for the FARA retrieval core (network-free, pure):
  - registrant name gate: match our node names to FARA registrant rows, reusing
    the LP/LLC/role/numeral trap logic; never match the wrong firm.
  - column auto-map: resilient to the moved/transitioning bulk schema (match by
    normalized header substrings, not fixed positions).
  - extract: filter the bulk foreign-principal rows to our matched registrants.

One test (test_discover_real_graph_surfaces_fara_firms_not_domestic_noise) is a
LIVE-GRAPH CANARY (@pytest.mark.live_graph): it reads live nodes/edges to check
discovery against the real graph. A post-dedup breakage usually means the graph
moved (an expected O-id folded), not a code regression. Exclude with:
pytest -m "not live_graph".
"""
from wt import paths
import pytest
from wt.sources.fara.fara_resolver import FaraRegistrant, match_registrant
from wt.sources.fara.fara_parse import automap_columns, extract_for_registrants


def _r(num, name, addr="1 K St NW, Washington, DC", status="Active"):
    return FaraRegistrant(reg_number=num, name=name, address=addr, status=status,
                          reg_date="2017-03-01", term_date="")


# ---- registrant gate ----
def test_firm_matches_capitalized_fara_name_with_suffix():
    m = match_registrant("Balfour Partners",
                         [_r("7070", "BALFOUR PARTNERS LLP")])
    assert m.status == "matched" and m.reg_number == "7070"


def test_does_not_match_a_different_firm():
    m = match_registrant("Prentiss Group",
                         [_r("1111", "PRENTISS & ASSOCIATES INC")])  # different core
    assert m.status == "no_match"


def test_group_is_distinguishing_not_generic():
    m = match_registrant("McKellan Group",
                         [_r("6391", "THE MCKELLAN GROUP, INC.")])
    assert m.status == "matched" and m.reg_number == "6391"


def test_two_registrants_same_name_is_ambiguous():
    m = match_registrant("Balfour Partners",
                         [_r("7070", "BALFOUR PARTNERS LLP"),
                          _r("9999", "BALFOUR PARTNERS LLP")])
    assert m.status == "ambiguous"
    assert set(m.candidate_regs) == {"7070", "9999"}


# ---- column auto-map (schema-resilient) ----
def test_automap_handles_varied_headers():
    headers = ["Registration_Number", "Registrant Name", "Foreign Principal",
               "FP_Country/Location", "Address_1", "Registration Date",
               "Termination_Date", "Fees"]
    m = automap_columns(headers)
    assert m["reg_number"] == "Registration_Number"
    assert m["foreign_principal"] == "Foreign Principal"
    assert m["country"] == "FP_Country/Location"
    assert m["fees"] == "Fees"


def test_automap_missing_optional_field_is_none():
    m = automap_columns(["Registration_Number", "Registrant Name"])
    assert m["reg_number"] == "Registration_Number"
    assert m.get("fees") is None


# ---- extract ----
def test_extract_filters_to_matched_registrants_only():
    fp_rows = [
        {"Registration_Number": "7070", "Foreign Principal": "EMBASSY OF SAUDI ARABIA",
         "Country": "SAUDI ARABIA", "Fees": "120000"},
        {"Registration_Number": "0001", "Foreign Principal": "SOMEONE ELSE",
         "Country": "FRANCE", "Fees": "5000"},
    ]
    colmap = {"reg_number": "Registration_Number",
              "foreign_principal": "Foreign Principal",
              "country": "Country", "fees": "Fees"}
    out = extract_for_registrants(fp_rows, colmap, {"7070": "O90386"})
    assert len(out) == 1
    assert out[0]["org_id"] == "O90386"
    assert out[0]["foreign_principal"] == "EMBASSY OF SAUDI ARABIA"
    assert out[0]["fp_country"] == "SAUDI ARABIA"


# ---- runtime target discovery ----
import pandas as pd
from wt.sources.fara.fara_parse import discover_targets
from wt.sources.fara.fara_client import _items


def _nodes():
    return pd.DataFrame([
        {"id": "P90308", "name": "Ned Coldwell", "schema": "Person", "person_role": "lobbyist"},
        {"id": "P90293", "name": "Max Pomeroy", "schema": "Person", "person_role": "revolving_door"},
        {"id": "P90114", "name": "Pen Brandt", "schema": "Person", "person_role": "gov_official;revolving_door"},
        {"id": "O90386", "name": "Balfour Partners", "schema": "Organization", "person_role": ""},
        {"id": "O90028", "name": "Eastvale PHF", "schema": "Organization", "person_role": "", "classification": "foreign_gov_entity"},
        {"id": "O90426", "name": "Harbor Crisis Watch", "schema": "Event", "person_role": ""},
    ])


def _edges():
    return pd.DataFrame([{"source": "O90386", "target": "O90028",
                          "relationship_canonical": "LOBBIED_FOR"}])


def test_discover_includes_lobbyist_edge_source_and_allowlist():
    t = dict(discover_targets(_nodes(), _edges(), allowlist={"P90114"}))
    assert "P90308" in t and "O90386" in t and "P90114" in t      # lobbyist, edge-src, allowlist


def test_discover_excludes_bare_revolving_door_and_non_agent_nodes():
    t = dict(discover_targets(_nodes(), _edges(), allowlist={"P90114"}))
    assert "P90293" not in t        # revolving_door only -> excluded
    assert "O90028" not in t        # foreign principal, not an agent
    assert "O90426" not in t        # Event schema dropped


def test_extra_ids_extend_the_set():
    t = dict(discover_targets(_nodes(), _edges(), allowlist={"P90114"}, extra_ids={"P90293"}))
    assert "P90293" in t


def test_client_items_tolerates_shapes():
    assert _items([{"a": 1}]) == ([{"a": 1}], None)
    rows, nxt = _items({"items": [{"a": 1}], "links": [{"rel": "next", "href": "/p2"}]})
    assert rows == [{"a": 1}] and nxt == "/p2"
    assert _items({"data": [{"b": 2}]})[0] == [{"b": 2}]


# ---- short-form person matching (catches Brandt et al.) ----
from wt.sources.fara.fara_resolver import ShortForm, match_person


def _sf(name, reg, principal="EMBASSY OF QATAR", primary="BALFOUR PARTNERS LLP"):
    return ShortForm(name=name, reg_number=reg, primary_registrant=primary,
                     foreign_principal=principal)


def test_short_form_catches_brandt_first_name_abbrev():
    m = match_person("Pen Brandt", [_sf("Brandt, Penelope Jo", "7070")])
    assert m.status == "matched"
    assert m.reg_number == "7070"
    assert m.foreign_principal == "EMBASSY OF QATAR"


def test_short_form_handles_hyphenated_surname():
    m = match_person("Ilse Ross-Lehman", [_sf("Ross-Lehman, Ilse", "6555")])
    assert m.status == "matched"


def test_short_form_rejects_wrong_given_name_same_surname():
    m = match_person("Pen Brandt", [_sf("Brandt, Robert", "9999")])
    assert m.status == "no_match"


def test_short_form_patil_and_zelnik():
    assert match_person("Kit Patil", [_sf("Patil, Kitson", "1212")]).status == "matched"
    assert match_person("Lars Zelnik", [_sf("Zelnik, Lars", "1313")]).status == "matched"


def test_short_form_ambiguous_two_matches():
    m = match_person("Pen Brandt", [_sf("Brandt, Penelope", "1"), _sf("Brandt, Pen", "2")])
    assert m.status == "ambiguous" and set(m.candidate_regs) == {"1", "2"}


@pytest.mark.live_graph
def test_discover_real_graph_surfaces_fara_firms_not_domestic_noise():
    n = pd.read_csv(str(paths.NODES), dtype=str).fillna("")
    e = pd.read_csv(str(paths.EDGES), dtype=str).fillna("")
    t = dict(discover_targets(n, e, {"P90114", "P90314"}))
    for oid in ["O90385", "O90386", "O90396", "O90397", "O90398", "O90403", "O90404"]:  # FARA firms
        assert oid in t, f"missed FARA registrant firm {oid}"
    for oid in ["O90507", "O90510", "O90511"]:   # GM / Zeta / Swisden = domestic, not FARA
        assert oid not in t, f"domestic-lobbying noise leaked in: {oid}"


def test_short_form_nickname_resolves_bill_to_william():
    m = match_person("Bill Prentiss", [_sf("Prentiss, William", "5926")])
    assert m.status == "matched" and m.reg_number == "5926"


def test_short_form_nickname_does_not_overmatch_unrelated():
    # different person, shared surname, unrelated names must still reject
    m = match_person("Bill Prentiss", [_sf("Prentiss, Lawrence", "1")])
    assert m.status == "no_match"
