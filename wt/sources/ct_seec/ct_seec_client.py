"""eCRIS Receipt Search client (seec.ct.gov).

CT publishes NO SEEC campaign-finance dataset on the data.ct.gov Socrata portal
(confirmed by exhaustive catalog probing — see CT_SEEC_README.md), so
no Socrata route exists and this uses the
eCRIS route.

eCRIS Receipt Search is a stateful ASP.NET WebForms page
(/eCrisReporting/SearchingContribution.aspx). Retrieval is a three-step postback:

    1. GET the page            -> harvest __VIEWSTATE / __VIEWSTATEGENERATOR + the
                                  ASP.NET_SessionId cookie.
    2. POST the search         -> btnSearch + the criteria (contributor name, date
                                  range, committee type = All so BOTH state and
                                  municipal committees are returned); refreshes the
                                  hidden state.
    3. POST the export         -> ucSearchMenu1$btnPrint=Export, rblPageRange=A,
                                  off the post-search state -> a real CSV attachment.

The Export ALWAYS returns a CSV after a real search; a zero-result search yields a
HEADER-ONLY CSV (the genuine-zero shape). A non-CSV export response means the
search step failed -> RuntimeError (the discovery driver turns that into a STOP,
never a silent zero).

NO credential is required (public search). An optional CT_OPEN_DATA_APP_TOKEN only
raises Socrata rate limits and is unused here (eCRIS, not Socrata); it is NEVER
hardcoded or logged. This client deliberately does NOT subclass wt.sources._base
BaseClient: that transport returns r.json(), and eCRIS returns HTML/CSV.
"""
import re
import time

BASE = "https://seec.ct.gov/eCrisReporting/SearchingContribution.aspx"
from wt.sources._base.rawcache import user_agent  # F10: the user agent is the user's
USER_AGENT = user_agent()
P = "ctl00$ContentPlaceHolder1$"
_MENU = "ctl00$ucSearchMenu1$"
_CSV_HEADER_PREFIX = "Committee,Contributor Name"
_HIDDEN = ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION",
           "__VIEWSTATEENCRYPTED")


class ECrisClient:
    def __init__(self, session=None, min_interval=1.0, timeout=120, tries=3,
                 sleep=time.sleep):
        if session is None:
            import requests  # lazy: tests inject a fake session
            session = requests.Session()
        self.s = session
        try:
            self.s.headers.update({"User-Agent": USER_AGENT})
        except AttributeError:
            pass
        self.min_interval = min_interval
        self.timeout = timeout
        self.tries = tries
        self._sleep = sleep
        self._last = 0.0

    # -- transport ---------------------------------------------------------- #
    @staticmethod
    def _hidden(html):
        out = {}
        for n in _HIDDEN:
            m = re.search(r'id="%s"[^>]*value="([^"]*)"' % n, html or "")
            out[n] = m.group(1) if m else ""
        return out

    def _pace(self):
        if self.min_interval:
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)

    def _get(self, url):
        self._pace()
        r = self.s.get(url, timeout=self.timeout)
        self._last = time.monotonic()
        r.raise_for_status()
        return r

    def _post(self, url, data):
        self._pace()
        r = self.s.post(url, data=data, timeout=self.timeout)
        self._last = time.monotonic()
        r.raise_for_status()
        return r

    # -- payloads ----------------------------------------------------------- #
    @staticmethod
    def _criteria(state, name, start, end, committee_type):
        pay = dict(state)
        pay["__EVENTTARGET"] = ""
        pay["__EVENTARGUMENT"] = ""
        pay[P + "txtContributorName"] = name
        pay[P + "txtCity"] = ""
        pay[P + "txtEmployerName"] = ""
        pay[P + "txtTransactionStartDate"] = start
        pay[P + "txtTransactionEndDate"] = end
        pay[P + "txtMinAmount"] = ""
        pay[P + "txtMaxAmount"] = ""
        pay[P + "txtCommittee"] = ""
        pay[P + "rblCommitteeType"] = committee_type
        pay[P + "rblShowHistory"] = "0"
        pay[P + "chkAll"] = "on"
        for i in range(20):
            pay[P + "chkContributionType$%d" % i] = "on"
        return pay

    def _search_payload(self, state, name, start, end, committee_type):
        pay = self._criteria(state, name, start, end, committee_type)
        pay[P + "btnSearch"] = "Search"
        return pay

    def _export_payload(self, state, name, start, end, committee_type):
        pay = self._criteria(state, name, start, end, committee_type)
        pay[_MENU + "rblPageRange"] = "A"          # A = all pages
        pay[_MENU + "btnPrint"] = "Export"
        return pay

    @staticmethod
    def _is_csv(resp):
        cd = (resp.headers.get("Content-Disposition", "") or "").lower()
        if "attachment" in cd:
            return True
        body = resp.content[:64] if getattr(resp, "content", b"") else b""
        return body.startswith(_CSV_HEADER_PREFIX.encode("ascii", "ignore"))

    # -- public ------------------------------------------------------------- #
    def fetch_receipts(self, contributor_name, start_date, end_date,
                       committee_type="All"):
        """GET -> POST search -> POST export. Returns the export CSV as text.

        Raises RuntimeError if the export is not a CSV (search step failed) — the
        driver turns that into a STOP, so a broken search is never read as a zero.
        """
        g = self._get(BASE)
        st = self._hidden(g.text)
        r1 = self._post(BASE, self._search_payload(
            st, contributor_name, start_date, end_date, committee_type))
        st2 = self._hidden(r1.text)
        r2 = self._post(BASE, self._export_payload(
            st2, contributor_name, start_date, end_date, committee_type))
        if not self._is_csv(r2):
            raise RuntimeError(
                "eCRIS export did not return a CSV for contributor=%r "
                "(search step failed; not a zero)" % contributor_name)
        return r2.content.decode("utf-8", errors="replace")
