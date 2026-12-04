"""Build the frozen small canary from the demo graph. A fixture builder, not a test: the leading
underscore keeps pytest from collecting it. It copies demo/data/ under the names CanonSource.from_dir
reads, writes the four planted probes, and regenerates the two goldens from the code as it stands, so
read the diff of expected_entities.json and cq_expected.json before committing one.

    PYTHONPATH=. python tests/fixtures/canary_small/_build.py

The demo graph is the coverage set: one instance of every FtM target schema, one edge per FtM edge
family and per dossier claim type, a trap pair kept distinct (O90201, O90202), a structural pointer
(E90065), and a document per record family.
"""
from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

from wt import canary

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
DEMO = ROOT / "demo" / "data"
NAMES = {"nodes_v2.csv": "nodes.csv", "edges_v2.csv": "edges_core.csv", "edges_v2_leaf.csv": "edges_leaf.csv",
         "documents_v2.csv": "documents.csv", "deals_v2.csv": "deals.csv"}
NATIONALITY_HOLDER = "P90003"
IDENTITY_COLS = ("innCode", "ogrnCode", "idNumber", "id_provenance")
DOCKET_EDGE = "E90069"
LONG_NOTE_NODE = "O90031"
PROBES = [
    dict(kind="edges", id="PROBE-E1", field="relationship_canonical", value="LIAISED_WITH", expect="unknown_value"),
    dict(kind="documents", id="PROBE-S1", field="doc_type", value="newsy_thing", expect="unknown_value"),
    dict(kind="nodes", id="PROBE-O1", field="classification", value="[GAP: LOW_PRIORITY]", expect="gap_sentinel"),
    dict(kind="edges", id="PROBE-E2", field="relationship_canonical", value="NOMINATED", expect="deprecated_value"),
]


def main():
    for source, name in NAMES.items():
        shutil.copyfile(DEMO / source, OUT / name)
    # Three changes beyond the demo. A person's nationality, which the canon server withholds by default. No
    # workflow state in a controlled field, since the vocabulary sweep must read clean here. And no identity columns,
    # since the server's tests add those themselves.
    with open(OUT / "nodes.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        if row["id"] == NATIONALITY_HOLDER:
            row["nationality"] = "AL"
        if row["id"] == LONG_NOTE_NODE:      # one row wide enough to reach the server's character ceilings
            row["notes"] = (row["notes"] + " " + "Padding for the character ceiling. " * 350).strip()
        if row["classification"].startswith("[GAP"):
            row["classification"] = "holding_co"
        for col in IDENTITY_COLS:
            del row[col]
    with open(OUT / "nodes.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    # A docket token on one edge, the source form a court pull writes.
    with open(OUT / "edges_core.csv", encoding="utf-8", newline="") as fh:
        edges = list(csv.DictReader(fh))
    for edge in edges:
        if edge["edge_id"] == DOCKET_EDGE:
            edge["source_ids"] = "CL:90000017"
    with open(OUT / "edges_core.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(edges[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(edges)
    with open(OUT / "probes.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["kind", "id", "field", "value", "expect"], lineterminator="\n")
        w.writeheader()
        w.writerows(PROBES)
    sg = canary.load_fixture(OUT)
    ents = canary.export_entities(sg, OUT)
    (OUT / "expected_entities.json").write_text(json.dumps(ents, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    (OUT / "cq_expected.json").write_text(json.dumps(canary.cq_answers(sg), indent=1) + "\n", encoding="utf-8", newline="\n")
    print("%d entities, %d competency questions" % (len(ents), len(canary.cq_answers(sg))))


if __name__ == "__main__":
    main()
