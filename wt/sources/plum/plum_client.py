"""OPM PLUM reporting transport. Catalogue row OFFL-02.

The PLUM Act (5 U.S.C. 3330f) has OPM publish every political-appointee and senior position in
the executive branch with its incumbent, appointment type, pay plan and dates, updated as
agencies certify (Tier A at OPM). The public page at
https://www.opm.gov/about-us/open-government/plum-reporting/plum-data/ renders client-side from
OPM's own JSON service; this client calls that service directly. Operator guide:
docs/sources/PLUM_README.md.

Endpoint shape read from the page's script and a live response on a local machine on 2026-09-30
(recon); plum_parse STOPs on a departure:

  POST https://escs.opm.gov/escs-net/api/pbpub/filter-records
       {"agencyId", "componentId", "positionTitle", "positionStatus", "appointmentType",
        "payPlan", "isCFO", "isHistorical", "textFilter", "sortById", "currentPage" (1-based),
        "recsPerPage", "isPaging"}
  -> {"results": [agency{agencyName, agencyId, certificationDate,
                         componentNames: [component{componentName, componentId,
                                                    positions: [position]}]}],
      "rowCount": <positions in the whole result>, "carryOverCount"}

Keyless. www.opm.gov's robots file allows the page; escs.opm.gov serves no robots file.
Pacing: one request a second; a full current roster is about twenty pages of 500.
"""
import time

from wt.sources._base.rawcache import PacedClient

API = "https://escs.opm.gov/escs-net/api/pbpub"
PAGE_SIZE = 500
MAX_PAGES = 60
# Known answer: a seat that always exists. UNVERIFIED on the public tree until a first live run.
PROBE_TEXT = "SECRETARY OF STATE"


class PlumClient(PacedClient):
    """Keyless, paced, bounded client. Inject ``fetch`` in tests; the default is urllib."""

    def __init__(self, fetch=None, min_interval=1.0, timeout=120, tries=4, sleep=time.sleep,
                 clock=time.monotonic, base=API):
        super().__init__(fetch=fetch, min_interval=min_interval, timeout=timeout, tries=tries,
                         sleep=sleep, clock=clock, headers={"Accept": "application/json"})
        self.base = base.rstrip("/")

    @property
    def filter_url(self):
        return self.base + "/filter-records"

    @staticmethod
    def filter_body(page=1, size=PAGE_SIZE, text="", historical=False, agency_id=None):
        return {"agencyId": agency_id, "componentId": None, "positionTitle": "",
                "positionStatus": None, "appointmentType": None, "payPlan": None,
                "isCFO": False, "isHistorical": bool(historical), "textFilter": text or "",
                "sortById": None, "currentPage": int(page), "recsPerPage": int(size),
                "isPaging": int(page) > 1}

    def filter_records(self, page=1, size=PAGE_SIZE, text="", historical=False, agency_id=None):
        return self.post_json(self.filter_url,
                              self.filter_body(page, size, text, historical, agency_id))

    def all_pages(self, size=PAGE_SIZE, text="", historical=False, agency_id=None,
                  max_pages=MAX_PAGES):
        """Page until every position in rowCount has been seen, a page comes back empty, or
        max_pages. Returns the page payloads; the driver checks the count."""
        pages, seen = [], set()
        for page in range(1, max_pages + 1):
            payload = self.filter_records(page, size, text, historical, agency_id)
            pages.append(payload)
            got = [p.get("id") for a in (payload.get("results") or [])
                   for c in (a.get("componentNames") or []) for p in (c.get("positions") or [])]
            if not got:
                break
            seen.update(got)
            total = payload.get("rowCount")
            if isinstance(total, int) and len(seen) >= total:
                break
        return pages

    def probe(self):
        """One call: the text filter for PROBE_TEXT. Returns (hit, [(name, title, agency)])."""
        payload = self.filter_records(1, 50, PROBE_TEXT)
        found = [(p.get("nameOfIncumbent"), p.get("positionTitle"), a.get("agencyName"))
                 for a in (payload.get("results") or []) for c in (a.get("componentNames") or [])
                 for p in (c.get("positions") or [])]
        hit = any(PROBE_TEXT in (t or "").upper() for _, t, _ in found)
        return hit, found
