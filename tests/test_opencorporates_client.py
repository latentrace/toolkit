"""Pins for the OpenCorporates API client (wiring, 2026-09-08).

the frozen-fixture rule: zero network, zero live canonical. Every call below runs against an
injected fake session with a fake clock/sleep, exactly as tests/test_sources_base.py
does for the shared transport.

The load-bearing pin is the SECRET one: OC carries its credential as a query
parameter, so a naive "{url}" exhaust template would put the token into a
RuntimeError message, a log line, and a traceback. Every failure path here is
asserted to name the PATH and never the token (the fec/np/gleif precedent).
"""
import pytest

from wt.sources.opencorporates.oc_client import NotWiredError, OCClient


# --------------------------------------------------------------------------- #
# Fakes (same shape as tests/test_sources_base.py).
# --------------------------------------------------------------------------- #
class FakeClock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeSleep:
    def __init__(self, clock):
        self.clock = clock
        self.calls = []

    def __call__(self, seconds):
        self.calls.append(seconds)
        self.clock.t += seconds


class FakeHTTPError(Exception):
    def __init__(self, status):
        super().__init__("http %d" % status)
        self.status = status


class FakeResponse:
    def __init__(self, status_code, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json body")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise FakeHTTPError(self.status_code)


class FakeSession:
    """Records (url, kwargs) per GET and replays a queued response list."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.headers = {}

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


# OpenCorporates' own API host: the client refuses any other host. FakeSession means nothing leaves
# the process.
BASE = "https://api.opencorporates.com/v0.4"
TOKEN = "tok_SECRET_do_not_leak"


def _client(responses):
    clock = FakeClock()
    sleep = FakeSleep(clock)
    session = FakeSession(responses)
    c = OCClient(base_url=BASE, api_token=TOKEN, session=session,
                 sleep=sleep, clock=clock)
    return c, session, sleep


# --------------------------------------------------------------------------- #
# Construction / config.
# --------------------------------------------------------------------------- #
def _fake_env(monkeypatch, mapping):
    """Patch the ONE env reader (wt.graphdb._env.env) rather than os.environ.

    env() reads repo-root .env FIRST and only then the process environment, so
    a monkeypatch.setenv here would be shadowed by the operator's real .env --
    and the assertion would silently run against a real credential. Patching
    the reader keeps these tests independent of what .env happens to hold
    (frozen fixtures, never live state)."""
    import wt.graphdb._env as _e
    monkeypatch.setattr(_e, "env", lambda key, default=None: mapping.get(key, default))


def test_reads_api_key_env_name_that_actually_exists(monkeypatch):
    """The scaffold read OPENCORPORATES_API_TOKEN; the keyboard .env carries
    OPENCORPORATES_API_KEY. Accept both, KEY first."""
    _fake_env(monkeypatch, {"OPENCORPORATES_API_KEY": "from_key_name",
                            "OPENCORPORATES_BASE_URL": BASE})
    c = OCClient(session=FakeSession([]))
    assert c.api_token == "from_key_name"


def test_falls_back_to_the_briefed_token_name(monkeypatch):
    _fake_env(monkeypatch, {"OPENCORPORATES_API_TOKEN": "from_token_name",
                            "OPENCORPORATES_BASE_URL": BASE})
    c = OCClient(session=FakeSession([]))
    assert c.api_token == "from_token_name"


def test_missing_base_url_is_a_named_config_error_not_notwired(monkeypatch):
    _fake_env(monkeypatch, {"OPENCORPORATES_API_KEY": "x"})
    c = OCClient(session=FakeSession([]))
    with pytest.raises(ValueError) as e:
        c.search_companies("Verity Corporation")
    assert "OPENCORPORATES_BASE_URL" in str(e.value)


def test_missing_token_is_a_named_config_error(monkeypatch):
    _fake_env(monkeypatch, {})
    c = OCClient(base_url=BASE, session=FakeSession([]))
    with pytest.raises(ValueError) as e:
        c.search_companies("Verity Corporation")
    assert "OPENCORPORATES_API_KEY" in str(e.value)


# --------------------------------------------------------------------------- #
# search_companies.
# --------------------------------------------------------------------------- #
SEARCH_PAYLOAD = {
    "results": {
        "companies": [
            {"company": {"name": "VERITY CORPORATION",
                         "company_number": "90000001F",
                         "jurisdiction_code": "us_la",
                         "current_status": "Active",
                         "incorporation_date": "1961-09-12",
                         "registered_address_in_full": "Pinegrove, LA",
                         "opencorporates_url":
                             "https://opencorporates.com/companies/us_la/90000001F"}},
        ],
        "page": 1, "per_page": 30, "total_count": 1,
    }
}


def test_search_companies_hits_the_search_path_with_jurisdiction_filter():
    c, session, _ = _client([FakeResponse(200, SEARCH_PAYLOAD)])
    out = c.search_companies("Verity Corporation", jurisdiction="us_la")
    url, kwargs = session.calls[0]
    assert url == BASE + "/companies/search"
    assert kwargs["params"]["q"] == "Verity Corporation"
    assert kwargs["params"]["jurisdiction_code"] == "us_la"
    assert len(out) == 1
    assert out[0]["company_number"] == "90000001F"


def test_search_companies_normalizes_to_flat_records():
    """The caller maps to resolver.Candidate; unwrap OC's {'company': {...}}."""
    c, _, _ = _client([FakeResponse(200, SEARCH_PAYLOAD)])
    rec = c.search_companies("Verity Corporation")[0]
    for key in ("name", "company_number", "jurisdiction_code", "current_status"):
        assert key in rec
    assert "company" not in rec


def test_search_companies_empty_is_an_empty_list_not_an_error():
    payload = {"results": {"companies": [], "total_count": 0}}
    c, _, _ = _client([FakeResponse(200, payload)])
    assert c.search_companies("No Such Company Anywhere") == []


# --------------------------------------------------------------------------- #
# get_company.
# --------------------------------------------------------------------------- #
COMPANY_PAYLOAD = {
    "results": {
        "company": {
            "name": "VERITY CORPORATION",
            "company_number": "90000001F",
            "jurisdiction_code": "us_la",
            "current_status": "Active",
            "incorporation_date": "1961-09-12",
            "registered_address_in_full": "Pinegrove, LA",
            "officers": [
                {"officer": {"id": 1, "name": "JED L STANFIELD",
                             "position": "agent", "start_date": "2026-02-15",
                             "end_date": None}},
            ],
        }
    }
}


def test_get_company_path_is_jurisdiction_then_number():
    c, session, _ = _client([FakeResponse(200, COMPANY_PAYLOAD)])
    rec = c.get_company("us_la", "90000001F")
    url, _ = session.calls[0]
    assert url == BASE + "/companies/us_la/90000001F"
    assert rec["name"] == "VERITY CORPORATION"


def test_get_company_flattens_the_officer_list():
    c, _, _ = _client([FakeResponse(200, COMPANY_PAYLOAD)])
    rec = c.get_company("us_la", "90000001F")
    assert [o["name"] for o in rec["officers"]] == ["JED L STANFIELD"]
    assert rec["officers"][0]["position"] == "agent"


# --------------------------------------------------------------------------- #
# search_officers (new: the worklist's Person rows need it).
# --------------------------------------------------------------------------- #
OFFICER_PAYLOAD = {
    "results": {
        "officers": [
            {"officer": {"id": 77, "name": "TATE LAMARCHE", "position": "director",
                         "start_date": "2026-01-18", "end_date": None,
                         "address": "Pinegrove, LA",
                         "company": {"name": "VERITY ELECTRIC SUPPLY INC",
                                     "company_number": "11111111X",
                                     "jurisdiction_code": "us_la"}}},
        ],
        "total_count": 1,
    }
}


def test_search_officers_hits_the_officer_path_and_flattens_company():
    c, session, _ = _client([FakeResponse(200, OFFICER_PAYLOAD)])
    out = c.search_officers("Tate LaMarche", jurisdiction="us_la")
    url, kwargs = session.calls[0]
    assert url == BASE + "/officers/search"
    assert kwargs["params"]["jurisdiction_code"] == "us_la"
    assert out[0]["name"] == "TATE LAMARCHE"
    assert out[0]["company_name"] == "VERITY ELECTRIC SUPPLY INC"
    assert out[0]["company_number"] == "11111111X"


# --------------------------------------------------------------------------- #
# THE SECRET PIN: the token never reaches a message, a log, or a repr.
# --------------------------------------------------------------------------- #
def test_exhausted_retries_name_the_path_never_the_token():
    c, _, _ = _client([FakeResponse(429, headers={"Retry-After": "0"})] * 4)
    with pytest.raises(RuntimeError) as e:
        c.search_companies("Verity Corporation")
    msg = str(e.value)
    assert TOKEN not in msg
    assert "/companies/search" in msg


def test_get_company_exhaustion_also_hides_the_token():
    c, _, _ = _client([FakeResponse(503)] * 4)
    with pytest.raises(RuntimeError) as e:
        c.get_company("us_la", "90000001F")
    assert TOKEN not in str(e.value)
    assert "/companies/us_la/90000001F" in str(e.value)


def test_query_mode_scrubs_a_requests_style_error_that_echoes_the_url():
    """A fake whose error text never contains the URL proves the scrub by
    construction only. `requests`' real HTTPError message embeds r.url, token and all; in query
    mode that message MUST come out scrubbed."""
    class LeakyHTTPError(Exception):
        """Shaped like requests.HTTPError: the message embeds the full URL."""

    class LeakyResponse(FakeResponse):
        def raise_for_status(self):
            raise LeakyHTTPError(
                "401 Client Error: Unauthorized for url: %s/companies/search"
                "?q=Verity&api_token=%s" % (BASE, TOKEN))

    clock = FakeClock()
    session = FakeSession([LeakyResponse(401)])
    c = OCClient(base_url=BASE, api_token=TOKEN, session=session,
                 sleep=FakeSleep(clock), clock=clock, auth_mode="query")
    with pytest.raises(RuntimeError) as e:
        c.search_companies("Verity")
    assert TOKEN not in str(e.value)
    assert "<token>" in str(e.value)


def test_token_is_not_in_the_client_repr():
    c, _, _ = _client([])
    assert TOKEN not in repr(c)


# --------------------------------------------------------------------------- #
# Auth mode. Header is the default: it keeps the credential out of the URL
# entirely, rather than scrubbing it back out of error paths afterwards.
# --------------------------------------------------------------------------- #
def test_header_auth_is_the_default_and_keeps_the_token_out_of_the_url():
    c, session, _ = _client([FakeResponse(200, SEARCH_PAYLOAD)])
    assert c.auth_mode == "header"
    assert session.headers["X-API-TOKEN"] == TOKEN
    c.search_companies("Verity Corporation")
    _url, kwargs = session.calls[0]
    assert "api_token" not in kwargs["params"], \
        "header auth must not also put the token in the query string"


def test_query_auth_remains_available_for_the_documented_url_form():
    clock, session = FakeClock(), FakeSession([FakeResponse(200, SEARCH_PAYLOAD)])
    c = OCClient(base_url=BASE, api_token=TOKEN, session=session,
                 sleep=FakeSleep(clock), clock=clock, auth_mode="query")
    c.search_companies("Verity Corporation")
    _url, kwargs = session.calls[0]
    assert kwargs["params"]["api_token"] == TOKEN
    assert "X-API-TOKEN" not in session.headers


def test_an_unknown_auth_mode_is_refused():
    with pytest.raises(ValueError):
        OCClient(base_url=BASE, api_token=TOKEN, session=FakeSession([]),
                 auth_mode="basic")


# --------------------------------------------------------------------------- #
# Transport divergence row: a 429 backs off, it does not storm.
# --------------------------------------------------------------------------- #
def test_429_backs_off_then_succeeds():
    c, session, sleep = _client([
        FakeResponse(429, headers={"Retry-After": "2"}),
        FakeResponse(200, SEARCH_PAYLOAD),
    ])
    out = c.search_companies("Verity Corporation")
    assert len(out) == 1
    assert len(session.calls) == 2
    assert any(s >= 2 for s in sleep.calls), "a 429 must sleep the Retry-After"


def test_the_scaffold_guard_is_gone_from_the_wired_methods():
    """The guards come off method by method; NotWiredError must no longer fire
    on the three wired paths (it stays importable for any unwired future one)."""
    c, _, _ = _client([FakeResponse(200, SEARCH_PAYLOAD)])
    try:
        c.search_companies("Verity Corporation")
    except NotWiredError:
        pytest.fail("search_companies is wired; NotWiredError must not fire")


# --------------------------------------------------------------------------- #
# Rate limit. OpenCorporates states 2 calls/sec for public-benefit keys
# (2026-09-08), on top of the dashboard's day/month ceilings. Staying inside it
# is contractual, so the pacing is pinned rather than left to a default.
# --------------------------------------------------------------------------- #
def test_default_pacing_stays_strictly_under_two_calls_per_second():
    c = OCClient(base_url=BASE, api_token=TOKEN, session=FakeSession([]))
    assert c.min_interval > 0.5, \
        "0.5s sits exactly ON the 2/sec ceiling; jitter puts a request over it"
    assert c.min_interval <= 0.6, "do not pace slower than the limit requires"


def test_the_transport_sleeps_between_consecutive_calls():
    clock = FakeClock()
    sleep = FakeSleep(clock)
    session = FakeSession([FakeResponse(200, SEARCH_PAYLOAD),
                           FakeResponse(200, SEARCH_PAYLOAD)])
    c = OCClient(base_url=BASE, api_token=TOKEN, session=session,
                 sleep=sleep, clock=clock)
    c.search_companies("A")
    c.search_companies("B")
    assert sleep.calls, "the second call must be paced, not fired immediately"
    assert sum(sleep.calls) >= c.min_interval
