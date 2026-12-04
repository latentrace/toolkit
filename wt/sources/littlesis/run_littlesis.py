"""LittleSis power-map driver. Seeds (canon nodes, curated in
inputs/littlesis/<roster>.csv) -> LittleSis search -> match -> relationships ->
counterparts resolved vs canon (wt.graph.near_miss) -> STAGED lead-tier
candidates. Lead-emit-only: NO canon write, NO merge, NO tier promotion, NO
mint (counterparts are RANKED for adjudication; the kickoff + safe_apply own
any write). Operator guide: docs/sources/LITTLESIS_README.md.

Modes:
  --probe                 egress + known-answer probe (one search call); no staging.
  --fetch-only            fetch every seed's search + relationship pages and persist
                          the RAW payload cache (raw/index.json + one file per URL,
                          sha256 manifest). The keyboard-lane leg when the remote
                          lane's egress policy blocks littlesis.org.
  --from-raw <dir>        replay the pipeline from a raw cache (no egress): the
                          remote-lane leg. Same parsers, same STOPs.
  --resolve-demo          --from-raw over the frozen test fixture cache, staged as
                          PARTIAL under work/. Proves the wiring without the network.
  (default)               fetch + stage in one go (needs egress).

A zero is a hypothesis: a seed search that returns zero hits is reported as
NO_MATCH in the entity map and counted in the digest; a payload that is not the
expected shape is a SchemaMismatch STOP (exit 2). An egress/policy block is an
EGRESS-STOP (exit 3), never retried or routed around.
"""
import argparse
import csv
import hashlib
import json
import pathlib
import sys
from datetime import date

import pandas as pd

from wt import paths
from wt.graph import near_miss as nm
from wt.sources.littlesis import littlesis_parse as lp
from wt.sources.littlesis.littlesis_client import LittleSisClient, EgressBlocked

OUTDIR = paths.WORK / "littlesis"
SEEDS = paths.INPUTS / "littlesis" / "seeds.csv"
FIXTURE_RAW = paths.ROOT / "tests" / "fixtures" / "littlesis" / "raw"
MAX_PAGES = 10

EDGE_COLS = ["edge_id", "source", "target", "relationship_canonical", "original_verb",
             "role", "post", "tier", "Q", "R", "F", "C", "confidence_score",
             "source_ids", "startDate", "endDate", "status", "extraction_method",
             "lead_type", "notes", "amountUsd", "currency", "sharesValue"]
EDGE_EXTRA = ["ls_rel_id", "ls_category", "via_near_miss"]


def _sha256(b):
    return hashlib.sha256(b).hexdigest()


# --- seeds ----------------------------------------------------------------------

def load_seeds(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    seeds = []
    for r in rows:
        seeds.append({
            "node_id": (r.get("node_id") or "").strip(),
            "name": (r.get("name") or "").strip(),
            "schema": (r.get("schema") or "Organization").strip(),
            "query": (r.get("query") or r.get("name") or "").strip(),
            "aliases": [a for a in (r.get("aliases") or "").split("|") if a.strip()],
            "role": (r.get("role") or "").strip(),
        })
    return seeds


# --- raw cache --------------------------------------------------------------------

def _raw_name(url):
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16] + ".json"


def write_raw_cache(client, raw_dir):
    raw_dir = pathlib.Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    index, manifest = {}, {}
    for url, text in client.raw.items():
        name = _raw_name(url)
        (raw_dir / name).write_text(text, encoding="utf-8")
        index[url] = name
        manifest[name] = _sha256(text.encode("utf-8"))
    (raw_dir / "index.json").write_text(json.dumps(index, indent=1, sort_keys=True),
                                        encoding="utf-8")
    (raw_dir / "manifest.sha256.json").write_text(
        json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return index, manifest


def cache_fetch(raw_dir):
    """fetch(url, timeout) that replays a raw cache. A URL absent from the cache
    is a STOP (RuntimeError), never a silent empty payload. Verifies each file
    against the sha256 manifest when one is present (the checksum gate)."""
    raw_dir = pathlib.Path(raw_dir)
    index = json.loads((raw_dir / "index.json").read_text(encoding="utf-8"))
    mpath = raw_dir / "manifest.sha256.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else {}

    def fetch(url, timeout):
        name = index.get(url)
        if not name:
            raise RuntimeError("raw cache miss (not fetched): %s" % url)
        text = (raw_dir / name).read_text(encoding="utf-8")
        want = manifest.get(name)
        if want and _sha256(text.encode("utf-8")) != want:
            raise RuntimeError("raw cache CHECKSUM MISMATCH: %s" % name)
        return 200, text
    return fetch


# --- pipeline ---------------------------------------------------------------------

def match_seeds(client, seeds):
    """Search each seed; pick_match; return entity-map rows (one per seed)."""
    rows = []
    for s in seeds:
        payload = client.search(s["query"])
        hits = lp.normalize_search_hits(payload)
        m = lp.pick_match(s, hits)
        rows.append({**s, "aliases": "|".join(s["aliases"]), "n_hits": len(hits), **m})
    return rows


def fetch_relationships(client, entity_map, max_pages=MAX_PAGES):
    """Relationship pages for every LINKed seed. Returns (rels, included, truncated)."""
    all_rels, included, truncated = [], {}, []
    seen = set()
    for row in entity_map:
        if row["disposition"] != "LINK":
            continue
        pages = client.relationships_all(row["ls_id"], max_pages=max_pages)
        if len(pages) >= max_pages:
            truncated.append(row["ls_id"])
        rels, inc = lp.normalize_relationships(pages)
        for r in rels:
            if r["ls_rel_id"] not in seen:
                seen.add(r["ls_rel_id"])
                all_rels.append(r)
        for k, v in inc.items():
            included.setdefault(k, v)
    return all_rels, included, truncated


def _next_edge_id(edges_core, edges_leaf):
    mx = 0
    for p in (edges_core, edges_leaf):
        with open(p, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                eid = r.get("edge_id", "")
                if eid.startswith("E") and eid[1:].isdigit():
                    mx = max(mx, int(eid[1:]))
    return mx + 1


def _next_s_id(documents):
    mx = 0
    with open(documents, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            sid = r.get("id", "")
            if sid.startswith("S") and sid[1:].isdigit():
                mx = max(mx, int(sid[1:]))
    return "S%d" % (mx + 1)


def build_stage(entity_map, rels, included, nodes_df, batch_sid, today,
                first_edge_no=None):
    """entity map + rels + canon nodes -> the staged tables (pure over inputs)."""
    id_map = {}
    for row in entity_map:
        if row["disposition"] == "LINK" and row["node_id"]:
            id_map[int(row["ls_id"])] = row["node_id"]
    for rec in included.values():
        pass
    # counterparts: everything unmapped; resolve against canon via near_miss
    cands = lp.counterpart_candidates(rels, included, id_map)
    findings = nm.check_candidates(cands, nodes_df) if cands else []
    counterparts = []
    for c, f in zip(cands, findings):
        via = ""
        if f.disposition == "LINK" and f.near_id:
            id_map[c["ls_id"]] = f.near_id
            via = f.near_id
        counterparts.append({
            "ls_id": c["ls_id"], "name": c["name"], "schema": c["schema"],
            "degree": c["degree"], "types": c["types"], "url": c["url"],
            "near_disposition": f.disposition, "near_id": f.near_id,
            "near_name": f.near_name, "near_basis": f.basis,
            "all_matches": ";".join("%s:%s" % (m.node_id, m.kind) for m in f.matches),
            "mapped_via_near_miss": via,
            "blurb": lp.wrap_external(c["blurb"]),
        })
    # edges between two canon-resolved endpoints
    edges, dropped = [], {"unmapped_endpoint": 0, "no_canon_term": 0, "self_loop": 0}
    seed_ids = set(id_map.values())
    for rel in rels:
        term, _ = lp.CATEGORY_TO_CANON.get(rel["category"], (None, ""))
        if term is None:
            dropped["no_canon_term"] += 1
            continue
        e = lp.rel_to_edge(rel, id_map, batch_sid, today, included)
        if e is None:
            src, tgt = id_map.get(rel["entity1_id"]), id_map.get(rel["entity2_id"])
            dropped["self_loop" if (src and src == tgt) else "unmapped_endpoint"] += 1
            continue
        near_side = [x for x in (e["source"], e["target"])
                     if any(cp["mapped_via_near_miss"] == x for cp in counterparts)]
        e["via_near_miss"] = ";".join(near_side)
        edges.append(e)
    edges.sort(key=lambda e: e["ls_rel_id"])
    if first_edge_no is not None:
        for i, e in enumerate(edges):
            e["edge_id"] = "E%d" % (first_edge_no + i)
    stamps = [lp.node_stamp(r["node_id"], r["ls_id"], r["url"], batch_sid, today)
              for r in entity_map if r["disposition"] == "LINK" and r["node_id"]]
    return {"entity_map": entity_map, "counterparts": counterparts, "edges": edges,
            "stamps": stamps, "dropped": dropped, "id_map": id_map}


def _write_csv(path, rows, cols):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})


def stage(result, rels, outdir, batch_sid, today, partial=False, truncated=(),
          seeds_path=None):
    outdir = pathlib.Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    em_cols = ["node_id", "name", "schema", "role", "query", "aliases", "n_hits",
               "disposition", "ls_id", "ls_name", "basis", "alternatives", "url"]
    _write_csv(outdir / "entity_map.csv", result["entity_map"], em_cols)
    cp_cols = ["ls_id", "name", "schema", "degree", "types", "near_disposition",
               "near_id", "near_name", "near_basis", "all_matches",
               "mapped_via_near_miss", "url", "blurb"]
    _write_csv(outdir / "counterparts_ranked.csv", result["counterparts"], cp_cols)
    _write_csv(outdir / "edges_add_lead.csv", result["edges"], EDGE_COLS + EDGE_EXTRA)
    _write_csv(outdir / "node_stamps.csv", result["stamps"],
               ["id", "external_ids_add", "notes_add"])
    rel_cols = ["ls_rel_id", "entity1_id", "entity2_id", "category_id", "category",
                "description1", "description2", "description", "amount", "currency",
                "start_date", "end_date", "is_current", "url"]
    _write_csv(outdir / "relationships_raw.csv", rels, rel_cols)

    em = result["entity_map"]
    disp = {}
    for r in em:
        disp[r["disposition"]] = disp.get(r["disposition"], 0) + 1
    cps = result["counterparts"]
    nd = {}
    for c in cps:
        nd[c["near_disposition"]] = nd.get(c["near_disposition"], 0) + 1
    tag = "PARTIAL (resolve-demo over the frozen fixture cache)" if partial else "run"
    lines = [
        "# LittleSis power-map - staged candidates (%s)" % tag, "",
        "Lead-emit-only. NOT canon. Community-sourced: every row is tier=lead and",
        "corroboration-only; nothing here merges, promotes, or mints. The kickoff",
        "and safe_apply own any write.", "",
        "batch document id (minted at staging): %s   date: %s" % (batch_sid, today),
        "seeds: %s" % (seeds_path or "(fixture)"), "",
        "## Seeds -> LittleSis entity map",
        "  " + ", ".join("%s=%d" % kv for kv in sorted(disp.items())),
        "  NO_MATCH seeds are STOPs to verify (a zero is a hypothesis), listed in entity_map.csv.",
        "  HOLD = ambiguous exact hits (never auto-picked); REVIEW = containment only.", "",
        "## Relationships fetched: %d  (Education dropped: %d; unmapped endpoint: %d; self-loop: %d)" % (
            len(rels), result["dropped"]["no_canon_term"],
            result["dropped"]["unmapped_endpoint"], result["dropped"]["self_loop"]),
        "  truncated at max_pages: %s" % (", ".join(str(t) for t in truncated) or "none"), "",
        "## Staged lead edges (both endpoints in canon): %d  -> edges_add_lead.csv" % len(result["edges"]),
        "  via_near_miss marks an endpoint resolved by exact-name near_miss LINK, not by seed id;",
        "  the reviewer confirms identity before apply (name match alone is never merge evidence).", "",
        "## Node stamps (external_ids littlesis:entity:<id>): %d -> node_stamps.csv" % len(result["stamps"]), "",
        "## Counterparts NOT in canon (ranked by degree, resolved vs canon): %d -> counterparts_ranked.csv" % len(cps),
        "  near_miss: " + ", ".join("%s=%d" % kv for kv in sorted(nd.items())),
        "  A counterpart enters canon only through the ER gate + this run's signed kickoff.", "",
    ]
    top = [c for c in cps if c["near_disposition"] != "LINK"][:25]
    if top:
        lines.append("### Top unmapped counterparts")
        for c in top:
            lines.append("  - LS%d %s [%s] degree=%d near=%s%s" % (
                c["ls_id"], c["name"], c["schema"], c["degree"], c["near_disposition"],
                (" -> %s %s" % (c["near_id"], c["near_name"])) if c["near_id"] else ""))
    (outdir / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    manifest = {}
    for p in sorted(outdir.glob("*.csv")):
        manifest[p.name] = _sha256(p.read_bytes())
    (outdir / "stage_manifest.sha256.json").write_text(
        json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return outdir


def run_pipeline(client, seeds, nodes_df, outdir, batch_sid, today, first_edge_no,
                 max_pages=MAX_PAGES, partial=False, seeds_path=None):
    entity_map = match_seeds(client, seeds)
    rels, included, truncated = fetch_relationships(client, entity_map, max_pages)
    result = build_stage(entity_map, rels, included, nodes_df, batch_sid, today,
                         first_edge_no)
    stage(result, rels, outdir, batch_sid, today, partial=partial,
          truncated=truncated, seeds_path=seeds_path)
    return result, rels


def _load_nodes():
    return pd.read_csv(paths.NODES, dtype=str, keep_default_na=False, encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="LittleSis power-map driver (lead-emit-only).")
    ap.add_argument("--probe", action="store_true", help="egress + known-answer probe only")
    ap.add_argument("--fetch-only", action="store_true",
                    help="fetch and persist the raw payload cache; stage nothing")
    ap.add_argument("--from-raw", metavar="DIR", help="replay from a raw cache (no egress)")
    ap.add_argument("--resolve-demo", action="store_true",
                    help="replay the frozen fixture cache -> PARTIAL stage under work/")
    ap.add_argument("--seeds", default=str(SEEDS))
    ap.add_argument("--outdir", default=str(OUTDIR))
    ap.add_argument("--raw-dir", default=None, help="raw cache dir (default <outdir>/raw)")
    ap.add_argument("--max-pages", type=int, default=MAX_PAGES)
    args = ap.parse_args(argv)
    today = date.today().isoformat()
    outdir = pathlib.Path(args.outdir)
    raw_dir = pathlib.Path(args.raw_dir) if args.raw_dir else outdir / "raw"

    if args.probe:
        client = LittleSisClient()
        try:
            n, names = client.probe()
        except EgressBlocked as e:
            print("EGRESS-STOP:", e)
            print("littlesis.org is not on this session's egress allowlist. Report the "
                  "blocked host; do not route around it. Run --fetch-only at the "
                  "keyboard, commit the raw cache, then --from-raw here.")
            return 3
        print("probe: %d hits for %r; sample: %s" % (n, "Foundation", names))
        return 0 if n else 2

    if args.resolve_demo:
        seeds_path = FIXTURE_RAW.parent / "seeds_fixture.csv"
        client = LittleSisClient(fetch=cache_fetch(FIXTURE_RAW), min_interval=0,
                                 sleep=lambda s: None)
        seeds = load_seeds(seeds_path)
        nodes = _load_nodes()
        sid = _next_s_id(paths.DOCUMENTS)
        first = _next_edge_id(paths.EDGES, paths.EDGES_LEAF)
        out = outdir / "resolve_demo"
        try:
            result, rels = run_pipeline(client, seeds, nodes, out, sid, today, first,
                                        args.max_pages, partial=True,
                                        seeds_path=str(seeds_path))
        except lp.SchemaMismatch as e:
            print("SCHEMA-MISMATCH STOP:", e)
            return 2
        print("resolve-demo staged PARTIAL to %s: %d seeds, %d rels, %d edges, %d counterparts"
              % (out, len(result["entity_map"]), len(rels), len(result["edges"]),
                 len(result["counterparts"])))
        return 0

    if not pathlib.Path(args.seeds).exists():
        ap.error("no seed file at %s: name a CSV with --seeds" % args.seeds)
    seeds = load_seeds(args.seeds)
    if args.from_raw:
        client = LittleSisClient(fetch=cache_fetch(args.from_raw), min_interval=0,
                                 sleep=lambda s: None)
    else:
        client = LittleSisClient()

    try:
        if args.fetch_only:
            entity_map = match_seeds(client, seeds)
            fetch_relationships(client, entity_map, args.max_pages)
            index, manifest = write_raw_cache(client, raw_dir)
            print("fetch-only: %d URLs cached to %s (manifest sha256 written); "
                  "commit the cache and replay with --from-raw" % (len(index), raw_dir))
            return 0
        nodes = _load_nodes()
        sid = _next_s_id(paths.DOCUMENTS)
        first = _next_edge_id(paths.EDGES, paths.EDGES_LEAF)
        result, rels = run_pipeline(client, seeds, nodes, outdir, sid, today, first,
                                    args.max_pages, seeds_path=args.seeds)
        if not args.from_raw:
            write_raw_cache(client, raw_dir)
    except EgressBlocked as e:
        print("EGRESS-STOP:", e)
        return 3
    except lp.SchemaMismatch as e:
        print("SCHEMA-MISMATCH STOP:", e)
        return 2
    print("staged to %s: %d seeds, %d rels, %d lead edges, %d counterparts (see RUN_DIGEST.md)"
          % (outdir, len(result["entity_map"]), len(rels), len(result["edges"]),
             len(result["counterparts"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
