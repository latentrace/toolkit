"""Pins for the citation register and its archive lookup.

the frozen-fixture rule: frozen synthetic inputs only, written to tmp. Zero network: every request goes to an
injected fake session, and time is a fake clock advanced by a fake sleep. The ledger hosts are
example.test pages invented for these tests. Since an earlier job the lookup asks
the CDX API first, so ``found``/``none`` answer in the CDX shape and ``avail_found``/``avail_none``
in the availability API's; a script keyed by (endpoint, url) answers that endpoint alone.
"""
import csv
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

from wt.dossier import citation_register as cr
from wt.sources.wayback import lookup as lk

NOW = datetime(2026, 10, 24, 12, 0, 0, tzinfo=timezone.utc)
_NO_JSON = object()


class FakeClock:
    def __init__(self, t=1000.0):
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


class FakeHTTPError(OSError):
    def __init__(self, response):
        super().__init__("http %d" % response.status_code)
        self.response = response


class FakeResponse:
    def __init__(self, status_code, payload=_NO_JSON, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}

    def json(self):
        if self._payload is _NO_JSON:
            raise ValueError("no JSON body")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise FakeHTTPError(self)


def found(url, ts="20260101000000", original=None):
    """The CDX API's answer: the header row, then the newest capture with status 200."""
    return FakeResponse(200, [list(lk.CDX_FIELDS), [ts, "200", original or url]])


def none(url):
    return FakeResponse(200, [])


def avail_found(url, ts="20260101000000"):
    return FakeResponse(200, {"url": url, "archived_snapshots": {"closest": {
        "url": "http://web.archive.org/web/%s/%s" % (ts, url), "timestamp": ts,
        "status": "200", "available": True}}})


def avail_none(url):
    return FakeResponse(200, {"url": url, "archived_snapshots": {}})


def throttled(code=429, retry_after=None):
    return FakeResponse(code, None, {"Retry-After": retry_after} if retry_after is not None else {})


class FakeSession:
    """Answers by the queried URL from a script; the last scripted answer repeats. A key of
    (endpoint, url) answers that endpoint only; an unscripted URL has a copy on either route."""

    def __init__(self, script, clock):
        self.script = {k: list(v) for k, v in script.items()}
        self.clock = clock
        self.headers = {}
        self.calls = []                 # (endpoint, queried url, clock time)

    def get(self, url, timeout=None, params=None):
        q = (params or {}).get("url", "")
        self.calls.append((url, q, self.clock.t))
        answers = self.script.get((url, q), self.script.get(q))
        if answers is None:
            return found(q) if url == lk.CDX else avail_found(q)
        if isinstance(answers[0], Exception):
            exc = answers.pop(0) if len(answers) > 1 else answers[0]
            raise exc
        return answers.pop(0) if len(answers) > 1 else answers[0]


def make(script=None):
    clock = FakeClock()
    sleep = FakeSleep(clock)
    session = FakeSession(script or {}, clock)
    client = lk.LookupClient(session, sleep=sleep, clock=clock, now=lambda: NOW)
    return client, session, sleep


def rows_of(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def asked(session):
    return [q for _, q, _ in session.calls]


URLS = ["https://a.example.test/1", "https://b.example.test/2", "https://c.example.test/3",
        "https://d.example.test/4", "https://e.example.test/5"]


# ---------------------------------------------------------------- the lookup


def test_lookup_never_saves_and_asks_the_cdx_api_first(tmp_path):
    client, session, _ = make({URLS[1]: [none(URLS[1])]})
    res = lk.run(URLS[:3], tmp_path / "ck.csv", client, log=lambda m: None)
    assert res.asked == 3 and not res.stopped
    assert {u for u, _, _ in session.calls} == {lk.CDX}       # CDX answered, so no fallback
    assert not any("/save" in u or "/save" in q for u, q, _ in session.calls)
    assert asked(session)[0] == lk.PROBE_URL
    out = {r["url"]: r["outcome"] for r in rows_of(tmp_path / "ck.csv")}
    assert out == {URLS[0]: "found", URLS[1]: "none", URLS[2]: "found"}


def test_probe_miss_stops_and_writes_no_row(tmp_path):
    client, session, _ = make({lk.PROBE_URL: [none(lk.PROBE_URL)]})
    res = lk.run(URLS[:2], tmp_path / "ck.csv", client, log=lambda m: None)
    assert res.stopped.startswith("probe:") and "no zero" in res.stopped
    assert asked(session) == [lk.PROBE_URL]
    assert not (tmp_path / "ck.csv").exists()


def test_probe_throttled_stops(tmp_path):
    client, session, _ = make({lk.PROBE_URL: [throttled(429)]})
    res = lk.run(URLS[:2], tmp_path / "ck.csv", client, log=lambda m: None)
    assert "throttled" in res.stopped and res.resumable
    assert "--wait-for-probe" in res.stopped                   # the wait advice
    assert asked(session) == [lk.PROBE_URL] * (2 * lk.TRIES)   # CDX's tries, then the fallback's
    assert not (tmp_path / "ck.csv").exists()


def test_probe_connection_error_names_the_vpn(tmp_path):
    client, session, _ = make({lk.PROBE_URL: [ConnectionResetError("reset by peer")]})
    res = lk.run(URLS[:2], tmp_path / "ck.csv", client, log=lambda m: None)
    assert "VPN" in res.stopped and not res.resumable
    assert not (tmp_path / "ck.csv").exists()


def test_retry_after_seconds_is_honoured_and_the_interval_widens(tmp_path):
    client, session, sleep = make({URLS[0]: [throttled(429, "42"), found(URLS[0])]})
    res = lk.run(URLS[:1], tmp_path / "ck.csv", client, log=lambda m: None)
    assert 42.0 in sleep.calls
    assert res.counts == {"found": 1} and res.throttles == 1
    assert client.min_interval == 2 * lk.DEFAULT_INTERVAL


def test_retry_after_forms():
    later = format_datetime(NOW + timedelta(seconds=90), usegmt=True)
    assert lk.retry_after_seconds(later, NOW) == 90.0
    assert lk.retry_after_seconds("7", NOW) == 7.0
    assert lk.retry_after_seconds("-3", NOW) == 0.0
    assert lk.retry_after_seconds(format_datetime(NOW - timedelta(seconds=5), usegmt=True), NOW) == 0.0
    assert lk.retry_after_seconds("soon", NOW) is None
    assert lk.retry_after_seconds(None, NOW) is None


def test_without_retry_after_the_steps_apply(tmp_path):
    client, session, sleep = make({URLS[0]: [throttled(503), throttled(503), found(URLS[0])]})
    lk.run(URLS[:1], tmp_path / "ck.csv", client, log=lambda m: None)
    assert lk.STEPS[0] in sleep.calls and lk.STEPS[1] in sleep.calls


def test_a_long_retry_after_ends_the_run_resumably(tmp_path):
    client, session, sleep = make({URLS[1]: [throttled(429, "86400"), found(URLS[1])]})
    res = lk.run(URLS[:3], tmp_path / "ck.csv", client, log=lambda m: None)
    assert res.resumable and "asked to wait 86400" in res.stopped
    assert max(sleep.calls) < lk.MAX_WAIT                 # the day is not waited out
    assert [r["url"] for r in rows_of(tmp_path / "ck.csv")] == [URLS[0]]
    assert URLS[2] not in asked(session)


def test_computed_waits_are_capped(tmp_path):
    soon = format_datetime(NOW + timedelta(seconds=lk.MAX_WAIT - 1), usegmt=True)
    client, session, sleep = make({URLS[0]: [throttled(503, soon), found(URLS[0])]})
    lk.run(URLS[:1], tmp_path / "ck.csv", client, log=lambda m: None)
    assert max(sleep.calls) <= lk.MAX_WAIT


def test_a_throttle_is_deferred_never_none(tmp_path):
    client, session, _ = make({URLS[0]: [throttled(429)]})
    res = lk.run(URLS[:1], tmp_path / "ck.csv", client, log=lambda m: None)
    [row] = rows_of(tmp_path / "ck.csv")
    assert row["outcome"] == "deferred" and row["http_status"] == "429"
    assert res.counts == {"deferred": 1}


def test_a_network_drop_mid_run_is_deferred(tmp_path):
    client, session, _ = make({URLS[0]: [TimeoutError("read timed out")]})
    lk.run(URLS[:2], tmp_path / "ck.csv", client, log=lambda m: None)
    out = {r["url"]: r for r in rows_of(tmp_path / "ck.csv")}
    assert out[URLS[0]]["outcome"] == "deferred" and out[URLS[0]]["detail"].startswith("network")
    assert out[URLS[1]]["outcome"] == "found"


def test_a_wall_stops_the_run_and_keeps_every_answer(tmp_path):
    script = {u: [throttled(429)] for u in URLS[1:4]}
    client, session, _ = make(script)
    res = lk.run(URLS, tmp_path / "ck.csv", client, log=lambda m: None)
    assert res.stopped.startswith("the archive is walling")
    assert URLS[4] not in asked(session)
    out = {r["url"]: r["outcome"] for r in rows_of(tmp_path / "ck.csv")}
    assert out == {URLS[0]: "found", URLS[1]: "deferred", URLS[2]: "deferred", URLS[3]: "deferred"}


def test_the_next_run_asks_only_what_is_open(tmp_path):
    ck = tmp_path / "ck.csv"
    client, _, _ = make({u: [throttled(429)] for u in URLS[1:4]})
    lk.run(URLS, ck, client, log=lambda m: None)
    client2, session2, _ = make()
    res = lk.run(URLS, ck, client2, log=lambda m: None)
    assert asked(session2) == [lk.PROBE_URL] + URLS[1:]
    assert not res.stopped
    latest = lk.load_checkpoint(ck)
    assert {u: latest[u]["outcome"] for u in URLS} == {u: "found" for u in URLS}


def test_nothing_open_means_no_request(tmp_path):
    ck = tmp_path / "ck.csv"
    client, _, _ = make()
    lk.run(URLS[:2], ck, client, log=lambda m: None)
    client2, session2, _ = make()
    res = lk.run(URLS[:2], ck, client2, log=lambda m: None)
    assert session2.calls == [] and res.probe == "not needed"


def test_a_reply_of_another_shape_stops_without_writing_the_row(tmp_path):
    client, session, _ = make({URLS[1]: [FakeResponse(200, {"unexpected": True})]})
    res = lk.run(URLS[:3], tmp_path / "ck.csv", client, log=lambda m: None)
    assert "unexpected shape" in res.stopped
    out = [r["url"] for r in rows_of(tmp_path / "ck.csv")]
    assert out == [URLS[0]]
    # a CDX reply with another header is a changed contract, not a fallback (rule 2)
    client, session, _ = make({URLS[1]: [FakeResponse(200, [["urlkey", "timestamp"], ["a", "b"]])]})
    res = lk.run(URLS[:3], tmp_path / "ck2.csv", client, log=lambda m: None)
    assert "CDX reply has an unexpected shape" in res.stopped
    assert lk.API not in {u for u, _, _ in session.calls}


def test_a_body_that_is_not_json_stops(tmp_path):
    client, session, _ = make({URLS[0]: [FakeResponse(200)]})
    res = lk.run(URLS[:1], tmp_path / "ck.csv", client, log=lambda m: None)
    assert "did not parse" in res.stopped


def test_a_non_http_url_is_skipped_and_never_sent(tmp_path):
    bad = "javascript:alert(1)"
    client, session, _ = make()
    lk.run([bad, URLS[0], "ftp://x.example.test/f"], tmp_path / "ck.csv", client, log=lambda m: None)
    assert bad not in asked(session) and "ftp://x.example.test/f" not in asked(session)
    out = {r["url"]: r["outcome"] for r in rows_of(tmp_path / "ck.csv")}
    assert out[bad] == "skipped" and out[URLS[0]] == "found"


def test_an_api_404_is_an_error_and_the_run_goes_on(tmp_path):
    client, session, _ = make({URLS[0]: [FakeResponse(404, None)]})
    res = lk.run(URLS[:2], tmp_path / "ck.csv", client, log=lambda m: None)
    assert res.counts == {"error": 1, "found": 1} and not res.stopped
    assert asked(session).count(URLS[0]) == 2          # a 404 is not retried on either route


def test_pacing_holds_the_interval_and_relaxes_after_clean_answers(tmp_path):
    urls = ["https://p.example.test/%d" % i for i in range(lk.RELAX_AFTER + 3)]
    client, session, _ = make({urls[0]: [throttled(429, "1"), found(urls[0])]})
    lk.run(urls, tmp_path / "ck.csv", client, log=lambda m: None)
    times = [t for _, _, t in session.calls]
    assert all(b - a >= lk.DEFAULT_INTERVAL - 1e-9 for a, b in zip(times, times[1:]))
    assert client.throttles == 1
    assert client.min_interval == lk.DEFAULT_INTERVAL  # doubled by the throttle, then halved back


def test_an_interval_below_one_second_is_refused():
    with pytest.raises(ValueError):
        lk.LookupClient(FakeSession({}, FakeClock()), base_interval=0.5)


def test_duplicate_urls_are_asked_once(tmp_path):
    client, session, _ = make()
    lk.run([URLS[0], URLS[0], URLS[1]], tmp_path / "ck.csv", client, log=lambda m: None)
    assert asked(session) == [lk.PROBE_URL, URLS[0], URLS[1]]


# ---------------------------------------------------------------- the register

LEDGER = """# A fictional package

The Pasha Ltd filing names the director [Primary, X1-1].

| ID | Record | Custodian | Date | Establishes | Status | Location |
|---|---|---|---|---|---|---|
| X1-1 | [Registry extract](https://registry.example.test/pasha) | Registry | October 1, 2026 | The director | Read | |
| X1-2 | [Channel post](https://t.me/examplechannel/77) | The channel | October 2, 2026 | The post | Read | |
| X1-3 | [Docket 14](https://ecf.nysd.uscourts.gov/doc1/123) | The court | October 3, 2026 | The filing | Read | |
| X1-4 | [Gazette notice](https://gazette.example.test/n/4) | The gazette | October 4, 2026 | The notice | Read | |
| X1-5 | Desk notes, no link | The desk | October 5, 2026 | Context | Read | |
| X1-6 | [Same extract again](https://registry.example.test/pasha) | Registry | October 1, 2026 | The director | Read | |
"""


def test_keep_rule():
    f = {"outcome": "found"}
    assert cr.keep_rule("https://news.example.test/a", f) == ("no", "")
    assert cr.keep_rule("https://news.example.test/a", {"outcome": "none"}) == ("yes", cr.REASON_NONE)
    assert cr.keep_rule("https://t.me/chan/1", f) == ("yes", cr.REASON_VOLATILE)
    assert cr.keep_rule("https://www.youtube.com/watch?v=x", f) == ("yes", cr.REASON_VOLATILE)
    assert cr.keep_rule("https://ecf.nysd.uscourts.gov/doc1/1", f) == ("yes", cr.REASON_GATED)
    assert cr.keep_rule("https://www.nysd.uscourts.gov/rules", f) == ("no", "")
    assert cr.keep_rule("https://news.example.test/a", {"outcome": "deferred"}) == ("pending", cr.REASON_PENDING)
    assert cr.keep_rule("https://news.example.test/a", None) == ("pending", cr.REASON_PENDING)
    assert cr.keep_rule("", None) == ("yes", cr.REASON_NO_URL)
    assert cr.keep_rule("ftp://files.example.test/a", None) == ("yes", cr.REASON_NO_URL)
    assert cr.keep_rule("https://news.example.test/a", {"outcome": "found", "archive_status": "302"}) == (
        "yes", cr.REASON_UNCLEAN % "302")
    assert cr.keep_rule("https://news.example.test/a", {"outcome": "found", "archive_status": "200"}) == ("no", "")
    keep, why = cr.keep_rule("https://t.me/chan/1", {"outcome": "none"})
    assert keep == "yes" and cr.REASON_VOLATILE in why and cr.REASON_NONE in why


def test_register_from_ledger_and_lookups(tmp_path):
    md = tmp_path / "brief.md"
    md.write_text(LEDGER, encoding="utf-8")
    rows = cr.sources(md)
    assert list(rows) == ["X1-1", "X1-2", "X1-3", "X1-4", "X1-5", "X1-6"]
    lookups = {"https://registry.example.test/pasha": {"outcome": "found", "archive_url": "http://web.archive.org/web/1/x",
                                                       "archive_timestamp": "1", "archive_status": "200"},
               "https://gazette.example.test/n/4": {"outcome": "none"}}
    reg = {r["source_id"]: r for r in cr.build_register(rows, lookups)}
    assert reg["X1-1"]["keep_copy"] == "no" and reg["X1-1"]["archive_url"].startswith("http://web.archive.org/")
    assert reg["X1-2"]["keep_copy"] == "yes" and reg["X1-3"]["keep_copy"] == "yes"
    assert reg["X1-4"]["keep_reason"] == cr.REASON_NONE
    assert reg["X1-5"]["keep_reason"] == cr.REASON_NO_URL
    assert reg["X1-6"]["archive_outcome"] == "found"


def test_a_rebuild_keeps_a_persons_columns(tmp_path):
    md = tmp_path / "brief.md"
    md.write_text(LEDGER, encoding="utf-8")
    path = tmp_path / "register.csv"
    reg = cr.build_register(cr.sources(md), {})
    reg[0].update(keep_override="yes", override_reason="Primary claim about a powerful person",
                  held_path="work/x/X1-1.txt", read_sha256="ab" * 32)
    cr.write_register(reg, path)
    again = cr.build_register(cr.sources(md), {}, cr.load_register(path))
    assert again[0]["keep_override"] == "yes" and again[0]["held_path"] == "work/x/X1-1.txt"
    assert again[0]["read_sha256"] == "ab" * 32
    assert cr.summary(again)["yes"] >= 1


# ---------------------------------------------------------------- the command


def _cli(argv, script=None):
    import tools.citation_register as cli
    clock = FakeClock()
    session = FakeSession(script or {}, clock)
    code = cli.main(argv, session=session, sleep=FakeSleep(clock), clock=clock, now=lambda: NOW)
    return code, session


def test_cli_lookup_then_build(tmp_path, capsys):
    md = tmp_path / "brief.md"
    md.write_text(LEDGER, encoding="utf-8")
    out = tmp_path / "out"
    # The registry copy is dated on the ledger's own date, so it stays a pointer; the default
    # capture (January 1) falls nine months before it and is pinned as a keep further down.
    code, session = _cli(["lookup", str(md), "--out-dir", str(out)],
                         {"https://gazette.example.test/n/4": [none("https://gazette.example.test/n/4")],
                          "https://registry.example.test/pasha": [
                              found("https://registry.example.test/pasha", ts="20261001000000")]})
    assert code == 0
    assert asked(session).count("https://registry.example.test/pasha") == 1
    reg = {r["source_id"]: r for r in rows_of(out / "register.csv")}
    assert reg["X1-4"]["keep_copy"] == "yes" and reg["X1-1"]["keep_copy"] == "no"
    assert (out / "lookup_runlog.txt").read_text(encoding="utf-8").count("probe OK") == 1
    printed = capsys.readouterr().out
    assert "REGISTER  6 sources" in printed
    import tools.citation_register as cli
    assert cli.main(["build", str(md), "--out-dir", str(out)]) == 0
    assert rows_of(out / "register.csv") == list(reg.values())


def test_cli_exit_codes(tmp_path):
    md = tmp_path / "brief.md"
    md.write_text(LEDGER, encoding="utf-8")
    code, _ = _cli(["lookup", str(md), "--out-dir", str(tmp_path / "a")],
                   {lk.PROBE_URL: [none(lk.PROBE_URL)]})
    assert code == 1
    wall = {u: [throttled(503)] for u in ("https://registry.example.test/pasha", "https://t.me/examplechannel/77",
                                           "https://ecf.nysd.uscourts.gov/doc1/123")}
    code, _ = _cli(["lookup", str(md), "--out-dir", str(tmp_path / "b")], wall)
    assert code == 3
    code, _ = _cli(["lookup", str(md), "--out-dir", str(tmp_path / "d")],
                   {"https://registry.example.test/pasha": [throttled(429, "7200")]})
    assert code == 3
    import tools.citation_register as cli
    assert cli.main(["lookup", str(md), "--interval", "0.2", "--out-dir", str(tmp_path / "c")]) == 2


# ---------------------------------------------------------------- edge cases


def test_an_isolated_deferred_row_leaves_the_run_open(tmp_path):
    client, session, _ = make({URLS[1]: [throttled(429)]})
    res = lk.run(URLS[:4], tmp_path / "ck.csv", client, log=lambda m: None)
    assert not res.stopped and res.counts == {"found": 3, "deferred": 1}
    assert res.open == 1


def test_max_leaves_the_rest_open(tmp_path):
    client, _, _ = make()
    res = lk.run(URLS, tmp_path / "ck.csv", client, max_rows=2, log=lambda m: None)
    assert not res.stopped and res.asked == 2 and res.open == 3
    client2, session2, _ = make()
    res = lk.run(URLS, tmp_path / "ck.csv", client2, max_rows=0, log=lambda m: None)
    assert session2.calls == [] and res.open == 3          # nothing asked, three still open


def test_cli_exits_resumable_while_any_row_is_open(tmp_path, capsys):
    md = tmp_path / "brief.md"
    md.write_text(LEDGER, encoding="utf-8")
    code, _ = _cli(["lookup", str(md), "--out-dir", str(tmp_path / "a")],
                   {"https://registry.example.test/pasha": [throttled(429)]})
    assert code == 3 and "OPEN     1 URL(s) still unresolved" in capsys.readouterr().out
    code, _ = _cli(["lookup", str(md), "--out-dir", str(tmp_path / "a")])
    assert code == 0                                      # the second run answers the deferred row
    code, _ = _cli(["lookup", str(md), "--out-dir", str(tmp_path / "b"), "--max", "1"])
    assert code == 3


# ---------------------------------------------------------------- 
# The availability API can wall an address for hours while the CDX API still answers. CDX is asked first and the availability API
# only when CDX errors; a wall at the probe is told from an unreachable archive; a run can wait.


def test_cdx_answers_first_and_the_availability_api_only_when_cdx_errors(tmp_path):
    slash = URLS[0] + "/"
    script = {URLS[0]: [found(URLS[0], ts="20250102030405", original=slash)],
              URLS[1]: [none(URLS[1])],
              (lk.CDX, URLS[2]): [throttled(503)],
              (lk.API, URLS[2]): [avail_found(URLS[2], ts="20240506070809")],
              (lk.CDX, URLS[3]): [ConnectionResetError("reset by peer")],
              (lk.API, URLS[3]): [avail_none(URLS[3])]}
    client, session, _ = make(script)
    res = lk.run(URLS[:4], tmp_path / "ck.csv", client, log=lambda m: None)
    assert not res.stopped and res.counts == {"found": 2, "none": 2}
    out = {r["url"]: r for r in rows_of(tmp_path / "ck.csv")}
    # the archive URL is built from the capture's own original, as the availability API does
    assert out[URLS[0]]["archive_url"] == "http://web.archive.org/web/20250102030405/" + slash
    assert out[URLS[0]]["archive_timestamp"] == "20250102030405"
    assert out[URLS[0]]["archive_status"] == "200" and out[URLS[0]]["detail"] == "cdx"
    assert out[URLS[1]]["outcome"] == "none" and out[URLS[1]]["detail"].endswith("; cdx")
    assert out[URLS[2]]["outcome"] == "found" and out[URLS[2]]["archive_timestamp"] == "20240506070809"
    assert out[URLS[2]]["detail"] == "availability after cdx: HTTP 503"
    assert out[URLS[3]]["outcome"] == "none"
    assert out[URLS[3]]["detail"].endswith("availability after cdx: network: ConnectionResetError")
    by_route = {}
    for endpoint, q, _ in session.calls:
        by_route.setdefault(endpoint, []).append(q)
    assert by_route[lk.API] == [URLS[2], URLS[3]]              # the fallback asked only the CDX errors
    assert by_route[lk.CDX].count(URLS[2]) == lk.TRIES          # CDX's tries ran out first
    assert client.fallbacks == 2
    # the CDX query asks for the newest capture with status 200 (limit=-1 counts from the end)
    params = dict(lk.CDX_PARAMS)
    assert params["limit"] == "-1" and params["filter"] == "statuscode:200"
    assert params["fl"] == "timestamp,statuscode,original" and params["output"] == "json"


def test_a_probe_throttled_then_dropped_is_a_wall_not_the_vpn(tmp_path):
    # the wall answers 429, then resets connections; the probe names the throttle and not the VPN
    script = {(lk.CDX, lk.PROBE_URL): [throttled(429), ConnectionResetError("reset by peer")],
              (lk.API, lk.PROBE_URL): [ConnectionResetError("reset by peer")]}
    client, session, _ = make(script)
    res = lk.run(URLS[:2], tmp_path / "ck.csv", client, log=lambda m: None)
    assert res.resumable and res.stopped.startswith("probe: throttled (HTTP 429)")
    assert "VPN" not in res.stopped and "--wait-for-probe" in res.stopped
    md = tmp_path / "brief.md"
    md.write_text(LEDGER, encoding="utf-8")
    code, _ = _cli(["lookup", str(md), "--out-dir", str(tmp_path / "a")], script)
    assert code == 3                                            # resumable: wait, then run again
    code, _ = _cli(["lookup", str(md), "--out-dir", str(tmp_path / "b")],
                   {lk.PROBE_URL: [ConnectionResetError("reset by peer")]})
    assert code == 1                                            # no 429 seen: the network, or the VPN


def test_a_cdx_throttle_on_a_single_try_is_remembered_across_the_fallback(tmp_path):
    # In wait mode each route gets one try, which never reaches the back-off hook. The throttle
    # is remembered all the same, so a CDX 429 followed by a dropped availability connection
    # reads as the wall and the probe waits it out
    script = {(lk.CDX, lk.PROBE_URL): [throttled(429), found(lk.PROBE_URL)],
              (lk.API, lk.PROBE_URL): [ConnectionResetError("reset by peer")]}
    client, session, sleep = make(script)
    lines = []
    res = lk.run(URLS[:2], tmp_path / "ck.csv", client, wait_for_probe=30, log=lines.append)
    assert not res.stopped and res.asked == 2 and res.probes == 2
    assert sleep.calls.count(30 * 60.0) == 1
    [wait] = [m for m in lines if "next probe in" in m]
    assert "HTTP 429" in wait and "VPN" not in wait
    # the same pair of answers on a row is a throttle, deferred with the status, never the network
    client, session, _ = make({(lk.CDX, URLS[0]): [throttled(503)],
                               (lk.API, URLS[0]): [TimeoutError("read timed out")]})
    res = lk.run(URLS[:1], tmp_path / "ck2.csv", client, log=lambda m: None)
    [row] = rows_of(tmp_path / "ck2.csv")
    assert row["outcome"] == "deferred" and row["http_status"] == "503"
    assert row["detail"] == "throttled (HTTP 503), then the connection dropped (after cdx: HTTP 503)"


def test_wait_for_probe_probes_once_per_interval_until_clean(tmp_path, capsys):
    # probe 1: 429 on both routes (the wall); probe 2: both routes drop the connection (the wall
    # resetting connections); probe 3: CDX answers, and the rows run
    script = {(lk.CDX, lk.PROBE_URL): [throttled(429), TimeoutError("read timed out"), found(lk.PROBE_URL)],
              (lk.API, lk.PROBE_URL): [throttled(429), TimeoutError("read timed out")]}
    client, session, sleep = make(script)
    lines = []
    res = lk.run(URLS[:2], tmp_path / "ck.csv", client, wait_for_probe=15, wait_cap=300,
                 log=lines.append)
    assert not res.stopped and res.asked == 2 and res.probes == 3
    probes = [q for _, q, _ in session.calls if q == lk.PROBE_URL]
    assert len(probes) == 5                 # one request per route on the two walled probes, then CDX
    assert sleep.calls.count(15 * 60.0) == 2
    waits = [m for m in lines if m.startswith("probe ") and "next probe in 15 min" in m]
    assert len(waits) == 2 and "HTTP 429" in waits[0] and "network: TimeoutError" in waits[1]
    assert waits[0].startswith("probe %s" % NOW.replace(microsecond=0).isoformat())
    # the cap: probes at 0, 30, 60 and 90 minutes (plus the pacing seconds), then exit 3 with
    # nothing written
    client, session, sleep = make({lk.PROBE_URL: [throttled(429)]})
    res = lk.run(URLS[:2], tmp_path / "ck2.csv", client, wait_for_probe=30, wait_cap=90,
                 log=lambda m: None)
    assert res.resumable and "wait cap of 90 min" in res.stopped and res.probes == 4
    assert sleep.calls.count(30 * 60.0) == 3
    assert not (tmp_path / "ck2.csv").exists()
    # a first probe that cannot connect still names the VPN: the wait is for a wall, not a dead link
    client, session, sleep = make({lk.PROBE_URL: [ConnectionResetError("reset by peer")]})
    res = lk.run(URLS[:2], tmp_path / "ck3.csv", client, wait_for_probe=30, log=lambda m: None)
    assert "VPN" in res.stopped and not res.resumable and res.probes == 1
    md = tmp_path / "brief.md"
    md.write_text(LEDGER, encoding="utf-8")
    code, _ = _cli(["lookup", str(md), "--out-dir", str(tmp_path / "c"), "--wait-for-probe", "30",
                    "--wait-cap", "60"], {lk.PROBE_URL: [throttled(429)]})
    assert code == 3 and "STOPPED  probe: still walled after" in capsys.readouterr().out
    import tools.citation_register as cli
    assert cli.main(["lookup", str(md), "--wait-for-probe", "0", "--out-dir", str(tmp_path / "d")]) == 2
    assert cli.main(["lookup", str(md), "--wait-for-probe", "30", "--wait-cap", "10",
                     "--out-dir", str(tmp_path / "d")]) == 2


# ---------------------------------------------------------------- the capture's date against the read
# an archived copy captured far from the read may show another version
# of the page, so it does not stand in for what was read. The Protocol's paras 157 to 160 (p. 60)
# define authenticity as showing an item unchanged since it was collected.


def test_read_date_takes_the_last_date_in_the_read_clause():
    d = cr.read_date
    assert d("read October 7, 2026").isoformat() == "2026-10-07"
    assert d("Read October 7, 2026").isoformat() == "2026-10-07"
    assert d("read October 7 and 8, 2026").isoformat() == "2026-10-08"
    assert d("October 1, 2025; read in full October 9, 2026").isoformat() == "2026-10-09"
    assert d("designated March 9, 2012; the list read November 4, 2026").isoformat() == "2026-11-04"
    assert d("April 2024; searched in full November 6, 2026, the pages cited read in full").isoformat() == "2026-11-06"
    assert d("Undated; read October 8, 2026").isoformat() == "2026-10-08"
    assert d("read and captured August 27, 2026").isoformat() == "2026-08-27"
    assert d("read 2026-10-08").isoformat() == "2026-10-08"
    assert d("read September 30, 2026 and October 7, 2026").isoformat() == "2026-10-07"
    assert d("read in part September 1, 2026; read in full October 9, 2026").isoformat() == "2026-10-09"
    assert d("October 8, 2026") is None                    # a bare date may be the record's own
    assert d("read in full") is None
    assert d("Thread posted October 1, 2026") is None      # "read" only as a word
    assert d("read February 30, 2026") is None             # not a date
    assert d("") is None


def test_ledger_date_is_the_latest_full_date_in_the_cell():
    d = cr.ledger_date
    assert d("September 24, 2024").isoformat() == "2024-09-24"
    assert d("October 1, 2025 to March 3, 2026").isoformat() == "2026-03-03"
    assert d("Filed May 2 and 9, 2025; read October 7, 2026").isoformat() == "2026-10-07"
    assert d("2022 to 2026") is None and d("December 2025") is None and d("") is None


def test_archive_date_reads_the_wayback_timestamp():
    assert cr.archive_date("20230105123000").isoformat() == "2023-01-05"
    assert cr.archive_date("20230105").isoformat() == "2023-01-05"
    assert cr.archive_date("1") is None and cr.archive_date("") is None
    assert cr.archive_date("20231340000000") is None


def _found(ts, status="200"):
    return {"outcome": "found", "archive_timestamp": ts, "archive_status": status}


NEWS = "https://news.example.test/a"


def test_a_capture_far_from_the_read_keeps_a_copy():
    keep, why = cr.keep_rule(NEWS, _found("20230105000000"), "read October 7, 2026")
    assert keep == "yes"
    assert why == cr.REASON_FAR % ("2023-01-05", 1371, "2026-10-07")


def test_a_capture_long_after_the_read_keeps_a_copy_too():
    keep, why = cr.keep_rule(NEWS, _found("20261210000000"), "read October 7, 2026")
    assert keep == "yes" and "64 days from the read" in why


def test_the_window_edge():
    w = cr.CAPTURE_WINDOW_DAYS
    assert w == 30
    assert cr.keep_rule(NEWS, _found("20260907000000"), "read October 7, 2026") == ("no", "")   # 30 days
    assert cr.keep_rule(NEWS, _found("20260906000000"), "read October 7, 2026")[0] == "yes"    # 31 days
    assert cr.keep_rule(NEWS, _found("20261106000000"), "read October 7, 2026") == ("no", "")   # 30 after


def test_without_a_read_date_a_capture_before_the_ledgers_date_keeps_a_copy():
    keep, why = cr.keep_rule(NEWS, _found("20260101000000"), "October 1, 2026")
    assert keep == "yes" and why == cr.REASON_BEFORE % ("2026-01-01", 273, "2026-10-01")
    # after the ledger's date, nothing says which version was read, so the rule does not keep
    assert cr.keep_rule(NEWS, _found("20261120000000"), "October 1, 2026") == ("no", "")
    assert cr.keep_rule(NEWS, _found("20260101000000"), "2022 to 2026") == ("no", "")


def test_the_date_check_runs_only_on_a_clean_copy_and_adds_to_other_reasons():
    keep, why = cr.keep_rule(NEWS, _found("20230105000000", "302"), "read October 7, 2026")
    assert keep == "yes" and why == cr.REASON_UNCLEAN % "302"
    keep, why = cr.keep_rule("https://t.me/chan/1", _found("20230105000000"), "read October 7, 2026")
    assert cr.REASON_VOLATILE in why and "1371 days from the read" in why
    assert cr.keep_rule(NEWS, _found("1"), "read October 7, 2026") == ("no", "")    # unreadable date
    assert cr.keep_rule(NEWS, {"outcome": "none"}, "read October 7, 2026") == ("yes", cr.REASON_NONE)


def test_capture_check_names_what_was_compared():
    c = cr.capture_check
    assert c(_found("20261001000000"), "read October 7, 2026")[0] == cr.CHECK_READ % 6
    assert c(_found("20230105000000"), "read October 7, 2026")[0] == cr.CHECK_READ % 1371
    assert c(_found("20261120000000"), "October 1, 2026")[0] == cr.CHECK_LEDGER
    assert c(_found("20260101000000"), "October 1, 2026")[0] == cr.CHECK_LEDGER
    assert c(_found("20261120000000"), "2022 to 2026")[0] == cr.CHECK_NO_DATE
    assert c(_found("1"), "read October 7, 2026")[0] == cr.CHECK_BAD_TS
    assert c({"outcome": "none"}, "read October 7, 2026") == ("", "")
    assert c(_found("20261001000000", "302"), "read October 7, 2026") == ("", "")
    assert c(None, "read October 7, 2026") == ("", "")


DATED = """# A fictional package, its reads dated

| ID | Record | Custodian | Date | Establishes | Status | Location |
|---|---|---|---|---|---|---|
| Y1-1 | [Company page](https://registry.example.test/y1) | Registry | Formed March 2, 2019; read October 7, 2026 | The director | Read | |
| Y1-2 | [Article](https://news.example.test/y2) | The paper | September 24, 2024 | The report | Read | |
| Y1-3 | [Agency notice](https://agency.example.test/y3) | The agency | read October 8, 2026 | The notice | Read | |
"""


def test_the_register_carries_the_capture_check(tmp_path):
    md = tmp_path / "dated.md"
    md.write_text(DATED, encoding="utf-8")
    lookups = {"https://registry.example.test/y1": _found("20210611000000"),
               "https://news.example.test/y2": _found("20250210000000"),
               "https://agency.example.test/y3": _found("20261010000000")}
    reg = {r["source_id"]: r for r in cr.build_register(cr.sources(md), lookups)}
    assert reg["Y1-1"]["keep_copy"] == "yes" and "read on 2026-10-07" in reg["Y1-1"]["keep_reason"]
    assert reg["Y1-1"]["capture_check"] == cr.CHECK_READ % 1944
    assert reg["Y1-2"]["keep_copy"] == "no" and reg["Y1-2"]["capture_check"] == cr.CHECK_LEDGER
    assert reg["Y1-3"]["keep_copy"] == "no" and reg["Y1-3"]["capture_check"] == cr.CHECK_READ % 2
    path = cr.write_register(list(reg.values()), tmp_path / "register.csv")
    assert "capture_check" in rows_of(path)[0]
    assert cr.capture_counts(list(reg.values())) == {"read": 2, "ledger": 1, "none": 0, "far": 1}


def test_cli_keeps_a_copy_for_a_capture_months_before_the_ledgers_date(tmp_path, capsys):
    md = tmp_path / "brief.md"
    md.write_text(LEDGER, encoding="utf-8")
    out = tmp_path / "out"
    code, _ = _cli(["lookup", str(md), "--out-dir", str(out)])   # every capture is January 1, 2026
    assert code == 0
    reg = {r["source_id"]: r for r in rows_of(out / "register.csv")}
    assert reg["X1-1"]["keep_copy"] == "yes"
    assert reg["X1-1"]["keep_reason"] == cr.REASON_BEFORE % ("2026-01-01", 273, "2026-10-01")
    assert "CAPTURE" in capsys.readouterr().out
