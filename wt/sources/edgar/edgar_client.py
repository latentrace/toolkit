"""Reusable SEC EDGAR connector.

Network layer for entity resolution. Pure match logic lives in resolver.py and is
unit-tested; this file is the thin, injectable I/O around SEC's documented API:

  - full-text search:  https://efts.sec.gov/LATEST/search-index?q="<phrase>"&forms=D
  - submissions:       https://data.sec.gov/submissions/CIK##########.json

SEC requires a descriptive User-Agent (name + email) or returns 403, and asks for
<=10 requests/sec. Set LT_SEC_UA, e.g.:
    export LT_SEC_UA="Latent Trace research (you@example.org)"

This module is NOT exercised in the build sandbox (no sec.gov egress). Its first
live run in the network-enabled terminal lane is the validation step: confirm a known CIK round-trips
(resolve a fund whose CIK you hold) before trusting the batch.

Transport (rate-limit + retry loop) delegates to wt.sources._base.client;
EDGAR's UA policy, retry set (429/5xx — efts.sec.gov intermittently 500s on
otherwise-valid phrase queries), pacing, and endpoint shaping stay here.
"""
import os
import time
import requests

from wt.sources._base.client import BaseClient, linear_backoff

FTS_URL = "https://efts.sec.gov/LATEST/search-index"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik10}.json"

from wt.sources.edgar.resolver import Candidate, adjudicate


class EdgarClient(BaseClient):
    def __init__(self, user_agent=None, min_interval=0.12, session=None, timeout=30):
        self.ua = user_agent or os.environ.get("LT_SEC_UA")
        if not self.ua or "@" not in self.ua:
            raise ValueError("Set LT_SEC_UA to 'Name (email)' — SEC 403s "
                             "requests without a descriptive User-Agent.")
        # session default kept local (original `or` semantics, golden-skipped
        # branch); sleep/clock are late-binding so monkeypatched time.sleep /
        # time.monotonic are honored exactly as the original module-attribute
        # lookups were.
        super().__init__(session or requests.Session(), min_interval, timeout,
                         retry_statuses=(429, 500, 502, 503, 504),
                         backoff=linear_backoff(1.5),
                         exhaust_template="EDGAR GET failed after {tries} tries: {url}",
                         headers={"User-Agent": self.ua,
                                  "Accept-Encoding": "gzip, deflate"},
                         sleep=lambda seconds: time.sleep(seconds),
                         clock=lambda: time.monotonic())

    def _get(self, url, params=None, tries=4):
        # Original EDGAR signature: params is ALWAYS forwarded (even None).
        return BaseClient._get(self, url, params=params, tries=tries)

    def fulltext_ciks(self, phrase, forms="D,D/A", cap=10):
        """Exact-phrase FTS -> unique candidate CIKs (most-relevant first)."""
        data = self._get(FTS_URL, params={"q": f'"{phrase}"', "forms": forms})
        seen, out = set(), []
        for hit in data.get("hits", {}).get("hits", []):
            for cik in hit.get("_source", {}).get("ciks", []):
                c = str(cik).lstrip("0") or "0"
                if c not in seen:
                    seen.add(c)
                    out.append(c)
        return out[:cap]

    def submissions(self, cik):
        cik10 = str(cik).zfill(10)
        d = self._get(SUBMISSIONS_URL.format(cik10=cik10))
        forms = sorted(set(d.get("filings", {}).get("recent", {}).get("form", [])))
        return Candidate(cik=cik10, name=d.get("name", ""),
                         forms=forms, state=d.get("stateOfIncorporation", ""))

    def resolve(self, target_name):
        """FTS -> submissions per candidate -> adjudicate. Returns (Resolution, [Candidate])."""
        try:
            ciks = self.fulltext_ciks(target_name)
        except Exception:
            ciks = []  # a flaky efts query shouldn't sink the whole batch
        candidates = []
        for cik in ciks:
            try:
                candidates.append(self.submissions(cik))
            except Exception:
                continue  # a dead CIK shouldn't sink the batch
        return adjudicate(target_name, candidates), candidates
