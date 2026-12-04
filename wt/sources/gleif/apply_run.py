"""Driver: apply gleif_batch_diff.csv to canonical nodes/documents via the tested
apply_gleif functions. Does NOT modify apply_gleif.py / gleif_resolver.py logic.

Decisions (from operator):
  - signal rows only: matched + review + ambiguous (no_match rows stay byte-identical)
  - hold the HOLD set (suspected name collisions): demote to review so no fields
    are written, only an attempt note recording the held LEI.
"""
from wt import paths
import shutil
import pandas as pd
from wt.sources.gleif.apply_gleif import apply_diff, mint_batch_doc

if __name__ != "__main__":  # layout hygiene: script module, runs canonical writes
    raise ImportError(f"{__name__} is a run-on-execute script; invoke via python -m, never import")


TODAY = "2026-06-05"
GURL = "https://api.gleif.org/api/v1/lei-records (batch 2026-06-05)"
HOLD = set()

# 1. load
diff = pd.read_csv(str(paths.WORK / "gleif_batch_diff.csv"), dtype=str).fillna("")
nodes = pd.read_csv(str(paths.NODES), dtype=str).fillna("")
docs = pd.read_csv(str(paths.DOCUMENTS), dtype=str).fillna("")

# 2. select signal rows
signal = diff[diff["status"].isin(["matched", "review", "ambiguous"])].copy()

# 3. demote the held collisions: status->review, annotate the reason w/ LEI
def _row_to_record(r):
    rec = r.to_dict()
    if rec["org_id"] in HOLD:
        rec["status"] = "review"
        rec["reject_reasons"] = (f"name_collision_suspected_held_for_adjudication; "
                                 f"GLEIF_LEI={rec.get('lei','')}; "
                                 f"matched_name={rec.get('matched_name','')}")
    return rec

records = [_row_to_record(r) for _, r in signal.iterrows()]
n_match = sum(1 for r in records if r["status"] == "matched")
print(f"signal rows: {len(records)} (matched-fill={n_match}, "
      f"review/ambiguous/held={len(records)-n_match})")

# 4. backup canonical
shutil.copy(str(paths.NODES), str(paths.NODES) + ".pre_gleif_apply.bak")
shutil.copy(str(paths.DOCUMENTS), str(paths.DOCUMENTS) + ".pre_gleif_apply.bak")

# 5. mint batch Document, then apply
docs_out, sid = mint_batch_doc(docs, TODAY, GURL)
print(f"minted batch Document {sid}")
nodes_out = apply_diff(nodes, records, TODAY, sid)

# 6. invariants
assert len(nodes_out) == len(nodes), "node row count changed!"
assert len(docs_out) == len(docs) + 1, "doc count != +1!"
changed = set(nodes_out[(nodes_out != nodes).any(axis=1)]["id"])
expected = set(r["org_id"] for r in records)
assert changed == expected, f"unexpected changed set: {changed ^ expected}"
# fill-empty guard: no pre-populated curated cell flipped to a different value
for col in ["leiCode", "jurisdiction", "legalForm", "address"]:
    before, after = nodes[col], nodes_out[col]
    bad = nodes[(before != "") & (before != after)]["id"].tolist()
    assert not bad, f"OVERWRITE in {col}: {bad}"
print(f"OK: {len(changed)} node rows touched, +1 document, no field overwrites")

# 7. write canonical (in place)
nodes_out.to_csv(str(paths.NODES), index=False, encoding="utf-8")
docs_out.to_csv(str(paths.DOCUMENTS), index=False, encoding="utf-8")
print("wrote nodes_v2.csv + documents_v2.csv")
