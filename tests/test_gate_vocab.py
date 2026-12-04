"""Gate check #7: an enumerated canon column takes only a vocabulary value (the BOUNDARY leg).

`gate.py --dir` is the stage-then-gate boundary every canon apply passes. A `doc_type` or a
`relationship_canonical` outside `inputs/vocab/` now makes it RED, so a new value is a vocabulary row
before it is a value in canon (inputs/vocab/README.md). A deprecated label is a visible line, not a
failure: live canon carries two, and the vocab verdict already lists them with their USE pointers.
Tiny frames under tmp_path; no live data."""
import pandas as pd

from wt.security import gate


def _write(d, verb="OWNS", leaf_verb="HOLDS_ASSET", doc_type=None):
    nodes = pd.DataFrame({"id": ["O1", "O2"], "schema": ["Organization", "Organization"],
                          "name": ["A", "B"], "status": ["", ""], "notes": ["", ""]})
    edges = pd.DataFrame({"edge_id": ["E1"], "source": ["O1"], "target": ["O2"],
                          "relationship_canonical": [verb], "source_ids": ["S1"], "notes": [""]})
    leaf = pd.DataFrame({"edge_id": ["E2"], "source": ["O1"], "target": ["O2"],
                         "relationship_canonical": [leaf_verb], "source_ids": [""], "notes": [""]})
    deals = pd.DataFrame({"id": ["D1"], "notes": [""]})
    docs = pd.DataFrame({"id": ["S1"], "notes": [""]})
    if doc_type is not None:
        docs["doc_type"] = [doc_type]
    for name, df in [("nodes_v2.csv", nodes), ("edges_v2.csv", edges), ("edges_v2_leaf.csv", leaf),
                     ("deals_v2.csv", deals), ("documents_v2.csv", docs)]:
        df.to_csv(d / name, index=False)


def test_vocabulary_values_are_green(tmp_path):
    _write(tmp_path, doc_type="sec_filing")
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green, res.failures
    assert any(ln.startswith("[vocab") for ln in res.lines)


def test_an_unknown_verb_in_either_edge_file_is_red(tmp_path):
    _write(tmp_path, verb="PALS_WITH")
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert not res.green and any("relationship_canonical" in f and "PALS_WITH" in f for f in res.failures)
    _write(tmp_path, leaf_verb="NEAR")
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert not res.green and any("edges leaf" in f and "NEAR" in f for f in res.failures)


def test_an_unknown_doc_type_is_red(tmp_path):
    _write(tmp_path, doc_type="napkin_sketch")
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert not res.green and any("doc_type" in f and "napkin_sketch" in f for f in res.failures)


def test_a_deprecated_label_is_a_line_not_a_failure(tmp_path):
    _write(tmp_path, verb="HOLDS")
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green, res.failures
    assert any("deprecated" in ln and "HOLDS" in ln for ln in res.lines)


def test_an_absent_column_is_tolerated_with_a_line(tmp_path):
    _write(tmp_path)                                    # documents carry no doc_type column
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green, res.failures
    assert any("doc_type column absent" in ln for ln in res.lines)
