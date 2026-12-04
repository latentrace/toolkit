"""CKAN Action API transport, pinned to a short list of portals. Catalogue row NET-28.

CKAN is the open-source platform behind many national and regional open-data portals. Its Action
API (docs.ckan.org/en/latest/api/) answers one question well for an investigation: does this
jurisdiction publish a record class as open data, and where does the bulk file sit. It holds
metadata and links; the data is in the linked files. Operator guide: docs/sources/CKAN_README.md.

This client replaces the Ondata CKAN MCP server, which the assessment
declined to register. The differences are the point:

* The portal is a key into PORTALS, never a URL. A portal is added by a code change in a PR; a
  run cannot be pointed at a host nobody reviewed (the Ondata server's `server_url` argument was
  the root of most of its SSRF advisories).
* Three read-only GET actions, nothing else. No DataStore SQL, no write action, no resource
  download in this version.
* HTTPS only, and a redirect that leaves the portal's hosts is a PinBreach STOP, never followed.
* The response body is capped, so a hostile portal cannot hand the run an endless payload.

Keyless. Pacing: one request a second. A portal's answer is data; the
parser flags injection-shaped text and the driver never prints a portal's free text.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from wt.sources._base.rawcache import EgressBlocked, PacedClient, SchemaMismatch, USER_AGENT
from wt.sources.ckan import ckan_parse as cp

ACTIONS = ("status_show", "package_search", "package_show")
MAX_BODY = 32 * 1024 * 1024
ROWS_MAX = 100          # CKAN's own ceiling for package_search rows
MAX_PAGES = 5

# Each entry: where the API sits (``base``) and the public site (``site``), the hosts a request or a redirect may reach, the catalogue row
# the portal serves, and a known-answer probe. ``probe`` is (action, identifier, needle): the
# dataset must exist and its title must contain the needle; ("status_show", None, None) only
# checks that the portal still answers as CKAN. ``read`` says how the entry was established.
PORTALS = {
    "data.gov.ua": {
        "label": "Unified State Open Data Portal of Ukraine",
        "base": "https://data.gov.ua/api/3/action",
        "site": "https://data.gov.ua",
        "hosts": ("data.gov.ua",),
        "row": "XBRD-57",
        "probe": ("package_show", "a1799820-195b-4982-8141-6e84f58103e7",
                  "Єдиний державний реєстр юридичних осіб"),
        "read": "the portal's API page and the EDR dataset page, read 2026-10-21",
    },
    "opendata.swiss": {
        "label": "opendata.swiss (Swiss federal open data)",
        "base": "https://ckan.opendata.swiss/api/3/action",
        "site": "https://opendata.swiss",
        "hosts": ("ckan.opendata.swiss", "opendata.swiss"),
        "row": "XBRD-08",
        "probe": ("package_show", "zefix-zentraler-firmenindex", "Zefix"),
        "read": "the official handbook's API page and the Zefix dataset page, read 2026-10-21",
    },
}


class UnknownPortal(KeyError):
    """The portal key is not in PORTALS."""


class PinBreach(EgressBlocked):
    """A request or redirect aimed outside the portal's pinned hosts, or off plain HTTPS. A STOP: the
    driver exits 3 and does not retry or route around it. The target is portal-controlled when it is
    a redirect's Location, so it is held in ``url`` for a data file and kept out of ``str()``, which
    reaches the console."""

    def __init__(self, url, hosts=()):
        super().__init__("a request or redirect left the pinned hosts (target held in the exception's "
                         "url attribute, not shown)")
        self.url = url if isinstance(url, str) else repr(url)
        self.hosts = tuple(sorted(hosts))


def portal_config(portal):
    if portal not in PORTALS:
        raise UnknownPortal("%r is not a pinned portal; known: %s" % (portal, ", ".join(sorted(PORTALS))))
    return PORTALS[portal]


def _check_url(url, hosts):
    """PinBreach unless ``url`` is https on a pinned host with no userinfo, backslash, whitespace,
    control character or non-default port (``ckan_parse.pinned_host``): the host we check must be
    the host the fetch connects to, whichever parser reads the string."""
    if not cp.pinned_host(url, hosts)[1]:
        raise PinBreach(url, hosts)


class _PinRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts):
        super().__init__()
        self.hosts = frozenset(hosts)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def pinned_fetch(hosts):
    """A ``fetch(url, timeout, method, body, headers) -> (status, bytes)`` for PacedClient that
    reaches only ``hosts`` over HTTPS and follows redirects only within them. A 4xx answer whose
    body is a CKAN error object raises CkanError (the portal's own words); a bare 403 or 407 is a
    proxy or policy denial and raises EgressBlocked, as in the base transport."""
    hosts = frozenset(h.lower() for h in hosts)
    opener = urllib.request.build_opener(_PinRedirects(hosts))

    def fetch(url, timeout, method="GET", body=None, headers=None):
        _check_url(url, hosts)
        hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        hdrs.update(headers or {})
        req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
        try:
            with opener.open(req, timeout=timeout) as r:
                data = r.read(MAX_BODY + 1)
                status = r.status
        except urllib.error.HTTPError as e:
            raw = e.read(1024 * 1024)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                payload = None
            if cp.looks_like_ckan_error(payload):
                raise cp.CkanError.from_payload(payload, e.code) from e
            if e.code in (403, 407):
                raise EgressBlocked("HTTP %d on %s" % (e.code, url)) from e
            return e.code, b""
        except urllib.error.URLError as e:
            reason = str(getattr(e, "reason", e))
            if "403" in reason or "407" in reason or "Tunnel connection failed" in reason:
                raise EgressBlocked("tunnel/policy block on %s (%s)" % (url, reason)) from e
            raise
        if len(data) > MAX_BODY:
            raise SchemaMismatch("response from %s is over the %d-byte cap" % (url, MAX_BODY))
        return status, data
    return fetch


class CkanClient(PacedClient):
    """Keyless, paced, bounded client for one pinned portal. Inject ``fetch`` in tests; the
    default is the pinned urllib fetch."""

    def __init__(self, portal, fetch=None, min_interval=1.0, timeout=60, tries=4,
                 sleep=time.sleep, clock=time.monotonic):
        self.portal = portal
        self.cfg = portal_config(portal)
        self.hosts = frozenset(h.lower() for h in self.cfg["hosts"])
        super().__init__(fetch=fetch or pinned_fetch(self.hosts), min_interval=min_interval,
                         timeout=timeout, tries=tries, sleep=sleep, clock=clock,
                         headers={"Accept": "application/json"})

    def url(self, action, **params):
        if action not in ACTIONS:
            raise ValueError("%r is not an allowed action; allowed: %s" % (action, ", ".join(ACTIONS)))
        url = "%s/%s" % (self.cfg["base"], action)
        _check_url(url, self.hosts)
        clean = {k: str(v) for k, v in params.items() if v not in (None, "")}
        return url + ("?" + urllib.parse.urlencode(sorted(clean.items())) if clean else "")

    def action(self, action, **params):
        return cp.unwrap(self.get_json(self.url(action, **params)))

    def status(self):
        return self.action("status_show")

    def package_show(self, ident):
        return self.action("package_show", id=ident)

    def package_search(self, q="", rows=ROWS_MAX, start=0, fq="", sort="name asc"):
        rows, start = int(rows), int(start)
        if not 1 <= rows <= ROWS_MAX or start < 0:
            raise ValueError("rows must be 1..%d and start >= 0" % ROWS_MAX)
        return self.action("package_search", q=q or "*:*", rows=rows, start=start, fq=fq, sort=sort)

    def all_pages(self, q="", fq="", rows=ROWS_MAX, max_pages=MAX_PAGES):
        """Page package_search until every dataset in ``count`` is seen, a page is empty, or
        max_pages. Returns the result dicts; the driver checks the count."""
        pages, seen = [], set()
        for n in range(max_pages):
            result = self.package_search(q, rows, n * rows, fq)
            cp.check_search(result)
            pages.append(result)
            got = [p.get("id") for p in result["results"] if isinstance(p, dict)]
            if not got:
                break
            seen.update(got)
            if len(seen) >= result["count"]:
                break
        return pages

    def probe(self):
        """The known-answer probe. Returns (hit, detail). A not-found answer is a MISS, not a
        crash: the point of the probe is to learn that the portal has moved. ``detail`` carries a
        verdict and a conforming id, never a portal title or message; keep the raw answer with
        --fetch-only to see what the portal said."""
        action, ident, needle = self.cfg["probe"]
        try:
            if action == "status_show":
                result = self.status()
                ok = isinstance(result, dict) and "ckan_version" in result
                return ok, ("answers as CKAN" if ok else "no ckan_version in the status answer")
            pkg = self.package_show(ident)
        except cp.CkanError as e:
            return False, str(e)
        if not isinstance(pkg, dict):
            raise SchemaMismatch("ckan: package_show result is not an object")
        title = " | ".join(t for t in (cp.text_of(pkg.get("title")), cp.text_of(pkg.get("display_name"))) if t)
        hit = needle in title and ident in (pkg.get("id"), pkg.get("name"))
        return hit, ("id=%s, title holds the expected text" % cp.safe_id(pkg.get("id")) if hit else
                     "id=%s, title or id differs from the known answer" % cp.safe_id(pkg.get("id")))
