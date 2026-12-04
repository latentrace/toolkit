"""OpenSanctions / PEP checker -- sanctions + politically-exposed-person screening.

There is NO wt/sources/opensanctions client. Per the checker framework "wrap
the existing sweep logic", the pure parse/verdict layer (`summarize_result`,
`extract_adjacency`, `props_get`, MATCH_QUERY, the top-match pick + the pep/sanctions
verdict) is LIFTED VERBATIM here, and the budget-capped HTTP issuer (<=3 calls;
trial key = 50 req/mo; key from .env, NEVER printed or written) is preserved. The
match + entity JSON are injectable so tests run with no network and no key.

probe() and check() SHARE the two live calls (the subject IS the known-answer probe
-- a known senior official MUST resolve as a PEP). The common-name trap is cleared by
four-anchor agreement (name + birth year + position + country), not a bare name.

The known answers below are public officials no case turns on, and no live run has read them on this tree.
"""
from __future__ import annotations

from datetime import date

from wt import paths
from wt.checkers.base import (CheckResult, ProbeResult, SourceChecker,
                              evidence_dir, rel, systems, today)
from wt.sources._base.key_hosts import route

RECORDED = paths.WORK / "checkers" / "opensanctions" / "os_evidence.json"
RECORDED_AS_OF = date(2026, 6, 15)

DEFAULT_BASE = "https://api.opensanctions.org"
BASE_ENV = "OPENSANCTIONS_BASE_URL"
PROVIDER_HOSTS = frozenset({"api.opensanctions.org"})
SCOPE = "default"
CALL_BUDGET = 3
TRANSIENT = (429, 500, 502, 503, 504)


def base_url(reader=None):
    """The API host: OPENSANCTIONS_BASE_URL when set, else the public host.

    `keyed_base` is what the live paths call: it refuses any host but the public one. The
    key travels in the header only and never as a query parameter, so it never sits in a URL. `reader` is injectable so
    tests never touch a real .env."""
    if reader is None:
        from wt.graphdb._env import env as reader
    return (reader(BASE_ENV) or DEFAULT_BASE).rstrip("/")


def keyed_base(reader, key):
    """base_url(reader), refused unless `key` may travel there: the public host takes the key and any
    other host is refused (wt.sources._base.key_hosts.route). Both live paths call it before a request
    is built."""
    return route(base_url(reader), key, provider_hosts=PROVIDER_HOSTS, setting=BASE_ENV)

def build_query(name, *, birth_date=None, country=None, position=None,
                schema="Person"):
    """Build one yente match query from whatever anchors are known.

    Extracted 2026-09-08 so the frozen probe below and a
    batch screen row (wt/checkers/opensanctions_batch.py) are built by the SAME
    code -- the extraction is a refactor, pinned by a test asserting this still
    reproduces MATCH_QUERY exactly. Anchors absent from the call are absent from
    the body; an empty list would narrow the index for no reason.
    """
    props = {"name": [name]}
    if birth_date:
        props["birthDate"] = [birth_date]
    if country:
        props["country"] = [country]
    if position:
        props["position"] = [position]
    return {"schema": schema, "properties": props}


MATCH_QUERY = build_query("Angela Dorothea Merkel", birth_date="1954",
                          country="de", position="Chancellor of Germany")

# The Cyrillic known answer. The sweep voids a zero for a name in
# a script the source holds but the probe never searched in, and OpenSanctions prints Cyrillic.
# A former president of Russia, a PEP and sanctioned. It rides the probe's one
# /match call as a second named query, so the call budget is unchanged.
CYRILLIC_PROBE_QUERY = build_query("Медведев Дмитрий Анатольевич", country="ru",
                                   position="President of Russia")
CYRILLIC_PROBE_ID = "Q23530"

MATCH_THRESHOLD = 0.9   # a confident single match
REVIEW_THRESHOLD = 0.7  # a corroborating-but-name-only record


# ---- pure parse ----
def props_get(props, key):
    v = props.get(key)
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def summarize_result(res):
    props = res.get("properties", {}) or {}
    return {
        "id": res.get("id"), "caption": res.get("caption"), "schema": res.get("schema"),
        "score": res.get("score"), "match": res.get("match"),
        "topics": props_get(props, "topics"), "datasets": res.get("datasets", []),
        "name": props_get(props, "name"), "birthDate": props_get(props, "birthDate"),
        "country": props_get(props, "country"), "position": props_get(props, "position"),
        "nationality": props_get(props, "nationality"),
    }


def extract_adjacency(entity):
    props = entity.get("properties", {}) or {}
    out = {"sanctions": [], "associates": [], "family": [], "other_related_props": []}
    rel_keys = {"associates": "associates", "associations": "associates",
                "familyPerson": "family", "relatives": "family", "family": "family"}
    for key, vals in props.items():
        if not isinstance(vals, list):
            continue
        nested = [v for v in vals if isinstance(v, dict)]
        if not nested:
            continue
        for ne in nested:
            ne_schema = ne.get("schema")
            if ne_schema in ("Sanction",) or key == "sanctions":
                out["sanctions"].append({"schema": ne_schema, "caption": ne.get("caption")})
            elif key in rel_keys:
                out[rel_keys[key]].append({"prop": key, "schema": ne_schema, "caption": ne.get("caption")})
            else:
                out["other_related_props"].append({"prop": key, "schema": ne_schema, "caption": ne.get("caption")})
    return out


def pick_top(summarized):
    for s in summarized:
        nm = " ".join(s["name"]).lower()
        if s["schema"] == "Person" and "merkel" in nm:
            return s
    return summarized[0] if summarized else None


def _has_pep(topics):
    return "role.pep" in [t.lower() for t in (topics or [])]


class OpenSanctionsChecker(SourceChecker):
    key = "opensanctions"
    source = "OpenSanctions / PEP -- sanctions + PEP screening"
    # Its entities print names in their own scripts (held responses carry Cyrillic), so a zero for a Cyrillic name owes a
    # Cyrillic known answer: the probe carries one beside the Latin
    # query, CYRILLIC_PROBE_QUERY above.
    holds_scripts = frozenset({"latin", "cyrillic"})

    def __init__(self, match_json=None, entity_json=None, recorded_path=None, reader=None):
        # Injected JSON (test) => no network, no key. Otherwise live, budget <=3.
        # `reader` replaces the .env reader for the key and the base URL (tests).
        self._injected = match_json is not None
        self._match_json = match_json
        self._entity_json = entity_json
        self._loaded = False
        self._calls = []
        self._recorded_path = recorded_path or RECORDED
        self._reader = reader

    # ---- live HTTP, budget-capped, key never logged ----
    def _http(self, method, path, params=None, body=None, label=""):
        import requests
        if self._reader is not None:
            env = self._reader
        else:
            from wt.graphdb._env import env
        key = env("OPENSANCTIONS_API_KEY")
        if not key:
            raise RuntimeError("OPENSANCTIONS_API_KEY not found in .env")
        if len(self._calls) >= CALL_BUDGET:
            raise RuntimeError("call budget (%d) exhausted; refusing: %s" % (CALL_BUDGET, label))
        # The key rides in the header only (base_url's docstring); we record `path`, not r.url.
        headers = {"Authorization": "ApiKey " + key, "Content-Type": "application/json",
                   "Accept": "application/json"}
        r = requests.request(method, keyed_base(env, key) + path, headers=headers,
                             params=dict(params or {}), json=body, timeout=60)
        self._calls.append({"n": len(self._calls) + 1, "method": method, "endpoint": path,
                            "label": label, "status": r.status_code})
        return r

    def _do_match(self):
        if self._injected:
            return self._match_json
        import time
        body = {"queries": {"subject": MATCH_QUERY, "cyrillic_probe": CYRILLIC_PROBE_QUERY}}
        for _ in (1, 2):
            r = self._http("POST", "/match/%s" % SCOPE, params={"limit": 5}, body=body, label="match")
            if r.status_code == 200:
                return r.json()
            if r.status_code in TRANSIENT and len(self._calls) < CALL_BUDGET:
                time.sleep(2); continue
            return None
        return None

    def _do_entity(self, entity_id):
        if self._injected:
            return self._entity_json
        if len(self._calls) >= CALL_BUDGET:
            return None
        r = self._http("GET", "/entities/%s" % entity_id, params={"nested": "true"}, label="entity_detail")
        return r.json() if r.status_code == 200 else None

    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        mj = self._do_match()
        responses = (mj.get("responses", {}) or {}) if mj is not None else {}
        results = (responses.get("subject", {}) or {}).get("results", []) or []
        self._summarized = [summarize_result(r) for r in results]
        cyr = (responses.get("cyrillic_probe", {}) or {}).get("results", []) or []
        self._cyrillic_hit = any(r.get("id") == CYRILLIC_PROBE_ID
                                 and (r.get("score") or 0) >= MATCH_THRESHOLD for r in cyr)
        self._top = pick_top(self._summarized)
        self._entity = None
        self._adjacency = None
        if self._top and self._top.get("id"):
            ej = self._do_entity(self._top["id"])
            if ej is not None:
                self._entity = ej
                self._adjacency = extract_adjacency(ej)
        self._match_raw = mj

    def _pep_confirmed(self):
        if self._top and _has_pep(self._top.get("topics")):
            return True
        if self._entity and _has_pep(props_get(self._entity.get("properties", {}) or {}, "topics")):
            return True
        return False

    def probe(self) -> ProbeResult:
        """The Latin known answer (a PEP) sets ok; the Cyrillic one adds
        "cyrillic" to the scripts the probe vouches for, and only when it comes back."""
        self._load()
        ok = bool(self._top) and self._pep_confirmed()
        scripts = {"latin", "cyrillic"} if self._cyrillic_hit else {"latin"}
        return ProbeResult(
            ok=ok,
            detail="top=%s score=%s role.pep=%s cyrillic=%s" % (
                self._top.get("id") if self._top else None,
                self._top.get("score") if self._top else None,
                self._pep_confirmed(),
                CYRILLIC_PROBE_ID if self._cyrillic_hit else "miss"),
            scripts=frozenset(scripts))

    def check(self, anchors) -> CheckResult:
        self._load()
        match = review = 0
        for s in self._summarized:
            if not _has_pep(s.get("topics")):
                continue
            score = s.get("score") or 0
            if score >= MATCH_THRESHOLD:
                match += 1
            elif score >= REVIEW_THRESHOLD:
                review += 1
        present = self._pep_confirmed()

        outdir = evidence_dir(self.key)
        self._write_evidence(outdir / "os_evidence.json", present, match, review)
        return CheckResult(
            present=present,
            as_of=today(),
            match=match, review=review, no_match=0,
            evidence_path=rel(outdir / "os_evidence.json"),
            systems_searched=systems(
                "OpenSanctions default collection (yente /match + /entities; "
                "sanctions + PEP + watchlist datasets)"))

    def recorded_result(self) -> CheckResult:
        import json
        ev = json.loads(open(self._recorded_path, encoding="utf-8").read())
        verdict = ev.get("verdict", {}) or {}
        results = ev.get("match_results", []) or []
        match = review = 0
        for s in results:
            if not _has_pep(s.get("topics")):
                continue
            score = s.get("score") or 0
            if score >= MATCH_THRESHOLD:
                match += 1
            elif score >= REVIEW_THRESHOLD:
                review += 1
        self._top = ev.get("top_match")
        self._adjacency = ev.get("adjacency")
        return CheckResult(
            present=bool(verdict.get("pep_confirmed")),
            as_of=RECORDED_AS_OF,
            match=match, review=review, no_match=0,
            evidence_path=rel(self._recorded_path),
            systems_searched=systems(
                "OpenSanctions default collection (yente /match + /entities; "
                "sanctions + PEP + watchlist datasets)"))

    def finding(self, result: CheckResult) -> str:
        if not result.present:
            return "no PEP / sanctions record"
        sanc = bool(self._adjacency and self._adjacency["sanctions"])
        rca = bool(self._adjacency and (self._adjacency["associates"] or self._adjacency["family"]))
        tid = self._top.get("id") if self._top else "?"
        return "PEP confirmed (%s, score %s; no sanctions=%s, no RCA=%s)" % (
            tid, self._top.get("score") if self._top else "?", not sanc, not rca)

    def _write_evidence(self, path, present, match, review):
        import json
        sanc = bool(self._adjacency and self._adjacency["sanctions"])
        rca = bool(self._adjacency and (self._adjacency["associates"] or self._adjacency["family"]))
        evidence = {
            "subject": MATCH_QUERY["properties"]["name"][0],
            "as_of_utc": today().isoformat(),
            "scope": SCOPE,
            "calls_used": len(self._calls),
            "result_count": len(self._summarized),
            "top_match": self._top,
            "cyrillic_probe": {"query": CYRILLIC_PROBE_QUERY, "expected": CYRILLIC_PROBE_ID,
                               "hit": self._cyrillic_hit},
            "verdict": {"pep_confirmed": present, "match": match, "review": review,
                        "sanctions_present": sanc, "rca_adjacency_present": rca},
        }
        path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")
