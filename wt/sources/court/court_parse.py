"""CourtListener record normalization (pure), resilient to v4 field-name variants."""


def _g(rec, subs, default=""):
    nk = {"".join(c for c in k.lower() if c.isalnum()): v for k, v in rec.items()}
    return nk_get(nk, subs, default)


def nk_get(nk, subs, default=""):
    # Match in sub-priority order, exact key first, then substring. This keeps a
    # specific sub ("docketid") from being pre-empted by a generic one ("id")
    # landing on an earlier key (e.g. assigned_to_id) in dict-iteration order.
    for s in subs:
        if s in nk:
            return nk[s]
    for s in subs:
        for k, v in nk.items():
            if s in k:
                return v
    return default


def normalize_docket(rec):
    return {
        "docket_id": str(_g(rec, ("docketid", "id")) or "").strip(),
        "case_name": str(_g(rec, ("casename",)) or "").strip(),
        "court": str(_g(rec, ("courtid", "court")) or "").strip(),
        "docket_number": str(_g(rec, ("docketnumber",)) or "").strip(),
        "date_filed": str(_g(rec, ("datefiled",)) or "").strip(),
    }


def normalize_party(rec):
    ptypes = rec.get("party_types") or rec.get("partyTypes") or []
    ptype = ""
    if isinstance(ptypes, list) and ptypes:
        ptype = str((ptypes[0].get("name") if isinstance(ptypes[0], dict) else ptypes[0]) or "")
    return {"name": str(_g(rec, ("name",)) or "").strip(), "party_type": ptype.strip()}


def normalize_attorney(rec):
    orgs = rec.get("organizations") or rec.get("attorney_organizations") or []
    firm = ""
    if isinstance(orgs, list) and orgs:
        firm = str((orgs[0].get("name") if isinstance(orgs[0], dict) else orgs[0]) or "")
    if not firm:
        firm = str(rec.get("contact_raw", "") or "").split("\n")[0].strip()
    return {"name": str(_g(rec, ("name",)) or "").strip(), "firm": firm.strip()}
