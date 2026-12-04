"""The fixtures rebuilt on the demo graph stay on it. tests/fixtures/dossier_demo/ is demo/data/ under other names, and
tests/fixtures/canary_small/ is the same with the three changes its _build.py names, so a change to the demo graph goes
red here until someone reruns the builders and reads the goldens' diff."""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo" / "data"
FIX = ROOT / "tests" / "fixtures"
NAMES = {"nodes_v2.csv": "nodes.csv", "edges_v2.csv": "edges_core.csv", "edges_v2_leaf.csv": "edges_leaf.csv",
         "documents_v2.csv": "documents.csv", "deals_v2.csv": "deals.csv"}


def _rows(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_the_dossier_fixture_is_the_demo_graph():
    for source, name in NAMES.items():
        assert _rows(FIX / "dossier_demo" / name) == _rows(DEMO / source), name


def test_the_canary_fixture_holds_the_same_rows_with_its_three_changes():
    for source, name in NAMES.items():
        key = "edge_id" if "edges" in source else "id"
        assert [r[key] for r in _rows(FIX / "canary_small" / name)] == [r[key] for r in _rows(DEMO / source)], name
    demo = {r["id"]: r for r in _rows(DEMO / "nodes_v2.csv")}
    canary = {r["id"]: r for r in _rows(FIX / "canary_small" / "nodes.csv")}
    changed = {i for i, row in canary.items() if any(row[c] != demo[i][c] for c in row)}
    assert changed == {"P90003", "O90031", "O90154", "O90155"}
    edges = {r["edge_id"]: r["source_ids"] for r in _rows(FIX / "canary_small" / "edges_core.csv")}
    assert edges["E90069"] == "CL:90000017"


def test_the_ftm_fixture_ids_sit_in_the_demo_range():
    for row in _rows(FIX / "ftm_demo" / "nodes.csv"):
        assert row["id"][1] == "9", row["id"]
