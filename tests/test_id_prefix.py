"""wt/graph/id_prefix.py -- an id's prefix must match the file it sits in
(a documents_v2.csv row that carries an O-prefixed id collides with a node id).

Pure function over {file: [ids]}; no live data (synthetic ids only).
"""
from wt.graph.id_prefix import EXPECTED_PREFIXES, mismatches


def test_expected_prefixes_cover_the_five_files():
    assert EXPECTED_PREFIXES == {"nodes_v2.csv": ("O", "P"), "edges_v2.csv": ("E",),
                                 "edges_v2_leaf.csv": ("E",), "deals_v2.csv": ("D",),
                                 "documents_v2.csv": ("S",)}


def test_a_document_row_with_a_node_id_is_named():
    ids = {"documents_v2.csv": ["S1", "O97376", "S3"], "nodes_v2.csv": ["O1", "P2"],
           "deals_v2.csv": ["D1"], "edges_v2.csv": ["E1"], "edges_v2_leaf.csv": ["E2"]}
    assert mismatches(ids) == [("documents_v2.csv", "O97376")]


def test_clean_ids_report_nothing():
    ids = {"documents_v2.csv": ["S1"], "nodes_v2.csv": ["O1", "P2"], "deals_v2.csv": ["D1"],
           "edges_v2.csv": ["E1"], "edges_v2_leaf.csv": ["E2"]}
    assert mismatches(ids) == []


def test_blank_and_unknown_files_are_ignored():
    assert mismatches({"nodes_v2.csv": ["", "O1"], "other.csv": ["Z9"]}) == []


def test_order_is_file_then_id_stable():
    ids = {"nodes_v2.csv": ["S9", "E1"], "deals_v2.csv": ["O2"]}
    assert mismatches(ids) == [("deals_v2.csv", "O2"), ("nodes_v2.csv", "S9"),
                               ("nodes_v2.csv", "E1")]
