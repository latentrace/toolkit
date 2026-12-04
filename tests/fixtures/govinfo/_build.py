"""Build the frozen GovInfo raw cache under tests/fixtures/govinfo/raw/ (not a test).

The payloads are API-SHAPED FROM PRIOR KNOWLEDGE of GPO's GovInfo API (github.com/usgpo/api),
not carved from live responses: api.govinfo.gov was not reachable from the authoring lane
(2026-09-30) and the key is keyboard-side. The kickoff probe verifies the live shape; a departure
is a SchemaMismatch STOP in govinfo_parse, which tests/test_govinfo.py pins. Titles and ids are
synthetic except the probe's known answer, "Executive Order 14338 of August 21, 2025", whose
subject is deliberately not asserted here.

    python3 tests/fixtures/govinfo/_build.py
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from wt.sources._base.rawcache import request_key, write_raw_cache  # noqa
from wt.sources.govinfo.govinfo_client import PROBE_QUERY, GovInfoClient, dumps_body  # noqa

RAW = pathlib.Path(__file__).resolve().parent / "raw"
PID = "FR-2025-08-26"


def _dl(pid, gid=None):
    base = "https://api.govinfo.gov/packages/%s" % pid
    if gid:
        base += "/granules/%s" % gid
    return {"pdfLink": base + "/pdf", "txtLink": base + "/htm", "xmlLink": base + "/xml",
            "modsLink": base + "/mods", "premisLink": base + "/premis", "zipLink": base + "/zip"}


def _hit(pid, gid, title, collection="FR", date="2025-08-26"):
    return {"title": title, "packageId": pid, "granuleId": gid, "collectionCode": collection,
            "dateIssued": date, "lastModified": date + "T12:00:00Z",
            "governmentAuthor": ["Office of the Regional Executive"],
            "resultLink": "https://api.govinfo.gov/packages/%s/granules/%s/summary" % (pid, gid),
            "download": _dl(pid, gid), "dateIngested": date}


def main():
    c = GovInfoClient(api_key="fixture")
    search1 = {"count": 3, "offsetMark": "AoE/mark2", "results": [
        _hit(PID, "2025-16453", "Executive Order 14338 of August 21, 2025"),
        _hit(PID, "2025-16453", "Executive Order 14338 of August 21, 2025"),   # duplicate hit
        _hit("FR-2025-08-27", "2025-16500", "Notice of Fixture; Executive Order 14338 cited",
             date="2025-08-27"),
    ]}
    search2 = {"count": 3, "offsetMark": "AoE/mark2", "results": []}
    summary = {"packageId": PID, "title": "Federal Register Vol. 90, No. 163 (fixture)",
               "collectionCode": "FR", "collectionName": "Federal Register", "category": "Rules and Regulations",
               "dateIssued": "2025-08-26", "lastModified": "2025-08-26T12:00:00Z",
               "governmentAuthor1": "Office of the Federal Register", "publisher": "Government Publishing Office",
               "documentType": "FR", "pages": "40",
               "detailsLink": "https://www.govinfo.gov/app/details/" + PID,
               "granulesLink": "https://api.govinfo.gov/packages/%s/granules" % PID,
               "download": _dl(PID), "branch": "executive"}
    granules = {"count": 2, "offset": 0, "pageSize": 100, "nextPage": None, "granules": [
        {"title": "Executive Order 14338 of August 21, 2025", "granuleId": "2025-16453",
         "granuleLink": "https://api.govinfo.gov/packages/%s/granules/2025-16453/summary" % PID,
         "granuleClass": "PRESDOCU"},
        {"title": "Fixture notice", "granuleId": "2025-16454",
         "granuleLink": "https://api.govinfo.gov/packages/%s/granules/2025-16454/summary" % PID,
         "granuleClass": "NOTICE"},
    ]}
    collections = {"collections": [
        {"collectionCode": "FR", "collectionName": "Federal Register", "packageCount": 30000, "granuleCount": 900000},
        {"collectionCode": "CPD", "collectionName": "Compilation of Presidential Documents", "packageCount": 30000, "granuleCount": 30000},
        {"collectionCode": "PLUMBOOK", "collectionName": "Plum Book", "packageCount": 8, "granuleCount": 400},
    ]}
    published = {"count": 1, "message": "", "nextPage": None, "previousPage": None, "packages": [
        {"packageId": PID, "lastModified": "2025-08-26T12:00:00Z",
         "packageLink": "https://api.govinfo.gov/packages/%s/summary" % PID, "docClass": "FR",
         "title": "Federal Register Vol. 90, No. 163 (fixture)", "congress": None, "dateIssued": "2025-08-26"}]}
    raw = {}

    def put(url, payload, method="GET", body=None):
        raw[request_key(url, method, body)] = json.dumps(payload).encode("utf-8")

    body1 = dumps_body(c.search_body(PROBE_QUERY, 100, "*"))
    body2 = dumps_body(c.search_body(PROBE_QUERY, 100, "AoE/mark2"))
    body_probe = dumps_body(c.search_body(PROBE_QUERY, 10, "*"))
    put(c.search_url(), search1, "POST", body1)
    put(c.search_url(), search2, "POST", body2)
    put(c.search_url(), search1, "POST", body_probe)
    # a page size of 3 exercises paging on offsetMark: page 1 full, page 2 empty
    put(c.search_url(), search1, "POST", dumps_body(c.search_body(PROBE_QUERY, 3, "*")))
    put(c.search_url(), search2, "POST", dumps_body(c.search_body(PROBE_QUERY, 3, "AoE/mark2")))
    put(c.summary_url(PID), summary)
    put(c.granules_url(PID), granules)
    put(c.collections_url(), collections)
    put(c.published_url("2025-08-26", "2025-08-26", ["FR"]), published)
    raw[request_key(c.rendition_url(PID, "pdf"))] = b"%PDF-1.4 fixture\n"
    index, manifest = write_raw_cache(raw, RAW)
    (RAW.parent / "bad_search.json").write_text(json.dumps({"hits": []}), encoding="utf-8")
    print("wrote %d cached requests to %s" % (len(index), RAW))


if __name__ == "__main__":
    main()
