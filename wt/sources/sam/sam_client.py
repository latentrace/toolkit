"""SAM.gov Entity Management and Exclusions API transport. Catalogue rows GOVM-02 and LEGAL-11.

SAM.gov is the federal award-eligibility register: every entity that takes a federal contract or
grant registers there under its UEI and CAGE code, and every suspension and debarment is posted
to its exclusions list (Tier A at the custodian, GSA). Operator guide: docs/sources/SAM_README.md.

Endpoint shapes below were read from live responses on a local machine on 2026-09-30 (recon for
an earlier job); the parsers in sam_parse STOP on a departure:

  GET /entity-information/v3/entities?ueiSAM=<UEI>|[<UEI>~<UEI>...]&page=&size=
  GET /entity-information/v3/entities?legalBusinessName=<name>&page=&size=
  GET /entity-information/v4/exclusions?ueiSAM=<UEI>|q=<text>&page=&size=

Auth: the SAM.gov public API key, sent as the X-Api-Key header (api.sam.gov accepted it
2026-09-30), so it never rides in a URL, a raw-cache index or a traceback. Env name
SAM_GOV_API_KEY, read through wt.graphdb._env only.

Quota: the daily cap depends on the SAM.gov account's role and the API returns no rate-limit
headers (checked 2026-09-30). A 429 is therefore a QUOTA-STOP, raised at once and never retried;
entity lookups batch ten UEIs a call (the page size cap) to spend as few calls as possible.

The exclusions endpoint serves application/hal+json and answers 406 to an Accept header of
application/json alone (2026-09-30), so the client asks for hal+json first.
"""
import os
import time
import urllib.parse

from wt.sources._base.rawcache import PacedClient, default_fetch

API = "https://api.sam.gov"
ENTITY_PATH = "/entity-information/v3/entities"
EXCLUSIONS_PATH = "/entity-information/v4/exclusions"
ENV_NAMES = ("SAM_GOV_API_KEY",)
ACCEPT = "application/hal+json, application/json;q=0.9, */*;q=0.8"
PAGE_SIZE = 10            # the entity API's page cap
# Known answers a desk holds: a registered entity's UEI and an excluded one's, from the environment.
PROBE_UEI = os.environ.get("LT_SAM_PROBE_UEI", "")
PROBE_EXCL_UEI = os.environ.get("LT_SAM_PROBE_EXCL_UEI", "")


class QuotaExhausted(RuntimeError):
    """HTTP 429 from api.sam.gov: the key's daily allowance is spent. The driver records a
    QUOTA-STOP and does not retry; the allowance resets the next day."""


def _quota_guard(fetch):
    def guarded(url, timeout, method="GET", body=None, headers=None):
        status, data = fetch(url, timeout, method, body, headers)
        if status == 429:
            raise QuotaExhausted("api.sam.gov returned HTTP 429 on %s" % url)
        return status, data
    return guarded


def _env_first(names):
    from wt.graphdb._env import env
    for n in names:
        v = env(n)
        if v:
            return v, n
    return None, names[0]


def uei_param(ueis):
    """One UEI as itself; several in the API's bracket-tilde list form."""
    ueis = [u.strip().upper() for u in ueis if u and u.strip()]
    if not ueis:
        raise ValueError("no UEI given")
    return ueis[0] if len(ueis) == 1 else "[%s]" % "~".join(ueis)


class SamClient(PacedClient):
    """Keyed, paced, bounded client. Inject ``fetch`` in tests; the default is urllib."""

    def __init__(self, api_key=None, fetch=None, min_interval=1.0, timeout=60, tries=3,
                 sleep=time.sleep, clock=time.monotonic, base=API):
        if api_key:
            self.api_key, self.key_env_name = api_key, "(explicit)"
        else:
            self.api_key, self.key_env_name = _env_first(ENV_NAMES)
        headers = {"Accept": ACCEPT}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        super().__init__(fetch=_quota_guard(fetch or default_fetch), min_interval=min_interval,
                         timeout=timeout, tries=tries, sleep=sleep, clock=clock, headers=headers)
        self.base = base.rstrip("/")

    def __repr__(self):
        return "SamClient(key=%s)" % ("set" if self.api_key else "unset")

    def require_key(self):
        if not self.api_key:
            raise ValueError("SAM_GOV_API_KEY is not set. The SAM.gov entity and exclusions APIs "
                             "take the account's public API key; keys live in the keyboard .env "
                             "and never in a container. See docs/sources/SAM_README.md.")

    # -- URL builders (pure; tests pin them) ---------------------------------------- #
    def _url(self, path, params):
        return self.base + path + "?" + urllib.parse.urlencode(params)

    def entity_url(self, ueis=None, name=None, page=0, size=PAGE_SIZE):
        params = []
        if ueis:
            params.append(("ueiSAM", uei_param(ueis)))
        if name:
            params.append(("legalBusinessName", name))
        if not params:
            raise ValueError("an entity query needs UEIs or a name")
        return self._url(ENTITY_PATH, params + [("page", str(page)), ("size", str(size))])

    def exclusions_url(self, uei=None, q=None, page=0, size=PAGE_SIZE):
        params = []
        if uei:
            params.append(("ueiSAM", uei.strip().upper()))
        if q:
            params.append(("q", q))
        if not params:
            raise ValueError("an exclusions query needs a UEI or a search text")
        return self._url(EXCLUSIONS_PATH, params + [("page", str(page)), ("size", str(size))])

    # -- endpoints and paging ------------------------------------------------------- #
    def entities(self, ueis=None, name=None, page=0, size=PAGE_SIZE):
        return self.get_json(self.entity_url(ueis, name, page, size))

    def exclusions(self, uei=None, q=None, page=0, size=PAGE_SIZE):
        return self.get_json(self.exclusions_url(uei, q, page, size))

    def _paged(self, call, list_key, max_pages):
        pages = []
        for page in range(max_pages):
            payload = call(page)
            pages.append(payload)
            total = payload.get("totalRecords") if isinstance(payload, dict) else None
            got = sum(len(p.get(list_key) or []) for p in pages)
            if not isinstance(total, int) or got >= total or not payload.get(list_key):
                break
        return pages

    def entities_by_uei(self, ueis):
        """Look up UEIs ten to a call. Returns the page payloads."""
        ueis = [u.strip().upper() for u in ueis if u and u.strip()]
        return [self.entities(ueis=ueis[i:i + PAGE_SIZE]) for i in range(0, len(ueis), PAGE_SIZE)]

    def entities_by_name(self, name, max_pages=2):
        return self._paged(lambda p: self.entities(name=name, page=p), "entityData", max_pages)

    def exclusions_search(self, q=None, uei=None, max_pages=2):
        return self._paged(lambda p: self.exclusions(uei=uei, q=q, page=p), "excludedEntity",
                           max_pages)

    # -- probe --------------------------------------------------------------------- #
    def probe(self):
        """Two calls: the entity known answer and the exclusion known answer. Returns
        (entity_hit, exclusion_hit, detail)."""
        if not (PROBE_UEI and PROBE_EXCL_UEI):
            return False, False, {"entity": "set LT_SAM_PROBE_UEI", "exclusion": "set LT_SAM_PROBE_EXCL_UEI"}
        ent = self.entities(ueis=[PROBE_UEI])
        rows = [e.get("entityRegistration") or {} for e in (ent.get("entityData") or [])]
        ent_hit = any(r.get("ueiSAM") == PROBE_UEI for r in rows)
        exc = self.exclusions(uei=PROBE_EXCL_UEI)
        ids = [e.get("exclusionIdentification") or {} for e in (exc.get("excludedEntity") or [])]
        exc_hit = any(i.get("ueiSAM") == PROBE_EXCL_UEI for i in ids)
        detail = {"entity": [(r.get("ueiSAM"), r.get("legalBusinessName"), r.get("cageCode"))
                             for r in rows],
                  "exclusion": [(i.get("ueiSAM"), i.get("entityName")) for i in ids]}
        return ent_hit, exc_hit, detail
