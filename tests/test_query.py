"""wt.query k-hop neighborhood - frozen tiny fixture, never live canon.

The fixture graph (tests/fixtures/query_graph/) is shaped to pin the traversal
semantics exactly:

    P1 --E1--> O1 --E2--> O2 --E3--> O3 <--E6-- O9   (O9 = unreachable island
    ^          |                                       at hops<=3)
    +---E4---- O4 <--E5-- O1                          (E5 joins two ring-1 nodes)
    leaf: O2 --E99001--> P1                            (leaf layer, off by default)
"""
import os

from wt.cli import dispatch
from wt.query import k_hop, load, main, resolve_sources, serialize, suggest

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "query_graph")


def _graph(leaf=False):
    np_, ep, lp = resolve_sources(FIX)
    return load(np_, ep, lp, include_leaf=leaf)


def _ids(edge_rows):
    return {e["edge_id"] for e in edge_rows}


def test_hops1_is_the_induced_subgraph_not_the_bfs_tree():
    _, edges = _graph()
    sub, inside = k_hop(edges, "P1", 1)
    # E5 connects two ring-1 neighbors (O1, O4): induced semantics include it
    assert _ids(sub) == {"E1", "E4", "E5"}
    assert inside == {"P1", "O1", "O4"}


def test_hops2_adds_ring2_but_no_boundary_crossing_edge():
    _, edges = _graph()
    sub, inside = k_hop(edges, "P1", 2)
    assert _ids(sub) == {"E1", "E2", "E4", "E5"}   # E3's far endpoint is 3 out
    assert inside == {"P1", "O1", "O2", "O4"}


def test_hops3_reaches_o3_never_the_island():
    _, edges = _graph()
    sub, inside = k_hop(edges, "P1", 3)
    assert "E3" in _ids(sub)
    assert "E6" not in _ids(sub)      # O9 sits 4 hops out
    assert "O9" not in inside


def test_direction_is_rendering_not_reach():
    # E4 points INTO the center (O4 -> P1); O4 must still be one hop away
    _, edges = _graph()
    _, inside = k_hop(edges, "P1", 1)
    assert "O4" in inside


def test_leaf_layer_changes_reach_only_when_asked():
    _, edges = _graph(leaf=False)
    sub, _ = k_hop(edges, "P1", 1)
    assert "E99001" not in _ids(sub)
    _, edges = _graph(leaf=True)
    sub, inside = k_hop(edges, "P1", 1)
    # the leaf edge pulls O2 into ring 1, and core E2 (O1-O2) rides along
    assert {"E99001", "E2"} <= _ids(sub)
    assert "O2" in inside


def test_serialize_header_citations_and_determinism():
    nodes, edges = _graph()
    sub, _ = k_hop(edges, "P1", 1)
    out = serialize(nodes, sub, "P1", 1, "core")
    assert out[0] == 'neighborhood P1 "Alpha Person" hops=1 layers=core'
    assert out[1].startswith("nodes=3 edges=3")
    assert "leaf layer NOT traversed" in out[1]   # layer honesty in the header
    body = out[2:]
    assert body == sorted(body)                   # deterministic ordering
    joined = "\n".join(body)
    assert "tier=confirmed" in joined
    assert "S90001;S90002" in joined                  # source_ids normalized, kept
    assert '(O4 "Epsilon Fund")' in joined        # names resolved inline


def test_leaf_edges_are_marked_in_the_rendering():
    nodes, edges = _graph(leaf=True)
    sub, _ = k_hop(edges, "P1", 1)
    out = serialize(nodes, sub, "P1", 1, "core+leaf")
    leaf_lines = [ln for ln in out if "E99001" in ln or "UNDERLYING_ASSET_OF" in ln]
    assert leaf_lines and all("leaf" in ln for ln in leaf_lines)
    assert "NOT traversed" not in out[1]


def test_truncation_is_loud_never_silent():
    nodes, edges = _graph()
    sub, _ = k_hop(edges, "P1", 3)
    out = serialize(nodes, sub, "P1", 3, "core", max_edges=2)
    assert any("truncated: showing 2 of" in ln for ln in out)


def test_suggest_matches_name_contains():
    nodes, _ = _graph()
    assert ("O2", "Gamma Capital") in suggest(nodes, "gamma")
    assert suggest(nodes, "zzz-no-such") == []


def test_main_missing_center_exits_2_with_suggestions(capsys):
    rc = main(["O2-typo-gamma", "--dir", FIX])
    assert rc == 2
    assert "not found" in capsys.readouterr().out


def test_main_find_mode_lists_ids(capsys):
    rc = main(["--find", "gamma", "--dir", FIX])
    assert rc == 0
    assert "O2" in capsys.readouterr().out


def test_main_out_writes_utf8_file(tmp_path, capsys):
    dest = tmp_path / "n.txt"
    rc = main(["P1", "--hops", "1", "--dir", FIX, "--out", str(dest)])
    assert rc == 0
    text = dest.read_text(encoding="utf-8")
    assert 'neighborhood P1 "Alpha Person"' in text
    capsys.readouterr()   # stdout mirrored; just drain it


def test_dispatcher_routes_query_readonly():
    calls = []
    rc = dispatch(["query", "O90231", "--hops", "1"],
                  lambda tail: calls.append(list(tail)) or 0)
    assert rc == 0
    assert calls == [["-m", "wt.query", "O90231", "--hops", "1"]]
