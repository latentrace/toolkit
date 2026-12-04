import re, csv, sys
from pathlib import Path
sys.path.insert(0, ".")
from wt import paths

REF = Path(paths.ROOT)/"docs"/"ftm_model_reference.md"
OUT = paths.WORK/"ftm_alignment_audit"/"report.md"
ref = REF.read_text(encoding="utf-8")
ftm_props = set(re.findall(r"^\|\s*`([A-Za-z0-9_]+)`\s*\|", ref, re.M))
ftm_schemas = set(re.findall(r"^##\s+([A-Za-z][A-Za-z0-9]+)", ref, re.M))
assert len(ftm_props) > 50

# same meaning, divergent name -> should verbatim align to the FtM property
RENAME = {
  "label": "name",                  # Thing:name (deals done V1; documents_v2 still uses it)
  "effective_date": "date",         # FtM date (also startDate)
  "url": "sourceUrl",               # FtM Thing/Document:sourceUrl (documents_v2)
  "published_date": "date",         # FtM Document:date (documents_v2)
}
# same meaning, but FtM has NO 1:1 type -> stays a WT sidecar BY DECISION, not an action item
DEFERRED = {
  "value_usd_low": "FtM has no money-range type; point value lives in amountUsd",
  "value_usd_high": "FtM has no money-range type; point value lives in amountUsd",
}
# genuinely ours (Lock 2 sidecars / structural edge model) -- no FtM 1:1
SIDECAR = {"id","subtype_legacy","ownership_context","person_role","key_identifier",
  "canonical_node_id","external_ids","tier","Q","R","F","C","confidence_score","source_ids",
  "extraction_method","lead_type","relationship_canonical","original_verb","edge_id","source",
  "target","instrument_legacy","deal_type","legal_authority","cfius_status","address_normalized","type","doc_type","outlet","archive_url"}

def cols(p):
    with open(p, newline="", encoding="utf-8") as f: return next(csv.reader(f))
def klass(c):
    if c in DEFERRED: return f"deferred sidecar (range; {DEFERRED[c]})"
    if c in RENAME: return f"RENAME -> `{RENAME[c]}`  (same meaning, divergent name)"
    if c == "schema": return "FtM-aligned (entity schema discriminator)"
    if c in ftm_props: return "FtM-aligned"
    if c in SIDECAR: return "sidecar (ours / structural, no FtM 1:1)"
    return "REVIEW"

L=["# FtM-alignment audit (Lock 6, at the source)","",
   f"Ground truth: docs/ftm_model_reference.md ({len(ftm_props)} FtM properties, {len(ftm_schemas)} schemata).",""]
ren=[]
for lbl,p in [("nodes_v2",paths.NODES),("edges_v2",paths.EDGES),("edges_v2_leaf",paths.EDGES_LEAF),("deals_v2",paths.DEALS),("documents_v2",paths.DOCUMENTS)]:
    L.append(f"## {lbl} columns")
    for c in cols(p):
        k=klass(c); L.append(f"- `{c}`  ->  {k}")
        if c in RENAME: ren.append((lbl,c,RENAME[c]))
    L.append("")
def cnt(p,pat):
    return sum(len(re.findall(pat,(r.get('notes','') or '')+';'+(r.get('external_ids','') or ''))) for r in csv.DictReader(open(p,newline='',encoding='utf-8')))
am=cnt(paths.EDGES,r"amount_usd="); tot=cnt(paths.EDGES,r"total="); vd=cnt(paths.EDGES,r"value_disclosed"); cik=cnt(paths.NODES,r"CIK:")
L+=["## Lock-6 action list","",
  "### A. RENAME (same meaning, make the name verbatim-FtM):"]
for lbl,c,t in ren: L.append(f"- {lbl}.`{c}`  ->  `{t}`")
L+=["",
  "### B. PROMOTE buried FtM-typed data out of freetext into a first-class FtM-named column:",
  f"- edge notes `amount_usd=` ({am}) + FEC `total=` ({tot})  ->  `amountUsd` + `currency` (route money edges to FtM **Payment**, not Event, which has no money prop)",
  f"- node external_ids `CIK:` ({cik})  ->  first-class `cikCode` column",
  f"- edge notes `value_disclosed` ({vd})  ->  a typed WT sidecar column (no FtM field; stop housing it in freetext)","",
  "### C. Already there (no action): node identity/legal fields + schema discriminator + dates already verbatim-FtM."]
OUT.parent.mkdir(parents=True,exist_ok=True); OUT.write_text("\n".join(L),encoding="utf-8")
print("\n".join(L)); print(f"\n-> {OUT}")
