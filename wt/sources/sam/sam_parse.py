"""Shape checks and flatteners for SAM.gov entity and exclusion payloads.

A payload that is not the shape read live is a SchemaMismatch STOP that
names the missing field. Points of contact are never carried into a staged row: they name
private people who administer a registration, not the entity's control.
"""
from wt.sources._base.rawcache import SchemaMismatch

ENTITY_COLUMNS = ["uei", "cage", "legal_business_name", "dba_name", "registration_status",
                  "uei_status", "registration_date", "last_update_date", "expiration_date",
                  "exclusion_status_flag", "entity_start_date", "entity_url",
                  "state_of_incorporation", "country_of_incorporation", "entity_structure",
                  "profit_structure", "physical_address", "physical_city", "physical_state",
                  "physical_zip", "physical_country", "congressional_district", "primary_naics"]
EXCLUSION_COLUMNS = ["uei", "cage", "entity_name", "first_name", "middle_name", "last_name",
                     "classification", "exclusion_type", "exclusion_program",
                     "excluding_agency_code", "excluding_agency_name", "create_date",
                     "activate_date", "termination_date", "termination_type", "record_status",
                     "city", "state", "country", "cross_references", "additional_comments"]


def _records(payload, list_key, where):
    if not isinstance(payload, dict) or "totalRecords" not in payload:
        raise SchemaMismatch("%s: payload lacks totalRecords" % where)
    recs = payload.get(list_key)
    if recs is None:
        if payload.get("totalRecords") in (0, "0"):
            return []
        raise SchemaMismatch("%s: payload lacks %s" % (where, list_key))
    if not isinstance(recs, list):
        raise SchemaMismatch("%s: %s is not a list" % (where, list_key))
    return recs


def _s(v):
    return "" if v is None else str(v).strip()


def _addr(a):
    a = a or {}
    return ", ".join(x for x in (_s(a.get("addressLine1")), _s(a.get("addressLine2"))) if x)


def entity_row(rec):
    reg = rec.get("entityRegistration")
    core = rec.get("coreData")
    if not isinstance(reg, dict) or not reg.get("ueiSAM"):
        raise SchemaMismatch("entity: record lacks entityRegistration.ueiSAM")
    if not isinstance(core, dict):
        raise SchemaMismatch("entity %s: record lacks coreData" % reg.get("ueiSAM"))
    info = core.get("entityInformation") or {}
    gen = core.get("generalInformation") or {}
    phys = core.get("physicalAddress") or {}
    goods = (rec.get("assertions") or {}).get("goodsAndServices") or {}
    return {"uei": _s(reg.get("ueiSAM")), "cage": _s(reg.get("cageCode")),
            "legal_business_name": _s(reg.get("legalBusinessName")),
            "dba_name": _s(reg.get("dbaName")),
            "registration_status": _s(reg.get("registrationStatus")),
            "uei_status": _s(reg.get("ueiStatus")),
            "registration_date": _s(reg.get("registrationDate")),
            "last_update_date": _s(reg.get("lastUpdateDate")),
            "expiration_date": _s(reg.get("registrationExpirationDate")),
            "exclusion_status_flag": _s(reg.get("exclusionStatusFlag")),
            "entity_start_date": _s(info.get("entityStartDate")),
            "entity_url": _s(info.get("entityURL")),
            "state_of_incorporation": _s(gen.get("stateOfIncorporationCode")),
            "country_of_incorporation": _s(gen.get("countryOfIncorporationCode")),
            "entity_structure": _s(gen.get("entityStructureDesc")),
            "profit_structure": _s(gen.get("profitStructureDesc")),
            "physical_address": _addr(phys), "physical_city": _s(phys.get("city")),
            "physical_state": _s(phys.get("stateOrProvinceCode")),
            "physical_zip": _s(phys.get("zipCode")),
            "physical_country": _s(phys.get("countryCode")),
            "congressional_district": _s(core.get("congressionalDistrict")),
            "primary_naics": _s(goods.get("primaryNaics"))}


def normalize_entities(pages):
    rows, seen = [], set()
    for p in pages:
        for rec in _records(p, "entityData", "entities"):
            r = entity_row(rec)
            if r["uei"] not in seen:
                seen.add(r["uei"])
                rows.append(r)
    return rows


def exclusion_row(rec):
    ident = rec.get("exclusionIdentification")
    det = rec.get("exclusionDetails")
    if not isinstance(ident, dict) or not isinstance(det, dict):
        raise SchemaMismatch("exclusion: record lacks exclusionIdentification or exclusionDetails")
    acts = ((rec.get("exclusionActions") or {}).get("listOfActions") or [{}])
    act = acts[0] if acts else {}
    addr = rec.get("exclusionPrimaryAddress") or {}
    other = rec.get("exclusionOtherInformation") or {}
    refs = ((other.get("references") or {}).get("referencesList") or [])
    return {"uei": _s(ident.get("ueiSAM")), "cage": _s(ident.get("cageCode")),
            "entity_name": _s(ident.get("entityName")),
            "first_name": _s(ident.get("firstName")), "middle_name": _s(ident.get("middleName")),
            "last_name": _s(ident.get("lastName")),
            "classification": _s(det.get("classificationType")),
            "exclusion_type": _s(det.get("exclusionType")),
            "exclusion_program": _s(det.get("exclusionProgram")),
            "excluding_agency_code": _s(det.get("excludingAgencyCode")),
            "excluding_agency_name": _s(det.get("excludingAgencyName")),
            "create_date": _s(act.get("createDate")), "activate_date": _s(act.get("activateDate")),
            "termination_date": _s(act.get("terminationDate")),
            "termination_type": _s(act.get("terminationType")),
            "record_status": _s(act.get("recordStatus")),
            "city": _s(addr.get("city")), "state": _s(addr.get("stateOrProvinceCode")),
            "country": _s(addr.get("countryCode")),
            "cross_references": "; ".join(" ".join(_s(r.get("exclusionName")).split())
                                          for r in refs if r.get("exclusionName")),
            "additional_comments": " ".join(_s(other.get("additionalComments")).split())}


def normalize_exclusions(pages):
    rows = []
    for p in pages:
        for rec in _records(p, "excludedEntity", "exclusions"):
            rows.append(exclusion_row(rec))
    return rows


def total(pages):
    for p in pages:
        if isinstance(p, dict) and isinstance(p.get("totalRecords"), int):
            return p["totalRecords"]
    return None
