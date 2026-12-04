"""GLEIF append-only apply (multi-field) + single batch Document node.

Canonical write targets (verified against nodes_v2.csv):
    lei         -> leiCode
    jurisdiction-> jurisdiction
    legalForm   -> legalForm
    hq_address  -> address

Mutation rules (lt-graph-mutation):
  - fill EMPTY fields only; never overwrite a populated curated field
  - an leiCode conflicting with an existing one is flagged (ENRICH_CONFLICT),
    not overwritten
  - every change appends one provenance note referencing the batch Document S-id;
    prior notes preserved
  - rows absent from the diff stay byte-identical; no rows added/dropped

next_s_id and the notes-append idiom delegate to wt.sources._base.applyutil;
the fill-empty / leiCode-conflict policy is GLEIF apply policy and stays here.
"""
import re
import pandas as pd

from wt.sources._base.applyutil import append_note, next_s_id

FIELD_MAP = [("lei", "leiCode"), ("jurisdiction", "jurisdiction"),
             ("legalForm", "legalForm"), ("hq_address", "address")]


def mint_batch_doc(documents, today, url):
    sid = next_s_id(documents)
    row = {"id": sid, "name": f"GLEIF LEI batch {today}", "doc_type": "gleif_lei",
           "outlet": "GLEIF", "sourceUrl": url, "tier": "ground_truth",
           "notes": f"[ENRICHED {today}: GLEIF LEI hydration batch]"}
    add = pd.DataFrame([row]).reindex(columns=documents.columns).fillna("")
    return pd.concat([documents, add], ignore_index=True), sid


def apply_diff(nodes, diff, today, source_id):
    out = nodes.copy()
    idx = {oid: i for i, oid in zip(out.index, out["id"])}
    for d in diff:
        i = idx[d["org_id"]]
        notes = out.at[i, "notes"]
        if d.get("status") == "matched":
            filled, conflict = [], False
            for src_key, col in FIELD_MAP:
                val = (d.get(src_key) or "").strip()
                if not val:
                    continue
                cur = out.at[i, col].strip()
                if not cur:
                    out.at[i, col] = val
                    filled.append(col)
                elif col == "leiCode" and cur != val:
                    conflict = True
            if conflict:
                add = (f"[ENRICH_CONFLICT {today}: src={source_id}; GLEIF LEI={d['lei']} "
                       f"conflicts with existing leiCode; not applied]")
            else:
                add = (f"[ENRICHED {today}: src={source_id}; LEI={d.get('lei','')}; "
                       f"filled={','.join(filled) or 'none(all populated)'}]")
            out.at[i, "notes"] = append_note(notes, add)
        else:  # review / no_match / ambiguous — record attempt, change nothing
            why = d.get("reject_reasons") or d.get("basis") or d.get("status")
            add = f"[ENRICH_ATTEMPT {today}: GLEIF {d.get('status')}; {why}]"
            out.at[i, "notes"] = append_note(notes, add)
    return out
