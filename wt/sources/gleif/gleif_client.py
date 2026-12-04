"""Reusable GLEIF LEI connector (JSON:API).

Free, no auth. Hard limit: 60 requests/min/user -> default 1.05s spacing + 429
backoff. To stay near one call/org, we try the exact legalName filter FIRST
(returns full records in one shot) and fall back to fuzzy-completion + retrieve
only on a miss.

  legalName filter: https://api.gleif.org/api/v1/lei-records?filter[entity.legalName]=NAME
  fuzzy:            https://api.gleif.org/api/v1/fuzzycompletions?field=entity.legalName&q=NAME
  retrieve by lei:  https://api.gleif.org/api/v1/lei-records?filter[lei]=L1,L2

NOT exercised in the build sandbox (no gleif.org egress). First live run is the
validation gate: resolve a known org to its known LEI before trusting the batch.

Transport (pace/retry/backoff loop) delegates to wt.sources._base.client:
retryable = 429 or any >=500; backoff = Retry-After(5)+1 on 429, 2*(attempt+1)
on 5xx; 5 tries; exhaustion message keeps the original path+params form.
"""
import time
import requests
from wt.sources._base.client import (BaseClient, linear_backoff,
                                     per_status_backoff, retry_after_backoff,
                                     retry_on)
from wt.sources.gleif.gleif_resolver import GleifCandidate, adjudicate

BASE = "https://api.gleif.org/api/v1"


def _addr(a):
    if not a:
        return ""
    parts = list(a.get("addressLines", []) or [])
    parts += [a.get(k, "") for k in ("city", "region", "country", "postalCode")]
    return ", ".join(p for p in parts if p)


def parse_record(rec):
    a = rec.get("attributes", {})
    ent = a.get("entity", {})
    lf = ent.get("legalForm", {}) or {}
    others = [o.get("name", "") for o in ent.get("otherNames", []) or []]
    others += [o.get("name", "") for o in ent.get("transliteratedOtherNames", []) or []]
    return GleifCandidate(
        lei=a.get("lei", ""),
        legal_name=ent.get("legalName", {}).get("name", ""),
        other_names=[o for o in others if o],
        legal_form=(lf.get("other") or lf.get("id") or ""),
        category=ent.get("category", "") or "",
        jurisdiction=ent.get("jurisdiction", "") or "",
        hq_address=_addr(ent.get("headquartersAddress") or ent.get("legalAddress")),
        entity_status=ent.get("status", "") or "",
        registration_status=(a.get("registration", {}) or {}).get("status", "") or "",
    )


class GleifClient(BaseClient):
    def __init__(self, min_interval=1.05, session=None, timeout=30):
        # sleep/clock resolved through THIS module's `time` name at init so an
        # injected fake clock (tests patch gleif_client.time) is honored.
        super().__init__(session=session or requests.Session(),
                         min_interval=min_interval, timeout=timeout,
                         tries=5,
                         retryable=retry_on({429}, any_5xx=True),
                         backoff=per_status_backoff(
                             {429: retry_after_backoff(5)}, linear_backoff(2)),
                         headers={"Accept": "application/vnd.api+json"},
                         sleep=time.sleep, clock=time.monotonic)

    def _get(self, path, params=None, tries=5):
        return super()._get(
            f"{BASE}/{path}", params=params, tries=tries,
            fail_message=f"GLEIF GET failed after {tries} tries: {path} {params}")

    def by_legal_name(self, name):
        d = self._get("lei-records", {"filter[entity.legalName]": name,
                                      "page[size]": 10})
        return [parse_record(r) for r in d.get("data", [])]

    def fuzzy_then_retrieve(self, name, cap=10):
        f = self._get("fuzzycompletions",
                      {"field": "entity.legalName", "q": name})
        leis = []
        for item in f.get("data", [])[:cap]:
            rel = (item.get("relationships", {})
                   .get("lei-records", {}).get("data", {}))
            if rel and rel.get("id"):
                leis.append(rel["id"])
        if not leis:
            return []
        d = self._get("lei-records", {"filter[lei]": ",".join(leis),
                                      "page[size]": cap})
        return [parse_record(r) for r in d.get("data", [])]

    def by_lei(self, leis):
        """Full lei-records for KNOWN LEIs (the filter[lei] retrieval above),
        returned raw so registeredAs / registeredAt survive; parse_record maps
        a record to a candidate when that is what the caller wants."""
        leis = [x for x in (leis or []) if x]
        if not leis:
            return []
        d = self._get("lei-records", {"filter[lei]": ",".join(leis),
                                      "page[size]": len(leis)})
        return list(d.get("data", []))

    def resolve(self, name):
        cands = self.by_legal_name(name)
        res = adjudicate(name, cands)
        if res.status in ("matched", "ambiguous", "review"):
            return res
        cands2 = self.fuzzy_then_retrieve(name)
        return adjudicate(name, cands2) if cands2 else res
