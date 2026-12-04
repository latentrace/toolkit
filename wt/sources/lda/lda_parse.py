"""Shape checks and flatteners for LDA filings and LD-203 contribution reports.

Field names were read from live lda.gov responses on a local machine on 2026-09-30, including the
foreign_entities and affiliated_organizations lists. A departure is a
SchemaMismatch STOP naming the field. Income (lobbying firms) and expenses (in-house
registrants) are carried as filed under their own names and never summed together.
"""
from wt.sources._base.rawcache import SchemaMismatch

FILING_COLUMNS = ["filing_uuid", "filing_type", "filing_type_display", "filing_year",
                  "filing_period", "dt_posted", "income", "expenses", "termination_date",
                  "registrant_id", "house_registrant_id", "registrant_name", "client_id",
                  "client_name", "client_state", "client_country", "client_ppb_country",
                  "client_general_description", "n_activities", "issue_codes", "lobbyists",
                  "covered_positions", "government_entities", "foreign_entities",
                  "affiliated_organizations", "conviction_disclosures", "filing_document_url"]
ACTIVITY_COLUMNS = ["filing_uuid", "filing_year", "filing_period", "registrant_id",
                    "registrant_name", "client_id", "client_name", "general_issue_code",
                    "description", "lobbyist_id", "lobbyist_first_name", "lobbyist_last_name",
                    "covered_position", "new", "government_entities"]
FOREIGN_COLUMNS = ["filing_uuid", "filing_year", "client_id", "client_name", "kind", "name",
                   "contribution", "ownership_percentage", "city", "country", "ppb_country"]
CONTRIBUTION_COLUMNS = ["filing_uuid", "filing_type", "filing_year", "filing_period", "dt_posted",
                        "filer_type", "registrant_id", "registrant_name", "lobbyist_id",
                        "lobbyist_first_name", "lobbyist_last_name", "no_contributions", "pacs",
                        "contribution_type", "contributor_name", "payee_name", "honoree_name",
                        "amount", "date", "filing_document_url"]
CONVICTION_COLUMNS = ["filing_uuid", "filing_year", "filing_period", "registrant_id",
                      "registrant_name", "client_id", "client_name", "lobbyist_id",
                      "lobbyist_first_name", "lobbyist_last_name", "date", "description",
                      "filing_document_url"]
FILING_REQUIRED = ("filing_uuid", "filing_type", "filing_year", "registrant", "client",
                   "lobbying_activities")
CONTRIBUTION_REQUIRED = ("filing_uuid", "filing_type", "filing_year", "registrant",
                         "contribution_items")


def _s(v):
    return "" if v is None else " ".join(str(v).split())


def results(payload, where):
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list) \
            or "count" not in payload:
        raise SchemaMismatch("%s: payload lacks count or a results list" % where)
    return payload["results"]


def count(pages):
    for p in pages:
        if isinstance(p, dict) and isinstance(p.get("count"), int):
            return p["count"]
    return None


def rows_seen(pages):
    """Result rows received across pages, duplicates included. The API's count is a row count:
    a filter on activity text (filing_specific_lobbying_issues) returns a filing once per
    matching activity (one two-word search for 2025: 65 rows, 33 filings, 2026-09-30), so truncation is
    rows_seen below count, never distinct filings below count."""
    return sum(len(p.get("results") or []) for p in pages if isinstance(p, dict))


def _need(rec, keys, where):
    missing = [k for k in keys if k not in rec]
    if missing:
        raise SchemaMismatch("%s %s: record lacks %s" % (where, rec.get("filing_uuid", "?"),
                                                         ", ".join(missing)))


def _person(lob):
    lob = lob or {}
    return _s(lob.get("id")), _s(lob.get("first_name")), _s(lob.get("last_name"))


def _conviction(item):
    """One conviction disclosure as (lobbyist id, first, last, date, description). ASSUMPTION: the item carries a lobbyist object, a date and a description,
    the shape the API documents for the filing's conviction_disclosures list; the fixture rows
    carry empty lists, so a string item is kept whole as the description until a live row is read."""
    if isinstance(item, dict):
        lid, first, last = _person(item.get("lobbyist"))
        return lid, first, last, _s(item.get("date")), _s(item.get("description"))
    return "", "", "", "", _s(item)


def _conviction_text(item):
    lid, first, last, when, desc = _conviction(item)
    who = ("%s %s" % (first, last)).strip()
    head = ("%s (%s)" % (who, when) if who and when else who or when)
    return ("%s: %s" % (head, desc)) if head else desc


def conviction_rows(pages):
    """One row per conviction disclosure on a filing (the red-flag shape); none when the lists are
    empty, so a staged convictions.csv with only a header means none were disclosed, not none pulled."""
    rows, seen = [], set()
    for payload in pages:
        for rec in results(payload, "filings"):
            uuid = _s(rec.get("filing_uuid"))
            if not uuid or uuid in seen:
                continue
            seen.add(uuid)
            reg, cli = rec.get("registrant") or {}, rec.get("client") or {}
            for item in rec.get("conviction_disclosures") or []:
                lid, first, last, when, desc = _conviction(item)
                rows.append({"filing_uuid": uuid, "filing_year": _s(rec.get("filing_year")),
                             "filing_period": _s(rec.get("filing_period")),
                             "registrant_id": _s(reg.get("id")), "registrant_name": _s(reg.get("name")),
                             "client_id": _s(cli.get("id")), "client_name": _s(cli.get("name")),
                             "lobbyist_id": lid, "lobbyist_first_name": first, "lobbyist_last_name": last,
                             "date": when, "description": desc,
                             "filing_document_url": _s(rec.get("filing_document_url"))})
    return rows


def flatten_filings(pages):
    """(filings, activities, foreign) rows; filings deduplicated on filing_uuid."""
    filings, acts, foreign, seen = [], [], [], set()
    for payload in pages:
        for rec in results(payload, "filings"):
            _need(rec, FILING_REQUIRED, "filing")
            uuid = _s(rec["filing_uuid"])
            if uuid in seen:
                continue
            seen.add(uuid)
            reg, cli = rec.get("registrant") or {}, rec.get("client") or {}
            base = {"filing_uuid": uuid, "filing_year": _s(rec.get("filing_year")),
                    "filing_period": _s(rec.get("filing_period")),
                    "registrant_id": _s(reg.get("id")), "registrant_name": _s(reg.get("name")),
                    "client_id": _s(cli.get("id")), "client_name": _s(cli.get("name"))}
            names, covered, ents, codes = [], [], [], []
            for a in rec.get("lobbying_activities") or []:
                ge = "; ".join(_s(g.get("name")) for g in (a.get("government_entities") or []))
                codes.append(_s(a.get("general_issue_code")))
                ents += [g for g in ge.split("; ") if g]
                for entry in a.get("lobbyists") or []:
                    lid, first, last = _person(entry.get("lobbyist"))
                    cp = _s(entry.get("covered_position"))
                    names.append(("%s %s" % (first, last)).strip())
                    if cp:
                        covered.append("%s %s: %s" % (first, last, cp))
                    acts.append(dict(base, general_issue_code=_s(a.get("general_issue_code")),
                                     description=_s(a.get("description")), lobbyist_id=lid,
                                     lobbyist_first_name=first, lobbyist_last_name=last,
                                     covered_position=cp, new=_s(entry.get("new")),
                                     government_entities=ge))
            for kind, key in (("foreign_entity", "foreign_entities"),
                              ("affiliated_organization", "affiliated_organizations")):
                for f in rec.get(key) or []:
                    foreign.append({"filing_uuid": uuid, "filing_year": base["filing_year"],
                                    "client_id": base["client_id"], "client_name": base["client_name"],
                                    "kind": kind, "name": _s(f.get("name")),
                                    "contribution": _s(f.get("contribution")),
                                    "ownership_percentage": _s(f.get("ownership_percentage")),
                                    "city": _s(f.get("city")), "country": _s(f.get("country")),
                                    "ppb_country": _s(f.get("ppb_country"))})
            filings.append(dict(base, filing_type=_s(rec.get("filing_type")),
                                filing_type_display=_s(rec.get("filing_type_display")),
                                dt_posted=_s(rec.get("dt_posted")), income=_s(rec.get("income")),
                                expenses=_s(rec.get("expenses")),
                                termination_date=_s(rec.get("termination_date")),
                                house_registrant_id=_s(reg.get("house_registrant_id")),
                                client_state=_s(cli.get("state")), client_country=_s(cli.get("country")),
                                client_ppb_country=_s(cli.get("ppb_country")),
                                client_general_description=_s(cli.get("general_description")),
                                n_activities=str(len(rec.get("lobbying_activities") or [])),
                                issue_codes="; ".join(sorted(set(c for c in codes if c))),
                                lobbyists="; ".join(sorted(set(n for n in names if n))),
                                covered_positions=" | ".join(sorted(set(covered))),
                                government_entities="; ".join(sorted(set(ents))),
                                foreign_entities="; ".join(_s(f.get("name")) for f in rec.get("foreign_entities") or []),
                                affiliated_organizations="; ".join(_s(f.get("name")) for f in rec.get("affiliated_organizations") or []),
                                conviction_disclosures=" | ".join(_conviction_text(c) for c in rec.get("conviction_disclosures") or []),
                                filing_document_url=_s(rec.get("filing_document_url"))))
    return filings, acts, foreign


def flatten_contributions(pages):
    """One row per contribution item; a report with no items keeps one row flagged
    no_contributions so an empty report is visible, never dropped."""
    rows, seen = [], set()
    for payload in pages:
        for rec in results(payload, "contributions"):
            _need(rec, CONTRIBUTION_REQUIRED, "contribution report")
            uuid = _s(rec["filing_uuid"])
            if uuid in seen:
                continue
            seen.add(uuid)
            reg = rec.get("registrant") or {}
            lid, first, last = _person(rec.get("lobbyist"))
            base = {"filing_uuid": uuid, "filing_type": _s(rec.get("filing_type")),
                    "filing_year": _s(rec.get("filing_year")),
                    "filing_period": _s(rec.get("filing_period")), "dt_posted": _s(rec.get("dt_posted")),
                    "filer_type": _s(rec.get("filer_type")), "registrant_id": _s(reg.get("id")),
                    "registrant_name": _s(reg.get("name")), "lobbyist_id": lid,
                    "lobbyist_first_name": first, "lobbyist_last_name": last,
                    "no_contributions": _s(rec.get("no_contributions")),
                    "pacs": "; ".join(_s(p if isinstance(p, str) else p.get("name"))
                                      for p in rec.get("pacs") or []),
                    "filing_document_url": _s(rec.get("filing_document_url"))}
            items = rec.get("contribution_items") or []
            if not items:
                rows.append(base)
            for it in items:
                rows.append(dict(base, contribution_type=_s(it.get("contribution_type")),
                                 contributor_name=_s(it.get("contributor_name")),
                                 payee_name=_s(it.get("payee_name")),
                                 honoree_name=_s(it.get("honoree_name")),
                                 amount=_s(it.get("amount")), date=_s(it.get("date"))))
    return rows
