"""SUPERSEDED 2026-10-04 by wt.security.safe_merge: it refuses to run
against canon (wt/graph/superseded.py).

Security-tier dedup: collapse EXACT-normalized duplicate Security nodes
(case/punctuation/mojibake-dash variants of the same instrument). Distinct
tranches/series are preserved (normalization keeps every series/tranche token).
Survivor = highest edge-degree, tie->lowest numeric ID; survivor name normalized
to the cleanest variant (prefer mixed-case, real '-' over the mojibake char).
Reuses the proven fold/rewire/verify logic. Backups + residual/provenance checks.
"""
from wt import paths
import re, shutil
from datetime import date
import pandas as pd
from collections import defaultdict

if __name__ != "__main__":  # layout hygiene: script module, runs canonical writes
    raise ImportError(f"{__name__} is a run-on-execute script; invoke via python -m, never import")
from wt.graph.superseded import refuse_live_canon  # noqa 
refuse_live_canon("wt.graph.merge_security")


TODAY = date.today().isoformat()
n = pd.read_csv(str(paths.NODES), dtype=str, engine="python").fillna("")
core = pd.read_csv(str(paths.EDGES), dtype=str, engine="python").fillna("")
leaf = pd.read_csv(str(paths.EDGES_LEAF), dtype=str, engine="python").fillna("")

def norm(s):
    s = s.lower()
    s = re.sub(r"[‐-―�−]+", "-", s)  # dashes + replacement char
    s = re.sub(r"[.,]", "", s)
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

sec = n[n["schema"] == "Security"].copy()
groups = defaultdict(list)
for _, r in sec.iterrows():
    groups[norm(r["name"])].append(r["id"])
clusters = [ids for ids in groups.values() if len(ids) > 1]

def deg(o):
    return (int(((core.source==o)|(core.target==o)).sum())
            + int(((leaf.source==o)|(leaf.target==o)).sum()))
def num(o):
    return int(re.sub(r"\D","",o) or 0)
def clean_score(name):
    # lower is cleaner: penalize mojibake and ALL-CAPS
    moji = name.count("�")
    allcaps = 1 if name == name.upper() else 0
    return (moji, allcaps, len(name))

PAIRS = {}      # victim -> survivor
RENAME = {}     # survivor -> cleanest name
nmap = {r["id"]: r["name"] for _, r in sec.iterrows()}
for ids in clusters:
    survivor = sorted(ids, key=lambda o: (-deg(o), num(o)))[0]
    cleanest = sorted(ids, key=lambda o: clean_score(nmap[o]))[0]
    RENAME[survivor] = nmap[cleanest]
    for v in ids:
        if v != survivor:
            PAIRS[v] = survivor

print(f"clusters={len(clusters)} victims={len(PAIRS)} survivors={len(set(PAIRS.values()))}")
for ids in clusters:
    sv = [o for o in ids if o not in PAIRS][0]
    print(f"  survivor {sv} <- {[v for v in ids if v!=sv]}  name={RENAME[sv]!r}")

FILL_COLS = ["classification","ownership_context","person_role","jurisdiction",
             "nationality","incorporationDate","address","address_normalized",
             "key_identifier","leiCode","taxNumber","registrationNumber",
             "legalForm","external_ids","subtype_legacy"]
TIER_RANK = {"": 0, "lead": 1, "tentative": 2, "corroborated": 3, "ground_truth": 4}

shutil.copy(str(paths.NODES),str(paths.NODES) + ".pre_dedup_security.bak")
shutil.copy(str(paths.EDGES),str(paths.EDGES) + ".pre_dedup_security.bak")
shutil.copy(str(paths.EDGES_LEAF),str(paths.EDGES_LEAF) + ".pre_dedup_security.bak")

idx = {oid:i for i,oid in zip(n.index, n["id"])}
def uniq(parts):
    out=[]
    for p in parts:
        p=p.strip()
        if p and p not in out: out.append(p)
    return out
def remap_token(s):
    if not s: return s
    return re.sub(r"\bO\d+\b", lambda m: PAIRS.get(m.group(0), m.group(0)), s)

for victim, sur in PAIRS.items():
    vi, si = idx[victim], idx[sur]
    vrow, srow = n.loc[vi], n.loc[si]
    sur_name = RENAME.get(sur, srow["name"])
    al = uniq(srow["alias"].split("|") + [vrow["name"], srow["name"]] + vrow["alias"].split("|"))
    al = [a for a in al if a != sur_name]
    n.at[si,"alias"] = "|".join(al)
    n.at[si,"topics"] = "|".join(uniq(srow["topics"].split("|")+vrow["topics"].split("|")))
    for c in FILL_COLS:
        if not srow[c].strip() and vrow[c].strip():
            n.at[si,c] = vrow[c]
    n.at[si,"name"] = sur_name
    disc = f"; victim_status={vrow['status']}" if vrow["status"]!=srow["status"] else ""
    merged = f"[MERGED {TODAY}: absorbed {victim}; exact-normalized duplicate security of {sur}{disc}]"
    s_notes = srow["notes"].strip(); vn = vrow["notes"].strip()
    n.at[si,"notes"] = " ".join(x for x in [s_notes,
                              (f"[from {victim}] {vn}" if vn else ""), merged] if x)

touched_core = set(core[(core.source.isin(PAIRS))|(core.target.isin(PAIRS))]["edge_id"])
touched_leaf = set(leaf[(leaf.source.isin(PAIRS))|(leaf.target.isin(PAIRS))]["edge_id"])
for e in (core, leaf):
    e["source"] = e["source"].map(lambda x: PAIRS.get(x,x))
    e["target"] = e["target"].map(lambda x: PAIRS.get(x,x))
    e["source_ids"] = e["source_ids"].map(remap_token)
    e["notes"] = e["notes"].map(remap_token)

# structural fields remapped on ALL rows (no provenance lives there); notes
# stay third-party-only -- survivor [MERGED ...] lines keep victim ids literal
vic = set(PAIRS); survivors = set(PAIRS.values())
n["canonical_node_id"] = n["canonical_node_id"].map(lambda x: PAIRS.get(x,x))
for c in ("key_identifier","external_ids","alias"):
    n[c] = n[c].map(remap_token)
third = ~n["id"].isin(vic | survivors)
n.loc[third,"notes"] = n.loc[third,"notes"].map(remap_token)

# Keep-one rule: per duplicate key, exactly one row survives (all untouched
# twins stay; otherwise the lowest-edge_id touched edge); the dropped
# duplicates' source_ids are unioned into the survivor and the survivor takes
# the MAX tier of the collapsed set (never a silent downgrade -- matches the
# merge_leg4/merge_safe2 reference contract).
def clean_edges(e, touched, name):
    loops = e[(e.edge_id.isin(touched)) & (e.source==e.target)]
    e = e[~e.edge_id.isin(loops["edge_id"])].copy()
    e["_k"] = e["source"]+"|"+e["target"]+"|"+e["relationship_canonical"]
    has_tier = "tier" in e.columns
    dup_ids, keep_sids, keep_tier = [], {}, {}
    for _, grp in e.groupby("_k", sort=False):
        t = grp[grp.edge_id.isin(touched)]
        if t.empty or len(grp) < 2: continue
        u = grp[~grp.edge_id.isin(touched)]
        if len(u):
            keep, drop = u.loc[u.edge_id.map(num).idxmin()], t
        else:
            keep = t.loc[t.edge_id.map(num).idxmin()]
            drop = t[t.edge_id != keep["edge_id"]]
        if len(drop):
            dup_ids += drop["edge_id"].tolist()
            keep_sids[keep["edge_id"]] = ";".join(uniq(
                keep["source_ids"].split(";")
                + [p for s in drop["source_ids"] for p in s.split(";")]))
            if has_tier:  # survivor takes MAX tier of {keep} u {dropped dups}
                keep_tier[keep["edge_id"]] = max(
                    [keep["tier"]] + drop["tier"].tolist(),
                    key=lambda x: TIER_RANK.get(x, 0))
    e = e[~e.edge_id.isin(dup_ids)].drop(columns="_k")
    for eid, sids in keep_sids.items():
        e.loc[e.edge_id == eid, "source_ids"] = sids
    for eid, tier in keep_tier.items():
        e.loc[e.edge_id == eid, "tier"] = tier
    print(f"{name}: touched={len(touched)}, {len(loops)} self-loop, {len(dup_ids)} dup-edge dropped")
    return e
core = clean_edges(core, touched_core, "core")
leaf = clean_edges(leaf, touched_leaf, "leaf")
n_out = n[~n["id"].isin(vic)].copy()

# verify
struct = ["id","canonical_node_id","key_identifier","external_ids"]
non_sur = ~n_out["id"].isin(survivors)
resid=[]
for v in vic:
    pat=re.compile(rf"\b{v}\b")
    for c in struct:
        if n_out[c].apply(lambda s: bool(pat.search(s))).any(): resid.append((v,"nodes."+c))
    if n_out.loc[non_sur,"notes"].apply(lambda s: bool(pat.search(s))).any(): resid.append((v,"notes(non-sur)"))
    if n_out["alias"].apply(lambda s: bool(pat.search(s))).any(): resid.append((v,"alias"))
    for nm,e in [("core",core),("leaf",leaf)]:
        for c in ["source","target","source_ids","notes"]:
            if e[c].apply(lambda s: bool(pat.search(s))).any(): resid.append((v,nm+"."+c))
assert not resid, f"RESIDUAL: {resid}"
prov=[v for v in vic if not n_out["notes"].str.contains(rf"absorbed {v}\b").any()]
assert not prov, f"LOST provenance: {prov}"
print(f"verify clean: 0 structural refs; {len(vic)} provenance lines intact")
print(f"nodes {len(n)} -> {len(n_out)}; Security {int((n.schema=='Security').sum())} -> {int((n_out.schema=='Security').sum())}")

n_out.to_csv(str(paths.NODES), index=False, encoding="utf-8")
core.to_csv(str(paths.EDGES), index=False, encoding="utf-8")
leaf.to_csv(str(paths.EDGES_LEAF), index=False, encoding="utf-8")
print("wrote nodes_v2.csv + edges_v2.csv + edges_v2_leaf.csv")
