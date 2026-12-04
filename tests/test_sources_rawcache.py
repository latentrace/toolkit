"""Pins for wt.sources._base.rawcache: the paced retry loop, the egress STOP, the credential
scrub, and the raw cache round trip with its checksum gate. No network, no live canon."""
import json

import pytest

from wt.sources._base import rawcache as rc


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def _client(script, **kw):
    """``script`` is a list of (status, bytes) returned in order by the fake fetch."""
    clock = Clock()
    sleeps = []

    def sleep(s):
        sleeps.append(s)
        clock.t += s

    seq = list(script)

    def fetch(url, timeout, method="GET", body=None, headers=None):
        fetch.seen.append((url, method, body, dict(headers or {})))
        return seq.pop(0)
    fetch.seen = []
    c = rc.PacedClient(fetch=fetch, sleep=sleep, clock=clock, min_interval=0.5, **kw)
    return c, fetch, sleeps


def test_retries_on_429_then_returns_the_200_body_and_caches_it():
    c, fetch, sleeps = _client([(429, b""), (200, b'{"a": 1}')])
    assert c.get_json("https://x.invalid/a") == {"a": 1}
    assert [s for _, s in c.calls] == [429, 200]
    assert 2 in sleeps                      # the linear backoff after the 429
    assert c.raw["https://x.invalid/a"] == b'{"a": 1}'


def test_non_retryable_status_raises_without_the_query_key():
    c, _, _ = _client([(404, b"")])
    with pytest.raises(RuntimeError) as e:
        c.get_text("https://x.invalid/a?api_key=SECRET&b=1")
    assert "SECRET" not in str(e.value) and "api_key=<key>" in str(e.value)


def test_401_is_key_rejected_unretried_and_scrubbed():
    # GovInfo answered a refused key with 401, which reached the
    # generic raise and left the driver without its KEY-STOP exit.
    c, fetch, _ = _client([(401, b"")])
    with pytest.raises(rc.KeyRejected) as e:
        c.post_json("https://x.invalid/search?api_key=SECRET", {"query": "q"})
    assert isinstance(e.value, RuntimeError)            # older handlers still catch it
    assert "SECRET" not in str(e.value) and "401" in str(e.value)
    assert len(fetch.seen) == 1


def test_exhaustion_after_tries_is_a_runtime_error():
    c, _, _ = _client([(503, b"")] * 2, tries=2)
    with pytest.raises(RuntimeError, match="failed after 2 tries"):
        c.get_bytes("https://x.invalid/a")


def test_egress_block_propagates_unretried():
    def fetch(url, timeout, method="GET", body=None, headers=None):
        raise rc.EgressBlocked("HTTP 403 on " + url)
    c = rc.PacedClient(fetch=fetch, sleep=lambda s: None, clock=Clock(), min_interval=0)
    with pytest.raises(rc.EgressBlocked):
        c.get_json("https://x.invalid/a")
    assert c.calls == []


def test_post_json_sends_a_sorted_body_and_the_content_type():
    c, fetch, _ = _client([(200, b'{"ok": true}')])
    assert c.post_json("https://x.invalid/s", {"b": 2, "a": 1}, headers={"X-Api-Key": "k"}) == {"ok": True}
    url, method, body, headers = fetch.seen[0]
    assert method == "POST" and body == b'{"a": 1, "b": 2}'
    assert headers["Content-Type"] == "application/json" and headers["X-Api-Key"] == "k"


def test_non_json_body_is_a_schema_mismatch():
    c, _, _ = _client([(200, b"<html>")])
    with pytest.raises(rc.SchemaMismatch):
        c.get_json("https://x.invalid/a")


def test_request_key_separates_post_bodies_and_keeps_get_urls_bare():
    assert rc.request_key("https://x/a") == "https://x/a"
    k1 = rc.request_key("https://x/s", "POST", b"1")
    k2 = rc.request_key("https://x/s", "POST", b"2")
    assert k1 != k2 and k1.startswith("POST https://x/s #")


def test_raw_cache_round_trip_and_checksum_gate(tmp_path):
    raw = {"https://x/a": b"alpha", rc.request_key("https://x/s", "POST", b"q"): b"beta"}
    index, manifest = rc.write_raw_cache(raw, tmp_path / "raw")
    assert set(index) == set(raw) and len(manifest) == 2
    for f in ("index.json", "manifest.sha256.json"):     # LF on every platform
        assert b"\r" not in (tmp_path / "raw" / f).read_bytes()
    fetch = rc.cache_fetch(tmp_path / "raw")
    assert fetch("https://x/a", 5) == (200, b"alpha")
    assert fetch("https://x/s", 5, "POST", b"q") == (200, b"beta")
    with pytest.raises(RuntimeError, match="raw cache miss"):
        fetch("https://x/missing", 5)
    # tamper with a cached file: the manifest catches it
    name = index["https://x/a"]
    (tmp_path / "raw" / name).write_bytes(b"tampered")
    with pytest.raises(RuntimeError, match="CHECKSUM MISMATCH"):
        fetch("https://x/a", 5)


def test_fixture_fetch_maps_str_bytes_and_tuples():
    f = rc.fixture_fetch({"u1": "text", "u2": b"bin", "u3": (500, "err")})
    assert f("u1", 1) == (200, b"text")
    assert f("u2", 1) == (200, b"bin")
    assert f("u3", 1) == (500, b"err")
    with pytest.raises(RuntimeError, match="fixture miss"):
        f("u4", 1)


def test_manifest_is_json_with_sha256_values(tmp_path):
    rc.write_raw_cache({"https://x/a": b"alpha"}, tmp_path / "raw")
    m = json.loads((tmp_path / "raw" / "manifest.sha256.json").read_text())
    assert list(m.values()) == [rc.sha256_bytes(b"alpha")]
