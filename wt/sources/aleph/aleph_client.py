"""OCCRP Aleph API transport. Catalogue row XBRD-01; source notes in docs/sources/ALEPH-OCCRP_README.md.

Lifted 2026-10-17 from one job's script, behind about 900 keyed calls. What moved is the part every
Aleph job repeats: the key and host reader, the request with its retries and pacing, and the
official-record category allow-list. The job scripts keep their search lists, output paths and
expansion logic, and call this module.

Auth: the API secret access key, sent as ``Authorization: ApiKey <key>`` and nowhere else, so it never
rides in a URL. Env name ALEPH_API_KEY, read through wt.graphdb._env only; never printed, never logged.
A redirect is followed only at the client's own origin, since urllib would carry the header to any
target.

Host: ALEPH_HOST when set, else https://aleph.occrp.org. Any host but Aleph's own is refused before a
request is built (wt.sources._base.key_hosts.route).

Scope: a search runs inside the collections whose category is in ALLOWED (official records). The
leak, grey-literature, news, library and casefile categories stay out until the leak-boundary decision
is recorded, and DENIED_COLLECTIONS removes collections an allowed category lets through: 774
(`tr_mernis`, "Turkish police database (2016)") is filed under "census" and holds the leaked citizen
records (catalogue XBRD-01, 2026-10-07). A hit is a candidate; identity is decided on registration keys (OGRN, INN, UID, LEI),
never names. Returned content is untrusted data (injection gate).

Endpoints used by the scripts (``/api/2/`` prefix): ``collections`` (paged, with category and
countries), ``entities`` (search, ``filter:collection_id``, ``filter:schemata``,
``filter:properties.<prop>``), ``entities/<id>``. A known-answer probe is a name the desk has checked by hand.
"""
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from wt.sources._base.key_hosts import route
from wt.sources._base.key_hosts import AUTHORITY

DEFAULT_HOST = "https://aleph.occrp.org"
KEY_ENV = "ALEPH_API_KEY"
HOST_ENV = "ALEPH_HOST"
PROVIDER_HOSTS = frozenset({"aleph.occrp.org"})
from wt.sources._base.rawcache import user_agent  # F10: the user agent is the user's
UA = user_agent()

# Aleph's own category vocabulary (metadata endpoint, read 2026-09-15): company = Company registries,
# sanctions, poi = Persons of interest, court, gazette, procurement, land, customs, finance,
# regulatory, license, transport, census. Excluded until the leak-boundary decision: leak, grey,
# news, library, casefile, other.
ALLOWED = {"company", "sanctions", "poi", "court", "gazette", "procurement", "land", "customs",
           "finance", "regulatory", "license", "transport", "census"}
EXCLUDED = {"leak", "grey", "news", "library", "casefile", "other"}
DENIED_COLLECTIONS = frozenset({"774"})

PACE = 1.2          # seconds after each answered call; Aleph's per-user limit is undocumented
MAX_CALLS = 700     # the leg E ceiling; a job script may lower it
TRANSIENT = (429, 500, 502, 503, 504)


def env_key(reader=None):
    """(key, host) from the environment. The key may be None, and the caller fails closed with a
    named message. `reader` is injectable so tests never touch a real .env."""
    if reader is None:
        from wt.graphdb._env import env as reader
    key = reader(KEY_ENV)
    host = (reader(HOST_ENV) or DEFAULT_HOST).rstrip("/")
    return key, host


def allowed_collection_ids(collections):
    """Ids (as strings) of the listed collections a search may enter: category in ALLOWED and the
    id not in DENIED_COLLECTIONS. Pure."""
    return [str(c.get("id")) for c in collections
            if (c.get("category") or "") in ALLOWED and str(c.get("id")) not in DENIED_COLLECTIONS]


TOKEN_PARAM = "token"


def _strip_token(url):
    """`url` with every `token=` query field removed and nothing else changed; the `?` goes with the
    last field. Not a URL (whitespace in it, or no query) comes back unchanged."""
    if "?" not in url or any(c.isspace() for c in url):
        return url
    head, _, rest = url.partition("?")
    query, hashmark, fragment = rest.partition("#")
    fields = query.split("&")
    kept = [f for f in fields if f.partition("=")[0] != TOKEN_PARAM]
    if len(kept) == len(fields):
        return url
    return head + ("?" + "&".join(kept) if kept else "") + hashmark + fragment


def scrub_tokens(data):
    """A copy of an Aleph response with the signed `token` parameter removed from every string that is a
    URL carrying one (Aleph's download links, `links.file` / `pdf` / `csv`, at any depth, including under
    `properties.document[]`). The link stays, so a reader sees which file Aleph offered; the file is fetched
    again under the key when a job needs it. Every other value, prose
    included, is returned as Aleph sent it, and entities in a restricted collection stay (D2). Pure."""
    if isinstance(data, dict):
        return {k: scrub_tokens(v) for k, v in data.items()}
    if isinstance(data, list):
        return [scrub_tokens(v) for v in data]
    if isinstance(data, str):
        return _strip_token(data)
    return data


def build_url(host, path, params=None):
    url = host.rstrip("/") + "/api/2/" + path.lstrip("/")
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    return url


def same_origin(url, origin):
    """True when `url` is https at the host and port of `origin`, itself https, and its authority is a
    plain host and optional port (``key_hosts.AUTHORITY``: no '@', backslash or other character two
    parsers could read apart). A port written out (``:443``) is not the same as none. Pure."""
    t, o = urllib.parse.urlsplit(url), urllib.parse.urlsplit(origin)
    if t.scheme != "https" or o.scheme != "https" or not AUTHORITY.fullmatch(t.netloc):
        return False
    try:
        return (t.hostname, t.port) == (o.hostname, o.port)
    except ValueError:
        return False


class _SameOriginRedirects(urllib.request.HTTPRedirectHandler):
    """urllib follows a 3xx by itself and copies every header, the key included, to the target. This
    handler follows a target only at the client's own origin, which ``route`` approved for the key;
    for any other it declines, urllib raises the 3xx as an HTTPError, and ``api`` returns it like any
    other status, so the key is never sent there."""

    def __init__(self, origin):
        super().__init__()
        self.origin = origin

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not same_origin(newurl, self.origin):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class AlephClient:
    """One run's transport: host, key, a call ceiling, and the count of calls made (every attempt,
    retries included, counts). `urlopen` and `sleep` are injectable so tests make no call."""

    def __init__(self, host, key, max_calls=MAX_CALLS, *, pace=PACE, urlopen=None, sleep=None):
        self.host = route(host.rstrip("/"), key, provider_hosts=PROVIDER_HOSTS, setting=HOST_ENV)
        self._key = key
        self.max_calls = max_calls
        self.calls = 0
        self.pace = pace
        self._urlopen = urlopen or self._pinned_open
        self._sleep = sleep or time.sleep
        self._ctx = ssl.create_default_context()

    def __repr__(self):
        return "AlephClient(host=%r, calls=%d/%d, key=%s)" % (
            self.host, self.calls, self.max_calls, "set" if self._key else "unset")

    def _pinned_open(self, req, timeout=None, context=None):
        """The default transport: urllib, with redirects held to this client's origin."""
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context or self._ctx),
                                             _SameOriginRedirects(self.host))
        return opener.open(req, timeout=timeout)

    @classmethod
    def from_env(cls, reader=None, **kw):
        key, host = env_key(reader)
        if not key:
            raise RuntimeError("%s is absent (names checked, never values)" % KEY_ENV)
        return cls(host, key, **kw)

    def api(self, path, params=None):
        """GET /api/2/<path>; returns (status, data). A non-200 comes back as (code, {"_error": ...})
        after up to two retries on a transient status; RuntimeError at the call ceiling."""
        if self.calls >= self.max_calls:
            raise RuntimeError("call ceiling %d reached" % self.max_calls)
        req = urllib.request.Request(build_url(self.host, path, params),
                                     headers={"User-Agent": UA, "Accept": "application/json",
                                              "Authorization": "ApiKey " + self._key})
        for attempt in range(3):
            try:
                self.calls += 1
                with self._urlopen(req, timeout=60, context=self._ctx) as r:
                    data = json.loads(r.read().decode("utf-8", "replace"))
                self._sleep(self.pace)
                return r.status, data
            except urllib.error.HTTPError as e:
                body = e.read()[:200]
                if e.code in TRANSIENT and attempt < 2:
                    self._sleep(8 * (attempt + 1))
                    continue
                return e.code, {"_error": "HTTP %d %s" % (e.code, body.decode("utf-8", "replace"))}
            except Exception as e:
                if attempt < 2:
                    self._sleep(5)
                    continue
                return 0, {"_error": type(e).__name__}
        return 0, {"_error": "retries exhausted"}
