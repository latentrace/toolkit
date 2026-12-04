"""API-first FARA eFile connector (JSON).

The path has moved and the API is mid-transition (V1 at /ords/fara/r/fara_ws/api/
alongside legacy f?p=API:). Endpoints are constants to CONFIRM at --validate; if
they moved, change them here and nowhere else. Rate limit is 5 requests / 10s, so
spacing is 2.1s with 429 backoff. JSON shape is handled tolerantly (bare list,
{items,links}, or {data}) because the two surfaces differ.

Bulk download + parser remains the right future path for the full dataset; the
pure parser (fara_parse) already consumes either, so only this I/O layer swaps.
"""
import time
from urllib.parse import urljoin, urlparse
import requests
from wt.sources._base.client import BaseClient, retry_after_backoff
from wt.sources.fara.fara_parse import automap_columns
from wt.sources.fara.fara_resolver import FaraRegistrant, ShortForm

# CONFIRMED LIVE 2026-06-05 (efile.fara.gov ORDS v1; capitalized paths, Active filter).
# Registrants is a whole-dataset pull; FP + short-forms are PER registration number
# (`{reg}` is required by the API — the bare path 404s), fetched only for matched firms.
BASE = "https://efile.fara.gov"
PIN_NETLOC = urlparse(BASE).netloc      # pagination is followed only on this host over https
REGISTRANTS = "/api/v1/Registrants/json/Active"                       # whole dataset
FOREIGN_PRINCIPALS = "/api/v1/ForeignPrincipals/json/Active/{reg}"    # per reg number
SHORT_FORMS = "/api/v1/ShortFormRegistrants/json/Active/{reg}"        # per reg number


def _on_pin(url):
    """True for an https URL on PIN_NETLOC: the rule for a links.next URL and for a redirect target."""
    u = urlparse(url)
    return u.scheme == "https" and u.netloc == PIN_NETLOC


class _PinnedSession(requests.Session):
    """The session FaraClient builds for itself: it refuses a redirect off https://efile.fara.gov
    before the target is requested. requests follows a 3xx by itself, to any host or scheme;
    ``get_redirect_target`` is what its ``resolve_redirects`` reads before each hop."""

    def get_redirect_target(self, resp):
        target = super().get_redirect_target(resp)
        if target is not None:
            absolute = urljoin(resp.url, target)
            if not _on_pin(absolute):
                raise RuntimeError(
                    f"FARA redirect refused off-host/insecure target: {absolute} "
                    f"(pinned to https://{PIN_NETLOC}; an http:// downgrade is rejected)")
        return target


def _items(payload):
    """Return (rows, next_url). Tolerates the live ORDS envelope
    ({NAME:{"ROW":[...]}} / {"ROWSET":{"ROW":[...]}}, single ROW may be a dict)
    as well as list / {items,links} / {data}."""
    if isinstance(payload, list):
        return payload, None
    if isinstance(payload, dict):
        for v in payload.values():                      # ORDS: outer key -> {"ROW": [...]}
            if isinstance(v, dict) and "ROW" in v:
                row = v["ROW"]
                return (row if isinstance(row, list) else [row]), None
        rows = payload.get("items") or payload.get("data") or []
        nxt = None
        for link in payload.get("links", []) or []:
            if link.get("rel") == "next":
                nxt = link.get("href")
        return rows, nxt
    return [], None


class FaraClient(BaseClient):
    """Transport (pacing + retry loop) delegates to BaseClient; everything
    fara-specific (5 tries, 2.1s spacing, 429/503 with Retry-After backoff,
    the FARA exhaust message, Accept header) is passed as parameters.

    sleep/clock are late-binding closures over this module's ``time`` global
    (not bound references) so test harnesses that monkeypatch
    ``fara_client.time`` keep working exactly as before."""

    def __init__(self, min_interval=2.1, session=None, timeout=60):
        super().__init__(
            session=session or _PinnedSession(),   # falsy -> the pinned session (original `or`)
            min_interval=min_interval, timeout=timeout,
            tries=5, retry_statuses=(429, 503),
            backoff=retry_after_backoff(10),
            exhaust_template="FARA GET failed after {tries} tries: {url}",
            headers={"Accept": "application/json"},
            sleep=lambda d: time.sleep(d),
            clock=lambda: time.monotonic())

    # _get is inherited from BaseClient: calls session.get(url, timeout=...)
    # with NO params kwarg (fara never sends params), default tries=5.

    def _dataset(self, path, cap_pages=200):
        url, rows = BASE + path, []
        for _ in range(cap_pages):
            page = self._get(url)
            items, nxt = _items(page)
            rows.extend(items)
            if not nxt:
                break
            url = nxt if nxt.startswith("http") else BASE + nxt
            if not _on_pin(url):
                raise RuntimeError(
                    f"FARA pagination refused off-host/insecure next URL: {url} "
                    f"(pinned to https://{PIN_NETLOC}; an http:// downgrade is rejected)")
        keys = list(rows[0].keys()) if rows else []
        return rows, keys

    def _dataset_for(self, template, reg, tries=8):
        """Per-registration-number fetch. The FP/short-form endpoints intermittently
        return HTTP 404 ({Success:false, "Unable to retrieve data set"}) under load
        even when rows exist (observed ~50% flake, alternating 200/404), so a 404 is
        retried; only a 404 that persists across all tries is accepted as a genuine
        empty set for that registrant."""
        url = BASE + template.format(reg=reg)
        for _ in range(tries):
            try:
                page = self._get(url)
            except requests.HTTPError as e:
                if getattr(e.response, "status_code", None) == 404:
                    continue                       # flaky 404 — retry (spacing in _get)
                raise
            rows, _ = _items(page)
            return rows, (list(rows[0].keys()) if rows else [])
        return [], []

    def registrants(self):
        return self._dataset(REGISTRANTS)

    def foreign_principals_for(self, reg):
        return self._dataset_for(FOREIGN_PRINCIPALS, reg)

    def short_forms_for(self, reg):
        return self._dataset_for(SHORT_FORMS, reg)

    @staticmethod
    def to_shortforms(rows, keys):
        """Build ShortForm(name, reg_number, primary_registrant). Lobbyist name is
        a combined Last/First if present, else a generic name column."""
        m = automap_columns(keys)
        last_k = next((k for k in keys if "last" in k.lower() and "name" in k.lower()), None)
        first_k = next((k for k in keys if "first" in k.lower() and "name" in k.lower()), None)
        name_k = next((k for k in keys if "name" in k.lower()), None)
        # live JSON uses REG_NUMBER / REGISTRANT_NAME, which automap's bulk-CSV
        # vocabulary ('registration number') doesn't fully reach.
        reg_k = m.get("reg_number") or next(
            (k for k in keys if k.lower().replace("_", "") in ("regnumber", "registrationnumber")), None)
        prim_k = m.get("registrant_name") or next(
            (k for k in keys if "registrant" in k.lower() and "name" in k.lower()), None)
        out = []
        for r in rows:
            if last_k:
                nm = f"{r.get(last_k,'') or ''}, {r.get(first_k,'') if first_k else ''}".strip().strip(",").strip()
            else:
                nm = str(r.get(name_k, "") or "").strip()
            reg = str(r.get(reg_k, "") or "").strip() if reg_k else ""
            prim = str(r.get(prim_k, "") or "").strip() if prim_k else ""
            if nm and reg:
                out.append(ShortForm(name=nm, reg_number=reg, primary_registrant=prim))
        return out

    @staticmethod
    def to_foreign_principals(rows):
        """Rename live FP fields (REG_NUMBER / FP_NAME / COUNTRY_NAME) into the
        bulk-CSV header vocabulary that fara_parse.automap_columns expects, so the
        frozen parser/extract path consumes them unchanged. (The live FP endpoint
        carries no fees/services columns.)"""
        return [{"Registration_Number": str(r.get("REG_NUMBER", "") or "").strip(),
                 "Foreign Principal": str(r.get("FP_NAME", "") or "").strip(),
                 "Country": str(r.get("COUNTRY_NAME", "") or "").strip()}
                for r in rows]

    @staticmethod
    def to_registrants(rows, keys):
        m = automap_columns(keys)
        status_key = next((k for k in keys if "status" in k.lower()), None)
        # live Active JSON names the firm 'Name' (no 'registrant' token) and splits
        # the street across Address_1/Address_2 — automap reaches neither cleanly.
        name_key = m.get("registrant_name") or next(
            (k for k in keys if k.lower() == "name"
             or ("registrant" in k.lower() and "name" in k.lower())), None)
        kfind = lambda *names: next((k for k in keys if k.lower() in names), None)
        addr2_key, city_key, state_key, zip_key = (
            kfind("address_2", "address2"), kfind("city"), kfind("state"), kfind("zip", "zipcode"))
        out = []
        for r in rows:
            g = lambda k: str(r.get(m.get(k), "") or "").strip() if m.get(k) else ""
            gk = lambda k: str(r.get(k, "") or "").strip().strip(",").strip() if k else ""
            name = str(r.get(name_key, "") or "").strip() if name_key else g("registrant_name")
            # assemble full mailing address: street[, suite], City, State Zip
            parts = [p for p in (g("address"), gk(addr2_key), gk(city_key)) if p]
            tail = " ".join(p for p in (gk(state_key), gk(zip_key)) if p)
            if tail:
                parts.append(tail)
            address = ", ".join(parts)
            out.append(FaraRegistrant(
                reg_number=g("reg_number"), name=name,
                address=address, reg_date=g("reg_date"), term_date=g("term_date"),
                status=str(r.get(status_key, "") or "").strip() if status_key else "Active"))
        return [r for r in out if r.reg_number and r.name]
