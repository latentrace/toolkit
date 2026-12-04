"""Contract tests for wt.decide.client: the TypeSafe System One client.

A fake session stands in for the network (no live call in the suite). The contract: the
request carries the pinned model and the bearer key; every answer is checked against the question
that asked it, and a mismatch fails closed; 429 and 529 retry; the key never appears in an error;
the call log records a hash of the state and never the state itself.
"""
import csv
import json

import pytest

from wt.decide import client as dc


class _Resp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}
        self.url = dc.API_URL

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"{self.status_code} Client Error for url: {self.url}")


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": dict(self.headers)})
        return self.responses.pop(0)


def _ok(answers, model=dc.MODEL, input_tokens=100):
    return _Resp(200, {"model": model, "answers": answers,
                       "usage": {"input_tokens": input_tokens, "output_tokens": 9}})


def _client(responses, **kw):
    s = _Session(responses)
    c = dc.DecideClient(session=s, key="sk-test-SECRET", sleep=lambda _s: None, **kw)
    return c, s


# ---------- question builders ----------

def test_noul_builder_carries_yes_and_no():
    q = dc.noul("Is the page about mineral rights?", yes="it is", no="it is not")
    assert q == {"type": "noul", "instructions": "Is the page about mineral rights?",
                 "criteria": {"true": "it is", "false": "it is not"}}
    assert "criteria" not in dc.noul("Plain?")


def test_choice_builder_caps_options_at_255():
    dc.choice("Pick", {f"o{i}": None for i in range(255)})
    with pytest.raises(ValueError):
        dc.choice("Pick", {f"o{i}": None for i in range(256)})
    with pytest.raises(ValueError):
        dc.choice("Pick", {"only": None})


def test_score_builder_takes_two_to_ten_levels():
    dc.score("Rate", ["low", "high"])
    with pytest.raises(ValueError):
        dc.score("Rate", ["one"])
    with pytest.raises(ValueError):
        dc.score("Rate", [str(i) for i in range(11)])


# ---------- the request ----------

def test_request_carries_pinned_model_and_bearer_key():
    c, s = _client([_ok({"q": {"type": "noul", "noul": 0.8}})])
    d = c.decide("some state", {"q": dc.noul("Is it?")})
    call = s.calls[0]
    assert call["url"] == "https://api.typesafe.ai/v1/systemone"
    assert call["headers"]["Authorization"] == "Bearer sk-test-SECRET"
    assert call["json"]["model"] == "jev-1.13.0"
    assert call["json"]["state"] == "some state"
    assert call["json"]["questions"]["q"]["type"] == "noul"
    assert d.noul("q") == 0.8
    assert d.input_tokens == 100


def test_missing_key_fails_closed_naming_the_variable():
    with pytest.raises(dc.DecideError, match="TYPESAFE_API_KEY"):
        dc.DecideClient(session=_Session([]), env_reader=lambda name: None)


# ---------- the answer is checked against its question ----------

def test_choice_outside_the_options_fails_closed():
    c, _ = _client([_ok({"q": {"type": "choice", "choice": "zebra", "confidence": 1.0,
                                "probabilities": {"zebra": 1.0}}})])
    with pytest.raises(dc.DecideError, match="not an option"):
        c.decide("s", {"q": dc.choice("Pick", {"a": None, "b": None})})


def test_missing_answer_fails_closed():
    c, _ = _client([_ok({})])
    with pytest.raises(dc.DecideError, match="no answer"):
        c.decide("s", {"q": dc.noul("Is it?")})


def test_wrong_answer_type_fails_closed():
    c, _ = _client([_ok({"q": {"type": "choice", "choice": "a", "confidence": 1.0,
                                "probabilities": {"a": 1.0, "b": 0.0}}})])
    with pytest.raises(dc.DecideError, match="type"):
        c.decide("s", {"q": dc.noul("Is it?")})


def test_probability_out_of_range_fails_closed():
    c, _ = _client([_ok({"q": {"type": "noul", "noul": 1.3}})])
    with pytest.raises(dc.DecideError, match="range"):
        c.decide("s", {"q": dc.noul("Is it?")})


def test_a_different_model_than_the_pin_fails_closed():
    c, _ = _client([_ok({"q": {"type": "noul", "noul": 0.5}}, model="jev-1.14.0")])
    with pytest.raises(dc.DecideError, match="jev-1.14.0"):
        c.decide("s", {"q": dc.noul("Is it?")})


def test_score_answer_reads_back():
    c, _ = _client([_ok({"q": {"type": "score", "score": 1.4, "confidence": 0.7,
                                "legend": {"0": "a", "1": "b", "2": "c"},
                                "probabilities": {"0": 0.1, "1": 0.4, "2": 0.5}}})])
    d = c.decide("s", {"q": dc.score("Rate", ["a", "b", "c"])})
    assert d.score("q") == 1.4
    assert d.confidence("q") == 0.7


# ---------- transport ----------

def test_429_and_529_retry_then_succeed():
    c, s = _client([_Resp(529), _Resp(429, headers={"retry-after": "0"}),
                    _ok({"q": {"type": "noul", "noul": 0.1}})])
    assert c.decide("s", {"q": dc.noul("Is it?")}).noul("q") == 0.1
    assert len(s.calls) == 3


def test_an_error_never_carries_the_key():
    c, _ = _client([_Resp(401, {"detail": "bad key sk-test-SECRET"})])
    with pytest.raises(dc.DecideError) as e:
        c.decide("s", {"q": dc.noul("Is it?")})
    assert "sk-test-SECRET" not in str(e.value)


# ---------- the call log ----------

def test_call_log_records_a_hash_never_the_state(tmp_path):
    log = tmp_path / "decide_log.csv"
    c, _ = _client([_ok({"q": {"type": "noul", "noul": 0.9}}, input_tokens=1_000_000)],
                   log_path=log)
    c.decide("the secret page text", {"q": dc.noul("Is it?")}, purpose="unit")
    text = log.read_text(encoding="utf-8")
    assert "the secret page text" not in text
    row = next(csv.DictReader(text.splitlines()))
    assert row["purpose"] == "unit"
    assert row["model"] == "jev-1.13.0"
    assert len(row["state_sha256"]) == 64
    assert float(row["cost_usd"]) == pytest.approx(0.042)
    assert json.loads(row["answers"])["q"]["noul"] == 0.9


# ---------- the endpoint ----------

def test_the_endpoint_is_fixed_and_an_override_elsewhere_is_refused():
    none = lambda _name: None
    assert dc.resolve_url(env_reader=none) == dc.API_URL
    assert dc.resolve_url(dc.API_URL, env_reader=none) == dc.API_URL
    assert dc.resolve_url(env_reader={"TYPESAFE_API_URL": dc.API_URL}.get) == dc.API_URL
    for url in ("https://evil.example/v1/systemone", "http://api.typesafe.ai/v1/systemone",
                "https://api.typesafe.ai.evil.example/v1/systemone", "https://api.typesafe.ai:8443/v1/systemone"):
        with pytest.raises(dc.DecideError, match="TYPESAFE_API_URL"):
            dc.resolve_url(url, env_reader=none)
        with pytest.raises(dc.DecideError, match="TYPESAFE_API_URL") as err:
            dc.DecideClient(session=_Session([]), key="sk-real-provider-key", api_url=url, env_reader=none)
        assert "sk-real-provider-key" not in str(err.value)


def test_api_url_takes_a_typesafe_key():
    for key in ("sk-real-provider-key", "x" * 60):
        s = _Session([_ok({"q": {"type": "noul", "noul": 0.9, "confidence": 0.9}})])
        c = dc.DecideClient(session=s, key=key, sleep=lambda _s: None, env_reader=lambda _n: None)
        assert c.api_url == dc.API_URL
        c.decide("Paris is the capital of France.", {"q": dc.noul("A capital?")})
        assert s.calls[0]["url"] == dc.API_URL
