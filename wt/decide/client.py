"""TypeSafe System One client: one POST, typed questions in, checked answers out.

The API is docs.typesafe.ai/api (read 2026-10-05): POST /v1/systemone with
a bearer key, a `state` (text or JSON) and a map of typed questions (noul, choice, score); the reply
carries one answer per question and the input-token count. Output tokens are free and input costs
$0.042 per million (docs.typesafe.ai/models, same date).

What this module holds the line on:
  * the model is pinned to a versioned id (`jev-1.13.0`); a reply from any other version fails
    closed, because thresholds tuned on one version do not carry to the next;
  * every answer is checked against the question that asked it (its type, a choice inside the
    options, probabilities in range) and a mismatch fails closed, never defaults;
  * the key is read through wt.graphdb._env (repo .env, then the environment), sent only in the
    Authorization header, and scrubbed from every error;
  * the key goes only to API_URL, TypeSafe's own host: a TYPESAFE_API_URL naming any other is
    refused before a request is built;
  * the call log records a SHA-256 of the state and never the state itself.

No SDK: the transport is wt.sources._base.client.BaseClient over requests, already a dependency.
"""
from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import json
import time
from pathlib import Path

from wt.sources._base.client import BaseClient

API_URL = "https://api.typesafe.ai/v1/systemone"
URL_ENV = "TYPESAFE_API_URL"   # an override must name API_URL
MODEL = "jev-1.13.0"
ALIASES = frozenset({"jev-latest", "jev-preview"})
KEY_NAME = "TYPESAFE_API_KEY"
PRICE_PER_MTOK = 0.042            # USD per million input tokens; output free (read 2026-10-05)
RETRY_STATUSES = (429, 500, 502, 503, 529)
MAX_OPTIONS = 255
MIN_LEVELS, MAX_LEVELS = 2, 10
SUM_TOLERANCE = 0.02

LOG_FIELDS = ["ts_utc", "purpose", "model", "state_sha256", "state_chars", "questions",
              "answers", "input_tokens", "cost_usd", "elapsed_s"]


class DecideError(RuntimeError):
    """A call that failed, or an answer that does not fit its question. Never carries the key."""


# --- question builders -------------------------------------------------------

def noul(instructions, yes=None, no=None):
    """A yes/no question; the answer is the probability of yes. `yes`/`no` say what each means."""
    q = {"type": "noul", "instructions": instructions}
    if yes is not None or no is not None:
        q["criteria"] = {"true": yes or "", "false": no or ""}
    return q


def choice(instructions, options):
    """One option from `options` ({key: description or None}), 2 to 255 of them."""
    options = dict(options)
    if not 2 <= len(options) <= MAX_OPTIONS:
        raise ValueError(f"a choice takes 2 to {MAX_OPTIONS} options, got {len(options)}")
    return {"type": "choice", "instructions": instructions, "criteria": options}


def score(instructions, levels):
    """A position on ordered `levels` (low to high), 2 to 10 of them."""
    levels = list(levels)
    if not MIN_LEVELS <= len(levels) <= MAX_LEVELS:
        raise ValueError(f"a score takes {MIN_LEVELS} to {MAX_LEVELS} levels, got {len(levels)}")
    return {"type": "score", "instructions": instructions, "criteria": levels}


# --- answers -------------------------------------------------------------------

class Decision:
    """The checked reply: `answers` keyed by question id, the answering `model`, and the cost."""

    def __init__(self, model, answers, input_tokens):
        self.model = model
        self.answers = answers
        self.input_tokens = int(input_tokens or 0)
        self.cost_usd = self.input_tokens * PRICE_PER_MTOK / 1_000_000

    def noul(self, qid):
        return float(self.answers[qid]["noul"])

    def choice(self, qid):
        return self.answers[qid]["choice"]

    def score(self, qid):
        return float(self.answers[qid]["score"])

    def confidence(self, qid):
        return float(self.answers[qid]["confidence"])

    def probabilities(self, qid):
        return dict(self.answers[qid].get("probabilities") or {})


def _unit(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0.0 <= float(x) <= 1.0


def _check_distribution(qid, probs, allowed):
    if not isinstance(probs, dict) or not probs:
        raise DecideError(f"answer {qid!r}: no probabilities")
    stray = sorted(set(probs) - set(allowed))
    if stray:
        raise DecideError(f"answer {qid!r}: probability for {stray[0]!r}, not an option it was asked")
    if not all(_unit(v) for v in probs.values()):
        raise DecideError(f"answer {qid!r}: a probability out of range [0, 1]")
    if abs(sum(float(v) for v in probs.values()) - 1.0) > SUM_TOLERANCE:
        raise DecideError(f"answer {qid!r}: probabilities do not sum to 1")


def check_answers(questions, answers):
    """Raise DecideError unless every question has an answer of its own type that fits it."""
    if not isinstance(answers, dict):
        raise DecideError("reply has no answers map")
    for qid, q in questions.items():
        a = answers.get(qid)
        if not isinstance(a, dict):
            raise DecideError(f"question {qid!r}: no answer in the reply")
        if a.get("type") != q["type"]:
            raise DecideError(f"answer {qid!r}: type {a.get('type')!r}, asked {q['type']!r}")
        if q["type"] == "noul":
            if not _unit(a.get("noul")):
                raise DecideError(f"answer {qid!r}: noul out of range [0, 1]")
            continue
        if not _unit(a.get("confidence")):
            raise DecideError(f"answer {qid!r}: confidence out of range [0, 1]")
        if q["type"] == "choice":
            options = list(q["criteria"])
            if a.get("choice") not in options:
                raise DecideError(f"answer {qid!r}: {a.get('choice')!r} is not an option it was asked")
            _check_distribution(qid, a.get("probabilities"), options)
        else:
            n = len(q["criteria"])
            s = a.get("score")
            if not (isinstance(s, (int, float)) and not isinstance(s, bool) and 0 <= s <= n - 1):
                raise DecideError(f"answer {qid!r}: score out of range [0, {n - 1}]")
            _check_distribution(qid, a.get("probabilities"), [str(i) for i in range(n)])


# --- transport -------------------------------------------------------------------

def _backoff(attempt, response):
    """Retry-After when the reply carries one (any case), else 1, 2, 4, 8 seconds, capped at 30."""
    headers = getattr(response, "headers", None) or {}
    for k, v in dict(headers).items():
        if str(k).lower() == "retry-after":
            try:
                return min(30.0, float(v))
            except (TypeError, ValueError):
                break
    return float(min(30, 2 ** attempt))


def _default_env(name):
    from wt.graphdb._env import env
    return env(name)


def resolve_url(api_url=None, env_reader=None):
    """The endpoint: API_URL. An override that names anything else is refused, so a misset variable
    cannot send the key to another host."""
    read = env_reader or _default_env
    url = api_url or read(URL_ENV) or API_URL
    if url == API_URL:
        return url
    raise DecideError(f"{URL_ENV} must be {API_URL}")


def state_sha256(state):
    raw = state if isinstance(state, str) else json.dumps(state, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest(), len(raw)


class DecideClient(BaseClient):
    """`decide(state, questions)` -> Decision. `log_path` appends one CSV row per call."""

    def __init__(self, session=None, key=None, model=MODEL, log_path=None, env_reader=None,
                 min_interval=0.02, timeout=60, tries=5, sleep=time.sleep, api_url=None):
        if key is None:
            key = (env_reader or _default_env)(KEY_NAME)
        if not key:
            raise DecideError(f"{KEY_NAME} is not set (repo .env or the environment); "
                              "the key is the maintainer's to add, never an agent's")
        super().__init__(session, min_interval, timeout, tries=tries,
                         retry_statuses=RETRY_STATUSES, backoff=_backoff,
                         headers={"Authorization": f"Bearer {key}",
                                  "Content-Type": "application/json"},
                         sleep=sleep)
        self._key = key
        self.model = model
        self.api_url = resolve_url(api_url, env_reader)
        self.log_path = Path(log_path) if log_path else None

    def _scrub(self, text):
        return str(text).replace(self._key, "<api_key>") if self._key else str(text)

    def decide(self, state, questions, purpose=""):
        body = {"model": self.model, "state": state, "questions": questions}
        t0 = time.monotonic()
        try:
            payload = self._post(self.api_url, json=body,
                                 fail_message=f"TypeSafe POST failed after {self.tries} tries")
        except Exception as exc:                      # noqa: BLE001 - re-raised scrubbed
            detail = self._scrub(f"{type(exc).__name__}: {exc}")
            resp = getattr(exc, "response", None)
            if resp is not None:
                try:
                    detail += " | " + self._scrub(json.dumps(resp.json())[:300])
                except Exception:                     # noqa: BLE001 - body is best-effort
                    pass
            raise DecideError(f"TypeSafe call failed ({detail})") from None
        elapsed = time.monotonic() - t0
        if not isinstance(payload, dict):
            raise DecideError("reply is not a JSON object")
        got = payload.get("model", "")
        if self.model not in ALIASES and got != self.model:
            raise DecideError(f"reply came from {got!r}, pinned {self.model!r}; re-tune before moving")
        check_answers(questions, payload.get("answers"))
        usage = payload.get("usage") or {}
        d = Decision(got, payload["answers"], usage.get("input_tokens", 0))
        self._log(purpose, state, questions, d, elapsed)
        return d

    def _log(self, purpose, state, questions, d, elapsed):
        if self.log_path is None:
            return
        digest, chars = state_sha256(state)
        new = not self.log_path.exists()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=LOG_FIELDS)
            if new:
                w.writeheader()
            w.writerow({
                "ts_utc": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "purpose": purpose, "model": d.model, "state_sha256": digest,
                "state_chars": chars, "questions": ";".join(questions),
                "answers": json.dumps(d.answers, sort_keys=True, separators=(",", ":")),
                "input_tokens": d.input_tokens, "cost_usd": f"{d.cost_usd:.8f}",
                "elapsed_s": f"{elapsed:.3f}",
            })
