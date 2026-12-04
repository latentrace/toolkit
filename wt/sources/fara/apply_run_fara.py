"""Driver: apply the matched FARA registrant field-fill (address + FARA#) from
fara_nodes_diff.csv to canonical nodes via the tested apply_fara.apply_diff, plus a
single batch Document for provenance. Mirrors apply_run.py.

Scope decisions (operator, T2-B):
  - MATCHED rows only. The no_match rows are left byte-identical and unannotated:
    they include persons who WERE caught via the short-form path
    (fara_person_edges.csv), so a registrant-'no_match' note on them would mislead.
  - NO edges minted, NO re-targeting here — those are adjudicated in
    chat. This driver only fills empty address + unions FARA# (append-only).
Does NOT modify apply_fara.py / fara_resolver.py / fara_parse.py logic.
"""
from wt import paths
import re
import shutil
import pandas as pd
from wt.sources.fara.apply_fara import apply_diff
from wt.sources._base.applyutil import next_s_id

if __name__ != "__main__":  # layout hygiene: script module, runs canonical writes
    raise ImportError(f"{__name__} is a run-on-execute script; invoke via python -m, never import")


TODAY = "2026-06-05"
FURL = ("https://efile.fara.gov/api/v1/Registrants|ForeignPrincipals|"
        "ShortFormRegistrants/json/Active (T2-B API pull 2026-06-05)")


def mint_batch_doc(documents, today, url):
    sid = next_s_id(documents)
    row = {"id": sid, "name": f"FARA eFile registrant batch {today}",
           "doc_type": "fara_registrant", "outlet": "FARA eFile (DOJ NSD)",
           "sourceUrl": url, "tier": "ground_truth",
           "notes": f"[ENRICHED {today}: FARA registrant address + FARA# field-fill batch]"}
    add = pd.DataFrame([row]).reindex(columns=documents.columns).fillna("")
    return pd.concat([documents, add], ignore_index=True), sid


# 1. load
# run_fara wrote this CSV in the platform (cp1252) encoding; latin-1 reads it
# losslessly and the matched rows we apply are ASCII.
diff = pd.read_csv(str(paths.WORK / "fara_nodes_diff.csv"), dtype=str, encoding="latin-1").fillna("")
nodes = pd.read_csv(str(paths.NODES), dtype=str).fillna("")
docs = pd.read_csv(str(paths.DOCUMENTS), dtype=str).fillna("")

# 2. matched field-fill rows ONLY
matched = diff[diff["status"] == "matched"].copy()
records = [r.to_dict() for _, r in matched.iterrows()]
print(f"matched field-fill rows: {len(records)} -> {[r['org_id'] for r in records]}")

# 3. backup canonical
shutil.copy(str(paths.NODES), "nodes_v2.csv.pre_fara_apply.bak")
shutil.copy(str(paths.DOCUMENTS), "documents_v2.csv.pre_fara_apply.bak")

# 4. mint batch Document, then apply
docs_out, sid = mint_batch_doc(docs, TODAY, FURL)
print(f"minted batch Document {sid}")
nodes_out = apply_diff(nodes, records, TODAY, sid)

# 5. invariants
assert len(nodes_out) == len(nodes), "node row count changed!"
assert len(docs_out) == len(docs) + 1, "doc count != +1!"
changed = set(nodes_out[(nodes_out != nodes).any(axis=1)]["id"])
expected = set(r["org_id"] for r in records)
assert changed == expected, f"unexpected changed set: {changed ^ expected}"
# fill-empty guard: no pre-populated curated cell flipped to a different value
for col in ["address", "registrationNumber"]:
    before, after = nodes[col], nodes_out[col]
    bad = nodes[(before != "") & (before != after)]["id"].tolist()
    assert not bad, f"OVERWRITE in {col}: {bad}"
print(f"OK: {len(changed)} node rows touched, +1 document, no field overwrites")

# 6. write canonical (in place)
nodes_out.to_csv(str(paths.NODES), index=False, encoding="utf-8")
docs_out.to_csv(str(paths.DOCUMENTS), index=False, encoding="utf-8")
print("wrote nodes_v2.csv + documents_v2.csv")
