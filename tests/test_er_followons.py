"""the five kickoff items left by an earlier job.

Frozen fixture only (tests/fixtures/er_followons/nodes_v2.csv, synthetic rows in canon's
shape and CRLF); live canon is never read here. Covers:
  * the migration (tools/ftm/migrate_er_followons.py): four new columns, INN=/OGRN= tokens
    moved to innCode/ogrnCode, the remaining KEY=VALUE tokens written KEY:VALUE, and the
    Yes/No/Inactive column-shift cleared from address and jurisdiction with the value kept
    in a note; every gate it runs before a write;
  * the export contract: wt.ftm_export.idfields reads the new columns so the projector
    input of every row is identical before and after the move;
  * the taxonomy: the idNumber column and the per-identifier provenance cell.
"""
import csv
import importlib.util
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "er_followons" / "nodes_v2.csv"

from wt.ftm_export import idfields  # noqa
from wt.graph import anchor_taxonomy as at  # noqa
from wt.graph import near_miss as nm  # noqa


def _load_migration():
    p = ROOT / "tools" / "ftm" / "migrate_er_followons.py"
    spec = importlib.util.spec_from_file_location("migrate_er_followons", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["migrate_er_followons"] = mod  # dataclasses need the registration (3.11)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mig():
    return _load_migration()


def _rows():
    with open(FIX, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def _dicts(rows):
    hdr = rows[0]
    return {r[0]: dict(zip(hdr, r)) for r in rows[1:]}


@pytest.fixture(scope="module")
def migrated(mig):
    rows = _rows()
    new_rows, changes = mig.migrate(rows, tag="[JOB-NZBQSP 2026-10-02")
    return rows, new_rows, changes


# --- the migration ------------------------------------------------------------

def test_header_gains_four_columns_at_the_end(migrated, mig):
    old, new, _ = migrated
    assert new[0] == old[0] + ["innCode", "ogrnCode", "idNumber", "id_provenance"]
    assert mig.NEW_COLS == ["innCode", "ogrnCode", "idNumber", "id_provenance"]
    assert len(new) == len(old)
    assert all(len(r) == len(new[0]) for r in new)


def test_inn_and_ogrn_move_to_their_columns(migrated):
    _, new, _ = migrated
    d = _dicts(new)
    assert d["O99001"]["innCode"] == "0043012346"
    assert d["O99001"]["ogrnCode"] == "1215000111116"
    assert d["O99001"]["external_ids"] == ""
    assert d["P99001"]["innCode"] == "000100732230"
    assert d["P99001"]["ogrnCode"] == ""
    assert d["P99001"]["external_ids"] == ""


def test_equals_tokens_written_with_a_colon_and_order_kept(migrated):
    _, new, _ = migrated
    d = _dicts(new)
    assert d["O99007"]["external_ids"] == "ZEFIX:CHE-123.456.789;littlesis:entity:77"
    assert d["O99006"]["external_ids"] == "littlesis:entity:428"


def test_column_shift_cleared_and_value_kept_in_a_note(migrated):
    old, new, _ = migrated
    d, o = _dicts(new), _dicts(old)
    for nid, val in (("O99002", "No"), ("O99003", "Inactive"), ("O99004", "Yes")):
        assert d[nid]["address"] == "" and d[nid]["jurisdiction"] == ""
        assert d[nid]["notes"].startswith(o[nid]["notes"])
        assert '[JOB-NZBQSP 2026-10-02' in d[nid]["notes"]
        assert 'address=jurisdiction="%s"' % val in d[nid]["notes"]


def test_a_lone_yes_with_a_real_jurisdiction_is_left_alone(migrated):
    old, new, _ = migrated
    assert _dicts(new)["O99005"] == {**_dicts(old)["O99005"], "innCode": "", "ogrnCode": "",
                                    "idNumber": "", "id_provenance": ""}


def test_untouched_rows_identical_but_for_the_new_empty_cells(migrated):
    old, new, _ = migrated
    assert new[-1] == old[-1] + ["", "", "", ""]


def test_change_log_lists_every_cell_changed(migrated):
    old, new, changes = migrated
    hdr_old = old[0]
    counted = 0
    for a, b in zip(old[1:], new[1:]):
        for i, col in enumerate(hdr_old):
            if a[i] != b[i]:
                counted += 1
        for col, val in zip(new[0][len(hdr_old):], b[len(hdr_old):]):
            if val:
                counted += 1
    assert len(changes) == counted
    assert {c[0] for c in changes} == {"O99001", "P99001", "O99002", "O99003", "O99004", "O99007"}


def test_gates_green_on_the_fixture(migrated, mig):
    old, new, _ = migrated
    assert mig.gates(old, new) == []


def test_gate_refuses_a_bad_check_digit(mig):
    rows = _rows()
    i = [r[0] for r in rows].index("O99001")
    col = rows[0].index("external_ids")
    rows[i][col] = "INN=5043012346;OGRN=1215000111116"
    with pytest.raises(SystemExit, match="check digit"):
        mig.migrate(rows, tag="[JOB-NZBQSP 2026-10-02")


def test_gate_refuses_two_values_for_one_column(mig):
    rows = _rows()
    i = [r[0] for r in rows].index("O99001")
    col = rows[0].index("external_ids")
    rows[i][col] = "INN=0043012346;INN=000100732230"
    with pytest.raises(SystemExit, match="two values"):
        mig.migrate(rows, tag="[JOB-NZBQSP 2026-10-02")


def test_gate_refuses_an_already_migrated_file(migrated, mig):
    _, new, _ = migrated
    with pytest.raises(SystemExit, match="already"):
        mig.migrate(new, tag="[JOB-NZBQSP 2026-10-02")


def test_gate_catches_a_dropped_identifier(migrated, mig):
    old, new, _ = migrated
    bad = [list(r) for r in new]
    i = [r[0] for r in bad].index("O99001")
    bad[i][bad[0].index("ogrnCode")] = ""
    errs = mig.gates(old, bad)
    assert any("O99001" in e for e in errs)


def test_gate_catches_an_untouched_cell_changed(migrated, mig):
    old, new, _ = migrated
    bad = [list(r) for r in new]
    i = [r[0] for r in bad].index("O99008")
    bad[i][bad[0].index("name")] = "Changed Inc"
    assert any("O99008" in e for e in mig.gates(old, bad))


# --- the export contract --------------------------------------------------------

def test_projector_input_identical_for_every_row(migrated):
    old, new, _ = migrated
    o, n = _dicts(old), _dicts(new)
    for nid in o:
        assert idfields.parse_node_ids(o[nid]) == idfields.parse_node_ids(n[nid]), nid


def test_idfields_routes_inn_and_ogrn_columns_to_native_props():
    ids = idfields.parse_node_ids({"innCode": "0043012346", "ogrnCode": "1215000111116"})
    assert ids["native"] == {"innCode": "0043012346", "ogrnCode": "1215000111116"}
    assert ids["idents"] == []


def test_idfields_routes_inn_and_ogrn_tokens_the_same_way():
    tok = idfields.parse_node_ids({"external_ids": "INN=0043012346;OGRN=1215000111116"})
    col = idfields.parse_node_ids({"innCode": "0043012346", "ogrnCode": "1215000111116"})
    assert tok == col


def test_idfields_reads_a_schemed_id_number_bare():
    ids = idfields.parse_node_ids({"idNumber": "TR:10000000146"})
    assert ids["id_numbers"] == [{"scheme": "TR", "value": "10000000146"}]
    assert ids["idents"] == []


def _sg():
    from wt.dossier.loader import Subgraph
    return Subgraph(anchor="P99001", subject={}, nodes={}, deals={}, documents={},
                    core_edges=[], leaf_edges=[])


def test_person_id_number_projects_natively_with_its_identification():
    from wt.ftm_export import project
    node = {"id": "P99002", "name": "Synthetic Person", "schema": "Person",
            "idNumber": "TR:10000000146"}
    ent, ftm, idents = project.project_node(node, _sg(), [])
    assert ftm == "Person"
    assert ent["properties"]["idNumber"] == ["10000000146"]
    assert "registrationNumber" not in ent["properties"]
    assert len(idents) == 1
    ip = idents[0]["properties"]
    assert idents[0]["schema"] == "Identification"
    assert ip["number"] == ["10000000146"] and ip["holder"] == ["wt-P99002"]
    assert ip["country"] == ["tr"] and ip["recordId"] == ["TR"]


def test_inn_and_ogrn_project_natively_without_registration_number():
    from wt.ftm_export import project
    org = {"id": "O99001", "name": "Volnoretsk Progress LLC", "schema": "Organization",
           "innCode": "0043012346", "ogrnCode": "1215000111116"}
    ent, ftm, idents = project.project_node(org, _sg(), [])
    assert ent["properties"]["innCode"] == ["0043012346"]
    assert ent["properties"]["ogrnCode"] == ["1215000111116"]
    assert "registrationNumber" not in ent["properties"]
    assert idents == []
    person = {"id": "P99001", "name": "Ivan Petrov", "schema": "Person", "innCode": "000100732230"}
    ent, ftm, _ = project.project_node(person, _sg(), [])
    assert ftm == "Person" and ent["properties"]["innCode"] == ["000100732230"]


def test_id_number_without_a_scheme_is_refused_at_export():
    ids = idfields.parse_node_ids({"idNumber": "10000000146"})
    assert ids["id_numbers"] == [] and "IDNUMBER_WITHOUT_SCHEME" in ids["flags"]


# --- near_miss and the taxonomy ---------------------------------------------------

def test_near_miss_index_identical_for_every_row(migrated):
    old, new, _ = migrated
    o, n = _dicts(old), _dicts(new)
    for nid in o:
        fam = nm._family(o[nid]["schema"])
        assert nm._node_id_tokens(o[nid], fam) == nm._node_id_tokens(n[nid], fam), nid


def test_id_number_column_feeds_the_idnumber_anchor():
    assert at.COLUMNS["idNumber"] == "idnumber"
    key = at.id_key("Person", "idNumber", "TR", "10000000146")
    assert key == ("idnumber", "TR", "10000000146")
    toks = nm._node_id_tokens({"idNumber": "TR:10000000146"}, "Person")
    assert toks == {"IDNUMBER:TR:10000000146"}


def test_provenance_cell_parses():
    cell = ("leiCode:984500DEMO0000000433 tie=name_search job=GLEIF-BATCH date=2026-06-05 src=S90356;"
            " external_ids:littlesis:entity:990374 tie=aggregator job=LITTLESIS date=2026-09-03")
    p = at.parse_provenance(cell)
    assert p[("leiCode", "984500DEMO0000000433")] == at.Tie("name_search", "GLEIF-BATCH",
                                                             "2026-06-05", "S90356")
    assert p[("external_ids", "littlesis:entity:990374")].tie == "aggregator"
    assert p[("external_ids", "littlesis:entity:990374")].source == ""


@pytest.mark.parametrize("cell,msg", [
    ("leiCode:X tie=guess job=J date=2026-01-01", "unknown tie"),
    ("leiCode:X job=J date=2026-01-01", "tie"),
    ("leiCode:X tie=aggregator job=J date=01/01/2026", "date"),
    ("leiCode:X tie=aggregator date=2026-01-01", "job"),
    ("leiCode tie=aggregator job=J date=2026-01-01", "column:value"),
])
def test_provenance_cell_refuses_a_malformed_entry(cell, msg):
    with pytest.raises(ValueError, match=msg):
        at.parse_provenance(cell)


def test_row_observations_carry_the_recorded_tie():
    row = {"schema": "Organization", "leiCode": "984500DEMO0000000433", "cikCode": "9916797",
           "external_ids": "littlesis:entity:990374",
           "id_provenance": "leiCode:984500DEMO0000000433 tie=name_search job=GLEIF-BATCH "
                            "date=2026-06-05 src=S90356"}
    obs = {(o.prop, o.value): o for o in at.row_observations(row)}
    assert obs[("leiCode", "984500DEMO0000000433")].tie == "name_search"
    assert obs[("leiCode", "984500DEMO0000000433")].as_of == "2026-06-05"
    assert obs[("cikCode", "9916797")].tie == at.CANON_COLUMN
    assert obs[("external_ids", "entity:990374")].scheme == "LITTLESIS"


def test_a_recorded_name_search_tie_caps_the_grade_at_lead():
    lei = "984500DEMO0000000433"
    a = {"schema": "Organization", "name": "Harborbase", "leiCode": lei,
         "id_provenance": "leiCode:%s tie=name_search job=GLEIF-BATCH date=2026-06-05" % lei}
    b = {"schema": "Organization", "name": "Harborbase", "leiCode": lei}
    g = at.grade(at.row_observations(a), at.row_observations(b), "LegalEntity")
    lei_res = [r for r in g.anchors if r.key == "lei"][0]
    assert lei_res.direction == at.SAME and lei_res.strength == at.LEAD
