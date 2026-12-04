"""Driver: apply the matched USASpending UEI field-fill from usa_nodes_diff.csv to
canonical nodes via the tested apply_usa.apply_diff, plus a single batch Document for
provenance. Mirrors apply_run_fara.py / apply_run.py.

Scope decisions (operator, gate opened in chat):
  - MATCHED rows only (20). UEI -> registrationNumber (append-only union, conflict-
    aware) + a [USASPENDING] obligations note. Pre-checked: all 20 targets have an
    empty registrationNumber (0 conflicts, 0 already-present), and no USASpending UEI
    collides with a different existing node.
  - no_match (53) + ambiguous (17) rows are left byte-identical and unannotated: they
    are unresolved retrieval leads (no federal awards under the name, or a UEI that
    needs disambiguation) and stay in usa_nodes_diff.csv / usaspending_extract.csv for
    chat adjudication. Annotating 70 unresolved contractor nodes would be canonical noise.
  - NO edges minted. recipient->DoW-agency edges are adjudicated in chat (the agency
    node is itself a dedup target).
Does NOT modify apply_usa.py / usa_resolver.py / usa_parse.py / usa_client.py logic.
"""
from wt import paths
import shutil
import pandas as pd
from wt.sources.usa.apply_usa import apply_diff
from wt.sources._base.applyutil import next_s_id

if __name__ != "__main__":  # layout hygiene: script module, runs canonical writes
    raise ImportError(f"{__name__} is a run-on-execute script; invoke via python -m, never import")


TODAY = "2026-06-05"
UURL = ("https://api.usaspending.gov /api/v2/recipient/ + "
        "/api/v2/search/spending_by_award/ (DoW/DoD contractor award pull 2026-06-05)")


def mint_batch_doc(documents, today, url):
    sid = next_s_id(documents)
    row = {"id": sid, "name": f"USASpending DoW/DoD award batch {today}",
           "doc_type": "usaspending_award", "outlet": "USASpending.gov",
           "sourceUrl": url, "tier": "ground_truth",
           "notes": f"[ENRICHED {today}: USASpending recipient UEI + DoW/DoD obligation field-fill batch]"}
    add = pd.DataFrame([row]).reindex(columns=documents.columns).fillna("")
    return pd.concat([documents, add], ignore_index=True), sid


# 1. load
diff = pd.read_csv(str(paths.WORK / "usa_nodes_diff.csv"), dtype=str).fillna("")
nodes = pd.read_csv(str(paths.NODES), dtype=str).fillna("")
docs = pd.read_csv(str(paths.DOCUMENTS), dtype=str).fillna("")

# 2. matched UEI-fill rows ONLY
matched = diff[diff["status"] == "matched"].copy()
records = [r.to_dict() for _, r in matched.iterrows()]
print(f"matched UEI-fill rows: {len(records)} -> {[r['org_id'] for r in records]}")

# 3. backup canonical
shutil.copy(str(paths.NODES), "nodes_v2.csv.pre_usa_apply.bak")
shutil.copy(str(paths.DOCUMENTS), "documents_v2.csv.pre_usa_apply.bak")

# 4. mint batch Document, then apply
docs_out, sid = mint_batch_doc(docs, TODAY, UURL)
print(f"minted batch Document {sid}")
nodes_out = apply_diff(nodes, records, TODAY, sid)

# 5. invariants
assert len(nodes_out) == len(nodes), "node row count changed!"
assert len(docs_out) == len(docs) + 1, "doc count != +1!"
changed = set(nodes_out[(nodes_out != nodes).any(axis=1)]["id"])
expected = set(r["org_id"] for r in records)
assert changed == expected, f"unexpected changed set: {changed ^ expected}"
# append-only union guard: apply_usa unions UEI into registrationNumber (CIK etc.
# preserved), so the invariant is "no pre-existing token dropped or altered" — every
# prior ';'-token survives verbatim and no held UEI is overwritten (conflicts are
# flagged, not applied). A plain old==new check would wrongly flag a legit CIK+UEI union.
before_rn = dict(zip(nodes["id"], nodes["registrationNumber"]))
after_rn = dict(zip(nodes_out["id"], nodes_out["registrationNumber"]))
for oid in expected:
    b_toks = [t.strip() for t in before_rn[oid].split(";") if t.strip()]
    after_toks = [t.strip() for t in after_rn[oid].split(";") if t.strip()]
    dropped = [t for t in b_toks if t not in after_toks]
    assert not dropped, f"DROPPED registrationNumber token(s) on {oid}: {dropped}"
print(f"OK: {len(changed)} node rows touched, +1 document, append-only union (no token dropped/overwritten)")

# 6. write canonical (in place)
nodes_out.to_csv(str(paths.NODES), index=False, encoding="utf-8")
docs_out.to_csv(str(paths.DOCUMENTS), index=False, encoding="utf-8")
print("wrote nodes_v2.csv + documents_v2.csv")
