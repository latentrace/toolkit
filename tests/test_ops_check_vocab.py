"""The vocabulary LINT leg:
orient WARNs when live canon carries a doc_type or relationship_canonical the vocabulary does not know.
The gate already refuses one at the commit boundary (check #7); this is the earlier notice, and the
catch for a value that reached canon before the gate learned the rule. Deprecated labels are an OK
line with the count, not a WARN: a standing warning on a known, listed debt trains the reader to skip
the check. Tiny CSVs under tmp_path; no live data."""
import pandas as pd

import ops_check as oc


def _canon(d, verb="OWNS", doc_type="sec_filing"):
    pd.DataFrame({"id": ["O1", "O2"], "schema": ["Organization"] * 2, "name": ["A", "B"],
                  "status": ["", ""], "notes": ["", ""]}).to_csv(d / "nodes_v2.csv", index=False)
    pd.DataFrame({"edge_id": ["E1"], "source": ["O1"], "target": ["O2"], "relationship_canonical": [verb],
                  "source_ids": ["S1"], "notes": [""]}).to_csv(d / "edges_v2.csv", index=False)
    pd.DataFrame({"edge_id": ["E2"], "source": ["O1"], "target": ["O2"], "relationship_canonical": ["HOLDS"],
                  "source_ids": [""], "notes": [""]}).to_csv(d / "edges_v2_leaf.csv", index=False)
    pd.DataFrame({"id": ["D1"], "notes": [""]}).to_csv(d / "deals_v2.csv", index=False)
    pd.DataFrame({"id": ["S1"], "doc_type": [doc_type], "notes": [""]}).to_csv(d / "documents_v2.csv", index=False)


def test_known_values_pass_with_the_deprecated_count(tmp_path, capsys):
    _canon(tmp_path)
    before = len(oc.warnings)
    oc.check_vocab(data_dir=tmp_path)
    out = capsys.readouterr().out
    assert len(oc.warnings) == before
    assert "OK" in out and "deprecated" in out and "HOLDS" in out


def test_an_unknown_live_value_warns(tmp_path, capsys):
    _canon(tmp_path, verb="PALS_WITH", doc_type="napkin_sketch")
    before = len(oc.warnings)
    oc.check_vocab(data_dir=tmp_path)
    out = capsys.readouterr().out
    assert len(oc.warnings) == before + 2
    assert "PALS_WITH" in out and "napkin_sketch" in out and "inputs/vocab" in out


def test_the_check_is_registered():
    assert ("vocab", oc.check_vocab) in oc.CHECKS
