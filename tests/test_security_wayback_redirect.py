"""The Wayback apply step's snapshot GET follows a redirect only while every hop
stays on an Internet Archive host. A crafted archive_url cell, or a redirect from one, could otherwise aim the
request at an address on the operator's own network. Injected fake GET only; zero network."""
from wt.sources.wayback import run_apply as wa


class _Resp:
    def __init__(self, status, location=None):
        self.status_code = status
        self.headers = {"Location": location} if location else {}


class _Get:
    """Scripted responses; records each URL asked for and the redirect setting it was asked with."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.urls = []
        self.follow = []

    def __call__(self, url, allow_redirects=True, timeout=None, headers=None):
        self.urls.append(url)
        self.follow.append(allow_redirects)
        return self.responses.pop(0)


SNAP = "https://web.archive.org/web/2026/https://example.test/a"


def test_archive_url_ok_unit():
    assert wa._archive_url_ok(SNAP)
    assert wa._archive_url_ok("http://archive.org/x")
    assert not wa._archive_url_ok("https://web.archive.org.evil.test/x")
    assert not wa._archive_url_ok("https://169.254.169.254/latest/meta-data/")
    assert not wa._archive_url_ok("http://localhost:8080/")
    assert not wa._archive_url_ok("https://user:pw" + "@web.archive.org/x")
    assert not wa._archive_url_ok("https://web.archive.org:8443/x")
    assert not wa._archive_url_ok("file:///etc/passwd")
    assert not wa._archive_url_ok("https://web.archive.org:notaport/x")


def test_a_plain_200_passes_without_following_redirects_itself():
    get = _Get(_Resp(200))
    ok, detail = wa._verify_snapshot(SNAP, get=get)
    assert ok and "HTTP 200" in detail
    assert get.follow == [False]


def test_a_redirect_within_the_archive_is_followed():
    get = _Get(_Resp(302, "/web/20260101000000/https://example.test/a"), _Resp(200))
    ok, _ = wa._verify_snapshot(SNAP, get=get)
    assert ok
    assert get.urls[1] == "https://web.archive.org/web/20260101000000/https://example.test/a"


def test_a_redirect_off_the_archive_is_refused_before_any_request_to_it():
    get = _Get(_Resp(302, "http://192.168.1.1/admin"), _Resp(200))
    ok, detail = wa._verify_snapshot(SNAP, get=get)
    assert not ok and "redirect off the Internet Archive" in detail
    assert get.urls == [SNAP]


def test_a_cell_that_is_not_an_archive_url_is_never_requested():
    get = _Get(_Resp(200))
    ok, detail = wa._verify_snapshot("http://127.0.0.1:9200/_cat/indices", get=get)
    assert not ok and detail.startswith("refused")
    assert get.urls == []


def test_a_redirect_loop_stops():
    get = _Get(*[_Resp(302, SNAP) for _ in range(wa.MAX_REDIRECTS + 1)])
    ok, detail = wa._verify_snapshot(SNAP, get=get)
    assert not ok and "redirects" in detail
    assert len(get.urls) == wa.MAX_REDIRECTS + 1
