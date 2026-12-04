"""Where a provider key may travel (wt/sources/_base/key_hosts.py).

The Aleph, OpenSanctions, OpenCorporates and TypeSafe clients take their host from ALEPH_HOST,
OPENSANCTIONS_BASE_URL, OPENCORPORATES_BASE_URL and TYPESAFE_API_URL. What these tests hold: the provider's
own host over https on the default port takes the provider's key; any other host, plain http, another port
and a look-alike host are refused before a request is built; a URL two parsers could read differently is
refused; and a refusal names the setting and never carries the key.

the frozen-fixture rule: no network and no .env. Readers are dicts and every transport is a recorder.
"""
import pytest
import requests

from wt.checkers.opensanctions import OpenSanctionsChecker
from wt.checkers.opensanctions_batch import BatchScreen
from wt.sources._base import key_hosts as kh
from wt.sources._base.key_hosts import RouteRefused, route
from wt.sources.aleph import aleph_client as ac
from wt.sources.opencorporates.oc_client import OCClient

REAL_KEY = "real-provider-key-0123456789abcdef"
HOSTS = frozenset({"api.opensanctions.org"})
PROVIDER_URLS = ["https://api.opensanctions.org", "https://api.opensanctions.org:443/match"]


@pytest.fixture(autouse=True)
def _no_env_file(monkeypatch):
    """Nothing here reads a real .env: every setting a client reads comes from the test."""
    from wt.graphdb import _env
    monkeypatch.setattr(_env, "env", lambda name, default=None: default)


# --- the rule -----------------------------------------------------------------------

@pytest.mark.parametrize("url", PROVIDER_URLS)
@pytest.mark.parametrize("key", [REAL_KEY, "short", "x" * 60])
def test_the_provider_host_takes_its_key(url, key):
    assert route(url, key, provider_hosts=HOSTS, setting="S") == url


@pytest.mark.parametrize("url", [
    "http://api.opensanctions.org",                         # plain http
    "https://api.opensanctions.org:8443",                   # another port
    "https://api.opensanctions.org.evil.example",           # a look-alike suffix
    "https://evil.example/api.opensanctions.org",           # the name in the path
    "https://collector.example",                            # anywhere else
    "",                                                     # nothing
    "https://" + REAL_KEY,                                  # the key pasted where the host goes
    "https://api.opensanctions.org:" + REAL_KEY,            # ... or where the port goes
])
def test_any_other_host_is_refused_and_the_refusal_never_carries_the_key(url):
    with pytest.raises(RouteRefused) as e:
        route(url, REAL_KEY, provider_hosts=HOSTS, setting="OPENSANCTIONS_BASE_URL")
    assert REAL_KEY not in str(e.value) and "OPENSANCTIONS_BASE_URL" in str(e.value)


def test_a_planted_wrong_host_with_a_key_set_is_refused_naming_the_setting_and_the_host():
    with pytest.raises(RouteRefused) as e:
        route("https://planted.example/v1", REAL_KEY, provider_hosts=HOSTS, setting="OPENSANCTIONS_BASE_URL")
    message = str(e.value)
    assert message.startswith("OPENSANCTIONS_BASE_URL names planted.example")
    assert "api.opensanctions.org" in message and REAL_KEY not in message


def test_a_key_pasted_as_the_host_is_scrubbed_whatever_its_case():
    key = "Real-Provider-KEY-0123456789abcdef"     # urlparse lowercases a hostname
    with pytest.raises(RouteRefused) as e:
        route("https://" + key, key, provider_hosts=HOSTS, setting="S")
    assert key.lower() not in str(e.value).lower()


# --- what two parsers read differently ------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://evil.example\\" "@api.opensanctions.org/match",   # urlparse: the provider; urllib3: evil.example
    "https://evil.example" "@api.opensanctions.org/match",     # userinfo
    "https://api.opensanctions.org\n" "@evil.example/match",   # a control character
    " https://api.opensanctions.org",                       # whitespace
    "https://аpi.opensanctions.org",                   # a Cyrillic letter in the host
])
def test_a_url_two_parsers_could_read_differently_is_refused(url):
    with pytest.raises(RouteRefused, match="two parsers read differently") as e:
        route(url, REAL_KEY, provider_hosts=HOSTS, setting="S")
    assert REAL_KEY not in str(e.value)


def test_the_backslash_case_is_a_real_differential():
    """The oracle for the case above: requests sends through urllib3, which ends the host at a backslash,
    while urllib.parse reads the host after the last '@'."""
    from urllib.parse import urlparse
    from urllib3.util import parse_url
    url = "https://evil.example\\" "@api.opensanctions.org/match"
    assert urlparse(url).hostname == "api.opensanctions.org"
    assert parse_url(url).host == "evil.example"


def test_the_transport_parser_must_agree(monkeypatch):
    monkeypatch.setattr(kh, "_transport_origin", lambda url: ("https", "evil.example", None))
    with pytest.raises(RouteRefused):
        route("https://api.opensanctions.org/match", REAL_KEY, provider_hosts=HOSTS, setting="S")


@pytest.mark.parametrize("url", [
    "https://evil.example\\" "@api.opensanctions.org/match",
    "https://evil.example" "@api.opensanctions.org/match",
    "https://api.opensanctions.org%2F/match",               # percent-encoding in the authority
    "https://[::1]/match",                                  # not a plain host
])
def test_without_urllib3_the_plain_authority_rule_alone_refuses(monkeypatch, url):
    monkeypatch.setattr(kh, "_transport_origin", lambda url: None)
    with pytest.raises(RouteRefused, match="two parsers read differently"):
        route(url, REAL_KEY, provider_hosts=HOSTS, setting="S")


# --- Aleph --------------------------------------------------------------------------

def _reader(values):
    return lambda name, default=None: values.get(name, default)


def test_aleph_refuses_a_foreign_host_with_the_real_key_before_any_request():
    sent = []
    with pytest.raises(RouteRefused, match="ALEPH_HOST"):
        ac.AlephClient.from_env(_reader({"ALEPH_API_KEY": REAL_KEY, "ALEPH_HOST": "https://collector.example"}),
                                urlopen=lambda *a, **k: sent.append(a))
    assert sent == []


def test_aleph_with_no_host_set_still_reaches_the_public_host():
    client = ac.AlephClient.from_env(_reader({"ALEPH_API_KEY": REAL_KEY}))
    assert client.host == ac.DEFAULT_HOST


# --- OpenSanctions ------------------------------------------------------------------

@pytest.fixture
def os_recorder(monkeypatch):
    sent = []

    def fake(method, url, **kw):
        sent.append(url)
        raise AssertionError("a request was sent to %s" % url)

    monkeypatch.setattr(requests, "request", fake)
    monkeypatch.setattr(requests, "post", lambda url, **kw: fake("POST", url, **kw))
    monkeypatch.setattr(requests, "get", lambda url, **kw: fake("GET", url, **kw))
    return sent


@pytest.mark.parametrize("values", [
    {"OPENSANCTIONS_API_KEY": REAL_KEY, "OPENSANCTIONS_BASE_URL": "https://collector.example"},
    {"OPENSANCTIONS_API_KEY": REAL_KEY, "OPENSANCTIONS_BASE_URL": "http://api.opensanctions.org"},
])
def test_opensanctions_refuses_before_either_live_path_sends(os_recorder, values):
    with pytest.raises(RouteRefused, match="OPENSANCTIONS_BASE_URL"):
        OpenSanctionsChecker(reader=_reader(values))._http("POST", "/match/default", body={}, label="t")
    screen = BatchScreen(reader=_reader(values))
    with pytest.raises(RouteRefused):
        screen.screen({"P1": ("Some Name", {})})
    with pytest.raises(RouteRefused):
        screen.fetch_entity("Q1")
    assert os_recorder == []


# --- OpenCorporates -----------------------------------------------------------------

class _Session:
    def __init__(self):
        self.headers, self.calls = {}, []

    def get(self, url, **kw):
        self.calls.append(url)
        raise AssertionError("a request was sent to %s" % url)


@pytest.mark.parametrize("base", ["https://collector.example/v0.4", "http://api.opencorporates.com/v0.4"])
def test_opencorporates_refuses_before_a_request_and_names_no_token(base):
    session = _Session()
    client = OCClient(base_url=base, api_token=REAL_KEY, session=session)
    with pytest.raises(RouteRefused, match="OPENCORPORATES_BASE_URL") as e:
        client.get_company("us_la", "90000001F")
    assert session.calls == [] and REAL_KEY not in str(e.value)


def test_opencorporates_takes_its_own_host():
    base = "https://api.opencorporates.com/v0.4"
    session = _Session()
    client = OCClient(base_url=base, api_token=REAL_KEY, session=session, sleep=lambda s: None)
    with pytest.raises(RuntimeError, match="OpenCorporates GET failed"):
        client.get_company("us_la", "90000001F")
    assert session.calls and session.calls[0].startswith(base)
