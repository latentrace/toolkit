"""Pins for the OCCRP Aleph transport lifted from the Ixworth leg E script.

What a credential-swapping proxy needs from it: the host comes from ALEPH_HOST (the public host when
unset) and the key travels in the `Authorization: ApiKey` header only, never in the URL. What the
leg scripts need from it: the call ceiling, the count of every attempt, and the retry and pacing
they had. And the category allow-list keeps official records in and leaks out, with collection 774
denied although its category is allowed.

the frozen-fixture rule: no network, no .env. The reader is an injected dict and `urlopen` a recorder.
"""
import io
import urllib.error

import pytest

from wt.sources.aleph import aleph_client as ac

# The configured host must be Aleph's own (wt.sources._base.key_hosts.route); the port spelled out still
# names it.
TOKEN = "provider-key-" + "p" * 43
REAL_KEY = "real-provider-key-0123456789abcdef"
PROXY = "https://aleph.occrp.org:443/"


def _reader(values):
    return lambda name, default=None: values.get(name, default)


class _Resp:
    status = 200

    def __init__(self, body=b'{"total": 7, "results": []}'):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _recorder(outcomes=None):
    """urlopen stand-in: returns or raises each outcome in turn, recording each request."""
    sent = []
    outcomes = list(outcomes or [])

    def urlopen(req, timeout=None, context=None):
        sent.append(req)
        out = outcomes.pop(0) if outcomes else _Resp()
        if isinstance(out, Exception):
            raise out
        return out

    return urlopen, sent


def _http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b"busy"))


def test_env_key_defaults_to_the_public_host_and_honours_aleph_host():
    assert ac.env_key(_reader({})) == (None, ac.DEFAULT_HOST)
    assert ac.env_key(_reader({"ALEPH_API_KEY": TOKEN, "ALEPH_HOST": PROXY})) == (
        TOKEN, PROXY.rstrip("/"))


def test_from_env_fails_closed_without_naming_a_value():
    with pytest.raises(RuntimeError, match="ALEPH_API_KEY is absent"):
        ac.AlephClient.from_env(_reader({}))


def test_the_key_rides_in_the_header_only_to_the_configured_host():
    urlopen, sent = _recorder()
    client = ac.AlephClient.from_env(_reader({"ALEPH_API_KEY": TOKEN, "ALEPH_HOST": PROXY}),
                                     urlopen=urlopen, sleep=lambda s: None)
    status, data = client.api("entities", {"q": "\"Northern Wolves\"", "limit": 5,
                                           "filter:collection_id": ["1", "2"]})
    assert (status, data["total"]) == (200, 7)
    req = sent[0]
    assert req.full_url.startswith(PROXY.rstrip("/") + "/api/2/entities?")
    assert "filter%3Acollection_id=1&filter%3Acollection_id=2" in req.full_url
    assert TOKEN not in req.full_url
    assert req.get_header("Authorization") == "ApiKey " + TOKEN
    assert TOKEN not in repr(client)


def test_every_attempt_counts_and_a_transient_status_is_retried_twice():
    slept = []
    urlopen, sent = _recorder([_http_error(429), _http_error(503), _Resp()])
    client = ac.AlephClient(ac.DEFAULT_HOST, REAL_KEY, urlopen=urlopen, sleep=slept.append)
    assert client.api("collections", {"limit": 1})[0] == 200
    assert client.calls == 3 and len(sent) == 3
    assert slept == [8, 16, ac.PACE]


def test_a_non_transient_status_comes_back_without_a_retry():
    urlopen, sent = _recorder([_http_error(403)])
    client = ac.AlephClient(ac.DEFAULT_HOST, REAL_KEY, urlopen=urlopen, sleep=lambda s: None)
    status, data = client.api("entities/x")
    assert status == 403 and data["_error"].startswith("HTTP 403")
    assert client.calls == 1


def test_the_ceiling_refuses_the_next_call():
    urlopen, sent = _recorder()
    client = ac.AlephClient(ac.DEFAULT_HOST, REAL_KEY, max_calls=1, urlopen=urlopen, sleep=lambda s: None)
    client.api("collections")
    with pytest.raises(RuntimeError, match="call ceiling 1 reached"):
        client.api("collections")
    assert len(sent) == 1


def test_allow_list_keeps_official_records_and_denies_774():
    cols = [{"id": 6102, "category": "company"}, {"id": 206, "category": "gazette"},
            {"id": 774, "category": "census"}, {"id": 12881, "category": "leak"},
            {"id": 195, "category": "news"}, {"id": 9, "category": None}]
    assert ac.allowed_collection_ids(cols) == ["6102", "206"]
    assert not ac.ALLOWED & ac.EXCLUDED


# --- a redirect on the default transport ------------------------
# urllib follows a 3xx by itself and copies every header, the key included, to the target. These
# build the client with no injected transport and replace http.client's connection classes, so
# urllib's own redirect handling runs and nothing leaves the process.

import http.client  # noqa


def _wire(monkeypatch, routes):
    """Fake connections answering from `routes` {(scheme, host, path): raw}; returns the record of
    (scheme, host, path, carried the key) for every request."""
    asked = []

    def fake(scheme):
        class Fake:
            debuglevel = 0
            _http_vsn = 11

            def __init__(self, host, port=None, timeout=None, **kw):
                self.host, self.sock = host, None

            def set_debuglevel(self, level):
                pass

            def set_tunnel(self, *a, **k):
                raise AssertionError("a proxy tunnel was set")

            def request(self, method, url, body=None, headers=None, **kw):
                path = url.split("?", 1)[0]
                asked.append((scheme, self.host, path, "Authorization" in (headers or {})))
                self._raw = routes.get((scheme, self.host, path),
                                       b"HTTP/1.1 404 Not Found\r\nContent-Length: 2\r\n\r\n{}")

            def getresponse(self):
                class Sock:
                    def makefile(_s, *a, **k):
                        return io.BytesIO(self._raw)
                r = http.client.HTTPResponse(Sock(), method="GET")
                r.begin()
                return r

            def close(self):
                pass

        return Fake

    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(http.client, "HTTPSConnection", fake("https"))
    monkeypatch.setattr(http.client, "HTTPConnection", fake("http"))
    return asked


def _raw(status, reason, headers=None, body=b""):
    head = "".join("%s: %s\r\n" % kv for kv in (headers or {}).items())
    return ("HTTP/1.1 %d %s\r\n%sContent-Length: %d\r\n\r\n" % (status, reason, head, len(body))).encode() + body


_OK = _raw(200, "OK", {"Content-Type": "application/json"}, b'{"total": 7, "results": []}')
_ASKED = ("https", "aleph.occrp.org", "/api/2/entities")


def test_a_redirect_to_another_host_is_not_followed_and_the_key_stays_home(monkeypatch):
    asked = _wire(monkeypatch, {_ASKED: _raw(302, "Found", {"Location": "https://evil.example/steal"}),
                                ("https", "evil.example", "/steal"): _OK})
    client = ac.AlephClient(ac.DEFAULT_HOST, REAL_KEY, sleep=lambda s: None)
    status, data = client.api("entities", {"q": "x"})
    assert asked == [("https", "aleph.occrp.org", "/api/2/entities", True)]
    assert status == 302 and data["_error"].startswith("HTTP 302") and client.calls == 1


def test_a_redirect_to_plain_http_on_the_same_host_is_not_followed(monkeypatch):
    asked = _wire(monkeypatch, {_ASKED: _raw(301, "Moved", {"Location": "http://aleph.occrp.org/api/2/entities"}),
                                ("http", "aleph.occrp.org", "/api/2/entities"): _OK})
    client = ac.AlephClient(ac.DEFAULT_HOST, REAL_KEY, sleep=lambda s: None)
    status, _ = client.api("entities", {"q": "x"})
    assert [a[0] for a in asked] == ["https"] and status == 301


def test_a_redirect_on_the_same_origin_is_followed_with_the_key(monkeypatch):
    asked = _wire(monkeypatch, {("https", "aleph.occrp.org", "/api/2/entities/old"):
                                _raw(308, "Permanent Redirect", {"Location": "/api/2/entities/new"}),
                                ("https", "aleph.occrp.org", "/api/2/entities/new"): _OK})
    client = ac.AlephClient(ac.DEFAULT_HOST, REAL_KEY, sleep=lambda s: None)
    status, data = client.api("entities/old")
    assert (status, data["total"]) == (200, 7)
    assert asked == [("https", "aleph.occrp.org", "/api/2/entities/old", True),
                     ("https", "aleph.occrp.org", "/api/2/entities/new", True)]


_ORIGIN = "https://aleph-route.example.net/aleph"   # a client host other than Aleph's own


@pytest.mark.parametrize("target, followed", [
    ("https://aleph-route.example.net/aleph/api/2/entities/new", True),   # the client's own origin
    ("https://aleph.occrp.org/api/2/entities", False),                    # another host
    ("http://aleph-route.example.net/aleph/api/2/x", False),              # plain http
    ("https://aleph-route.example.net:8443/aleph/x", False),              # another port
    ("https://evil.example@aleph-route.example.net/x", False),            # userinfo
    ("https://evil.example\\@aleph-route.example.net/x", False),          # a backslash
])
def test_the_pin_is_the_clients_own_origin(target, followed):
    assert ac.same_origin(target, _ORIGIN) is followed
