"""Path grade -- a chain of hops is as strong as its weakest hop.

A chain claim ("A owns B, whose director is C") rests on every hop at once. Sayari's traversal
crosses possibly-same-as links by default, links its own documentation says are made by blocking
keys alone; BvD grades an ultimate owner by the weakest link in its path (UO+, UO, UO-). Canon
already holds the per-edge tier; this grades the chain:

- each hop's effective tier is its tier, capped by its basis: an edge that cites no record caps at
  lead; a derived edge caps at corroborated (inferred edges cap at corroborated, the house rule);
  an identity hop that rests on a name alone, or a vendor's possibly-same-as link, caps at lead;
- the floor is the lowest effective tier over the chain, and the weakest hops are named;
- consecutive hops must share an endpoint, or the chain is refused.

A hop is a canon edge (``E#####``), an identity hop between two canon nodes the chain treats as one
(``same:P1=P2:name`` or ``same:O1=O2:identifier``), or a staged row (a vendor path's hop, with its
``basis``). The grade is a reading aid, never a merge or an adjudication: a name-only hop
goes to the entity-resolution procedure, not into a sentence. Read-only; ids, relations, tiers and
bases only, never names or notes. ASCII-only stdout.

    python3 -m wt.graph.path_grade <edge> same:<id>=<id>:name <edge> [--dir <canary>] [--staged <csv>]
"""
from __future__ import annotations

import argparse
import csv
import re
import sys

from wt import query

TIERS = ("lead", "tentative", "corroborated", "ground_truth")
RANK = {t: n for n, t in enumerate(TIERS)}
BASES = ("record", "derived", "unsourced", "identity_identifier", "identity_name_only",
         "vendor_psa", "vendor_record")
CAPS = {"unsourced": "lead", "derived": "corroborated", "identity_name_only": "lead",
        "vendor_psa": "lead"}
IDENTITY_DEFAULT_TIER = {"identity_identifier": "corroborated", "identity_name_only": "lead"}
CAP_NOTES = {
    "unsourced": "a hop that cites no record caps the chain at lead",
    "derived": "a derived edge caps the chain at corroborated",
    "identity_name_only": "a hop that rests on a name alone caps the chain at lead: it goes to "
                          "entity resolution before it goes into a sentence",
    "vendor_psa": "a vendor's possibly-same-as link caps the chain at lead: it is a blocking-key "
                  "group, not a match",
}
_IDENTITY = re.compile(r"^same:([A-Z]+\d+)=([A-Z]+\d+):(name|identifier)$")
_IDS = re.compile(r"[;,\s]+")


def _tier(t, where):
    t = (t or "").strip()
    if t not in RANK:
        raise ValueError("%s: tier %r is not one of %s" % (where, t, TIERS))
    return t


def edge_basis(e):
    """The basis of one canon edge row, from the fields canon records."""
    method = (e.get("extraction_method") or "").lower()
    tokens = [t.strip() for t in (e.get("lead_type") or "").upper().split(";")]
    # DERIVED and DERIVED_FROM_DEAL_PARTIES mark an inference; *_DERIVABLE names a source to check
    if method.startswith("derived") or any(t == "DERIVED" or t.startswith("DERIVED_") for t in tokens):
        return "derived"
    # source_ids alone decides "unsourced": on 2026-10-20, 925 of the 938 edges whose lead_type
    # carries MISSING_SOURCE cited at least one document, so the flag does not mean "no record"
    if not [s for s in _IDS.split(e.get("source_ids") or "") if s]:
        return "unsourced"
    return "record"


def edge_hop(e):
    eid = e.get("edge_id", "")
    return {"hop": eid, "a": e.get("source", ""), "b": e.get("target", ""),
            "relation": e.get("relationship_canonical") or e.get("original_verb") or "",
            "tier": _tier(e.get("tier"), eid), "basis": edge_basis(e)}


def parse_identity(tok):
    """(a, b, basis) from ``same:A=B:name`` or ``same:A=B:identifier``."""
    m = _IDENTITY.match((tok or "").strip())
    if not m:
        raise ValueError("an identity hop is same:<id>=<id>:name or same:<id>=<id>:identifier, not %r"
                         % tok)
    return m.group(1), m.group(2), "identity_name_only" if m.group(3) == "name" else "identity_identifier"


def identity_hop(a, b, how, tier=None):
    basis = "identity_name_only" if how == "name" else "identity_identifier"
    token = "same:%s=%s:%s" % (a, b, how)
    return {"hop": token, "a": a, "b": b, "relation": "SAME_AS",
            "tier": _tier(tier or IDENTITY_DEFAULT_TIER[basis], token), "basis": basis}


def staged_hop(row):
    hid = row.get("hop_id", "")
    basis = (row.get("basis") or "").strip()
    if basis not in BASES:
        raise ValueError("%s: basis %r is not one of %s" % (hid, basis, BASES))
    return {"hop": hid, "a": row.get("source", ""), "b": row.get("target", ""),
            "relation": row.get("relationship", ""), "tier": _tier(row.get("tier"), hid),
            "basis": basis}


def grade_path(hops):
    """The chain's floor, each hop's effective tier, the weakest hops and the notes that apply."""
    if not hops:
        raise ValueError("a path needs at least one hop")
    for prev, nxt in zip(hops, hops[1:]):
        if not ({prev["a"], prev["b"]} & {nxt["a"], nxt["b"]}):
            raise ValueError("the path breaks between %s and %s: they share no endpoint"
                             % (prev["hop"], nxt["hop"]))
    out, notes = [], []
    for h in hops:
        eff, capped = h["tier"], ""
        cap = CAPS.get(h["basis"])
        if cap and RANK[cap] < RANK[eff]:
            eff, capped = cap, h["basis"]
        if h["basis"] in CAP_NOTES and CAP_NOTES[h["basis"]] not in notes:
            notes.append(CAP_NOTES[h["basis"]])
        out.append(dict(h, effective=eff, capped_by=capped))
    floor = min((h["effective"] for h in out), key=RANK.get)
    return {"floor": floor, "hops": out,
            "weakest": [h["hop"] for h in out if h["effective"] == floor], "notes": notes}


def _canon_edges(dir_=None):
    nodes_p, edges_p, leaf_p = query.resolve_sources(dir_)
    _, edges = query.load(nodes_p, edges_p, leaf_p, include_leaf=True)
    return {e.get("edge_id"): e for e in edges if e.get("edge_id")}


def hops_from_tokens(tokens, edges, staged=None):
    staged = staged or {}
    hops = []
    for tok in tokens:
        if tok.startswith("same:"):
            a, b, basis = parse_identity(tok)
            hops.append(identity_hop(a, b, "name" if basis == "identity_name_only" else "identifier"))
        elif tok in staged:
            hops.append(staged_hop(staged[tok]))
        elif tok in edges:
            hops.append(edge_hop(edges[tok]))
        else:
            raise ValueError("%s is not a canon edge, a staged hop or an identity hop" % tok)
    return hops


def render(g):
    lines = ["path floor %s; weakest %s" % (g["floor"], ", ".join(g["weakest"]))]
    for h in g["hops"]:
        lines.append("  %s  %s -[%s]- %s  tier %s  basis %s  effective %s%s"
                     % (h["hop"], h["a"], h["relation"], h["b"], h["tier"], h["basis"], h["effective"],
                        "  (capped by %s)" % h["capped_by"] if h["capped_by"] else ""))
    lines += ["  note: " + n for n in g["notes"]]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("hops", nargs="+", help="E#####, same:A=B:name|identifier, or a staged hop_id")
    ap.add_argument("--dir", help="a staged or fixture directory in place of live canon")
    ap.add_argument("--staged", help="a CSV of staged hops: hop_id,source,target,relationship,tier,basis")
    a = ap.parse_args(argv)
    staged = {}
    if a.staged:
        with open(a.staged, encoding="utf-8", newline="") as fh:
            staged = {r["hop_id"]: r for r in csv.DictReader(fh)}
    try:
        g = grade_path(hops_from_tokens(a.hops, _canon_edges(a.dir), staged))
    except ValueError as e:
        print("path_grade: %s" % e)
        return 2
    print(render(g).encode("ascii", "replace").decode("ascii"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
