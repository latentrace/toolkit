"""GovInfo (Government Publishing Office) REST API transport. Catalogue row LEGIS-01.

GovInfo publishes the Federal Register, the CFR, bill texts by version, committee reports and
hearings, U.S. Courts opinions, GAO reports, the Plum Book, the Budget and presidential
documents, each package at its custodian (Tier A under the source-tiering rule). GPO also runs a remote MCP
server over the same store (https://api.govinfo.gov/mcp, tools searchGovInfo and
describePackageOrGranule, public preview since January 2026); its client configuration is Tier D
(never applied by an agent; the maintainer configures it on his own machine), and this module is the
scripted route that needs no configuration beyond a key.

Endpoint shapes below are PRIOR-KNOWLEDGE claims from GPO's API documentation as remembered
(github.com/usgpo/api), verified at the kickoff probe; the parsers in govinfo_parse STOP on a
shape they do not recognize rather than guess:

  GET  /collections
  GET  /collections/{collection}/{lastModifiedStartDate}?pageSize=&offsetMark=*
  GET  /published/{dateIssuedStart}/{dateIssuedEnd}?collection=A,B&pageSize=&offsetMark=*
  GET  /packages/{packageId}/summary
  GET  /packages/{packageId}/granules?pageSize=&offsetMark=*
  GET  /packages/{packageId}/granules/{granuleId}/summary
  GET  /packages/{packageId}/{htm|pdf|xml|mods|premis|zip}      (a rendition, bytes)
  POST /search  {"query","pageSize","offsetMark","sorts","historical","resultLevel"}
  GET  /related/{accessId}[/{collection}]

Auth: an api.data.gov key, sent as the X-Api-Key header so it never rides in a URL that a
proxy log or a traceback could echo. Env name GOVINFO_API_KEY (the <SOURCE>_API_KEY
convention); DATA_GOV_API_KEY is accepted as a fallback name because one api.data.gov key
serves many agency APIs. The value is read through wt.graphdb._env only.

Pacing: api.data.gov's default is 1,000 requests an hour per key; the default min_interval
of 0.6 s stays well under it. A 429 backs off and never storms.
"""
import json
import time
import urllib.parse

from wt.sources._base.rawcache import PacedClient
from wt.sources._base.searchlog import PagedResult, total_results

API = "https://api.govinfo.gov"
ENV_NAMES = ("GOVINFO_API_KEY", "DATA_GOV_API_KEY")
PROBE_QUERY = "\"Executive Order 14338\""
PROBE_EXPECT = "14338"     # the number must appear in a hit's title or package id
DEFAULT_PAGE = 100
RENDITIONS = ("htm", "pdf", "xml", "mods", "premis", "zip")


def _env_first(names):
    from wt.graphdb._env import env
    for n in names:
        v = env(n)
        if v:
            return v, n
    return None, names[0]


class GovInfoClient(PacedClient):
    """Keyed, paced, bounded client. Inject ``fetch`` in tests; default is urllib."""

    def __init__(self, api_key=None, fetch=None, min_interval=0.6, timeout=60, tries=4,
                 sleep=time.sleep, clock=time.monotonic, base=API):
        if api_key:
            self.api_key, self.key_env_name = api_key, "(explicit)"
        else:
            self.api_key, self.key_env_name = _env_first(ENV_NAMES)
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        super().__init__(fetch=fetch, min_interval=min_interval, timeout=timeout, tries=tries,
                         sleep=sleep, clock=clock, headers=headers)
        self.base = base.rstrip("/")

    def __repr__(self):
        return "GovInfoClient(key=%s)" % ("set" if self.api_key else "unset")

    def require_key(self):
        if not self.api_key:
            raise ValueError(
                "%s is not set (also accepted: %s). The GovInfo API and MCP server take an "
                "api.data.gov key; keys live in the keyboard .env and never in a container. "
                "See docs/sources/GOVINFO_README.md." % ENV_NAMES)

    # -- URL builders (pure; tests pin them) ---------------------------------------- #
    def _url(self, path, params=None):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return url

    def collections_url(self):
        return self._url("/collections")

    def collection_url(self, collection, since, page_size=DEFAULT_PAGE, offset_mark="*"):
        return self._url("/collections/%s/%s" % (collection, since),
                         [("pageSize", str(page_size)), ("offsetMark", offset_mark)])

    def published_url(self, start, end, collections, page_size=DEFAULT_PAGE, offset_mark="*"):
        return self._url("/published/%s/%s" % (start, end),
                         [("collection", ",".join(collections)), ("pageSize", str(page_size)),
                          ("offsetMark", offset_mark)])

    def summary_url(self, package_id):
        return self._url("/packages/%s/summary" % package_id)

    def granules_url(self, package_id, page_size=DEFAULT_PAGE, offset_mark="*"):
        return self._url("/packages/%s/granules" % package_id,
                         [("pageSize", str(page_size)), ("offsetMark", offset_mark)])

    def granule_summary_url(self, package_id, granule_id):
        return self._url("/packages/%s/granules/%s/summary" % (package_id, granule_id))

    def rendition_url(self, package_id, kind):
        if kind not in RENDITIONS:
            raise ValueError("rendition must be one of %s" % (RENDITIONS,))
        return self._url("/packages/%s/%s" % (package_id, kind))

    def search_url(self):
        return self._url("/search")

    def related_url(self, access_id, collection=None):
        path = "/related/%s" % access_id + ("/%s" % collection if collection else "")
        return self._url(path)

    @staticmethod
    def search_body(query, page_size=DEFAULT_PAGE, offset_mark="*", sorts=None,
                    historical=True, result_level="default"):
        return {"query": query, "pageSize": int(page_size), "offsetMark": offset_mark,
                "sorts": sorts or [{"field": "score", "sortOrder": "DESC"}],
                "historical": bool(historical), "resultLevel": result_level}

    # -- endpoints ----------------------------------------------------------------- #
    def collections(self):
        return self.get_json(self.collections_url())

    def collection_updates(self, collection, since, page_size=DEFAULT_PAGE, offset_mark="*"):
        return self.get_json(self.collection_url(collection, since, page_size, offset_mark))

    def published(self, start, end, collections, page_size=DEFAULT_PAGE, offset_mark="*"):
        return self.get_json(self.published_url(start, end, collections, page_size,
                                                offset_mark))

    def package_summary(self, package_id):
        return self.get_json(self.summary_url(package_id))

    def granules(self, package_id, page_size=DEFAULT_PAGE, offset_mark="*"):
        return self.get_json(self.granules_url(package_id, page_size, offset_mark))

    def granule_summary(self, package_id, granule_id):
        return self.get_json(self.granule_summary_url(package_id, granule_id))

    def rendition(self, package_id, kind):
        """Bytes of one rendition (htm, pdf, xml, mods, premis, zip)."""
        return self.get_bytes(self.rendition_url(package_id, kind), headers={"Accept": "*/*"})

    def search(self, query, page_size=DEFAULT_PAGE, offset_mark="*", sorts=None,
               historical=True):
        return self.post_json(self.search_url(),
                              self.search_body(query, page_size, offset_mark, sorts, historical))

    def related(self, access_id, collection=None):
        return self.get_json(self.related_url(access_id, collection))

    # -- paging ------------------------------------------------------------------- #
    def search_all(self, query, page_size=DEFAULT_PAGE, max_pages=5):
        """Page /search on offsetMark until the results run out or max_pages. Returns the
        page payloads; a page count at the cap is reported as TRUNCATED by the driver."""
        pages, mark = [], "*"
        for _ in range(max_pages):
            payload = self.search(query, page_size, mark)
            pages.append(payload)
            results = payload.get("results") if isinstance(payload, dict) else None
            nxt = payload.get("offsetMark") if isinstance(payload, dict) else None
            if not results or not nxt or nxt == mark or len(results) < page_size:
                break
            mark = nxt
        return pages

    def published_all(self, start, end, collections, page_size=DEFAULT_PAGE, max_pages=10):
        """The published list's pages, as a list that also says where it stopped (``capped``,
        ``n_returned``, ``n_total``, ``stop_note``)."""
        pages, mark, capped, returned = [], "*", False, 0
        for n in range(1, max_pages + 1):
            payload = self.published(start, end, collections, page_size, mark)
            pages.append(payload)
            nxt = payload.get("nextPage") if isinstance(payload, dict) else None
            packages = payload.get("packages") if isinstance(payload, dict) else None
            returned += len(packages or [])
            if not packages or not nxt:
                break
            mark = _offset_mark(nxt) or mark
            if mark == "*" or len(packages) < page_size:
                break
            capped = n == max_pages
        return PagedResult(pages, capped=capped, n_returned=returned,
                           n_total=total_results(pages[-1]) if pages else None)

    # -- probe --------------------------------------------------------------------- #
    def probe(self):
        """Single known-answer probe: search PROBE_QUERY; return (n_hits, titles, hit).
        ``hit`` is True when a result's title or packageId carries PROBE_EXPECT."""
        payload = self.search(PROBE_QUERY, page_size=10)
        results = payload.get("results") or [] if isinstance(payload, dict) else []
        titles = [str(r.get("title") or "") for r in results][:5]
        hit = any(PROBE_EXPECT in (str(r.get("title") or "") + " " + str(r.get("packageId") or ""))
                  for r in results)
        return len(results), titles, hit


def _offset_mark(next_url):
    """The offsetMark inside a nextPage URL, or None."""
    try:
        q = urllib.parse.urlparse(next_url).query
        return urllib.parse.parse_qs(q).get("offsetMark", [None])[0]
    except (ValueError, AttributeError):
        return None


def dumps_body(payload):
    """The exact bytes post_json sends, for cache keys and tests."""
    return json.dumps(payload, sort_keys=True).encode("utf-8")
