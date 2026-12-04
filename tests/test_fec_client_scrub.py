"""Pin: FecClient never lets the api_key out through an exception.

The key rides in every request URL. On a NON-retryable HTTP status (a 504 is not
in the client's retry set) `requests.HTTPError` carries `r.url` verbatim in its
message. Every failure out of `_get` is a RuntimeError naming the PATH
with the key scrubbed, the OCClient precedent. Retry exhaustion already used a
path-only message; this pins both. the frozen-fixture rule: fake session, no network.
"""
import pytest

from wt.sources.fec.fec_client import FecClient

KEY = "FAKE-KEY-0123456789"


class _Resp:
    def __init__(self, status, payload=None, url=""):
        self.status_code = status
        self._payload = payload
        self.headers = {}
        self.url = url

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            # Shaped like requests.HTTPError: the message embeds the full URL.
            raise RuntimeError("%d Server Error: Timeout for url: %s" % (self.status_code, self.url))


class _Session:
    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.headers = {}
        self.urls = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        status = self.statuses.pop(0)
        return _Resp(status, payload={"results": []}, url=url)


@pytest.fixture
def client(monkeypatch):
    import wt.sources.fec.fec_client as fc
    monkeypatch.setattr(fc, "_load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(fc.time, "sleep", lambda s: None)   # no real backoff in a unit test
    monkeypatch.setenv("FEC_API_KEY", KEY)

    def make(statuses):
        s = _Session(statuses)
        return FecClient(session=s, min_interval=0), s
    return make


def test_non_retryable_status_raises_path_only_with_the_key_scrubbed(client):
    c, s = client([504])
    with pytest.raises(RuntimeError) as e:
        c.committees("Pennant Hollow PAC")
    msg = str(e.value)
    assert KEY in s.urls[0], "the request itself still carries the key (query auth)"
    assert KEY not in msg
    assert "/committees/" in msg and "<api_key>" in msg


def test_retry_exhaustion_message_is_still_path_only(client):
    c, s = client([503, 503, 503, 503])
    with pytest.raises(RuntimeError) as e:
        c.committee_by_id("C99000879")
    assert KEY not in str(e.value) and "/committee/C99000879/" in str(e.value)
    assert len(s.urls) == 4


def test_success_path_is_unchanged(client):
    c, _ = client([200])
    assert c.committees("Pennant Hollow PAC") == []
