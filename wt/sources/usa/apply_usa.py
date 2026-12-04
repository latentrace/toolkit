"""USASpending append-only field-fill: UEI -> registrationNumber (union, conflict-
aware) + a [USASPENDING] obligations note. No edges (recipient->DoW agency edges
are adjudicated in chat; the agency node is itself a dedup target)."""


from wt.sources._base.applyutil import append_note, union_semicolon


def _add_uei(existing, uei):
    # UEIs are case-insensitive: the already_present check compares upper().
    return union_semicolon(existing, "UEI", uei, case_insensitive_value=True)


def apply_diff(nodes, diff, today, source_id):
    out = nodes.copy()
    idx = {oid: i for i, oid in zip(out.index, out["id"])}
    for d in diff:
        i = idx[d["org_id"]]
        notes = out.at[i, "notes"]
        if d.get("status") == "matched":
            new_rn, oc = _add_uei(out.at[i, "registrationNumber"], d["uei"])
            obl = f"DoW_obligations={d.get('dod_obligations','?')} over {d.get('award_count','?')} awards {d.get('fy_range','')}".strip()
            if oc == "filled":
                out.at[i, "registrationNumber"] = new_rn
                add = f"[USASPENDING {today}: src={source_id}; UEI={d['uei']}; {obl}]"
            elif oc == "already_present":
                add = f"[USASPENDING {today}: src={source_id}; UEI={d['uei']} already present; {obl}]"
            else:
                add = (f"[ENRICH_CONFLICT {today}: src={source_id}; USASpending UEI={d['uei']} "
                       f"conflicts with existing; not applied; {obl}]")
            out.at[i, "notes"] = append_note(notes, add)
        else:
            why = d.get("reject_reasons") or d.get("status")
            out.at[i, "notes"] = append_note(
                notes, f"[ENRICH_ATTEMPT {today}: USASpending {d.get('status')}; {why}]")
    return out
