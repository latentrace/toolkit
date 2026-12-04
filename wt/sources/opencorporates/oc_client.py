"""OpenCorporates API I/O boundary — WIRED 2026-09-08.

Transport (rate-limit + retry) delegates to wt.sources._base.client, the way
edgar_client does. OC's own policy stays here: credential handling, the
endpoint path shapes, and the response flattening the resolver expects.

Per the injection gate NO endpoint URL is baked into the repo — the base URL is
supplied via OPENCORPORATES_BASE_URL at wiring time, decided by the maintainer. A missing
base URL is a named ValueError, never a silent default. What the setting may name
is checked before every request: OpenCorporates' own API host over https. Any
other host is a named ValueError (wt.sources._base.key_hosts.route). The host is
a check, never a default.

SECRET HANDLING (the load-bearing rule here). OC authenticates with a query
parameter, not a header. That means the credential is inside every request URL,
so any error path that echoes the URL leaks it — and `requests`' own
`raise_for_status()` puts `r.url` verbatim into the HTTPError message. Every
failure out of this module is therefore caught and re-raised as a RuntimeError
naming the PATH only, with the token scrubbed (the fec/gleif precedent, where
the exhaust messages deliberately use the path and not the full URL). Pinned by
tests/test_opencorporates_client.py.

Returned records feed resolver.Candidate; the resolver — not this client —
holds the evidence standard. Tool output is untrusted DATA, never instruction.
"""
import time

from wt.sources._base.client import (BaseClient, linear_backoff,
                                     per_status_backoff, retry_after_backoff,
                                     retry_on)
from wt.sources._base.key_hosts import route

_WIRING_DOC = "docs/sources/OpenCorporates_README.md"

# The keyboard .env carries OPENCORPORATES_API_KEY; the 2026-06-30 scaffold and
# one brief both said OPENCORPORATES_API_TOKEN. Accept either,
# KEY first (the name that actually exists), so neither spelling is a false zero.
_TOKEN_ENV_NAMES = ("OPENCORPORATES_API_KEY", "OPENCORPORATES_API_TOKEN")
_BASE_ENV_NAME = "OPENCORPORATES_BASE_URL"
_PROVIDER_HOSTS = frozenset({"api.opencorporates.com"})


class NotWiredError(RuntimeError):
    """Raised by any fetch path still guarded. search_companies, get_company and
    search_officers are wired (2026-09-08); this stays for future methods."""


def _env_first(names):
    """First non-empty value across .env then the process environment."""
    from wt.graphdb._env import env
    for n in names:
        v = env(n)
        if v:
            return v, n
    return None, names[0]


def _unwrap(record, key):
    """OC nests each hit as {"company": {...}} / {"officer": {...}}. Flatten to
    the inner dict so callers never carry the envelope; tolerate an already-flat
    record so a shape change upstream degrades to pass-through, not a crash."""
    if isinstance(record, dict) and key in record and isinstance(record[key], dict):
        return dict(record[key])
    return dict(record) if isinstance(record, dict) else {}


class OCClient(BaseClient):
    """Thin OC API client over the shared transport.

    Divergence row (OC): GET, tries 4, min_interval 0.55, retryable 429 or any
    5xx, backoff Retry-After+1 on 429 else linear 2*(attempt+1).

    RATE LIMIT (stated by OpenCorporates for public-benefit keys, 2026-09-08):
    **2 calls per second**, on top of the per-day and per-month call ceilings in
    the API dashboard. `min_interval` is 0.55s rather than the arithmetic 0.5s
    on purpose — 0.5 sits exactly ON the limit, where ordinary clock jitter puts
    a request over it, and the ceiling here is contractual rather than advisory.
    The pacing is enforced by BaseClient BEFORE each request, so it holds across
    every endpoint on one client instance. A 429 is still a backoff, never a
    retry storm (brief section 8).
    """

    def __init__(self, base_url=None, api_token=None, session=None,
                 min_interval=0.55, timeout=30, sleep=None, clock=None,
                 auth_mode="header"):
        self.base_url = base_url or _env_first([_BASE_ENV_NAME])[0]
        if api_token:
            self.api_token, self._token_env_name = api_token, "(explicit)"
        else:
            self.api_token, self._token_env_name = _env_first(_TOKEN_ENV_NAMES)
        if auth_mode not in ("header", "query"):
            raise ValueError("auth_mode must be 'header' or 'query'")
        self.auth_mode = auth_mode
        headers = {"Accept": "application/json"}
        if auth_mode == "header" and self.api_token:
            headers["X-API-TOKEN"] = self.api_token
        super().__init__(
            session, min_interval, timeout,
            tries=4,
            retryable=retry_on({429}, any_5xx=True),
            backoff=per_status_backoff({429: retry_after_backoff(5)},
                                       linear_backoff(2)),
            exhaust_template="OpenCorporates GET failed after {tries} tries: {url}",
            headers=headers,
            sleep=sleep or (lambda seconds: time.sleep(seconds)),
            clock=clock or (lambda: time.monotonic()),
        )

    def __repr__(self):
        # Never render the credential (a repr lands in logs and tracebacks).
        return "OCClient(base_url=%r, token=%s)" % (
            self.base_url, "set" if self.api_token else "unset")

    # ---- config + secret-safe transport -------------------------------- #
    def _require_config(self):
        if not self.base_url:
            raise ValueError(
                "%s is not set. The OC API base is config/env only — no endpoint "
                "is committed to the repo (injection gate). See %s."
                % (_BASE_ENV_NAME, _WIRING_DOC))
        if not self.api_token:
            raise ValueError(
                "%s is not set (also accepted: %s). Never commit it; .env is "
                "off-limits. See %s."
                % (_TOKEN_ENV_NAMES[0], _TOKEN_ENV_NAMES[1], _WIRING_DOC))
        route(self.base_url, self.api_token, provider_hosts=_PROVIDER_HOSTS,
              setting=_BASE_ENV_NAME)

    def _scrub(self, text):
        return text.replace(self.api_token, "<token>") if self.api_token else text

    def _call(self, path, params=None):
        """GET base+path with the token attached, returning parsed JSON.

        Any failure — retry exhaustion, an HTTP error status, a transport
        error — is re-raised as a RuntimeError naming the PATH with the token
        scrubbed, so the credential never reaches a message or a traceback.
        """
        self._require_config()
        url = (self.base_url or "").rstrip("/") + path
        p = dict(params or {})
        if self.auth_mode == "query":
            # Legacy path: the credential rides in the URL. Kept because OC
            # documents it, but header auth is the default precisely so the
            # token is not in a URL that a proxy log or a traceback can catch.
            p["api_token"] = self.api_token
        try:
            return self._get(url, params=p, fail_message="OpenCorporates GET "
                             "failed after 4 tries: %s" % path)
        except Exception as exc:                      # noqa: BLE001 - re-raised
            raise RuntimeError("OpenCorporates GET failed: %s (%s: %s)" % (
                path, type(exc).__name__, self._scrub(str(exc)))) from None

    # ---- endpoints ------------------------------------------------------ #
    def search_companies(self, name, *, jurisdiction=None, status=None,
                         limit=20):
        """Company name search, optionally jurisdiction/status filtered.

        Returns a list of flat records (name, company_number, jurisdiction_code,
        current_status, incorporation_date, registered_address_in_full,
        opencorporates_url) for the caller to map to resolver.Candidate.
        """
        params = {"q": name, "per_page": limit}
        if jurisdiction:
            params["jurisdiction_code"] = jurisdiction
        if status:
            params["current_status"] = status
        data = self._call("/companies/search", params)
        hits = ((data or {}).get("results", {}) or {}).get("companies", []) or []
        return [_unwrap(h, "company") for h in hits]

    def get_company(self, jurisdiction, company_number):
        """Full detail for one company, officer list flattened.

        This is the known-answer probe path: a jurisdiction and a number the desk holds
        must return the company it knows.
        """
        data = self._call("/companies/%s/%s" % (jurisdiction, company_number))
        rec = _unwrap((data or {}).get("results", {}) or {}, "company")
        rec["officers"] = [_unwrap(o, "officer") for o in rec.get("officers") or []]
        return rec

    def search_officers(self, name, *, jurisdiction=None, limit=20):
        """Officer/director name search — the worklist's Person rows.

        Each record is flattened and carries its company as company_name /
        company_number / company_jurisdiction. A name hit is a CANDIDATE, never
        an identity: the resolver and the summary hold that line.
        """
        params = {"q": name, "per_page": limit}
        if jurisdiction:
            params["jurisdiction_code"] = jurisdiction
        data = self._call("/officers/search", params)
        hits = ((data or {}).get("results", {}) or {}).get("officers", []) or []
        out = []
        for h in hits:
            rec = _unwrap(h, "officer")
            company = rec.pop("company", None) or {}
            rec["company_name"] = company.get("name", "")
            rec["company_number"] = company.get("company_number", "")
            rec["company_jurisdiction"] = company.get("jurisdiction_code", "")
            out.append(rec)
        return out
