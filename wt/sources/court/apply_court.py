"""CourtListener append-only apply: a [COURTLISTENER] provenance note on the
litigation node (D-ids -> deals_v2, O/P-ids -> nodes_v2). No structured field
exists for a docket, so this is a notes addendum only; prior notes preserved; no
edges (party/counsel nodes + edges are minted in chat from the extract).

The notes-append idiom delegates to wt.sources._base.applyutil.append_note."""
from wt.sources._base.applyutil import append_note


def _append(df, nid, text):
    m = df["id"] == nid
    if not m.any():
        return df
    i = df.index[m][0]
    df.at[i, "notes"] = append_note(df.at[i, "notes"], text)
    return df


def apply_diff(deals, nodes, diff, today, source_id):
    d_out, n_out = deals.copy(), nodes.copy()
    for x in diff:
        nid = x["node_id"]
        if x.get("status") == "matched":
            text = (f"[COURTLISTENER {today}: src={source_id}; docket={x.get('court','')}:"
                    f"{x.get('docket_number','')}; filed={x.get('date_filed','')}; "
                    f"{x.get('cl_url','')}]")
        else:
            text = (f"[ENRICH_ATTEMPT {today}: CourtListener {x.get('status')}; "
                    f"candidates={'|'.join(x.get('candidate_ids', []))}]")
        target = d_out if nid.startswith("D") else n_out
        if nid.startswith("D"):
            d_out = _append(d_out, nid, text)
        else:
            n_out = _append(n_out, nid, text)
    return d_out, n_out
