"""Build the frozen LDA raw cache under tests/fixtures/lda/raw/ (not a test).

Synthetic. The payloads are shaped to the lda.gov REST API's documented filing, contribution
report and registrant objects, and every name, address and identifier in them is invented: the
client, the registrants, the lobbyists, the foreign entity and the payee come from the
demonstration case's cast. Five filings for one client are split into a page of three and a
page of two (the next link is the URL the client builds), one LD-203 page carries two reports
for one payee, and the registrant object answers the client's probe request under a fixture
name. Nothing here was read from the live service.

    python3 tests/fixtures/lda/_build.py
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "wt" / "sources").is_dir())
sys.path.insert(0, str(ROOT))

from wt.sources._base.rawcache import request_key, write_raw_cache  # noqa
from wt.sources.lda.lda_client import LdaClient  # noqa

RAW = HERE / "raw"
SAMPLES = HERE / "samples"

CLIENT_FILTER = {"client_name": "Skerrowmere"}
PAYEE_FILTER = {"filing_year": "2025", "contribution_payee": "Pennant Hollow Fund"}
PROBE_REGISTRANT_ID = 1694          # the id the client's probe asks for
API = "https://lda.gov/api/v1"


def registrant(rid, name, house_id):
    return {"id": rid, "url": "%s/registrants/%d/" % (API, rid), "house_registrant_id": house_id,
            "name": name, "description": None, "address_1": "100 Example Avenue",
            "address_2": None, "address_3": None, "address_4": None, "city": "Northmarch",
            "state": "DC", "state_display": "District of Columbia", "zip": "00001",
            "country": "US", "country_display": "United States of America", "ppb_country": "US",
            "ppb_country_display": "United States of America", "contact_name": "FIXTURE CONTACT",
            "contact_telephone": "(fixture)", "dt_updated": "2025-01-15T09:00:00-05:00"}


def lobbyist(lid, first, last):
    return {"id": lid, "prefix": None, "prefix_display": None, "first_name": first,
            "nickname": None, "middle_name": None, "last_name": last, "suffix": None,
            "suffix_display": None}


HALE_VARGA = registrant(900001, "HALE VARGA PUBLIC AFFAIRS LLC", 990001)
OKAFOR = registrant(900002, "OKAFOR STRATEGIES INC", 990002)
CLIENT = {"id": 910001, "url": "%s/clients/910001/" % API, "client_id": 910001,
          "name": "SKERROWMERE TERMINALS LLC", "general_description": "Port terminal operator",
          "client_government_entity": False, "client_self_select": False, "state": "DE",
          "state_display": "Delaware", "country": "US",
          "country_display": "United States of America", "ppb_state": "DE",
          "ppb_state_display": "Delaware", "ppb_country": "US",
          "ppb_country_display": "United States of America", "effective_date": "2024-02-01"}
FOREIGN = {"name": "ASHGROVE KILN GROUP LTD", "contribution": "0.00",
           "ownership_percentage": "25", "address": "1 Example Lane", "city": "Eastvale",
           "state": None, "state_display": None, "country": "GB",
           "country_display": "United Kingdom", "ppb_city": "Eastvale", "ppb_state": None,
           "ppb_state_display": None, "ppb_country": "GB", "ppb_country_display": "United Kingdom"}
AFFILIATED = {"name": "QUILLMERE CAPITAL MANAGEMENT LP", "url": None,
              "address_1": "100 Example Avenue", "address_2": None, "address_3": None,
              "address_4": None, "city": "Northmarch", "state": "DE", "state_display": "Delaware",
              "zip": "00001", "country": "US", "country_display": "United States of America",
              "ppb_city": None, "ppb_state": "DE", "ppb_state_display": "Delaware",
              "ppb_country": "US", "ppb_country_display": "United States of America"}
HALE = lobbyist(920001, "TEODOR", "HALE")
VARGA = lobbyist(920002, "INES", "VARGA")
OKAFOR_M = lobbyist(920003, "MARISOL", "OKAFOR")


def filing(n, reg, ftype, period, period_display, people, income=None, foreign=(), affiliated=(),
           covered=None):
    uuid = "00000000-0000-4000-8000-%012d" % n
    return {
        "url": "%s/filings/%s/" % (API, uuid), "filing_uuid": uuid, "filing_type": ftype,
        "filing_type_display": "%s Report" % period_display,
        "filing_year": 2025, "filing_period": period, "filing_period_display": period_display,
        "filing_document_url": "https://lda.senate.gov/filings/public/filing/%s/print/" % uuid,
        "filing_document_content_type": "text/html", "income": income, "expenses": None,
        "expenses_method": None, "expenses_method_display": None, "posted_by_name": "FIXTURE FILER",
        "dt_posted": "2025-0%d-20T10:00:00-04:00" % (n + 3), "termination_date": None,
        "registrant_country": "United States of America", "registrant_ppb_country": None,
        "registrant_address_1": reg["address_1"], "registrant_address_2": None,
        "registrant_different_address": None, "registrant_city": reg["city"],
        "registrant_state": reg["state"], "registrant_zip": reg["zip"], "registrant": reg,
        "client": CLIENT,
        "lobbying_activities": [{
            "general_issue_code": "TRA", "general_issue_code_display": "Transportation",
            "description": "Harbor concession and ferry service appropriations (fixture)",
            "foreign_entity_issues": None,
            "lobbyists": [{"lobbyist": p, "covered_position": covered if i == 0 else None,
                           "new": False} for i, p in enumerate(people)],
            "government_entities": [{"id": 1, "name": "SENATE"},
                                    {"id": 2, "name": "HOUSE OF REPRESENTATIVES"}]}],
        "conviction_disclosures": [], "foreign_entities": list(foreign),
        "affiliated_organizations": list(affiliated)}


FILINGS = [
    filing(1, HALE_VARGA, "Q1", "first_quarter", "1st Quarter (Jan 1 - Mar 31)", [HALE, VARGA],
           income="40000.00", foreign=[FOREIGN], affiliated=[AFFILIATED],
           covered="Deputy Director, Fixture Concession Office"),
    filing(2, HALE_VARGA, "Q2", "second_quarter", "2nd Quarter (Apr 1 - June 30)", [HALE, VARGA],
           income="40000.00", foreign=[FOREIGN], affiliated=[AFFILIATED]),
    filing(3, OKAFOR, "Q2", "second_quarter", "2nd Quarter (Apr 1 - June 30)", [OKAFOR_M],
           income="15000.00"),
    filing(4, HALE_VARGA, "Q3", "third_quarter", "3rd Quarter (July 1 - Sep 30)", [HALE],
           income="45000.00", foreign=[FOREIGN]),
    filing(5, OKAFOR, "Q3", "third_quarter", "3rd Quarter (July 1 - Sep 30)", [OKAFOR_M],
           income="15000.00"),
]


def report(n, reg, person, items):
    uuid = "00000000-0000-4000-9000-%012d" % n
    return {
        "url": "%s/contributions/%s/" % (API, uuid), "filing_uuid": uuid, "filing_type": "MM",
        "filing_type_display": "Mid-Year Report", "filing_year": 2025, "filing_period": "mid_year",
        "filing_period_display": "Mid-Year (Jan 1 - Jun 30)",
        "filing_document_url": "https://lda.senate.gov/filings/public/contribution/%s/print/" % uuid,
        "filing_document_content_type": "text/html", "filer_type": "lobbyist" if person else "organization",
        "filer_type_display": "Lobbyist" if person else "Organization",
        "dt_posted": "2025-07-2%dT10:00:00-04:00" % n,
        "contact_name": None, "comments": None, "address_1": reg["address_1"], "address_2": None,
        "city": reg["city"], "state": reg["state"], "state_display": reg["state_display"],
        "zip": reg["zip"], "country": "US", "country_display": "United States of America",
        "registrant": reg, "lobbyist": person, "no_contributions": False,
        "pacs": ["FIXTURE CIVIC PAC"] if not person else [], "contribution_items": items}


def item(amount, contributor, when):
    return {"contribution_type": "honorary", "contribution_type_display": "Honorary Expenses",
            "contributor_name": contributor, "payee_name": "PENNANT HOLLOW FUND",
            "honoree_name": "CALLUM DESROSIERS", "amount": amount, "date": when}


REPORTS = [
    report(1, HALE_VARGA, None, [item("5000.00", "HALE VARGA PUBLIC AFFAIRS LLC", "2025-03-14")]),
    report(2, OKAFOR, OKAFOR_M, [item("1000.00", "MARISOL OKAFOR", "2025-04-02"),
                                 item("500.00", "MARISOL OKAFOR", "2025-05-19")]),
]


def text(payload):
    return (json.dumps(payload, indent=1, sort_keys=True) + "\n").encode("utf-8")


def main():
    c = LdaClient(use_env=False)
    samples = {
        "filings_p1.json": {"count": 5, "next": c.filings_url(CLIENT_FILTER, 2, 3), "previous": None,
                            "results": FILINGS[:3]},
        "filings_p2.json": {"count": 5, "next": None, "previous": c.filings_url(CLIENT_FILTER, 1, 3),
                            "results": FILINGS[3:]},
        "contributions.json": {"count": 2, "next": None, "previous": None, "results": REPORTS},
        "registrant.json": registrant(PROBE_REGISTRANT_ID, "FIXTURE REGISTRANT", 990003),
    }
    SAMPLES.mkdir(parents=True, exist_ok=True)
    for name, payload in samples.items():
        (SAMPLES / name).write_bytes(text(payload))
    raw = {
        request_key(c.filings_url(CLIENT_FILTER, 1, 3)): text(samples["filings_p1.json"]),
        request_key(c.filings_url(CLIENT_FILTER, 2, 3)): text(samples["filings_p2.json"]),
        request_key(c.contributions_url(PAYEE_FILTER, 1, 25)): text(samples["contributions.json"]),
        request_key(c.entity_url("registrants", PROBE_REGISTRANT_ID)): text(samples["registrant.json"]),
    }
    index, _ = write_raw_cache(raw, RAW)
    (HERE / "bad_filings.json").write_text(json.dumps({"results": [{"filing_uuid": "x"}], "count": 1}),
                                           encoding="utf-8", newline="\n")
    print("wrote %d cached requests to %s" % (len(index), RAW))


if __name__ == "__main__":
    main()
