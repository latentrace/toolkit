"""Sec-hardening #2/#3: pagination host-pinning on the court + fara clients.

A `next`/`links.next` URL that points off the trusted host (or downgrades to
http://) must be refused, not blindly followed — an attacker who can influence
that field could otherwise redirect the paginating GET anywhere. Frozen
synthetic sessions only; zero network, zero sleeps (min_interval=0)."""
import pytest

from wt.sources.court import court_client
from wt.sources.fara import fara_client


class _Resp:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        pass


class _Sess:
    """Injected session: pops scripted 200 responses; records nothing else."""

    def __init__(self, responses):
        self.headers = {}
        self._responses = [_Resp(p) for p in responses]

    def get(self, url, timeout=None, **kw):
        return self._responses.pop(0)


# ---------------------------------------------------------------------------
# court: parties_with_counsel follows `next`
# ---------------------------------------------------------------------------
def _party(name, ptype):
    return {"name": name, "party_types": [ptype], "attorneys": []}


def test_court_pagination_offhost_next_raises():
    page1 = {"results": [_party("X", "Plaintiff")],
             "next": "https://evil.example.com/api/rest/v4/parties/?docket=1&page=2"}
    c = court_client.CourtClient(min_interval=0, session=_Sess([page1]))
    with pytest.raises(RuntimeError, match="off-host"):
        c.parties_with_counsel("1")


def test_court_pagination_http_downgrade_raises():
    page1 = {"results": [],
             "next": "http://www.courtlistener.com/api/rest/v4/parties/?docket=1&page=2"}
    c = court_client.CourtClient(min_interval=0, session=_Sess([page1]))
    with pytest.raises(RuntimeError):
        c.parties_with_counsel("1")


def test_court_pagination_onhost_https_is_followed():
    page1 = {"results": [_party("A", "Plaintiff")],
             "next": "https://www.courtlistener.com/api/rest/v4/parties/?docket=1&page=2"}
    page2 = {"results": [_party("B", "Defendant")], "next": None}
    c = court_client.CourtClient(min_interval=0, session=_Sess([page1, page2]))
    out = c.parties_with_counsel("1")
    assert len(out) == 2  # both pages followed across the pinned-host `next`, no raise


# ---------------------------------------------------------------------------
# fara: _dataset (via registrants) follows links.next
# ---------------------------------------------------------------------------
def test_fara_pagination_http_downgrade_raises():
    page1 = {"items": [{"N": "p1"}],
             "links": [{"rel": "next", "href": "http://efile.fara.gov/page2"}]}
    c = fara_client.FaraClient(min_interval=0, session=_Sess([page1]))
    with pytest.raises(RuntimeError, match="downgrade|off-host|pinned"):
        c.registrants()


def test_fara_pagination_offhost_raises():
    page1 = {"items": [{"N": "p1"}],
             "links": [{"rel": "next", "href": "https://evil.example.com/page2"}]}
    c = fara_client.FaraClient(min_interval=0, session=_Sess([page1]))
    with pytest.raises(RuntimeError):
        c.registrants()


def test_fara_pagination_relative_next_is_followed():
    page1 = {"items": [{"N": "p1"}],
             "links": [{"rel": "next", "href": "/page2"}]}      # -> https://efile.fara.gov/page2
    page2 = {"items": [{"N": "p2"}], "links": []}
    c = fara_client.FaraClient(min_interval=0, session=_Sess([page1, page2]))
    rows, _ = c.registrants()
    assert [r["N"] for r in rows] == ["p1", "p2"]               # both pages, no raise


# ---------------------------------------------------------------------------
# fara: an HTTP redirect on any GET. The pin above
# covers links.next only, and requests follows a 3xx by itself. A fake transport
# adapter is mounted on the session the client builds for itself, so the real
# redirect logic runs and nothing leaves the process.
# ---------------------------------------------------------------------------
import io  # noqa

import requests  # noqa
from requests.adapters import BaseAdapter  # noqa

_REG = fara_client.BASE + fara_client.REGISTRANTS
_ROWS = b'{"items": [{"N": "r1"}], "links": []}'


class _Adapter(BaseAdapter):
    """Answers each request from a table keyed by URL and records every URL asked."""

    def __init__(self, answers):
        super().__init__()
        self.answers, self.asked = answers, []

    def send(self, request, **kw):
        self.asked.append(request.url)
        status, headers, body = self.answers.get(request.url, (404, {}, b"{}"))
        r = requests.Response()
        r.status_code, r.url, r.request, r.encoding = status, request.url, request, "utf-8"
        r.headers.update(headers)
        r._content, r.raw = body, io.BytesIO(body)
        return r

    def close(self):
        pass


def _fara_on(answers):
    c = fara_client.FaraClient(min_interval=0)        # no session injected: the client's own
    a = _Adapter(answers)
    c.s.mount("https://", a)
    c.s.mount("http://", a)
    return c, a


def test_fara_redirect_offhost_is_refused_before_it_is_followed():
    evil = "https://evil.example.com/rows"
    c, a = _fara_on({_REG: (302, {"Location": evil}, b""), evil: (200, {}, _ROWS)})
    with pytest.raises(RuntimeError, match="off-host|pinned"):
        c.registrants()
    assert evil not in a.asked


def test_fara_redirect_http_downgrade_is_refused():
    plain = "http://efile.fara.gov" + fara_client.REGISTRANTS
    c, a = _fara_on({_REG: (301, {"Location": plain}, b""), plain: (200, {}, _ROWS)})
    with pytest.raises(RuntimeError, match="off-host|pinned|downgrade"):
        c.registrants()
    assert plain not in a.asked


def test_fara_redirect_onhost_https_is_followed():
    moved = fara_client.BASE + "/api/v2/Registrants/json/Active"
    c, a = _fara_on({_REG: (308, {"Location": "/api/v2/Registrants/json/Active"}, b""),
                     moved: (200, {}, _ROWS)})
    rows, _ = c.registrants()
    assert [r["N"] for r in rows] == ["r1"] and a.asked == [_REG, moved]
