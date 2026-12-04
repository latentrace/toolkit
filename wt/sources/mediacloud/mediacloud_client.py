"""Media Cloud search and directory API transport. Catalogue row NET-19.

Media Cloud indexes online news from curated sources and groups them into collections by
country ("Russian Federation - National") and by state or region ("Moskva, Russia - State &
Local"). It answers who covered a name, where, when and in what language: story counts with
each collection's total as the denominator, daily timelines, top terms, language and outlet
mixes, and story URLs. It is an index (Tier C under the source-tiering rule): a story it returns is a lead to an
identified outlet, read at that outlet before it enters a deliverable as [Secondary].

Endpoint shapes below were read live on 2026-10-03 (keyboard probe, server
version 3.1.16) and match the official Python client (mediacloud 5.1.0, api.py):

  GET auth/profile                       the account (groups, quota)
  GET search/api-params                  {"params": {"query-rate": "2/m", ...}}
  GET sources/collections/?name=&platform=online_news&limit=&offset=     paged directory
  GET sources/collections/{id}/
  GET sources/sources/?collection_id=&name=&limit=&offset=              paged directory
  GET sources/sources/{id}/
  GET search/total-count?q=&start=&end=&platform=&cs=&ss=   {"count": {"relevant", "total"}}
  GET search/count-over-time?...         {"count_over_time": {"counts": [{date,count,total_count,ratio}]}}
  GET search/story-list?...&page_size=&pagination_token=    {"stories": [...], "pagination_token"}
  GET search/story?storyId=&platform=    {"story": {...}}
  GET search/languages?...               {"languages": [{language,value,ratio,sample_size}]}
  GET search/words?...&limit=            {"words": [{term,term_count,term_ratio,doc_count,...}]}
  GET search/sources?...                 outlet attention. The server 400s when `limit` is sent
                                         (2026-10-03: a TypeError in its view), so never send it.

Auth: the account token, sent as ``Authorization: Token <key>`` so it never rides in a URL.
Env name MEDIACLOUD_API_KEY, read through wt.graphdb._env only.

Pacing: the server reports a search rate of two queries a minute (search/api-params,
2026-10-03), so search calls are spaced SEARCH_INTERVAL apart and a 429 backs off a full window.
Directory calls are not on that limit and run at DIRECTORY_INTERVAL. The account also carries a
weekly quota (auth/profile, 2026-10-04: 10,000 searches a week on onlinenews-mediacloud);
`run_mediacloud --profile` prints the week's use.
"""
import socket
import time
import urllib.error
import urllib.parse

from wt.sources._base.rawcache import PacedClient, SchemaMismatch, default_fetch
from wt.sources._base.searchlog import PagedResult, total_results

API = "https://search.mediacloud.org/api/"
ENV_NAMES = ("MEDIACLOUD_API_KEY",)
PLATFORM = "onlinenews-mediacloud"          # search platform
DIRECTORY_PLATFORM = "online_news"          # directory platform for collections and sources
SEARCH_INTERVAL = 31.0
DIRECTORY_INTERVAL = 1.0
DEFAULT_PAGE = 1000                         # story-list page size; the server caps it

# Known-answer probe: one story-list call in the Russian national collection for the
# Cyrillic word for Moscow on one day returns stories. A miss voids the run (the probe tests the key, the egress, the multilingual index and
# the collection filter together).
PROBE = {"q": "Москва", "start": "2026-09-23",
         "end": "2026-09-23", "cs": (34412232,)}


def _env_first(names):
    from wt.graphdb._env import env
    for n in names:
        v = env(n)
        if v:
            return v, n
    return None, names[0]


TRANSIENT = (urllib.error.URLError, TimeoutError, ConnectionError, socket.timeout)


def transient_as_retry(fetch):
    """A socket-level failure (a TLS handshake timeout, a reset connection) comes back as HTTP
    503, so the transport's retry loop backs off a search window instead of the run dying
    mid-plan (2026-10-04: one handshake timeout ended the Opacity v2 run after 21 searches). A
    policy block is raised as EgressBlocked, which is not caught here, and still stops the run;
    an HTTP error never reaches here because the default fetch returns its status."""
    def wrapped(url, timeout, method="GET", body=None, headers=None):
        try:
            return fetch(url, timeout, method, body, headers)
        except TRANSIENT:
            return 503, b""
    return wrapped


def _ids(values):
    """A comma-joined id list for cs/ss, or '' when none."""
    return ",".join(str(int(v)) for v in (values or ()))


class MediaCloudClient(PacedClient):
    """Keyed, paced, bounded client. Inject ``fetch`` in tests; default is urllib."""

    def __init__(self, api_key=None, fetch=None, search_interval=SEARCH_INTERVAL,
                 min_interval=DIRECTORY_INTERVAL, timeout=90, tries=3, sleep=time.sleep,
                 clock=time.monotonic, base=API):
        if api_key:
            self.api_key, self.key_env_name = api_key, "(explicit)"
        else:
            self.api_key, self.key_env_name = _env_first(ENV_NAMES)
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Token " + self.api_key
        super().__init__(fetch=transient_as_retry(fetch or default_fetch),
                         min_interval=min_interval, timeout=timeout, tries=tries,
                         sleep=sleep, clock=clock, headers=headers,
                         backoff=lambda attempt: search_interval * (attempt + 1))
        self.base = base if base.endswith("/") else base + "/"
        self.search_interval = search_interval
        self._last_search = None

    def __repr__(self):
        return "MediaCloudClient(key=%s)" % ("set" if self.api_key else "unset")

    def require_key(self):
        if not self.api_key:
            raise ValueError(
                "%s is not set. Media Cloud takes the account's API token "
                "(search.mediacloud.org, account page); keys live in the keyboard .env and never "
                "in a container. See docs/sources/MEDIACLOUD_README.md." % ENV_NAMES[0])

    # -- URL builders (pure; tests pin them) ---------------------------------------- #
    def _url(self, path, params=None):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode([(k, v) for k, v in params if v not in ("", None)])
        return url

    @staticmethod
    def search_params(q, start, end, collections=(), sources=(), extra=()):
        """The ordered query pairs every search endpoint takes. Order is fixed so a request
        key (and so the raw cache) is the same on every run."""
        if not (collections or sources):
            # Media Cloud's own client warns on this; an unscoped query searches everything and
            # its count has no jurisdiction, so it is refused here.
            raise ValueError("scope the search with at least one collection or source id")
        return [("q", q), ("start", start), ("end", end), ("platform", PLATFORM),
                ("cs", _ids(collections)), ("ss", _ids(sources))] + list(extra)

    def search_url(self, endpoint, q, start, end, collections=(), sources=(), extra=()):
        return self._url("search/" + endpoint,
                         self.search_params(q, start, end, collections, sources, extra))

    def collections_url(self, name=None, limit=100, offset=0, source_id=None):
        return self._url("sources/collections/", [
            ("name", name), ("platform", DIRECTORY_PLATFORM), ("source_id", source_id),
            ("limit", str(limit)), ("offset", str(offset))])

    def collection_url(self, collection_id):
        return self._url("sources/collections/%d/" % int(collection_id))

    def sources_url(self, collection_id=None, name=None, limit=100, offset=0):
        return self._url("sources/sources/", [
            ("collection_id", collection_id), ("name", name), ("limit", str(limit)),
            ("offset", str(offset))])

    def source_url(self, source_id):
        return self._url("sources/sources/%d/" % int(source_id))

    def story_url(self, story_id):
        return self._url("search/story", [("storyId", story_id), ("platform", PLATFORM)])

    # -- transport ----------------------------------------------------------------- #
    def _search(self, url):
        """One search call, spaced SEARCH_INTERVAL after the previous search call."""
        if self._last_search is not None:
            wait = self.search_interval - (self._clock() - self._last_search)
            if wait > 0:
                self._sleep(wait)
        try:
            return self.get_json(url)
        finally:
            self._last_search = self._clock()

    # -- account ------------------------------------------------------------------- #
    def profile(self):
        return self.get_json(self._url("auth/profile"))

    def api_params(self):
        return self.get_json(self._url("search/api-params"))

    # -- directory ----------------------------------------------------------------- #
    def collections(self, name=None, limit=100, offset=0, source_id=None):
        return self.get_json(self.collections_url(name, limit, offset, source_id))

    def collection(self, collection_id):
        return self.get_json(self.collection_url(collection_id))

    def sources(self, collection_id=None, name=None, limit=100, offset=0):
        return self.get_json(self.sources_url(collection_id, name, limit, offset))

    def source(self, source_id):
        return self.get_json(self.source_url(source_id))

    def _all_pages(self, fetch_page, limit, max_pages):
        """The directory's pages, as a list that also says where it stopped (``capped``,
        ``n_returned``, ``n_total``, ``stop_note``)."""
        pages, offset, capped = [], 0, False
        for n in range(1, max_pages + 1):
            payload = fetch_page(offset)
            if not isinstance(payload, dict) or "results" not in payload:
                raise SchemaMismatch("directory page: expected an object with results")
            pages.append(payload)
            if not payload.get("next") or not payload["results"]:
                break
            capped = n == max_pages
            offset += limit
        return PagedResult(pages, capped=capped, n_returned=sum(len(p["results"]) for p in pages),
                           n_total=total_results(pages[-1]) if pages else None)

    def collections_all(self, name=None, limit=100, max_pages=20):
        return self._all_pages(lambda off: self.collections(name, limit, off), limit, max_pages)

    def sources_all(self, collection_id=None, name=None, limit=100, max_pages=50):
        return self._all_pages(lambda off: self.sources(collection_id, name, limit, off), limit,
                               max_pages)

    # -- search -------------------------------------------------------------------- #
    def total_count(self, q, start, end, collections=(), sources=()):
        return self._search(self.search_url("total-count", q, start, end, collections, sources))

    def count_over_time(self, q, start, end, collections=(), sources=()):
        return self._search(self.search_url("count-over-time", q, start, end, collections,
                                            sources))

    def story_list(self, q, start, end, collections=(), sources=(), page_size=DEFAULT_PAGE,
                   pagination_token=None, sort_order=None):
        extra = [("page_size", str(page_size))]
        if sort_order:
            extra.append(("sort_order", sort_order))
        if pagination_token:
            extra.append(("pagination_token", pagination_token))
        return self._search(self.search_url("story-list", q, start, end, collections, sources,
                                            extra))

    def story_list_all(self, q, start, end, collections=(), sources=(), page_size=DEFAULT_PAGE,
                       max_pages=5):
        """Page story-list on pagination_token until the stories run out or max_pages. The
        driver reports TRUNCATED when the cap stopped it and `more_pages` says the last page
        still offered another."""
        pages, token = [], None
        for _ in range(max_pages):
            payload = self.story_list(q, start, end, collections, sources, page_size, token)
            pages.append(payload)
            if not more_pages(payload, page_size, token):
                break
            token = payload["pagination_token"]
        return pages

    def story(self, story_id):
        return self._search(self.story_url(story_id))

    def languages(self, q, start, end, collections=(), sources=()):
        return self._search(self.search_url("languages", q, start, end, collections, sources))

    def words(self, q, start, end, collections=(), sources=(), limit=50):
        return self._search(self.search_url("words", q, start, end, collections, sources,
                                            [("limit", str(limit))]))

    def attention_by_source(self, q, start, end, collections=(), sources=()):
        # No `limit`: the server 400s on it (see the module docstring).
        return self._search(self.search_url("sources", q, start, end, collections, sources))

    # -- probe --------------------------------------------------------------------- #
    def probe(self):
        """One known-answer call: (n_stories, sample_titles, hit). ``hit`` is True when the
        probe window returns any story."""
        payload = self.story_list(PROBE["q"], PROBE["start"], PROBE["end"], PROBE["cs"],
                                  page_size=100)
        stories = payload.get("stories") or [] if isinstance(payload, dict) else []
        titles = [str(s.get("title") or "") for s in stories][:3]
        hit = bool(stories)
        return len(stories), titles, hit


def more_pages(payload, page_size, prev_token=None):
    """True when a story-list page advertises another: it is full, and it carries a
    pagination token that differs from the one that fetched it."""
    if not isinstance(payload, dict):
        return False
    stories, nxt = payload.get("stories"), payload.get("pagination_token")
    return bool(stories) and bool(nxt) and nxt != prev_token and len(stories) >= page_size


def rate_per_minute(api_params_payload):
    """The search rate the server reports ('2/m' -> 2), or None when absent or unparsed."""
    qr = ((api_params_payload or {}).get("params") or {}).get("query-rate")
    if isinstance(qr, str):
        n, _, unit = qr.partition("/")
        if n.isdigit() and unit == "m":
            return int(n)
    return None
