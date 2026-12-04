"""Pins for the GLEIF batch driver's cohort flags (SWEEPS, 2026-09-08).

the frozen-fixture rule: frozen fixtures on tmp paths, never the live checkpoint. The driver's
default `OUT` is the resumable checkpoint of the full-graph batch; a cohort run
appended there would mark its ids done for the wrong job (GLEIF README gotcha 2).
`--ids` filters the cohort and `--out` scopes both the diff and the done-set, and
the module default is untouched when the flag is absent. `queries` lets a cohort
run send the worklist's cleaned query form (canon aliases are short informal
forms that miss GLEIF's exact-legalName filter) while the diff keeps the canon
name in org_name, so the downstream apply reads the same columns as before.
"""
import csv
import io

import pytest

from wt.sources.gleif import run_batch
from wt.sources.gleif.gleif_resolver import GleifResolution

NODES = [
    {"id": "O1", "name": "Alpha Corp", "schema": "Organization", "status": "active"},
    {"id": "O2", "name": "Beta Inc", "schema": "Organization", "status": "active"},
    {"id": "O3", "name": "Gamma LLC", "schema": "Organization", "status": "active"},
    {"id": "O4", "name": "Old Gamma", "schema": "Organization", "status": "redirect"},
    {"id": "P1", "name": "Some Person", "schema": "Person", "status": "active"},
]


@pytest.fixture
def nodes_csv(tmp_path):
    p = tmp_path / "nodes.csv"
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "name", "schema", "status"])
        w.writeheader()
        w.writerows(NODES)
    return str(p)


@pytest.fixture
def module_out(tmp_path, monkeypatch):
    """Point the module default at a throwaway path so a test can prove the
    default checkpoint is NOT written by a cohort run (never the live file)."""
    p = tmp_path / "module_default_checkpoint.csv"
    monkeypatch.setattr(run_batch, "OUT", str(p))
    return p


class FakeClient:
    def __init__(self):
        self.names = []

    def resolve(self, name):
        self.names.append(name)
        return GleifResolution(status="matched", lei="LEI_" + name.split()[0].upper(),
                               matched_name=name, jurisdiction="US-DE",
                               basis="gleif:legal_name_exact", confidence=0.95)


def _rows(path):
    with io.open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_ids_filters_to_the_named_orgs_and_out_scopes_the_diff(nodes_csv, module_out, tmp_path):
    out = tmp_path / "cohort_diff.csv"
    c = FakeClient()
    run_batch.run(c, nodes_path=nodes_csv, ids=["O2", "O3"], out=str(out))
    assert [r["org_id"] for r in _rows(out)] == ["O2", "O3"]
    assert c.names == ["Beta Inc", "Gamma LLC"]
    assert not module_out.exists(), "a cohort run must never touch the module checkpoint"


def test_out_scopes_the_resumable_done_set(nodes_csv, module_out, tmp_path):
    out = tmp_path / "cohort_diff.csv"
    run_batch.run(FakeClient(), nodes_path=nodes_csv, ids=["O2"], out=str(out))
    c = FakeClient()
    run_batch.run(c, nodes_path=nodes_csv, ids=["O2", "O3"], out=str(out))
    assert c.names == ["Gamma LLC"], "O2 is done in THIS out file; only O3 resolves"
    assert [r["org_id"] for r in _rows(out)] == ["O2", "O3"]


def test_default_out_is_the_module_checkpoint_when_the_flag_is_absent(nodes_csv, module_out):
    c = FakeClient()
    run_batch.run(c, nodes_path=nodes_csv)
    assert module_out.exists()
    assert [r["org_id"] for r in _rows(module_out)] == ["O1", "O2", "O3"]
    assert c.names == ["Alpha Corp", "Beta Inc", "Gamma LLC"]


def test_queries_override_the_name_sent_but_the_diff_keeps_the_canon_name(nodes_csv, module_out, tmp_path):
    out = tmp_path / "cohort_diff.csv"
    c = FakeClient()
    run_batch.run(c, nodes_path=nodes_csv, ids=["O2", "O3"], out=str(out),
                  queries={"O2": "Beta Incorporated"})
    assert c.names == ["Beta Incorporated", "Gamma LLC"]
    rows = _rows(out)
    assert rows[0]["org_name"] == "Beta Inc", "org_name stays canon for the apply"
    assert list(rows[0].keys()) == run_batch.COLS, "the diff columns are unchanged"


def test_an_id_that_is_not_an_active_org_is_reported_not_silently_dropped(nodes_csv, module_out, tmp_path, capsys):
    out = tmp_path / "cohort_diff.csv"
    run_batch.run(FakeClient(), nodes_path=nodes_csv, ids=["O2", "O4", "P1", "O90999"],
                  out=str(out))
    assert [r["org_id"] for r in _rows(out)] == ["O2"]
    text = capsys.readouterr().out
    for missing in ("O4", "P1", "O90999"):
        assert missing in text


def test_parse_ids_accepts_a_comma_list_and_an_at_file(tmp_path):
    ids, queries = run_batch.parse_ids("O1, O2,O3")
    assert ids == ["O1", "O2", "O3"] and queries == {}

    plain = tmp_path / "ids.txt"
    plain.write_text("# cohort\nO2\n\nO3\n", encoding="utf-8")
    ids, queries = run_batch.parse_ids("@" + str(plain))
    assert ids == ["O2", "O3"] and queries == {}

    table = tmp_path / "ids.csv"
    table.write_text("canon_id,name,gleif_query\nO2,Beta Inc,Beta Incorporated\n"
                     "O3,Gamma LLC,\n", encoding="utf-8")
    ids, queries = run_batch.parse_ids("@" + str(table))
    assert ids == ["O2", "O3"]
    assert queries == {"O2": "Beta Incorporated"}, "a blank query means the canon name"


def test_parse_ids_refuses_a_delimiter_inside_a_query(tmp_path):
    """A `;` or `|` in a query column is a worklist build failure: it would go to GLEIF as one string and miss."""
    table = tmp_path / "ids.csv"
    table.write_text("canon_id,gleif_query\nO2,Beta Inc;Beta Incorporated\n",
                     encoding="utf-8")
    with pytest.raises(ValueError):
        run_batch.parse_ids("@" + str(table))
