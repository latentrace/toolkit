"""Shape checks, flattening and the roster diff for OPM PLUM payloads.

A payload that is not the shape read live is a SchemaMismatch STOP
naming the field. The diff keys on OPM's position id, so a seat that changes hands shows as
one changed row, never as a removal and an addition.
"""
from wt.sources._base.rawcache import SchemaMismatch

COLUMNS = ["record_id", "position_id", "incumbency_id", "individual_id", "agency_name",
           "agency_id", "certification_date", "component_name", "component_id",
           "position_title", "incumbent_name", "vacant", "position_status",
           "type_of_appointment", "pay_plan", "level_grade_pay", "location",
           "incumbent_begin_date", "incumbent_vacate_date", "expiration_date", "tenure",
           "is_acting", "is_performing_duties_of", "salary"]
DIFF_COLUMNS = ["change", "position_id", "agency_name", "component_name", "position_title",
                "prior_incumbent", "current_incumbent", "prior_individual_id",
                "current_individual_id", "current_begin_date"]
REQUIRED_POSITION = ("id", "positionId", "positionTitle", "nameOfIncumbent")


def _s(v):
    return "" if v is None else " ".join(str(v).split())


def _date(v):
    return _s(v)[:10]


def check_page(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise SchemaMismatch("plum: payload lacks a results list")
    if not isinstance(payload.get("rowCount"), int):
        raise SchemaMismatch("plum: payload lacks an integer rowCount")


def flatten(pages):
    """Rows, one per position record, deduplicated on OPM's record id across pages."""
    rows, seen = [], set()
    for payload in pages:
        check_page(payload)
        for a in payload["results"]:
            comps = a.get("componentNames")
            if not isinstance(comps, list):
                raise SchemaMismatch("plum: agency %r lacks componentNames" % a.get("agencyName"))
            for c in comps:
                for p in c.get("positions") or []:
                    missing = [k for k in REQUIRED_POSITION if k not in p]
                    if missing:
                        raise SchemaMismatch("plum: position lacks %s" % ", ".join(missing))
                    if p["id"] in seen:
                        continue
                    seen.add(p["id"])
                    name = _s(p.get("nameOfIncumbent"))
                    rows.append({
                        "record_id": _s(p["id"]), "position_id": _s(p["positionId"]),
                        "incumbency_id": _s(p.get("pbPubIncumbencyId")),
                        "individual_id": _s(p.get("individualId")),
                        "agency_name": _s(a.get("agencyName")), "agency_id": _s(a.get("agencyId")),
                        "certification_date": _date(a.get("certificationDate")),
                        "component_name": _s(c.get("componentName")),
                        "component_id": _s(c.get("componentId")),
                        "position_title": _s(p["positionTitle"]), "incumbent_name": name,
                        "vacant": "Y" if not name or _s(p.get("positionStatus")) == "V" else "N",
                        "position_status": _s(p.get("positionStatus")),
                        "type_of_appointment": _s(p.get("typeOfAppointment")),
                        "pay_plan": _s(p.get("payPlan")),
                        "level_grade_pay": _s(p.get("levelGradePay")),
                        "location": _s(p.get("location")),
                        "incumbent_begin_date": _date(p.get("incumbentBeginDate")),
                        "incumbent_vacate_date": _date(p.get("incumbentVacateDate")),
                        "expiration_date": _date(p.get("expirationDate")),
                        "tenure": _s(p.get("tenure")), "is_acting": _s(p.get("isActing")),
                        "is_performing_duties_of": _s(p.get("isPerformingDutiesOf")),
                        "salary": _s(p.get("salary"))})
    return rows


def row_count(pages):
    for p in pages:
        if isinstance(p, dict) and isinstance(p.get("rowCount"), int):
            return p["rowCount"]
    return None


def _by_position(rows):
    out = {}
    for r in rows:
        out.setdefault(r["position_id"], []).append(r)
    return out


def _who(rs):
    return sorted({(r["individual_id"], r["incumbent_name"]) for r in rs if r["vacant"] == "N"})


def diff_rosters(prior, current):
    """Rows of change: position_added, position_removed, incumbent_changed."""
    pri, cur = _by_position(prior), _by_position(current)
    out = []
    for pid in sorted(set(pri) | set(cur), key=lambda x: (len(x), x)):
        p, c = pri.get(pid), cur.get(pid)
        ref = (c or p)[0]
        base = {"position_id": pid, "agency_name": ref["agency_name"],
                "component_name": ref["component_name"], "position_title": ref["position_title"]}
        pw, cw = (_who(p) if p else []), (_who(c) if c else [])
        if p is None:
            change = "position_added"
        elif c is None:
            change = "position_removed"
        elif pw != cw:
            change = "incumbent_changed"
        else:
            continue
        out.append(dict(base, change=change,
                        prior_incumbent="; ".join(n for _, n in pw) or ("(vacant)" if p else ""),
                        current_incumbent="; ".join(n for _, n in cw) or ("(vacant)" if c else ""),
                        prior_individual_id="; ".join(i for i, _ in pw),
                        current_individual_id="; ".join(i for i, _ in cw),
                        current_begin_date=(c[0]["incumbent_begin_date"] if c else "")))
    return out
