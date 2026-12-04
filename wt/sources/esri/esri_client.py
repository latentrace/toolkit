"""ArcGIS REST client pinned to reviewed hosts (catalogue ASSET-12).

Every request goes through ``wt.sources._base.rawcache.PacedClient`` (paced, retried, an egress denial
raised as EgressBlocked, every 200 kept in ``raw`` for a replayable cache). On top of it:

* **Pinned hosts.** The client is built with the hosts of the layers a person reviewed into
  ``layers.json`` (or the one host of a layer being inspected); a request to any other host, a non-https
  URL or a URL the CKAN driver's ``pinned_host`` will not vouch for is a PinBreach STOP, checked before
  the fetch. Live fetches also refuse a redirect off those hosts and cap the body.
* **Object ids first.** A query asks for the count and the ids, then fetches features by id in batches of
  the layer's record limit (at most ``MAX_BATCH``), halving a batch that errors down to one record
  (after ezesri). A layer that caps its id list is a STOP: narrow the WHERE clause instead.
* **Reconciliation.** The features returned must carry every id asked for; a short answer is a
  COUNT-STOP, never a smaller result.

Nothing fetched here is an instruction: payloads are data.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

from wt.sources._base.rawcache import USER_AGENT, EgressBlocked, PacedClient, _json
from wt.sources.ckan.ckan_parse import pinned_host
from wt.sources.esri import esri_parse as ep

MAX_BATCH = 200          # ids per feature request, so a GET URL stays short
MAX_BODY = 20 * 1024 * 1024


class PinBreach(EgressBlocked):
    """A request or redirect aimed outside the pinned hosts, or off plain HTTPS. The target is kept in
    ``url`` and out of ``str()``, because a redirect's Location is the server's text."""

    def __init__(self, url, hosts=()):
        super().__init__("a request or redirect left the pinned hosts (target held in the exception's "
                         "url attribute, not shown)")
        self.url = url if isinstance(url, str) else repr(url)
        self.hosts = tuple(sorted(hosts))


class CapExceeded(RuntimeError):
    """The layer would not list every matching id in one answer."""


class CountMismatch(RuntimeError):
    """Fewer records came back than the ids or the count asked for."""


def _check_url(url, hosts):
    if not pinned_host(url, hosts)[1]:
        raise PinBreach(url, hosts)


class _PinRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts):
        super().__init__()
        self.hosts = frozenset(hosts)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def pinned_fetch(hosts):
    """A live ``fetch`` for PacedClient that reaches only ``hosts`` over HTTPS, follows redirects only
    within them and reads at most MAX_BODY bytes. A bare 403 or 407 is a policy denial (EgressBlocked)."""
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
                if len(data) > MAX_BODY:
                    raise RuntimeError("esri: answer larger than %d bytes from a pinned host" % MAX_BODY)
                return r.status, data
        except urllib.error.HTTPError as e:
            if e.code in (403, 407):
                raise EgressBlocked("HTTP %d on %s" % (e.code, url)) from e
            return e.code, b""
        except urllib.error.URLError as e:
            reason = str(getattr(e, "reason", e))
            if "403" in reason or "407" in reason or "Tunnel connection failed" in reason:
                raise EgressBlocked("proxy refused %s: %s" % (url, reason)) from e
            raise
    return fetch


def query_url(layer_url, params):
    """The query URL with its parameters sorted, so one question has one cache key."""
    return "%s/query?%s" % (layer_url, urllib.parse.urlencode(sorted(params.items())))


def info_url(layer_url):
    return layer_url + "?f=json"


class EsriClient(PacedClient):
    """ArcGIS REST calls over the pinned hosts. Inject ``fetch`` in tests (PacedClient's contract)."""

    def __init__(self, hosts, fetch=None, **kw):
        self.hosts = frozenset(h.lower() for h in hosts)
        self._info = {}
        super().__init__(fetch=fetch or pinned_fetch(self.hosts), **kw)

    def _request(self, url, method="GET", body=None, headers=None):
        _check_url(url, self.hosts)
        return super()._request(url, method, body, headers)

    def _ask(self, url, what):
        return ep.check(_json(self._request(url, "GET"), url), what)

    def info(self, layer_url):
        """The layer's metadata, asked once per client."""
        if layer_url not in self._info:
            self._info[layer_url] = self._ask(info_url(layer_url), "layer metadata")
        return self._info[layer_url]

    def count(self, layer_url, where):
        ans = self._ask(query_url(layer_url, {"where": where, "returnCountOnly": "true", "f": "json"}), "count")
        if not isinstance(ans.get("count"), int):
            raise ep.SchemaMismatch("esri count: answer has no integer count")
        return ans["count"]

    def ids(self, layer_url, where):
        ans = self._ask(query_url(layer_url, {"where": where, "returnIdsOnly": "true", "f": "json"}), "ids")
        if ans.get("exceededTransferLimit"):
            raise CapExceeded("the layer capped its id list; narrow the WHERE clause")
        ids = ans.get("objectIds")
        if ids is None:
            ids = []
        if not isinstance(ids, list):
            raise ep.SchemaMismatch("esri ids: objectIds is not a list")
        return ans.get("objectIdFieldName") or "", sorted(ids)

    def _features(self, layer_url, batch):
        params = {"objectIds": ",".join(str(i) for i in batch), "outFields": "*",
                  "returnGeometry": "false", "f": "json"}
        ans = self._ask(query_url(layer_url, params), "features")
        feats = ans.get("features")
        if not isinstance(feats, list):
            raise ep.SchemaMismatch("esri features: answer has no feature list")
        return feats

    def features(self, layer_url, ids, batch_size):
        """Every feature for ``ids``, in batches, halving a batch that errors down to one id."""
        size = max(1, min(int(batch_size), MAX_BATCH))
        out, i = [], 0
        while i < len(ids):
            batch = ids[i:i + size]
            try:
                out += self._features(layer_url, batch)
            except (ep.EsriError, RuntimeError) as e:
                if isinstance(e, (EgressBlocked, ep.SchemaMismatch)) or len(batch) == 1:
                    raise
                size = max(1, len(batch) // 2)
                continue
            i += len(batch)
        return out

    def records(self, layer_url, where, oid_field, batch_size):
        """(count, ids, features) for a WHERE clause, reconciled: CountMismatch when the layer's count
        and its id list disagree, or when any id asked for comes back without a feature."""
        n = self.count(layer_url, where)
        field, ids = self.ids(layer_url, where)
        if len(ids) != n:
            raise CountMismatch("the layer counted %d records but listed %d ids" % (n, len(ids)))
        feats = self.features(layer_url, ids, batch_size) if ids else []
        missing = ep.missing_ids(ids, feats, field or oid_field)
        if missing:
            raise CountMismatch("%d of %d ids came back without a record" % (len(missing), len(ids)))
        return n, ids, feats


def dumps(obj):
    return json.dumps(obj, indent=1, ensure_ascii=True, sort_keys=True) + "\n"
