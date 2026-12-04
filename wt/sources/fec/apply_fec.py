"""FEC provenance backfill (append-only) for DONATED_TO edges.

Matched contribution -> mint one FEC Schedule-A Document node and UNION its S-id
into the edge's source_ids (keeping the existing secondary source); append a [FEC]
note. Tier UPGRADE (tentative->ground_truth) is suggested in the diff but left to
chat. review/ambiguous/no_match -> log an attempt note, change nothing else.
No edges created/dropped; only the target edge's source_ids/notes change.

next_s_id / _union / the notes-append idiom delegate to
wt.sources._base.applyutil (next_s_id, union_plain, append_note) — same
behavior, shared mechanism."""
import re
import pandas as pd

from wt.sources._base.applyutil import append_note, next_s_id  # noqa: F401 (re-export)
from wt.sources._base.applyutil import union_plain as _union  # noqa: F401 (re-export)


def apply(edges, documents, diff, today):
    e_out, d_out = edges.copy(), documents.copy()
    eidx = {x: i for i, x in zip(e_out.index, e_out["edge_id"])}
    snum = int(next_s_id(documents)[1:])
    new_docs = []
    for d in diff:
        i = eidx[d["edge_id"]]
        notes = e_out.at[i, "notes"]
        if d.get("status") == "matched":
            sid = f"S{snum}"; snum += 1
            e_out.at[i, "source_ids"] = _union(e_out.at[i, "source_ids"], sid)
            e_out.at[i, "notes"] = append_note(notes,
                f"[FEC {today}: src={sid}; committee={d.get('committee_id','')}; "
                f"amount=${float(d.get('amount') or 0):,.0f}; date={d.get('date','')}; "
                f"image={d.get('image','')}; suggest_tier=ground_truth]")
            new_docs.append({"id": sid,
                             "name": f"FEC Schedule A — {d.get('committee_id','')} {d.get('date','')}",
                             "doc_type": "fec_schedule_a", "outlet": "FEC",
                             "sourceUrl": d.get("pdf_url", ""), "tier": "ground_truth",
                             "notes": f"[FEC {today}: sub_id={d.get('sub_id','')}]"})
        else:
            why = d.get("candidate_subs") or d.get("status")
            e_out.at[i, "notes"] = append_note(notes,
                f"[ENRICH_ATTEMPT {today}: FEC {d.get('status')}; {why}]")
    if new_docs:
        add = pd.DataFrame(new_docs).reindex(columns=documents.columns).fillna("")
        d_out = pd.concat([documents, add], ignore_index=True)
    return e_out, d_out
