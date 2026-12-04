"""Pins for wt.sources._base — the shared client/names/apply mechanisms.

the frozen-fixture rule: zero reads of live canonical; every fixture below is frozen
synthetic data. Zero network: the transport is exercised ONLY with injected
fake session objects and a fake clock/sleep.

Parity tests import the (pure, import-safe) source resolver/apply modules and
assert _base reproduces their behavior byte-for-byte on a battery of inputs,
so the port agents that follow can swap implementations with confidence.
"""
import pandas as pd
import pytest

from wt.sources._base.client import (BaseClient, linear_backoff,
                                     per_status_backoff, retry_after_backoff,
                                     retry_on)
from wt.sources._base import names as bn
from wt.sources._base.applyutil import (append_note, next_s_id, union_plain,
                                        union_semicolon)


# ---------------------------------------------------------------------------
# Fakes: clock, sleep, response, session. No real time passes; no sockets.
# ---------------------------------------------------------------------------

class FakeClock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeSleep:
    """Records every sleep and advances the fake clock by that amount."""

    def __init__(self, clock):
        self.clock = clock
        self.calls = []

    def __call__(self, seconds):
        self.calls.append(seconds)
        self.clock.t += seconds


class FakeHTTPError(Exception):
    def __init__(self, status):
        super().__init__(f"http {status}")
        self.status = status


_NO_JSON = object()


class FakeResponse:
    def __init__(self, status_code, payload=_NO_JSON, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}

    def json(self):
        if self._payload is _NO_JSON:
            raise ValueError("no json body")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise FakeHTTPError(self.status_code)


class FakeSession:
    """Pops queued responses; records (method, url, kwargs); optionally
    advances the clock per request to simulate latency."""

    def __init__(self, responses, clock=None, latency=0.0):
        self.responses = list(responses)
        self.clock = clock
        self.latency = latency
        self.calls = []
        self.headers = {}

    def _send(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.clock is not None:
            self.clock.t += self.latency
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        return self._send("get", url, **kwargs)

    def post(self, url, **kwargs):
        return self._send("post", url, **kwargs)


def make_client(responses, *, latency=0.0, **kw):
    clock = FakeClock()
    sleep = FakeSleep(clock)
    session = FakeSession(responses, clock=clock, latency=latency)
    client = BaseClient(session=session, sleep=sleep, clock=clock, **kw)
    return client, session, sleep, clock


# ---------------------------------------------------------------------------
# client.py — transport loop semantics
# ---------------------------------------------------------------------------

def test_get_200_returns_json_first_try():
    c, s, sleep, _ = make_client([FakeResponse(200, {"ok": 1})], min_interval=1.0)
    assert c._get("http://x/u") == {"ok": 1}
    assert len(s.calls) == 1
    assert sleep.calls == []          # _last=0.0, clock=100 -> no pacing sleep


def test_rate_limit_sleeps_before_second_request():
    c, s, sleep, _ = make_client(
        [FakeResponse(200, {}), FakeResponse(200, {})], min_interval=1.0)
    c._get("http://x/a")
    c._get("http://x/b")              # immediately: full min_interval owed
    assert sleep.calls == [1.0]


def test_rate_limit_accounts_for_elapsed_time():
    c, _, sleep, clock = make_client(
        [FakeResponse(200, {}), FakeResponse(200, {})], min_interval=1.0)
    c._get("http://x/a")
    clock.t += 0.4                    # caller burned 0.4s between requests
    c._get("http://x/b")
    assert sleep.calls == [pytest.approx(0.6)]


def test_last_is_set_after_response_not_before():
    # 0.3s of request latency: _last must be the POST-response clock reading.
    c, _, _, clock = make_client([FakeResponse(200, {})],
                                 min_interval=1.0, latency=0.3)
    t0 = clock.t
    c._get("http://x/u")
    assert c._last == pytest.approx(t0 + 0.3)


def test_retryable_status_backs_off_then_succeeds():
    c, s, sleep, _ = make_client(
        [FakeResponse(503), FakeResponse(200, {"ok": 1})],
        min_interval=0.0, retry_statuses=(429, 502, 503),
        backoff=linear_backoff(2))
    assert c._get("http://x/u") == {"ok": 1}
    assert len(s.calls) == 2
    assert 2.0 in sleep.calls         # 2 * (attempt 0 + 1)


def test_backoff_grows_linearly_with_attempt():
    c, _, sleep, _ = make_client(
        [FakeResponse(503), FakeResponse(503), FakeResponse(200, {})],
        min_interval=0.0, backoff=linear_backoff(3))
    c._get("http://x/u")
    assert sleep.calls == [3.0, 6.0]  # court/fec style 3*(attempt+1)


def test_non_retryable_status_raises_immediately():
    c, s, _, _ = make_client([FakeResponse(403)], min_interval=0.0)
    with pytest.raises(FakeHTTPError):
        c._get("http://x/u")
    assert len(s.calls) == 1


def test_retryable_status_on_last_attempt_raises_for_status():
    c, s, _, _ = make_client([FakeResponse(503), FakeResponse(503)],
                             min_interval=0.0, tries=2,
                             backoff=linear_backoff(2))
    with pytest.raises(FakeHTTPError):
        c._get("http://x/u")
    assert len(s.calls) == 2          # retried once, then raise_for_status


def test_exhaustion_runtime_error_with_template():
    # 3xx-ish: raise_for_status no-ops, loop runs out -> RuntimeError.
    c, s, sleep, _ = make_client(
        [FakeResponse(204), FakeResponse(204), FakeResponse(204)],
        min_interval=0.0, tries=3,
        exhaust_template="EDGAR GET failed after {tries} tries: {url}")
    with pytest.raises(RuntimeError, match=r"EDGAR GET failed after 3 tries: http://x/u"):
        c._get("http://x/u")
    assert len(s.calls) == 3
    assert sleep.calls == []          # NO backoff on the no-op path (original)


def test_per_call_fail_message_overrides_template():
    # fec/np/usa/gleif build path-based messages (fec's url carries the key).
    c, _, _, _ = make_client([FakeResponse(204)], min_interval=0.0, tries=1)
    with pytest.raises(RuntimeError, match=r"^FEC GET failed: /committees/$"):
        c._get("http://x/committees/?api_key=SECRET",
               fail_message="FEC GET failed: /committees/")


def test_retry_after_backoff_honors_header_and_default():
    # fara style: float(Retry-After, 10) + 1
    c, _, sleep, _ = make_client(
        [FakeResponse(429, headers={"Retry-After": "7"}),
         FakeResponse(503),            # no header -> default 10
         FakeResponse(200, {})],
        min_interval=0.0, tries=5, retry_statuses=(429, 503),
        backoff=retry_after_backoff(10))
    c._get("http://x/u")
    assert sleep.calls == [8.0, 11.0]


def test_gleif_two_branch_retry_and_backoff():
    # retryable: 429 or any >=500; backoff: 429 -> Retry-After(5)+1, 5xx -> 2*(n+1)
    c, s, sleep, _ = make_client(
        [FakeResponse(500),
         FakeResponse(429, headers={"Retry-After": "4"}),
         FakeResponse(504),
         FakeResponse(200, {"data": []})],
        min_interval=0.0, tries=5,
        retryable=retry_on({429}, any_5xx=True),
        backoff=per_status_backoff({429: retry_after_backoff(5)},
                                   linear_backoff(2)))
    assert c._get("http://x/u") == {"data": []}
    assert sleep.calls == [2.0, 5.0, 6.0]   # 5xx n=0; 429 header; 5xx n=2
    assert len(s.calls) == 4


def test_retry_on_predicate():
    p = retry_on({429}, any_5xx=True)
    assert p(429) and p(500) and p(599)
    assert not p(404) and not p(200)
    q = retry_on((429, 502, 503))
    assert q(502) and not q(500)


def test_allow_404_json_returns_parsed_body():
    # np: the Northmarch Ledger 404 + valid zero-result envelope == "no match", not error
    c, s, _, _ = make_client([FakeResponse(404, {"organizations": []})],
                             min_interval=0.0)
    assert c._get("http://x/search.json", allow_404_json=True) == {"organizations": []}
    assert len(s.calls) == 1


def test_allow_404_json_unparseable_body_raises():
    c, _, _, _ = make_client([FakeResponse(404)], min_interval=0.0)
    with pytest.raises(FakeHTTPError):
        c._get("http://x/search.json", allow_404_json=True)


def test_404_without_flag_raises():
    c, _, _, _ = make_client([FakeResponse(404, {"organizations": []})],
                             min_interval=0.0)
    with pytest.raises(FakeHTTPError):
        c._get("http://x/search.json")


def test_params_kwarg_omitted_when_not_passed():
    # court/fara/fec/np call s.get(url, timeout=...) with NO params kwarg
    c, s, _, _ = make_client([FakeResponse(200, {})], min_interval=0.0,
                             timeout=60)
    c._get("http://x/u")
    method, url, kwargs = s.calls[0]
    assert (method, url) == ("get", "http://x/u")
    assert kwargs == {"timeout": 60}


def test_params_forwarded_even_when_none():
    # edgar passes params=None on the submissions call; preserve the kwarg
    c, s, _, _ = make_client([FakeResponse(200, {}), FakeResponse(200, {})],
                             min_interval=0.0, timeout=30)
    c._get("http://x/u", params=None)
    c._get("http://x/u", params={"q": '"phrase"', "forms": "D"})
    assert s.calls[0][2] == {"timeout": 30, "params": None}
    assert s.calls[1][2] == {"timeout": 30, "params": {"q": '"phrase"', "forms": "D"}}


def test_post_dispatches_to_session_post_with_json_body():
    body = {"filters": {"award_type_codes": ["A"]}, "page": 1}
    c, s, _, _ = make_client([FakeResponse(200, {"results": []})],
                             min_interval=0.0, timeout=60)
    assert c._post("http://x/spending", json=body) == {"results": []}
    method, url, kwargs = s.calls[0]
    assert method == "post"
    assert kwargs == {"timeout": 60, "json": body}


def test_post_retry_and_exhaust_message():
    c, _, sleep, _ = make_client(
        [FakeResponse(429), FakeResponse(200, {"ok": 1})],
        min_interval=0.0, backoff=linear_backoff(2))
    assert c._post("http://x/p", json={}) == {"ok": 1}
    assert sleep.calls == [2.0]


def test_tries_overridable_per_call():
    c, s, _, _ = make_client([FakeResponse(204)] * 8, min_interval=0.0, tries=4)
    with pytest.raises(RuntimeError):
        c._get("http://x/u", tries=2)
    assert len(s.calls) == 2


def test_headers_merged_into_session():
    session = FakeSession([])
    BaseClient(session=session, headers={"User-Agent": "wt (x@example.org)"})
    assert session.headers == {"User-Agent": "wt (x@example.org)"}


# ---------------------------------------------------------------------------
# names.py — tokenize / is_numeral / parse / reject rules
# ---------------------------------------------------------------------------

def test_is_numeral_and_alias():
    assert bn.is_numeral("iv") and bn.is_numeral("xii") and bn.is_numeral("12")
    assert not bn.is_numeral("ivy")
    assert not bn.is_numeral("")
    assert bn._num is bn.is_numeral


def test_tokenize_strips_dots_by_default():
    assert bn.tokenize("Acme Partners IV, L.P.") == ["acme", "partners", "iv", "lp"]
    # fec mode: no dot-strip, None tolerated
    assert bn.tokenize("L.P. Fund", strip_dots=False) == ["l", "p", "fund"]
    assert bn.tokenize(None) == []
    assert bn.tokenize(None, strip_dots=False) == []


# Frozen synthetic name battery exercising forms, numerals, roles, generics.
NAMES = [
    "Quillmere Capital Partners IV, L.P.",
    "Quillmere Capital Partners V L.P.",
    "Quillmere Capital Partners IV GP LLC",
    "Quillmere Associates Management LLC",
    "Acme Holdings Inc.",
    "Foo Limited Liability Company",
    "Bar Limited Partnership",
    "Global Strategies LLP",
    "The Fund for America",
    "Latent Trace Institute Incorporated",
    "XYZ Corp 2",
    "Quux International Advisors Ltd",
    "Delta Fund III",
]


def test_parse_edgar_shape():
    from wt.sources.edgar import resolver as er
    got = bn.parse("Quillmere Capital Partners IV, L.P.",
                   form_tokens=er.FORM_TOKENS, generic=er.GENERIC,
                   role_tokens=er.ROLE_TOKENS)
    assert got == {"core": {"capital", "partners", "quillmere"}, "forms": {"lp"},
                   "numerals": {"iv"}, "role": set()}


def test_parse_parity_edgar():
    from wt.sources.edgar import resolver as er
    for n in NAMES:
        assert bn.parse(n, form_tokens=er.FORM_TOKENS, generic=er.GENERIC,
                        role_tokens=er.ROLE_TOKENS) == er.parse(n), n


def test_parse_parity_gleif():
    from wt.sources.gleif import gleif_resolver as gr
    for n in NAMES:
        assert bn.parse(n, form_tokens=gr.FORM_TOKENS, generic=gr.GENERIC,
                        role_tokens=gr.ROLE_TOKENS,
                        drop_tokens=set(),
                        normalize_forms=gr._norm_form) == gr.parse(n), n


def _fara_forms(toks):
    # the canonicalizer a fara port would keep local (mirrors fara_resolver.parse)
    s = set(toks)
    forms = set()
    if "llp" in s:
        forms.add("llp")
    if "llc" in s or ({"limited", "liability", "company"} <= s):
        forms.add("llc")
    if "lp" in s or ({"limited", "partnership"} <= s):
        forms.add("lp")
    if "inc" in s or "incorporated" in s or "corp" in s or "corporation" in s:
        forms.add("corp")
    return forms


def test_parse_parity_fara():
    from wt.sources.fara import fara_resolver as fr
    for n in NAMES:
        assert bn.parse(n, form_tokens=fr.FORM_TOKENS, generic=fr.GENERIC,
                        role_tokens=fr.ROLE_TOKENS,
                        normalize_forms=_fara_forms) == fr.parse(n), n


def test_predicates():
    t = {"core": {"acme"}, "forms": {"lp"}, "numerals": {"iv"}, "role": set()}
    p = {"core": {"acme"}, "forms": {"llc"}, "numerals": set(), "role": {"gp"}}
    assert bn.forms_mismatch(t, p)
    assert not bn.forms_mismatch({**t, "forms": set()}, p)   # one side silent
    assert not bn.forms_mismatch(t, {**p, "forms": set()})
    assert bn.numerals_mismatch(t, p)
    assert not bn.core_mismatch(t, p)
    assert bn.extra_role(t, p) == {"gp"}
    assert bn.extra_role(p, t) == set()
    # role-less dicts (np/usa shape) don't blow up
    assert bn.extra_role({"core": set()}, {"core": set()}) == set()


def test_reject_rules_detailed_formats():
    t = {"core": {"acme", "capital"}, "forms": {"lp"}, "numerals": {"iv"},
         "role": set()}
    p = {"core": {"acme"}, "forms": {"llc"}, "numerals": set(), "role": {"gp"}}
    assert bn.reject_rules(t, p, role="asymmetric", detailed=True) == [
        "legalform_mismatch:['llc']",
        "sibling_numeral:['none']",
        "role_mismatch:['gp']",
        "core_token_diff",
    ]
    assert bn.reject_rules(t, p, role="symmetric") == [
        "legalform_mismatch", "sibling_numeral", "role_mismatch",
        "core_token_diff"]
    assert bn.reject_rules(t, p, check_forms=False) == [
        "sibling_numeral", "core_token_diff"]
    # clean pair -> no reasons
    assert bn.reject_rules(t, t, role="asymmetric", detailed=True) == []


def test_reject_rules_symmetric_catches_target_only_role():
    # fara checks BOTH directions; asymmetric (edgar/gleif) only candidate-extra
    t = {"core": {"x"}, "forms": set(), "numerals": set(), "role": {"advisors"}}
    p = {"core": {"x"}, "forms": set(), "numerals": set(), "role": set()}
    assert bn.reject_rules(t, p, role="symmetric") == ["role_mismatch"]
    assert bn.reject_rules(t, p, role="asymmetric") == []


def test_reject_parity_fara():
    from wt.sources.fara import fara_resolver as fr
    for target in NAMES:
        t = fr.parse(target)
        for cand in NAMES:
            assert (bn.reject_rules(t, fr.parse(cand), role="symmetric")
                    == fr._reject(t, cand)), (target, cand)


def test_reject_parity_gleif():
    from wt.sources.gleif import gleif_resolver as gr
    for target in NAMES:
        t = gr.parse(target)
        for cand in NAMES:
            assert (bn.reject_rules(t, gr.parse(cand), role="asymmetric",
                                    detailed=True)
                    == gr._name_reject(t, cand)), (target, cand)


# ---------------------------------------------------------------------------
# applyutil.py — union_semicolon / union_plain / next_s_id / append_note
# ---------------------------------------------------------------------------

def test_union_semicolon_filled_into_empty():
    assert union_semicolon("", "CIK", "9900133") == ("CIK:9900133", "filled")


def test_union_semicolon_unions_with_existing_tokens():
    assert union_semicolon("CRD:282990", "CIK", "9900133") == (
        "CRD:282990;CIK:9900133", "filled")


def test_union_semicolon_already_present_and_conflict():
    assert union_semicolon("CIK:9900133", "CIK", "9900133") == (
        "CIK:9900133", "already_present")
    assert union_semicolon("CIK:9900133", "CIK", "999") == (
        "CIK:9900133", "conflict")
    # conflict never mutates the field
    val, oc = union_semicolon("CRD:1;CIK:2", "CIK", "3")
    assert (val, oc) == ("CRD:1;CIK:2", "conflict")


def test_union_semicolon_case_insensitive_value_flag():
    # usa: UEI values compare case-insensitively; others compare exactly
    assert union_semicolon("UEI:demouei00009", "UEI", "DEMOUEI00009",
                           case_insensitive_value=True) == (
        "UEI:demouei00009", "already_present")
    assert union_semicolon("UEI:demouei00009", "UEI", "DEMOUEI00009") == (
        "UEI:demouei00009", "conflict")


def test_union_semicolon_prefix_detection_case_insensitive():
    # prefix DETECTION is upper().startswith in all four originals, but the
    # already_present compare stays exact (unless the usa flag) — so a
    # case-twisted token with the same value is a conflict, not a fill.
    assert union_semicolon("cik:5", "CIK", "5") == ("cik:5", "conflict")
    assert union_semicolon("CIK:5", "cik", "5") == ("CIK:5", "conflict")


EXISTING_VALUES = ["", "CRD:282990", "X:1;Y:2", "{P}:{V}", "{P}:other",
                   " {P}:{V} ", "{P}:{V};Z:9", ";;"]


def _battery(prefix, value):
    for tmpl in EXISTING_VALUES:
        yield tmpl.replace("{P}", prefix).replace("{V}", value)


def test_union_semicolon_parity_usa():
    from wt.sources.usa.apply_usa import _add_uei
    for existing in list(_battery("UEI", "DEMOUEI00009")) + ["UEI:demouei00009"]:
        assert union_semicolon(existing, "UEI", "DEMOUEI00009",
                               case_insensitive_value=True) == \
            _add_uei(existing, "DEMOUEI00009"), existing


def test_union_plain_parity_fec():
    from wt.sources.fec.apply_fec import _union
    for existing in ["", "S1", "S1;S2", "S1; S2", ";;", "S10"]:
        for sid in ["S2", "S10", "S99"]:
            assert union_plain(existing, sid) == _union(existing, sid), (existing, sid)
    assert union_plain("S1;S2", "S2") == "S1;S2"
    assert union_plain("S1", "S2") == "S1;S2"
    assert union_plain("", "S3") == "S3"


def test_next_s_id_minting_and_parity():
    from wt.sources.edgar.apply import next_s_id as edgar_next
    docs = pd.DataFrame({"id": ["S1", "S12", "O3", "S7"]})
    assert next_s_id(docs) == "S13" == edgar_next(docs)
    no_s = pd.DataFrame({"id": ["O1", "P2"]})
    assert next_s_id(no_s) == "S1" == edgar_next(no_s)
    empty = pd.DataFrame({"id": pd.Series([], dtype=str)})
    assert next_s_id(empty) == "S1" == edgar_next(empty)


def test_append_note():
    assert append_note("", "[ENRICHED 2026-06-11: x]") == "[ENRICHED 2026-06-11: x]"
    assert append_note("[OLD]", "[NEW]") == "[OLD] [NEW]"
    # exact idiom parity
    notes, add = "prior note", "[ENRICH_ATTEMPT 2026-06-11: y]"
    assert append_note(notes, add) == (notes + " " + add).strip()
