"""Lobbying Disclosure Act REST API transport (lda.gov, formerly lda.senate.gov). Catalogue row
INFL-03.

The Senate Office of Public Records publishes every LD-1 registration, LD-2 quarterly report and
LD-203 contribution report (Tier A at the custodian). Operator guide:
docs/sources/SENATE-LDA_README.md.

Endpoint shapes read from live responses on a local machine on 2026-09-30 (recon);
lda_parse STOPs on a departure:

  GET /api/v1/filings/?<filters>&page=&page_size=        -> {count, next, previous, results}
  GET /api/v1/contributions/?<filters>&page=&page_size=  -> {count, next, previous, results}
  GET /api/v1/registrants/<id>/ | clients/<id>/ | lobbyists/<id>/

Paging follows the `next` URL the API returns. An unknown filter name is refused here before any
request, because the API answers an unrecognized parameter with the unfiltered set (2025 filings:
109,025 with or without a made-up filter, 2026-09-30), which reads as a result.

Auth: optional. With LDA_API_KEY (read through wt.graphdb._env) the key rides the
`Authorization: Token <key>` header and the documented limit is 120 requests a minute; keyless,
robots.txt asks a 4-second crawl delay (15 a minute). The client paces to match.
"""
import time
import urllib.parse

from wt.sources._base.rawcache import PacedClient
from wt.sources._base.searchlog import PagedResult, capped_note, count_results, log_page, total_results

API = "https://lda.gov/api/v1"
LEGACY_API = "https://lda.senate.gov/api/v1"
ENV_NAMES = ("LDA_API_KEY",)
PAGE_SIZE = 25
# Every filter below narrowed a live 2025 count on 2026-09-30 (README Runs). An unknown name,
# and `filing_government_entities`, returned the unfiltered 109,025: the API ignores a filter it
# does not know, so only this list is sent.
FILING_FILTERS = {"client_name", "registrant_name", "lobbyist_name", "filing_year",
                  "filing_period", "filing_type", "client_state", "client_country",
                  "lobbyist_covered_position", "filing_dt_posted_after",
                  "filing_dt_posted_before", "registrant_id", "client_id", "filing_uuid",
                  "filing_specific_lobbying_issues"}
CONTRIBUTION_FILTERS = {"registrant_name", "lobbyist_name", "filing_year", "filing_period",
                        "filing_type", "contribution_payee", "contribution_honoree",
                        "contribution_contributor", "contribution_type", "registrant_id",
                        "lobbyist_id", "filing_uuid", "filing_dt_posted_after",
                        "filing_dt_posted_before"}
# Known answer (README Runs 2026-09-10; recon 2026-09-30).
PROBE_REGISTRANT_ID = 1694


def _env_first(names):
    from wt.graphdb._env import env
    for n in names:
        v = env(n)
        if v:
            return v, n
    return None, names[0]


class LdaClient(PacedClient):
    """Paced, bounded client; keyed when LDA_API_KEY is set. Inject ``fetch`` in tests. Given a
    ``search_log`` (a ``searchlog.SearchLog``), ``pages`` writes one row a page."""

    def __init__(self, api_key=None, fetch=None, min_interval=None, timeout=60, tries=4,
                 sleep=time.sleep, clock=time.monotonic, base=API, use_env=True, search_log=None, source="lda"):
        if api_key:
            self.api_key, self.key_env_name = api_key, "(explicit)"
        elif use_env:
            self.api_key, self.key_env_name = _env_first(ENV_NAMES)
        else:
            self.api_key, self.key_env_name = None, ENV_NAMES[0]
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Token %s" % self.api_key
        if min_interval is None:
            min_interval = 0.6 if self.api_key else 4.0
        super().__init__(fetch=fetch, min_interval=min_interval, timeout=timeout, tries=tries,
                         sleep=sleep, clock=clock, headers=headers)
        self.base = base.rstrip("/")
        self._search_log, self._source = search_log, source

    def __repr__(self):
        return "LdaClient(key=%s)" % ("set" if self.api_key else "unset")

    # -- URL builders (pure; tests pin them) ---------------------------------------- #
    def _list_url(self, kind, filters, allowed, page, page_size):
        unknown = sorted(set(filters) - allowed)
        if unknown:
            raise ValueError("unknown %s filter(s): %s; allowed: %s"
                             % (kind, ", ".join(unknown), ", ".join(sorted(allowed))))
        params = sorted((k, str(v)) for k, v in filters.items() if v not in (None, ""))
        params += [("page", str(page)), ("page_size", str(page_size))]
        return "%s/%s/?%s" % (self.base, kind, urllib.parse.urlencode(params))

    def filings_url(self, filters, page=1, page_size=PAGE_SIZE):
        return self._list_url("filings", filters, FILING_FILTERS, page, page_size)

    def contributions_url(self, filters, page=1, page_size=PAGE_SIZE):
        return self._list_url("contributions", filters, CONTRIBUTION_FILTERS, page, page_size)

    def entity_url(self, kind, ident):
        if kind not in ("registrants", "clients", "lobbyists"):
            raise ValueError("kind must be registrants, clients or lobbyists")
        return "%s/%s/%d/" % (self.base, kind, int(ident))

    # -- endpoints and paging ------------------------------------------------------- #
    def entity(self, kind, ident):
        return self.get_json(self.entity_url(kind, ident))

    def pages(self, first_url, max_pages=40):
        """Follow `next` from first_url up to max_pages. Returns the page payloads as a list that
        also says where it stopped (`capped`, `n_returned`, `n_total`), and the search log's row for
        the last page says so when `next` was still set at the cap."""
        pages, url, returned, total, capped = [], first_url, 0, None, False
        for n in range(1, max_pages + 1):
            payload = self.get_json(url)
            pages.append(payload)
            returned += count_results(payload) or 0
            total = total_results(payload)
            nxt = payload.get("next") if isinstance(payload, dict) else None
            capped = bool(nxt) and n == max_pages
            log_page(self._search_log, self._source, url, payload,
                     capped_note(max_pages, returned, total) if capped else "")
            if not nxt:
                break
            url = nxt
        return PagedResult(pages, capped=capped, n_returned=returned, n_total=total)

    def filings(self, filters, page_size=PAGE_SIZE, max_pages=40):
        return self.pages(self.filings_url(filters, 1, page_size), max_pages)

    def contributions(self, filters, page_size=PAGE_SIZE, max_pages=40):
        return self.pages(self.contributions_url(filters, 1, page_size), max_pages)

    # -- probe --------------------------------------------------------------------- #
    def probe(self):
        """One call: the registrant known answer. Returns (hit, name)."""
        r = self.entity("registrants", PROBE_REGISTRANT_ID)
        name = str(r.get("name") or "") if isinstance(r, dict) else ""
        return (bool(name) and r.get("id") == PROBE_REGISTRANT_ID), name
