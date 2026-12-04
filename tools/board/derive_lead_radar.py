"""derive_lead_radar -- the terminal-lane canon derive for the lead radar
(Lead_Radar_v2_Spec_2026-06-21, P0; built 2026-08-05, decision-discipline audit).

Reads tools/board/lead_registry.json (the single source of truth for the lead set)
plus quiescent, committed canon (edges_v2.csv, documents_v2.csv) and writes:

  tools/board/lead_radar_data.json   -- the data of record
  tools/board/lead_radar_data.js     -- the same payload as `window.LEAD_RADAR_DATA`
                                        so the artifact renders under file:// (the
                                        board convention: artifact paints from a
                                        refreshed data file, never a live fetch)

Per lead (spec's judge-ratified P0 set):
  - rung badge: the registry's discrete state, passed through verbatim -- evidence
    is never reduced to one float.
  - tier histogram: anchor edges by ladder tier (composition, not an average).
  - records-held ratio: anchor edges whose source_ids resolve to a held documents_v2
    row (or a CL:<docket> reference) over bare internal pointers.
  - signal: SHIPPED DARK (the spec's own hard-no fallback: until the derive can
    distinguish a checkable-unresolved item from a re-report of a settled fact, a
    dark axis is honest and a buzz axis is not). The gap-rank therefore runs on
    evidence composition alone (the fallback the spec itself names).
  - sort key: the UNVERIFIED SHARE, round(100 * below-corroborated/total) --
    labeled a SORT KEY over the histogram, never "evidence strength" (spec
    hard-no #1). Chosen over a records-held gap because the source_ids invariant
    makes every canon edge resolvable, so held/total sits near 1 and cannot rank;
    composition varies and is the fallback the spec prescribes. The honest read of
    held-high + verified-low is: the records to verify from are already in hand.
  - high-stakes flag: registry high_stakes AND rung not settled; rendered
    "HIGH STAKES - SIGNAL DARK" while the signal axis is dark (the N-day dormancy
    rule activates only when signal lights up).

Selector language (registry `selector`, a list of clauses, union; always excludes
NODE_REDIRECT_OF): {"nodes": [...], "verbs": [...]} selects core edges incident to
any listed node (all verbs when `verbs` empty); {"cites": ["S28"]} selects edges
whose source_ids carry the named document id. A clause carrying BOTH nodes and
cites requires both (AND) -- the intersection form that keeps a widely-cited
document from dragging unrelated edges
onto a lead's spoke.

READ-ONLY over canon; run when canon is quiescent (terminal lane), never from a
mid-write sandbox. Zero hand-set numbers: every figure in the payload derives from
canon or passes through from the registry. ASCII-only output.
"""
import csv
import datetime as _dt
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from wt import paths  # noqa
from wt.dossier import classify  # noqa  (is_primary_doc: the map)

REGISTRY = HERE / "lead_registry.json"
OUT_JSON = HERE / "lead_radar_data.json"
OUT_JS = HERE / "lead_radar_data.js"
TIERS = ("ground_truth", "corroborated", "tentative", "lead")
MAX_DRAWER_RECORDS = 8
_TIER_RANK = {t: i for i, t in enumerate(TIERS)}  # ground_truth first


def _read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def split_ids(cell):
    return [t for t in (cell or "").replace(",", ";").split(";") if t.strip()]


def select_edges(edges, clauses):
    """Union of the registry clauses over CORE edges; redirects never count as
    evidence. Within one clause, nodes(+verbs) and cites are ANDed when both are
    present. Pure. Returns edges in stable edge_id order, deduped."""
    picked = {}
    for cl in clauses or []:
        nodes = set(cl.get("nodes") or [])
        verbs = set(cl.get("verbs") or [])
        cites = set(cl.get("cites") or [])
        if not nodes and not cites:
            continue                      # an empty clause selects nothing, loudly not everything
        for e in edges:
            if e.get("relationship_canonical") == "NODE_REDIRECT_OF":
                continue
            node_ok = True
            if nodes:
                node_ok = ((e.get("source") in nodes or e.get("target") in nodes)
                           and (not verbs or e.get("relationship_canonical") in verbs))
            cite_ok = True
            if cites:
                cite_ok = bool(cites & set(split_ids(e.get("source_ids"))))
            if node_ok and cite_ok:
                picked[e["edge_id"]] = e
    return [picked[k] for k in sorted(picked)]


def record_status(edge, documents):
    """(held, [(record_name, 'Primary'|'Secondary'), ...]) for one edge. Held iff
    any source_id resolves to a documents_v2 row or is a CL:<docket> reference --
    the record is in hand and NAMED, vs a bare internal pointer. Conservative:
    an unresolvable source_id holds nothing, and a derived_reference/PLACEHOLDER
    row is bookkeeping, not a held record. A CL docket renders named but stays
    Secondary (claims.py rule: a docket reference is resolvable, not a primary
    record we hold; the personal layer's held opinions are S### rows)."""
    recs = []
    for sid in split_ids(edge.get("source_ids")):
        doc = documents.get(sid)
        if doc and doc.get("doc_type") != "derived_reference" \
                and not (doc.get("name") or "").startswith("PLACEHOLDER"):
            kind = "Primary" if classify.is_primary_doc(doc.get("doc_type", "")) else "Secondary"
            recs.append(("%s (%s)" % (doc.get("name", sid), sid), kind))
        elif sid.startswith("CL:"):
            recs.append(("Federal court docket %s (CourtListener)" % sid[3:], "Secondary"))
    return bool(recs), recs


def derive_lead(reg_lead, edges, documents):
    """One registry lead -> one payload lead. Pure over its inputs."""
    anchor_edges = select_edges(edges, reg_lead.get("selector"))
    hist = {t: 0 for t in TIERS}
    off_ladder = 0
    held = 0
    held_primary = 0
    records, pointers = [], []
    for e in sorted(anchor_edges,
                    key=lambda e: (_TIER_RANK.get((e.get("tier") or "").strip(), 9),
                                   e.get("edge_id", ""))):
        t = (e.get("tier") or "").strip()
        if t in hist:
            hist[t] += 1
        else:
            off_ladder += 1  # gate check #6 makes this structurally impossible; counted, not hidden
        is_held, recs = record_status(e, documents)
        if is_held:
            held += 1
            if any(k == "Primary" for _, k in recs):
                held_primary += 1        # edge-grain, same denominator as held/total
            records.extend(recs)
        else:
            pointers.append("%s %s->%s" % (e.get("relationship_canonical", "?"),
                                           e.get("source", "?"), e.get("target", "?")))
    total = len(anchor_edges)
    seen, uniq = set(), []
    for name, kind in records:            # dedupe, strongest-first order preserved
        if name not in seen:
            seen.add(name)
            uniq.append([name, kind])
    drawer = uniq[:MAX_DRAWER_RECORDS]
    if len(uniq) > MAX_DRAWER_RECORDS:
        drawer.append(["+%d more held records in the claim sheet"
                       % (len(uniq) - MAX_DRAWER_RECORDS), "More"])
    for p in pointers[:max(0, MAX_DRAWER_RECORDS - len(drawer))]:
        drawer.append(["%s -- internal pointer, no record held yet" % p, "Pointer"])
    verified = hist["ground_truth"] + hist["corroborated"]
    rung = reg_lead["rung"]
    return {
        "id": reg_lead["id"],
        "title": reg_lead["title"],
        "short": reg_lead["short"],
        "pkg": reg_lead["pkg"],
        "rung": rung["label"],
        "rungClass": rung["class"],
        "hist": hist,
        "off_ladder": off_ladder,
        "total": total,
        "held": held,
        "held_pct": round(100.0 * held / total) if total else 0,
        "held_primary": held_primary,
        "verified_pct": round(100.0 * verified / total) if total else 0,
        "sort_key": round(100.0 * (total - verified) / total) if total else 100,
        "high_stakes_flag": bool(reg_lead.get("high_stakes")) and rung["class"] != "settled",
        "records": drawer,
        "sowhat": reg_lead["so_what"],
        "verify": reg_lead["verify_via"],
    }


def derive(registry, edges, documents_rows):
    documents = {d["id"]: d for d in documents_rows if d.get("id")}
    active = [ld for ld in registry["leads"] if not ld.get("held_off")]
    held_off = [ld["id"] for ld in registry["leads"] if ld.get("held_off")]
    leads = [derive_lead(ld, edges, documents) for ld in active]
    leads.sort(key=lambda x: (-x["sort_key"], x["id"]))
    return {
        "generated_at": _dt.datetime.now().replace(microsecond=0).isoformat(),
        "signal": {"dark": True,
                   "reason": ("signal axis shipped dark per the spec fallback: the derive "
                              "cannot yet distinguish checkable-unresolved items from "
                              "re-reports, so the gap-rank runs on evidence composition "
                              "alone; a dark axis is honest, a buzz axis is not")},
        "held_off": held_off,
        "leads": leads,
    }


def main():
    if not REGISTRY.is_file():
        print("no %s yet: write your lead set there first, as JSON of this shape:" % REGISTRY.relative_to(ROOT).as_posix())
        print('  {"leads": [{"id": "L1", "title": "...", "short": "...", "pkg": "...",')
        print('    "rung": {"label": "open", "class": "open|split|settled"},')
        print('    "selector": [{"nodes": ["<node id>"], "verbs": []}, {"cites": ["<document id>"]}],')
        print('    "so_what": "...", "verify_via": "...", "high_stakes": false, "held_off": false}]}')
        print("The selector language is in this file's docstring. On a fresh clone the graph is the demo graph.")
        return 2
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    edges = _read_csv(paths.EDGES)
    docs = _read_csv(paths.DOCUMENTS)
    payload = derive(registry, edges, docs)
    try:  # provenance stamp, fail-soft (no git in some environments)
        payload["canon_head"] = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
            text=True, timeout=10).stdout.strip()
    except Exception:
        payload["canon_head"] = ""
    OUT_JSON.write_text(json.dumps(payload, indent=1, ensure_ascii=True) + "\n",
                        encoding="utf-8")
    OUT_JS.write_text("window.LEAD_RADAR_DATA = %s;\n"
                      % json.dumps(payload, ensure_ascii=True), encoding="utf-8")
    for ld in payload["leads"]:
        print("%-10s total=%-3d held=%-3d sort_key=%-3d hist=%s" %
              (ld["id"], ld["total"], ld["held"], ld["sort_key"],
               {k: v for k, v in ld["hist"].items() if v}))
    print("held off: %s" % (payload["held_off"] or "none"))
    print("wrote %s + .js  (canon %s)" % (OUT_JSON.name, payload["canon_head"] or "?"))


if __name__ == "__main__":
    sys.exit(main())
