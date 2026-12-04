"""wt.query - read-only k-hop neighborhood over the canonical graph.

Answers "what surrounds node X" as citable triples: BFS the k-hop
neighborhood around a node id, then emit one sorted line per edge --

    (<id> "A Person") -[FOUNDED tier=confirmed <source ids>]-> (<id> "...")

-- so a session grounds an answer in exactly the edges that support it
(cite edges, never memory). Read-only over canon via wt.paths; never
writes data/. --dir points at a staged dir or fixture instead (the
state.py --dir pattern), accepting either the canonical filenames
(nodes_v2.csv / edges_v2.csv / edges_v2_leaf.csv) or the dossier-fixture
naming (nodes.csv / edges_core.csv / edges_leaf.csv).

Layer honesty: CORE edges only by default; --leaf folds in the leaf
layer, for reach and for rendering. The header always states which
layers were traversed -- an absence claim is only as good as the layers
swept. Truncation (--max-edges) is loud, never silent.

Stdout is ASCII-safe (the cp1252 terminal lane); --out additionally
writes the full UTF-8 rendering to a file (work/ by convention).

Exit codes (read-side convention): 0 = ok, 2 = center not found / bad dir.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import deque
from pathlib import Path

from wt import paths

# staged/fixture dir naming: canonical first, dossier-fixture fallback
_NODE_NAMES = ("nodes_v2.csv", "nodes.csv")
_EDGE_NAMES = ("edges_v2.csv", "edges_core.csv")
_LEAF_NAMES = ("edges_v2_leaf.csv", "edges_leaf.csv")

_ID_SEP = re.compile(r"[;,\s]+")


def _pick(d: Path, names):
    for n in names:
        p = d / n
        if p.exists():
            return p
    return None


def resolve_sources(dir_=None):
    """(nodes_path, edges_path, leaf_path) for live canon or a --dir override."""
    if dir_ is None:
        return paths.NODES, paths.EDGES, paths.EDGES_LEAF
    d = Path(dir_)
    nodes, edges, leaf = (_pick(d, _NODE_NAMES), _pick(d, _EDGE_NAMES),
                          _pick(d, _LEAF_NAMES))
    if nodes is None or edges is None:
        raise FileNotFoundError(
            f"--dir {d}: need nodes as one of {_NODE_NAMES} and edges as one "
            f"of {_EDGE_NAMES}")
    return nodes, edges, leaf


def _read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load(nodes_path, edges_path, leaf_path=None, include_leaf=False):
    """(id -> node row, edge rows). Each edge row gains a _layer tag so the
    rendering can mark leaf edges; leaf rows load ONLY when asked."""
    nodes = {r.get("id", ""): r for r in _read(nodes_path) if r.get("id")}
    edges = []
    for r in _read(edges_path):
        r["_layer"] = "core"
        edges.append(r)
    if include_leaf and leaf_path is not None and Path(leaf_path).exists():
        for r in _read(leaf_path):
            r["_layer"] = "leaf"
            edges.append(r)
    return nodes, edges


def k_hop(edges, center, hops):
    """(edge rows of the induced subgraph, node ids within radius).

    BFS treats edges as undirected -- direction is rendering, not reach
    (an owner is one hop from what it owns in either direction). An edge
    is included iff BOTH endpoints sit inside the radius, so the output
    is the induced k-hop subgraph, not just the BFS tree.
    """
    adj = {}
    for e in edges:
        s, t = e.get("source", ""), e.get("target", "")
        if s and t:
            adj.setdefault(s, set()).add(t)
            adj.setdefault(t, set()).add(s)
    dist = {center: 0}
    q = deque([center])
    while q:
        u = q.popleft()
        if dist[u] >= hops:
            continue
        for v in adj.get(u, ()):
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)
    inside = set(dist)
    sub = [e for e in edges
           if e.get("source") in inside and e.get("target") in inside]
    return sub, inside


def _name_of(nodes, nid):
    row = nodes.get(nid)
    return row.get("name", "") if row else "?unknown-id?"


def _edge_line(e, nodes):
    bits = [e.get("relationship_canonical") or e.get("original_verb") or "?"]
    tier = (e.get("tier") or "").strip()
    if tier:
        bits.append(f"tier={tier}")
    start, end = (e.get("startDate") or "").strip(), (e.get("endDate") or "").strip()
    if start or end:
        bits.append(f"{start}..{end}")
    sids = ";".join(t for t in _ID_SEP.split(e.get("source_ids") or "") if t)
    if sids:
        bits.append(sids)
    if e.get("_layer") == "leaf":
        bits.append("leaf")
    src, tgt = e.get("source", ""), e.get("target", "")
    return (f'({src} "{_name_of(nodes, src)}") '
            f'-[{" ".join(bits)}]-> '
            f'({tgt} "{_name_of(nodes, tgt)}")')


def serialize(nodes, sub_edges, center, hops, layers, max_edges=400):
    """Header + one sorted line per edge. Deterministic; truncation is loud."""
    lines = sorted(_edge_line(e, nodes) for e in sub_edges)
    node_ids = {center}
    for e in sub_edges:
        node_ids.add(e.get("source", ""))
        node_ids.add(e.get("target", ""))
    node_ids.discard("")
    head = [
        f'neighborhood {center} "{_name_of(nodes, center)}" hops={hops} '
        f'layers={layers}',
        f"nodes={len(node_ids)} edges={len(lines)}"
        + ("  (leaf layer NOT traversed; --leaf includes it)"
           if layers == "core" else ""),
    ]
    if len(lines) > max_edges:
        total = len(lines)
        lines = lines[:max_edges]
        lines.append(f"... truncated: showing {max_edges} of {total} edges "
                     f"(raise --max-edges)")
    return head + lines


def suggest(nodes, needle, limit=10):
    """Case-insensitive name/alias contains -- the not-found helper and the
    --find mode. Shortest names first (the most specific match reads first)."""
    low = (needle or "").lower()
    hits = [(nid, r.get("name", "")) for nid, r in nodes.items()
            if low and (low in (r.get("name") or "").lower()
                        or low in (r.get("alias") or "").lower())]
    hits.sort(key=lambda x: (len(x[1]), x[0]))
    return hits[:limit]


def _emit(lines, out=None):
    text = "\n".join(lines) + "\n"
    if out:
        p = Path(out)
        if p.parent and not p.parent.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    sys.stdout.write(text.encode("ascii", "backslashreplace").decode("ascii"))


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="wt.query",
        description="read-only k-hop neighborhood around a node, as citable "
                    "triples (core edges by default; --leaf adds the leaf layer)")
    ap.add_argument("center", nargs="?", help="node id (a letter and digits)")
    ap.add_argument("--find", metavar="SUBSTR",
                    help="list node ids whose name/alias contains SUBSTR; "
                         "no traversal")
    ap.add_argument("--hops", type=int, default=2)
    ap.add_argument("--leaf", action="store_true",
                    help="include the leaf edge layer (reach + rendering)")
    ap.add_argument("--dir", dest="dir_", default=None,
                    help="read a staged/fixture dir instead of live canon")
    ap.add_argument("--out", default=None,
                    help="also write the UTF-8 rendering to this file "
                         "(work/ by convention)")
    ap.add_argument("--max-edges", type=int, default=400)
    a = ap.parse_args(argv)
    if not a.center and not a.find:
        ap.error("need a node id or --find SUBSTR")
    try:
        np_, ep, lp = resolve_sources(a.dir_)
    except FileNotFoundError as e:
        sys.stderr.write(str(e) + "\n")
        return 2
    nodes, edges = load(np_, ep, lp, include_leaf=a.leaf)
    if a.find:
        hits = suggest(nodes, a.find, limit=25)
        _emit([f"{nid}  {name}" for nid, name in hits]
              or [f"no name/alias contains '{a.find}'"])
        return 0
    if a.center not in nodes:
        lines = [f"node id '{a.center}' not found"]
        hits = suggest(nodes, a.center)
        if hits:
            lines.append("nearest name/alias matches:")
            lines += [f"  {nid}  {name}" for nid, name in hits]
        _emit(lines)
        return 2
    sub, _inside = k_hop(edges, a.center, max(0, a.hops))
    layers = "core+leaf" if a.leaf else "core"
    _emit(serialize(nodes, sub, a.center, a.hops, layers, a.max_edges), a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
