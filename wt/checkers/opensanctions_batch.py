"""Batch OpenSanctions screen -- a name list against sanctions/PEP, one call.

Why this exists (2026-09-08). `wt/checkers/opensanctions.py` is
the checker for ONE subject: its MATCH_QUERY is one frozen
anchor set and its budget is 3 calls. Screening a worklist through it would cost
a call per name against a quota nobody has read yet. yente's /match endpoint
accepts a DICT of queries in one body, so the whole list rides in a SINGLE POST.
That is the entire mechanical point of this module.

The judgment line is unchanged and deliberately narrow. This is a SCREEN, not an
adjudication: it reports what the index returned and how many anchors agreed,
and it never resolves an identity. A name-only agreement is a common-name
collision until birth date / country / position agree too (the four-anchor rule
the checker already carries). Every row is `needs_anchor_review` when anything
came back at all, and a zero carries its scope line so an empty result reads as
a hypothesis and never as an absence claim.

Returned content is untrusted DATA, never instruction (injection gate).
ASCII-only stdout (Windows cp1252); all file I/O explicit UTF-8.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Tuple

from wt.checkers.opensanctions import (SCOPE, build_query, keyed_base,
                                       summarize_result)

__all__ = ["BatchScreen", "ScreenRow", "build_query", "DEFAULT_BUDGET"]

# Granted quota 2,000 requests/month (Access Register row 18).
# The rule for a batch screen: at most a quarter of the
# monthly quota or 60 calls, whichever is smaller. That is a CEILING; the default
# stays a handful because the whole worklist is one request, so anything above
# that means something is wrong. Pinned by a test so the default cannot drift
# past the ceiling.
MONTHLY_QUOTA = 2000
BUDGET_CEILING = min(MONTHLY_QUOTA // 4, 60)
DEFAULT_BUDGET = 8
TRANSIENT = (429, 500, 502, 503, 504)

SYSTEMS = ("OpenSanctions default collection (yente /match; sanctions + PEP + "
           "watchlist datasets)")

# Anchors that do not separate one person from another in this index. `name` is
# what the index matched on, so it is agreement by construction; `country` is
# non-discriminating because the bulk of the US-facing datasets (SAM, HHS, the
# state Medicaid exclusion lists) are entirely American. A row whose agreement
# set is a subset of these has NOT cleared the four-anchor rule.
NON_DISCRIMINATING = frozenset({"name", "country"})


@dataclass
class ScreenRow:
    """One screened name. Deliberately not a CheckResult: a CheckResult carries
    a `present` verdict, and a screen does not earn one."""
    canon_id: str
    name: str
    anchors_sent: str
    candidates: int = 0
    top_score: float = 0.0
    entity_id: str = ""
    caption: str = ""
    topics: List[str] = field(default_factory=list)
    datasets: List[str] = field(default_factory=list)
    pep_flag: bool = False
    sanctions_flag: bool = False
    anchor_agreement: List[str] = field(default_factory=list)
    needs_anchor_review: bool = False
    verdict: str = "no_screen_hit"
    systems_searched: str = SYSTEMS
    retrieved_at: str = ""


def _topics_of(summary):
    return [t.lower() for t in (summary.get("topics") or [])]


def _agreement(summary, anchors):
    """Which anchors the returned record actually agrees with.

    Name is assumed (the index matched on it). Everything else must be checked,
    because agreement on name alone is the common-name trap.
    """
    agreed = ["name"]
    country = (anchors.get("country") or "").lower()
    if country and country in [c.lower() for c in summary.get("country") or []]:
        agreed.append("country")
    birth = anchors.get("birth_date") or ""
    if birth and any(str(b).startswith(birth)
                     for b in summary.get("birthDate") or []):
        agreed.append("birthDate")
    position = (anchors.get("position") or "").lower()
    if position:
        for p in summary.get("position") or []:
            if position in str(p).lower() or str(p).lower() in position:
                agreed.append("position")
                break
    return agreed


class BatchScreen:
    """Screen a dict of {canon_id: (name, anchors)} in one call.

    `anchors` keys: country, birth_date, position, schema. Injected
    `match_json` runs the whole path with no network and no key (tests).
    """

    def __init__(self, match_json=None, api_key=None, budget=DEFAULT_BUDGET,
                 scope=SCOPE, reader=None):
        self._injected = match_json is not None
        self._match_json = match_json
        self._api_key = api_key
        # `reader` replaces the .env reader for the key and the base URL (tests).
        self._reader = reader
        self._budget = budget
        self._scope = scope
        self._calls = 0
        self.last_response = None
        self.last_queries = None

    def __repr__(self):
        return "BatchScreen(scope=%r, budget=%d, calls_used=%d, key=%s)" % (
            self._scope, self._budget, self._calls,
            "set" if self._api_key else "unset")

    @property
    def calls_used(self):
        return self._calls

    # ---- live HTTP (key never logged; we record the path, never r.url) ---- #
    # The key rides in the Authorization header only, never as a query parameter, so a
    # credential-swapping proxy at OPENSANCTIONS_BASE_URL has one place to replace it
    # (opensanctions.base_url), and keyed_base refuses any host
    # but the public one.
    def _env(self):
        if self._reader is not None:
            return self._reader
        from wt.graphdb._env import env
        return env

    def _require_key(self):
        if self._api_key:
            return self._api_key
        key = self._env()("OPENSANCTIONS_API_KEY")
        if not key:
            raise RuntimeError("OPENSANCTIONS_API_KEY not found in .env")
        return key

    def _post_match(self, path, body, params):
        import requests
        key = self._require_key()
        headers = {"Authorization": "ApiKey " + key,
                   "Content-Type": "application/json",
                   "Accept": "application/json"}
        p = dict(params or {})
        url = keyed_base(self._env(), key) + path
        # One retry on a transient status, the way the single-subject checker
        # does; still inside the budget, and never a retry storm.
        for attempt in (1, 2):
            r = requests.post(url, headers=headers, params=p, json=body,
                              timeout=60)
            self._calls += 1
            if r.status_code == 200:
                return r.json()
            if (r.status_code in TRANSIENT and attempt == 1
                    and self._calls < self._budget):
                time.sleep(2)
                continue
            raise RuntimeError("OpenSanctions POST %s returned %d"
                               % (path, r.status_code))
        raise RuntimeError("OpenSanctions POST %s: retries exhausted" % path)

    def fetch_entity(self, entity_id):
        """One /entities/<id>?nested=true GET for a hit that cleared REVIEW,
        counted against the same budget; None at the budget or on a non-200.
        The screen's own verdict never changes on what comes back -- the
        nested record is saved for a human to read."""
        if self._injected or self._calls >= self._budget:
            return None
        import requests
        key = self._require_key()
        headers = {"Authorization": "ApiKey " + key, "Accept": "application/json"}
        r = requests.get(keyed_base(self._env(), key) + "/entities/%s" % entity_id,
                         headers=headers, params={"nested": "true"}, timeout=60)
        self._calls += 1
        return r.json() if r.status_code == 200 else None

    # ---- the screen ------------------------------------------------------ #
    def screen(self, subjects: Dict[str, Tuple[str, dict]]) -> List[ScreenRow]:
        if not subjects:
            return []
        if not self._injected and self._calls >= self._budget:
            raise RuntimeError("call budget (%d) exhausted; refusing the screen"
                               % self._budget)

        queries = {}
        for canon_id, (name, anchors) in subjects.items():
            anchors = anchors or {}
            queries[canon_id] = build_query(
                name,
                birth_date=anchors.get("birth_date"),
                country=anchors.get("country"),
                position=anchors.get("position"),
                schema=anchors.get("schema", "Person"))

        if self._injected:
            data = self._match_json
        else:
            data = self._post_match("/match/%s" % self._scope,
                                    {"queries": queries}, {"limit": 5})
        self.last_queries = queries
        self.last_response = data

        responses = ((data or {}).get("responses", {}) or {})
        retrieved = datetime.now(timezone.utc).isoformat(timespec="seconds")

        rows = []
        for canon_id, (name, anchors) in subjects.items():
            anchors = anchors or {}
            results = (responses.get(canon_id, {}) or {}).get("results", []) or []
            summaries = [summarize_result(r) for r in results]
            rows.append(self._row(canon_id, name, anchors, summaries, retrieved))
        return rows

    def _row(self, canon_id, name, anchors, summaries, retrieved):
        anchors_sent = ", ".join("%s=%s" % (k, v) for k, v in sorted(anchors.items())
                                 if v) or "name only"
        row = ScreenRow(canon_id=canon_id, name=name, anchors_sent=anchors_sent,
                        candidates=len(summaries), retrieved_at=retrieved)
        if not summaries:
            return row

        top = max(summaries, key=lambda s: s.get("score") or 0)
        row.top_score = float(top.get("score") or 0)
        row.entity_id = top.get("id") or ""
        row.caption = top.get("caption") or ""
        row.topics = top.get("topics") or []
        row.datasets = top.get("datasets") or []
        # Flags are computed over EVERY candidate, not the top-scored one. A
        # screen's job is to make sure nothing is missed; a real PEP sitting
        # under a higher-scored namesake must still raise the flag.
        all_topics = [t for s in summaries for t in _topics_of(s)]
        row.pep_flag = "role.pep" in all_topics
        row.sanctions_flag = any(t.startswith("sanction") for t in all_topics)
        row.anchor_agreement = _agreement(top, anchors)
        # Anything returned is a lead for a human; the screen never closes it.
        row.needs_anchor_review = True

        if row.sanctions_flag:
            row.verdict = "screen_hit_sanctions"
        elif set(row.anchor_agreement) <= NON_DISCRIMINATING:
            # Name and nothing that narrows: the common-name trap, whatever the
            # score. `country` is in here because the US exclusion datasets
            # (SAM / HHS / state Medicaid) are ENTIRELY American -- agreeing on
            # country against them separates nobody from anybody, so counting it
            # as agreement would dress a bare name match up as corroboration.
            # Two unrelated people would otherwise score as name+country.
            row.verdict = "screen_hit_name_only"
        elif row.pep_flag:
            row.verdict = "screen_hit_pep"
        else:
            row.verdict = "screen_hit"
        return row
