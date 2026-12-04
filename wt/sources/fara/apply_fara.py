"""FARA registrant field-fill (append-only). Fills address + FARA number into
registrationNumber (union with any existing IDs; conflict on a DIFFERENT FARA
number is flagged, not overwritten). NO edges are written here — foreign-principal
edges are adjudicated in chat (the PIF-vs-embassy trap), never auto-minted.
"""


from wt.sources._base.applyutil import append_note, union_semicolon


def _add_fara(existing, reg):
    return union_semicolon(existing, "FARA", reg)


def apply_diff(nodes, diff, today, source_id):
    out = nodes.copy()
    idx = {oid: i for i, oid in zip(out.index, out["id"])}
    for d in diff:
        i = idx[d["org_id"]]
        notes = out.at[i, "notes"]
        if d.get("status") == "matched":
            filled = []
            addr = (d.get("address") or "").strip()
            if addr and not out.at[i, "address"].strip():
                out.at[i, "address"] = addr
                filled.append("address")
            new_rn, outcome = _add_fara(out.at[i, "registrationNumber"], d["reg_number"])
            if outcome == "filled":
                out.at[i, "registrationNumber"] = new_rn
                filled.append("registrationNumber")
            if outcome == "conflict":
                add = (f"[ENRICH_CONFLICT {today}: src={source_id}; FARA={d['reg_number']} "
                       f"conflicts with existing FARA number; not applied]")
            else:
                add = (f"[ENRICHED {today}: src={source_id}; FARA={d['reg_number']}; "
                       f"filled={','.join(filled) or 'none(all populated)'}]")
            out.at[i, "notes"] = append_note(notes, add)
        else:
            why = d.get("reject_reasons") or d.get("status")
            out.at[i, "notes"] = append_note(
                notes, f"[ENRICH_ATTEMPT {today}: FARA {d.get('status')}; {why}]")
    return out
