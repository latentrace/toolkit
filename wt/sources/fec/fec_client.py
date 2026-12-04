"""OpenFEC API client (api.open.fec.gov).

The API key is read from the FEC_API_KEY environment variable and passed as the
api_key query param. It is NEVER hardcoded or logged. Get a free key at
api.data.gov; default limit ~1000 req/hour, so we pace politely.

  committees: GET /v1/committees/?q=NAME
  schedule_a: GET /v1/schedules/schedule_a/?committee_id=C&contributor_name=NAME

Not exercised in the build sandbox (no api.open.fec.gov egress). First live run is
the validation gate: a known committee must resolve to a committee_id.

Transport (rate-limit + retry loop) delegates to wt.sources._base.client
BaseClient with fec's exact parameters: GET, tries=4, min_interval=0.5,
retry on 429/502/503, linear 3*(attempt+1) backoff, path-only exhaustion
message (the full URL would leak the api_key).
"""
import os
import time
from urllib.parse import urlencode
import requests
from wt.paths import WORK
from wt.sources._base.client import BaseClient, linear_backoff
from wt.sources.fec.fec_resolver import Committee, Contribution
from wt.sources.fec.fec_parse import normalize_contribution

BASE = "https://api.open.fec.gov/v1"


def _load_dotenv(path=None):
    """Populate os.environ from a local .env (KEY=VALUE lines) without external
    deps. Only fills vars that are not already set; never overrides the real
    environment and never logs values. Quietly no-ops if the file is absent.

    The default resolves to the .env beside work/ (wt.paths.WORK.parent/.env) — where the
    project's .env actually lives — not the fec package dir, so a no-argument
    call reads the repo-root credentials file."""
    path = path or os.path.join(str(WORK.parent), ".env")
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                os.environ.setdefault(k, v)
    except FileNotFoundError:
        pass


class FecClient(BaseClient):
    def __init__(self, min_interval=0.5, session=None, timeout=60):
        _load_dotenv()
        self.key = os.environ.get("FEC_API_KEY")
        if not self.key:
            raise ValueError("Set FEC_API_KEY in the environment (do not hardcode the key).")
        # `session or None` preserves the original `session or requests.Session()`
        # truthiness (a falsy session falls back to a real Session, built lazily
        # by BaseClient). sleep/clock are looked up at construction time, as the
        # original looked them up at call time.
        super().__init__(session or None, min_interval, timeout,
                         backoff=linear_backoff(3),
                         sleep=time.sleep, clock=time.monotonic)

    def _get(self, path, params, tries=4):
        params = {**params, "api_key": self.key}
        url = f"{BASE}{path}?{urlencode(params)}"
        # params omitted -> session.get(url, timeout=...) with no params kwarg,
        # exactly as the original; fail message never includes the key.
        try:
            return BaseClient._get(self, url, tries=tries,
                                   fail_message=f"FEC GET failed: {path}")
        except Exception as exc:                      # noqa: BLE001 - re-raised scrubbed
            # The key rides in the URL, and a non-retryable status (or the last
            # retry's raise_for_status) surfaces requests' HTTPError with r.url
            # verbatim; observed live 2026-09-08. Path only, key scrubbed.
            detail = str(exc).replace(self.key, "<api_key>") if self.key else str(exc)
            raise RuntimeError("FEC GET failed: %s (%s: %s)"
                               % (path, type(exc).__name__, detail)) from None

    def committees(self, name):
        data = self._get("/committees/", {"q": name, "per_page": 20})
        return [Committee(str(c.get("committee_id", "")), c.get("name", "") or "")
                for c in (data.get("results", []) or [])]

    def committee_by_id(self, committee_id):
        """Direct committee lookup by id (GET /committee/{id}/). Burial-immune:
        unlike committees(q=NAME) it does not depend on the 20-result name-search
        window where common-word PACs sink (one sits at
        ~rank 532 of 1,389 q= hits). Returns a Committee or None."""
        data = self._get("/committee/%s/" % committee_id, {})
        results = data.get("results", []) or []
        if not results:
            return None
        c = results[0]
        return Committee(str(c.get("committee_id", "")), c.get("name", "") or "")

    def schedule_a(self, committee_id, contributor_name):
        data = self._get("/schedules/schedule_a/",
                         {"committee_id": committee_id,
                          "contributor_name": contributor_name, "per_page": 100})
        out = []
        for rec in (data.get("results", []) or []):
            n = normalize_contribution(rec)
            out.append(Contribution(n["contributor"], n["amount"], n["date"],
                                    n["sub_id"], n["image"], n["pdf_url"]))
        return out

    def schedule_a_by_contributor(self, name, state, cycle, employer=None,
                                  per_page=100, max_pages=200):
        """Contributor-anchored itemized individual Schedule-A query (the
        discovery path; the existing schedule_a is committee-anchored and stays
        untouched).

        Queries by contributor_name + contributor_state + two_year_transaction_
        period (is_individual=true), keyset-paginating to exhaustion via OpenFEC's
        last_indexes cursor (last_index + last_contribution_receipt_date, sorted
        -contribution_receipt_date). ``employer`` optionally narrows the API query
        (contributor_employer); discovery leaves it None and classifies employer
        locally so geo-only matches survive.

        Returns the RAW OpenFEC result dicts (not Contribution objects): the
        discovery driver needs the full record set to checksum the raw fetch, run
        the schema gate against normalize_contribution, and read the richer
        contributor/committee fields the backfill path does not carry. The
        api_key is never logged (path-only fail messages, inherited).

        ``max_pages`` is a client-side runaway guard; the driver's
        thousands-of-rows STOP (common-name bleed) is the real magnitude gate.
        """
        params = {"contributor_name": name,
                  "contributor_state": state,
                  "two_year_transaction_period": cycle,
                  "is_individual": "true",
                  "per_page": per_page,
                  "sort": "-contribution_receipt_date"}
        if employer:
            params["contributor_employer"] = employer
        out = []
        last_index = last_date = None
        for _ in range(max_pages):
            p = dict(params)
            if last_index is not None:
                p["last_index"] = last_index
                p["last_contribution_receipt_date"] = last_date
            data = self._get("/schedules/schedule_a/", p)
            results = data.get("results", []) or []
            out.extend(results)
            idx = ((data.get("pagination") or {}).get("last_indexes") or {})
            nxt_index = idx.get("last_index")
            nxt_date = idx.get("last_contribution_receipt_date")
            if not results or len(results) < per_page or not nxt_index:
                break
            last_index, last_date = nxt_index, nxt_date
        return out
