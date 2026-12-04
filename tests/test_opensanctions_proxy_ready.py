"""Pins for the OpenSanctions clients behind a credential-swapping proxy.

A second investigator's machine reaches the grant key through a proxy: his client points
OPENSANCTIONS_BASE_URL at it and sends his personal token where the key goes, and the proxy
swaps the credential in that one place. Two things make that work, and these tests hold both:
the base URL comes from the environment (the public host when unset), and the key rides in
the `Authorization: ApiKey` header only, never as an `api_key` query parameter (the clients
sent it both ways until this job).

the frozen-fixture rule: no network, no .env. The reader is an injected dict and `requests` is replaced by a
recorder, so nothing leaves the process and no real key is read.
"""
import pytest
import requests

from wt.checkers.opensanctions import (DEFAULT_BASE, OpenSanctionsChecker,
                                       base_url)
from wt.checkers.opensanctions_batch import BatchScreen

# A configured base must be the provider's own host (wt.sources._base.key_hosts.route); the port spelled
# out still names it.
TOKEN = "provider-key-" + "p" * 43
REAL_KEY = "real-provider-key-0123456789abcdef"
PROXY = "https://api.opensanctions.org:443/"


class _Resp:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


@pytest.fixture
def recorder(monkeypatch):
    sent = []

    def fake(method, url, **kw):
        sent.append({"method": method, "url": url, **kw})
        if "/match/" in url:
            return _Resp({"responses": {}})
        return _Resp({"id": "x", "properties": {}})

    monkeypatch.setattr(requests, "request", fake)
    monkeypatch.setattr(requests, "post", lambda url, **kw: fake("POST", url, **kw))
    monkeypatch.setattr(requests, "get", lambda url, **kw: fake("GET", url, **kw))
    return sent


def _reader(values):
    return lambda name, default=None: values.get(name, default)


def _assert_header_only(call, key=TOKEN):
    assert call["headers"]["Authorization"] == "ApiKey " + key
    params = call.get("params") or {}
    assert "api_key" not in params
    assert key not in call["url"]
    assert all(key not in str(v) for v in params.values())


def test_base_url_defaults_to_the_public_host_and_honours_the_env_name():
    assert base_url(_reader({})) == DEFAULT_BASE
    assert base_url(_reader({"OPENSANCTIONS_BASE_URL": PROXY})) == PROXY.rstrip("/")


def test_checker_sends_the_key_in_the_header_only_to_the_configured_base(recorder):
    reader = _reader({"OPENSANCTIONS_API_KEY": TOKEN, "OPENSANCTIONS_BASE_URL": PROXY})
    chk = OpenSanctionsChecker(reader=reader)
    chk._http("POST", "/match/default", params={"limit": 5}, body={"queries": {}}, label="t")
    chk._http("GET", "/entities/Q1", params={"nested": "true"}, label="t")
    assert [c["url"] for c in recorder] == [PROXY.rstrip("/") + "/match/default",
                                            PROXY.rstrip("/") + "/entities/Q1"]
    for call in recorder:
        _assert_header_only(call)
    assert recorder[0]["params"] == {"limit": 5}


def test_batch_screen_sends_the_key_in_the_header_only_to_the_configured_base(recorder):
    reader = _reader({"OPENSANCTIONS_API_KEY": TOKEN, "OPENSANCTIONS_BASE_URL": PROXY})
    screen = BatchScreen(reader=reader)
    screen.screen({"P1": ("Some Name", {"country": "us"})})
    screen.fetch_entity("Q1")
    assert [c["method"] for c in recorder] == ["POST", "GET"]
    assert recorder[0]["url"] == PROXY.rstrip("/") + "/match/default"
    assert recorder[1]["url"] == PROXY.rstrip("/") + "/entities/Q1"
    for call in recorder:
        _assert_header_only(call)
    assert screen.calls_used == 2


def test_batch_screen_with_no_base_set_still_reaches_the_public_host(recorder):
    screen = BatchScreen(reader=_reader({"OPENSANCTIONS_API_KEY": REAL_KEY}))
    screen.screen({"P1": ("Some Name", {})})
    assert recorder[0]["url"] == DEFAULT_BASE + "/match/default"
    _assert_header_only(recorder[0], key=REAL_KEY)
