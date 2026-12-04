"""Read-only canon loader for the dossier projector.

Pulls the exact-id subgraph of a subject anchor. Exact-id join only, no fuzzy -
name-matching a neighbour would re-import the parent/subsidiary trap. All reads
go through an injectable CanonSource so the test points at the frozen fixture and
the live run points at canon via wt.paths; no module reads a bare filename.

Reads with newline="" + explicit UTF-8 (the CRLF read-mechanic). Writes nothing.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from wt import paths
from wt.dossier import classify

_ID_SEP = re.compile(r"[;, ]+")

# --- litigation overlay (P5 personal layer) ------------
# The court layer routes into the subject's dossier two ways:
#   * FIRM-LEVEL: party->Event edges whose litigant is an org the subject
#     FOUNDED/OWNS/CONTROLS, restricted to the CourtListener-minted layer
#     (source_ids carry a CL:<docket> token) - the firm-level footprint.
#   * PERSONAL: party->Event edges whose litigant is the SUBJECT
#     itself (source == anchor). These cite
#     a primary court_opinion (S###) rather than a CL: roster docket.
# Both are deterministic, exact-id, no fuzzy match.
LITIGATION_VERBS = frozenset({"PLAINTIFF", "DEFENDANT", "NAMED_IN"})
CONTROL_VERBS = frozenset({"FOUNDED", "OWNS", "CONTROLS"})
_REPRESENTED_BY = "REPRESENTED_BY"
_HELD_POSITION_AT = "HELD_POSITION_AT"


def split_ids(s: str):
    return [t for t in _ID_SEP.split(s or "") if t]


def _has_cl(edge: dict) -> bool:
    """The edge cites a CourtListener docket (the litigation layer)."""
    return any(t.startswith("CL:") for t in split_ids(edge.get("source_ids")))


@dataclass(frozen=True)
class CanonSource:
    """The five canonical tables as paths, + the (optional) source-coverage matrix.

    Injectable: live or fixture. `coverage` is the matrix CSV
    (work/checkers/<subject>_coverage.csv); it is a work/ artifact, NOT canon, so
    it is optional - a missing matrix omits the sweeps half of Source Coverage,
    never errors (the primary-disclosure half still renders from canon)."""
    nodes: Path
    edges: Path
    edges_leaf: Path
    documents: Path
    deals: Path
    coverage: Path | None = None

    @classmethod
    def live(cls, anchor: str = "none") -> "CanonSource":
        cov = paths.WORK / "checkers" / f"{anchor.lower()}_coverage.csv"
        return cls(paths.NODES, paths.EDGES, paths.EDGES_LEAF,
                   paths.DOCUMENTS, paths.DEALS, cov)

    @classmethod
    def from_dir(cls, d) -> "CanonSource":
        d = Path(d)
        cov = d / "coverage_matrix.csv"
        return cls(d / "nodes.csv", d / "edges_core.csv", d / "edges_leaf.csv",
                   d / "documents.csv", d / "deals.csv",
                   cov if cov.exists() else None)


def _read(path: Path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@dataclass
class Subgraph:
    anchor: str
    subject: dict
    nodes: dict            # id -> node row (P/O), includes the subject
    deals: dict            # id -> deal row (D endpoints)
    documents: dict        # id -> document row (S ids cited by the edges)
    core_edges: list       # edge rows touching the anchor (source or target)
    leaf_edges: list       # leaf edge rows touching the anchor
    # mission spine: NON-anchor edges on a bounded path from the
    # subject to a mission target. Kept separate from core/leaf so the claim sheet
    # (anchor edges only) and its counts are untouched. Defaulted, so callers that
    # build a Subgraph directly (the section-routing canary) need not supply them.
    spine_edges: list = field(default_factory=list)
    spine_nodes: dict = field(default_factory=dict)        # id -> node row (spine endpoints)
    spine_documents: dict = field(default_factory=dict)    # S id -> doc (cited by spine edges)
    # litigation overlay: the court layer reached
    # through the subject's CONTROLLED org. Kept separate from core/leaf so the claim
    # sheet (anchor edges only) and its counts stay untouched - a read-side overlay,
    # exactly like the mission spine.
    lit_party_edges: list = field(default_factory=list)    # firm-level party->Event PLAINTIFF/DEFENDANT/NAMED_IN
    lit_personal_edges: list = field(default_factory=list)  # subject-as-party->Event (P5 personal layer)
    lit_rep_edges: list = field(default_factory=list)      # party->firm / party->Person REPRESENTED_BY
    lit_hpa_edges: list = field(default_factory=list)      # counsel Person->firm HELD_POSITION_AT
    lit_nodes: dict = field(default_factory=dict)          # id -> node row (Event / firm / counsel)
    lit_documents: dict = field(default_factory=dict)      # S id -> doc cited by overlay edges
    coverage_rows: list = field(default_factory=list)      # matrix rows for the anchor

    def all_documents(self) -> dict:
        """Every document cited anywhere in the subgraph: anchor edges + the mission
        spine + the litigation overlay. Used to resolve a synthesis sidecar's
        source_id (which may cite a spine/overlay doc, not an anchor-edge doc)."""
        return {**self.documents, **self.spine_documents, **self.lit_documents}

    def neighbor(self, edge: dict) -> str:
        """The non-anchor endpoint of an edge."""
        return edge["target"] if edge["source"] == self.anchor else edge["source"]

    def display_name(self, node_id: str) -> str:
        """Human name for any endpoint id, falling back to the id itself."""
        if node_id in self.nodes:
            return self.nodes[node_id]["name"]
        if node_id in self.spine_nodes:
            return self.spine_nodes[node_id]["name"]
        if node_id in self.lit_nodes:
            return self.lit_nodes[node_id]["name"]
        if node_id in self.deals:
            return self.deals[node_id].get("name") or node_id   # deals label->name
        return node_id

    def is_resolved(self, node_id: str) -> bool:
        """A node carries a resolvable external id (LEI / CIK / EIN / regNum)."""
        n = self.nodes.get(node_id)
        if not n:
            return False
        keys = ("leiCode", "registrationNumber", "taxNumber", "external_ids",
                "key_identifier")
        return any((n.get(k) or "").strip() for k in keys)


def _mission_spine(anchor, all_edges, nodes_index):
    """Bounded mission-cluster edges: subject -> org -> mission target, where the
    hub org is adjacent to a mission target AND reachable from the anchor within
    two hops. Returns the set of edges on those paths (connector + branch), each a
    real canon edge carrying its source_ids. Deterministic: representative edges
    are chosen by smallest edge_id; nothing is fuzzy-matched.

    Edges are NON-anchor (they do not touch the subject), so they never enter the
    claim sheet - this is a read-side overlay for the cluster section only.
    """
    adj = {}            # node id -> list of (other id, edge)
    for e in all_edges:
        s, t = e["source"], e["target"]
        if s == t:      # skip self-loops (known debt)
            continue
        adj.setdefault(s, []).append((t, e))
        adj.setdefault(t, []).append((s, e))

    def smallest(edges):
        return min(edges, key=lambda e: e["edge_id"])

    # dist-1: anchor's neighbours, with a representative anchor edge each
    hop1 = {}
    for other, e in adj.get(anchor, []):
        hop1.setdefault(other, []).append(e)
    R1 = {nid: smallest(es) for nid, es in hop1.items()}

    # dist-2: nodes reached via some A in R1, with the (A, A-node edge) connector
    hop2 = {}
    for a in R1:
        for other, e in adj.get(a, []):
            if other == anchor or other in R1:
                continue
            hop2.setdefault(other, []).append((a, e))
    R2 = {nid: min(v, key=lambda ae: ae[1]["edge_id"]) for nid, v in hop2.items()}

    spine = {}          # edge_id -> edge (dedup)
    for nid, node in nodes_index.items():
        if nid == anchor or not classify.is_mission_target(node):
            continue
        for hub, e in adj.get(nid, []):
            if hub == anchor:
                continue                       # direct subject->target is a holding, not a cluster
            if hub in R1:                      # subject -> hub -> target (2 hops)
                spine[e["edge_id"]] = e
                ae = R1[hub]
                spine[ae["edge_id"]] = ae
            elif hub in R2:                    # subject -> A -> hub -> target
                spine[e["edge_id"]] = e
                a, ae2 = R2[hub]
                spine[ae2["edge_id"]] = ae2
                ae1 = R1[a]
                spine[ae1["edge_id"]] = ae1
    return list(spine.values())


def _litigation_overlay(anchor, all_edges, nodes_index):
    """The litigation layer reached through the subject's CONTROLLED org.

    1. controlled = orgs the subject FOUNDED / OWNS / CONTROLS (either edge dir).
    2. party_edges = party->Event litigation edges whose litigant is a controlled
       org AND that carry a CL:<docket> source_id (the CourtListener mint).
    3. enablers = REPRESENTED_BY edges off those controlled-org litigants
       (party->firm + party->lead-counsel-Person), and the HELD_POSITION_AT edges
       that place those lead counsel at their firms.
    4. personal = party->Event litigation edges whose litigant is the SUBJECT itself
       (source == anchor) - the personal-litigation layer (P5). These cite a primary
       court_opinion rather than a CL: roster docket, so they are NOT _has_cl-gated.
    Returns (party_edges, rep_edges, hpa_edges, personal_edges) - real canon edges.
    Every edge is a real canon row carrying its source_ids; nothing is fuzzy."""
    controlled = set()
    for e in all_edges:
        if e["relationship_canonical"] not in CONTROL_VERBS:
            continue
        if e["source"] == anchor:
            controlled.add(e["target"])
        elif e["target"] == anchor:
            controlled.add(e["source"])

    party_edges = [e for e in all_edges
                   if e["relationship_canonical"] in LITIGATION_VERBS
                   and e["source"] in controlled and _has_cl(e)]
    rep_edges = [e for e in all_edges
                 if e["relationship_canonical"] == _REPRESENTED_BY
                 and e["source"] in controlled and _has_cl(e)]
    counsel_ids = {e["target"] for e in rep_edges
                   if (nodes_index.get(e["target"]) or {}).get("schema") == "Person"}
    hpa_edges = [e for e in all_edges
                 if e["relationship_canonical"] == _HELD_POSITION_AT
                 and e["source"] in counsel_ids and _has_cl(e)]
    personal_edges = [e for e in all_edges
                      if e["relationship_canonical"] in LITIGATION_VERBS
                      and e["source"] == anchor]
    return party_edges, rep_edges, hpa_edges, personal_edges


def _read_coverage(path, anchor):
    """Read the source-coverage matrix rows for `anchor` (or [])."""
    if not path or not Path(path).exists():
        return []
    return [r for r in _read(path) if r.get("subject") == anchor]


def load_subgraph(anchor: str, source: CanonSource) -> Subgraph:
    """Pull the exact-id subgraph for `anchor` from a CanonSource (read-only)."""
    nodes_all = _read(source.nodes)
    edges_all = _read(source.edges)
    leaf_all = _read(source.edges_leaf)
    docs_all = _read(source.documents)
    deals_all = _read(source.deals)

    core = [e for e in edges_all if e["source"] == anchor or e["target"] == anchor]
    leaf = [e for e in leaf_all if e["source"] == anchor or e["target"] == anchor]

    endpoints, sids = set(), set()
    for e in core + leaf:
        endpoints.add(e["source"])
        endpoints.add(e["target"])
        sids.update(split_ids(e["source_ids"]))

    nodes = {n["id"]: n for n in nodes_all if n["id"] in endpoints}
    deals = {d["id"]: d for d in deals_all if d["id"] in endpoints}
    documents = {d["id"]: d for d in docs_all if d["id"] in sids}

    subject = nodes.get(anchor)
    if subject is None:
        raise ValueError(f"subject anchor {anchor!r} not found in nodes")

    nodes_index = {n["id"]: n for n in nodes_all}
    spine_edges = _mission_spine(anchor, edges_all + leaf_all, nodes_index)
    spine_nodes, spine_sids = {}, set()
    for e in spine_edges:
        for ep in (e["source"], e["target"]):
            if ep in nodes_index:
                spine_nodes[ep] = nodes_index[ep]
        spine_sids.update(split_ids(e["source_ids"]))
    spine_documents = {d["id"]: d for d in docs_all if d["id"] in spine_sids}

    # litigation overlay (feature f) - reached through the CONTROLLED org, like the
    # spine; its endpoint nodes / cited S-docs live in lit_nodes / lit_documents. The
    # personal layer (P5) is reached through the subject directly (source == anchor).
    lit_party, lit_rep, lit_hpa, lit_personal = _litigation_overlay(
        anchor, edges_all, nodes_index)
    lit_nodes, lit_sids = {}, set()
    for e in lit_party + lit_personal + lit_rep + lit_hpa:
        for ep in (e["source"], e["target"]):
            if ep in nodes_index:
                lit_nodes[ep] = nodes_index[ep]
        lit_sids.update(split_ids(e["source_ids"]))
    lit_documents = {d["id"]: d for d in docs_all if d["id"] in lit_sids}
    coverage_rows = _read_coverage(source.coverage, anchor)

    return Subgraph(anchor=anchor, subject=subject, nodes=nodes, deals=deals,
                    documents=documents, core_edges=core, leaf_edges=leaf,
                    spine_edges=spine_edges, spine_nodes=spine_nodes,
                    spine_documents=spine_documents,
                    lit_party_edges=lit_party, lit_personal_edges=lit_personal,
                    lit_rep_edges=lit_rep, lit_hpa_edges=lit_hpa,
                    lit_nodes=lit_nodes, lit_documents=lit_documents,
                    coverage_rows=coverage_rows)
