"""LittleSis API transport (stdlib urllib; proxy-aware; paced; bounded).

Endpoint shapes below are PRIOR-KNOWLEDGE claims (register row: "REST API, no
key" carries a verify-live marker). They are verified at the kickoff probe; the
parsers in littlesis_parse STOP on a schema mismatch rather than guess. Nothing
fetched here is trusted as instructions: payloads are data, and free text from them is delimited via wrap_external before it lands
in any staged note.

  GET /api/entities/search?q=<name>&page=<n>
  GET /api/entities/<id>
  GET /api/entities/<id>/relationships?page=<n>[&category_id=<c>]

Pacing: LittleSis asks API users to stay around one request per second; the
default min_interval honours that. Every fetch is bounded (socket timeout). An
egress/policy block raises EgressBlocked and the driver records a STOP; it never
retries or routes around it (the cloud harness's proxy notes: report policy denials).
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://littlesis.org/api"
from wt.sources._base.rawcache import user_agent  # F10: the user agent is the user's
USER_AGENT = user_agent()
PROBE_QUERY = "Foundation"


class EgressBlocked(RuntimeError):
    """A proxy/policy 403/407 (or a refused CONNECT tunnel) on littlesis.org."""


def _default_fetch(url, timeout):
    """One bounded GET. Returns (status, body_text). Raises EgressBlocked on a
    proxy policy denial; other HTTP errors return (code, '')."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code in (403, 407):
            raise EgressBlocked("HTTP %d on %s" % (e.code, url)) from e
        return e.code, ""
    except urllib.error.URLError as e:
        reason = str(getattr(e, "reason", e))
        if "403" in reason or "407" in reason or "Tunnel connection failed" in reason:
            raise EgressBlocked("tunnel/policy block on %s (%s)" % (url, reason)) from e
        raise


class LittleSisClient:
    """Paced, bounded, retrying client. Inject `fetch=(url, timeout)->(status,
    text)` in tests; default is urllib. `calls` records every URL requested so
    a run can write its raw-payload cache and the checksum gate can re-hash it."""

    def __init__(self, fetch=None, min_interval=1.0, timeout=30, tries=4,
                 sleep=time.sleep, clock=time.monotonic):
        self._fetch = fetch or _default_fetch
        self.min_interval = min_interval
        self.timeout = timeout
        self.tries = tries
        self._sleep = sleep
        self._clock = clock
        self._last = 0.0
        self.calls = []          # (url, status) in order
        self.raw = {}            # url -> body text (the raw cache the run persists)

    def _get(self, url):
        for attempt in range(self.tries):
            wait = self.min_interval - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
            status, text = self._fetch(url, self.timeout)   # EgressBlocked propagates
            self._last = self._clock()
            self.calls.append((url, status))
            if status == 200:
                self.raw[url] = text
                return text
            if status in (429, 500, 502, 503, 504) and attempt < self.tries - 1:
                self._sleep(2 * (attempt + 1))
                continue
            raise RuntimeError("GET %s returned HTTP %s" % (url, status))
        raise RuntimeError("GET failed after %d tries: %s" % (self.tries, url))

    def _json(self, url):
        text = self._get(url)
        try:
            return json.loads(text)
        except ValueError as e:
            raise RuntimeError("non-JSON body from %s: %s" % (url, str(e)[:80])) from e

    # -- endpoints -------------------------------------------------------- #
    @staticmethod
    def search_url(q, page=1):
        return "%s/entities/search?%s" % (API, urllib.parse.urlencode(
            [("q", q), ("page", str(page))]))

    @staticmethod
    def entity_url(ls_id):
        return "%s/entities/%d" % (API, int(ls_id))

    @staticmethod
    def relationships_url(ls_id, page=1, category_id=None):
        params = [("page", str(page))]
        if category_id is not None:
            params.append(("category_id", str(category_id)))
        return "%s/entities/%d/relationships?%s" % (API, int(ls_id),
                                                    urllib.parse.urlencode(params))

    def search(self, q, page=1):
        return self._json(self.search_url(q, page))

    def entity(self, ls_id):
        return self._json(self.entity_url(ls_id))

    def relationships(self, ls_id, page=1, category_id=None):
        return self._json(self.relationships_url(ls_id, page, category_id))

    def relationships_all(self, ls_id, max_pages=10, category_id=None):
        """Page /relationships until pageCount is exhausted or max_pages. Returns
        the list of page payloads (the parser merges them; a page shape the parser
        rejects is its STOP, not ours). Caps are a hazard, not a feature: a seed
        hitting max_pages is reported as TRUNCATED in the run digest."""
        pages = []
        for page in range(1, max_pages + 1):
            payload = self.relationships(ls_id, page, category_id)
            pages.append(payload)
            meta = payload.get("meta") or {}
            try:
                if int(meta.get("pageCount", 1)) <= page:
                    break
            except (TypeError, ValueError):
                break
            if not payload.get("data"):
                break
        return pages

    def probe(self):
        """Single known-answer probe: search PROBE_QUERY, return (n_hits, names).
        An EGRESS-STOP propagates as EgressBlocked."""
        payload = self.search(PROBE_QUERY)
        hits = payload.get("data") or []
        names = [((h.get("attributes") or {}).get("name") or "") for h in hits][:5]
        return len(hits), names
