"""Look up existing Internet Archive copies of the pages a package cites. Lookup only.

    python3 tools/citation_register.py lookup <briefing.md> [--ledger <annex.md> ...]
        [--wait-for-probe MINUTES [--wait-cap MINUTES]]

Why this exists. A lookup that writes "ratelimited" for a URL and moves on records a throttled
request as if it were an answer, and the copies the archive holds go unfound. Here a throttle is
never an answer: a throttled row is deferred and asked again on the
next run, and only the archive's own reply (a copy, or no copy) resolves a row.

The rules, each pinned by tests/test_citation_register.py:

1. Lookup only. The client reaches the CDX API (``CDX``) and the availability API (``API``) and
   nothing else, so no run can create a capture. A new capture is public: anyone who looks up the
   URL sees it, and before the partner publishes that can show a subject which pages are being
   read. Public capture belongs at publication, as its own reviewed run
   (docs/sources/WAYBACK_README.md, "separate run, separate review"). The lookup query itself is
   not published.
2. CDX first, the availability API only when CDX errors. On
   2026-10-25 and 2026-10-26 the availability API walled the keyboard's address three times, for
   four to six hours each, with an instant 429 and no Retry-After, while the CDX API answered 200
   through every wall (the README's hazard lines of those dates). The CDX query asks for the
   newest capture with status 200: ``limit=-1``, since the CDX server counts a negative limit
   from the end of the index and ``limit=1`` is the oldest capture (checked live on 2026-10-26).
   The row's archive URL is built from the capture's own ``original``, as the availability API
   builds ``closest.url``. The fallback runs when CDX exhausts its tries on a 429 or 5xx, answers
   another error status, drops the connection or sends a body that is not JSON; the row's
   ``detail`` names the route that answered. A CDX reply of another shape stops the run (rule 6):
   a changed contract is for a person to read, not for the fallback to hide. CDX's own rate
   behaviour is unmeasured, so the pacing of rule 4 is unchanged.
3. A known-answer probe first. A page the archive certainly holds is looked up before any row; if
   it does not come back with a copy, the run stops and writes no row, because every "none" it
   would write is void (probe missed, the zero is void). With ``wait_for_probe`` the
   probe is one request per route, sent again every that many minutes until it is clean, up to
   ``wait_cap`` minutes (``WAIT_CAP``, five hours: the walls seen lasted four to six); each probe
   logs its time and status, and a cap that passes stops the run, resumable. A probe that sees a
   429 is a wall, resumable, with the wait advice (``WAIT_ADVICE``); a probe that cannot connect
   without having seen one is a network failure (rule 7), unless a wall was already seen this
   run, in which case the archive is dropping connections and the wait goes on.
4. Pace, back off, stay slow. Requests are ``base_interval`` apart: 4 s by default, about 15 a
   minute, the rate past which the archive has been seen to block a client for five minutes
   (cirosantilli.com/wayback-machine-rate-limit, an observation, not a published limit), and never
   under 1 s (the README's etiquette). A 429 or 5xx is retried after the server's Retry-After
   (seconds or an HTTP date) or else the next step of ``STEPS``, whose last step outlasts that
   block; every throttle doubles the interval for the rest of the run, up to ``MAX_INTERVAL``, and
   ``RELAX_AFTER`` clean answers in a row halve it back toward the base. A Retry-After longer than
   ``MAX_WAIT`` is not waited out: the run stops, resumable, and the row stays unasked.
5. A throttle is not an answer. A row still throttled after its tries, or cut off by the network,
   is ``deferred``, never ``none``. A 429 or 5xx seen on the way to a dropped connection counts as
   the throttle, not the drop: on 2026-10-25 the wall answered 429 and then reset connections, and
   the probe called that the VPN. ``WALL_AFTER`` deferred rows in a row stop the run: the archive
   is walling and more requests only extend the wall. Every answered row is written as it lands,
   so the next run asks only the deferred and unasked rows. A run that ends with any row still
   open (``RunResult.open``), deferred or not yet asked, is resumable, wall or not.
6. The response shape is checked on every reply: a CDX reply is ``[]`` or a header row of
   ``CDX_FIELDS`` over rows of three strings, and an availability reply is url plus
   archived_snapshots; a reply of any
   other shape stops the run.
7. archive.org resets the ProtonVPN exit range, and the sandbox proxies block it (README hazards;
   the device shell's proxy answered 403 on 2026-10-24). A connection error on the probe stops the
   run with that hint rather than writing a run of deferred rows.
8. ``none`` means the Internet Archive holds no copy, not that the page was never archived. There
   is no archive.today fallback (README, 2026-09-21): a page with no copy is kept as a held copy.

Stdlib plus the house transport (wt.sources._base.client); the live session is requests, imported
lazily by BaseClient, so tests run on fakes with no network. ASCII-only log lines.
"""
from __future__ import annotations

import csv
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from wt.sources._base.client import BaseClient, retry_on

CDX = "https://web.archive.org/cdx/search/cdx"
CDX_FIELDS = ["timestamp", "statuscode", "original"]
CDX_PARAMS = {"limit": "-1", "fl": ",".join(CDX_FIELDS), "filter": "statuscode:200",
              "output": "json"}
API = "https://archive.org/wayback/available"   # the fallback (rule 2)
from wt.sources._base.rawcache import user_agent  # F10: the user agent is the user's
UA = user_agent()
PROBE_URL = "https://www.example.com/"

MIN_INTERVAL = 1.0           # the README's etiquette: no more than one request a second
DEFAULT_INTERVAL = 4.0       # about 15 a minute (rule 4)
MAX_INTERVAL = 30.0
STEPS = (30.0, 120.0, 330.0)  # waits before the 2nd, 3rd and 4th try when no Retry-After is sent
TRIES = len(STEPS) + 1
MAX_WAIT = 600.0
RELAX_AFTER = 25
WALL_AFTER = 3
TIMEOUT = 30
WAIT_CAP = 300.0             # minutes; the three walls of 2026-10-25/26 lasted four to six hours
WAIT_ADVICE = ("the archive is walling this address; the walls seen on 2026-10-25 and 2026-10-26 "
               "lasted four to six hours; run again later, or run with --wait-for-probe 30 to "
               "probe every 30 minutes until it lifts")

RESOLVED = ("found", "none", "error", "skipped")
CKPT_COLS = ["url", "outcome", "archive_url", "archive_timestamp", "archive_status",
             "http_status", "detail", "looked_up_at"]


class Stop(Exception):
    """The run cannot go on; nothing is written for the row in hand."""

    def __init__(self, message: str, resumable: bool = False):
        super().__init__(message)
        self.resumable = resumable


class _WaitTooLong(Exception):
    def __init__(self, seconds: float):
        super().__init__("Retry-After %.0f s" % seconds)
        self.seconds = seconds


def is_http(url: str) -> bool:
    try:
        return urlparse(url or "").scheme in ("http", "https") and bool(urlparse(url).netloc)
    except ValueError:
        return False


def retry_after_seconds(value, now: datetime) -> Optional[float]:
    """Retry-After as seconds: a delay ("120") or an HTTP date. None when absent or unreadable."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - now).total_seconds())


def schema_ok(js) -> bool:
    """The availability API's shape (rule 6)."""
    if not isinstance(js, dict) or "url" not in js:
        return False
    snaps = js.get("archived_snapshots")
    if not isinstance(snaps, dict):
        return False
    if snaps:
        closest = snaps.get("closest")
        if not isinstance(closest, dict):
            return False
        if {"url", "timestamp", "status", "available"} - set(closest):
            return False
    return True


def cdx_ok(js) -> bool:
    """The CDX API's shape (rule 6): ``[]``, or the header row over rows of three strings."""
    if not isinstance(js, list):
        return False
    if not js:
        return True
    if js[0] != CDX_FIELDS:
        return False
    return all(isinstance(r, list) and len(r) == len(CDX_FIELDS)
               and all(isinstance(x, str) for x in r) for r in js[1:])


def _status_of(exc) -> Optional[int]:
    resp = getattr(exc, "response", None)
    code = getattr(resp, "status_code", None)
    return code if isinstance(code, int) else None


def _why(exc, tries: int) -> str:
    """What CDX did, for the row's detail when the availability API answers instead."""
    code = _status_of(exc)
    if code is not None:
        return "HTTP %d" % code
    if isinstance(exc, ValueError):
        return "not JSON"
    if isinstance(exc, RuntimeError):
        return "no answer after %d tries" % tries
    return "network: %s" % type(exc).__name__


class LookupClient(BaseClient):
    """CDX first, then the availability API, on the house transport with adaptive pacing."""

    def __init__(self, session=None, *, base_interval: float = DEFAULT_INTERVAL,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic,
                 now: Optional[Callable[[], datetime]] = None):
        if base_interval < MIN_INTERVAL:
            raise ValueError("base_interval below %.1f s breaks the archive's etiquette" % MIN_INTERVAL)
        super().__init__(session, min_interval=base_interval, timeout=TIMEOUT, tries=TRIES,
                         retryable=retry_on({429}, any_5xx=True), backoff=self._backoff_for,
                         exhaust_template="archive lookup failed after {tries} tries",
                         headers={"User-Agent": UA}, sleep=sleep, clock=clock)
        self.base_interval = base_interval
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.clean = 0
        self.throttles = 0
        self.requests = 0
        self.fallbacks = 0
        self.saw_throttle: Optional[int] = None   # a 429 or 5xx met on the row in hand (rule 5)
        self.cdx_why = ""                          # why the row in hand left CDX for the fallback

    def widen(self) -> None:
        self.throttles += 1
        self.clean = 0
        self.min_interval = min(MAX_INTERVAL, self.min_interval * 2)

    def _backoff_for(self, attempt: int, response) -> float:
        code = getattr(response, "status_code", None)
        if isinstance(code, int):
            self.saw_throttle = code
        self.widen()
        headers = getattr(response, "headers", None) or {}
        wait = retry_after_seconds(headers.get("Retry-After"), self._now())
        if wait is not None and wait > MAX_WAIT:
            raise _WaitTooLong(wait)
        if wait is None:
            wait = STEPS[min(attempt, len(STEPS) - 1)]
        return min(MAX_WAIT, max(wait, self.min_interval))

    def _settled(self) -> None:
        self.clean += 1
        if self.clean >= RELAX_AFTER and self.min_interval > self.base_interval:
            self.min_interval = max(self.base_interval, self.min_interval / 2)
            self.clean = 0

    def cdx(self, url: str, tries: Optional[int] = None):
        self.requests += 1
        return self._get(CDX, params=dict(CDX_PARAMS, url=url), tries=tries)

    def availability(self, url: str, tries: Optional[int] = None):
        self.requests += 1
        return self._get(API, params={"url": url}, tries=tries)

    def lookup(self, url: str, tries: Optional[int] = None) -> Tuple[str, Any]:
        """One row: CDX, then the availability API only when CDX errors (rule 2).

        Returns (route, payload); ``cdx_why`` holds the CDX error behind a fallback."""
        if not is_http(url):
            raise ValueError("not an http(s) URL")
        self.saw_throttle = None
        self.cdx_why = ""
        try:
            js = self.cdx(url, tries=tries)
        except (OSError, RuntimeError, ValueError) as exc:
            self.cdx_why = _why(exc, tries or TRIES)
            code = _status_of(exc)
            if code is not None and (code == 429 or code >= 500):
                # a single try never reaches _backoff_for, so the throttle is remembered here
                # before the fallback can drop the connection (rule 5)
                self.saw_throttle = code
            self.fallbacks += 1
            js = self.availability(url, tries=tries)
            self._settled()
            return "availability", js
        self._settled()
        return "cdx", js


@dataclass
class RunResult:
    asked: int = 0
    counts: Dict[str, int] = field(default_factory=dict)
    stopped: str = ""
    resumable: bool = False
    open: int = 0                # URLs still unresolved after the run: deferred or not yet asked
    probe: str = ""
    probes: int = 0              # probe lookups sent (more than one only while waiting out a wall)
    interval: float = DEFAULT_INTERVAL
    throttles: int = 0


def load_checkpoint(path: Path) -> Dict[str, dict]:
    """The latest row per URL (a later row replaces an earlier one)."""
    out: Dict[str, dict] = {}
    if not path.exists():
        return out
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("url"):
                out[row["url"]] = row
    return out


def _append(path: Path, row: dict) -> None:
    new = not path.exists()
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CKPT_COLS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in CKPT_COLS})


def _stamp(client: LookupClient) -> str:
    return client._now().replace(microsecond=0).isoformat()


def _ask(client: LookupClient, url: str, tries: Optional[int] = None) -> dict:
    """One row's lookup. Raises Stop when the run must end without writing the row."""
    row = {"url": url, "looked_up_at": _stamp(client)}
    n = tries or TRIES
    try:
        route, js = client.lookup(url, tries=tries)
    except _WaitTooLong as exc:
        raise Stop("the archive asked to wait %.0f s; the row stays unasked, run again later"
                   % exc.seconds, resumable=True)
    except ValueError as exc:            # the body was not JSON (or the request was malformed)
        raise Stop("the archive's reply did not parse as JSON, or the request was refused as "
                   "malformed (%s)" % type(exc).__name__)
    except OSError as exc:               # requests' HTTPError, ConnectionError and Timeout are OSErrors
        code = _status_of(exc)
        dropped = code is None and client.saw_throttle is not None
        if dropped:
            code = client.saw_throttle
        after = " (after cdx: %s)" % client.cdx_why if client.cdx_why else ""
        if code is not None and (code == 429 or code >= 500):
            client.widen()
            detail = ("throttled (HTTP %d), then the connection dropped" % code if dropped
                      else "throttled after %d tries" % n)
            row.update(outcome="deferred", http_status=str(code), detail=detail + after)
        elif code is not None:
            row.update(outcome="error", http_status=str(code),
                       detail="HTTP %d from the API" % code + after)
        else:
            row.update(outcome="deferred", detail="network: %s" % type(exc).__name__ + after)
        return row
    except RuntimeError:                 # the transport's loop ran out on non-error statuses
        row.update(outcome="deferred", detail="no answer after %d tries" % n)
        return row
    if route == "cdx":
        if not cdx_ok(js):
            raise Stop("the CDX reply has an unexpected shape: %r" % (str(js)[:200],))
        hits = js[1:]
        if hits:
            ts, status, original = hits[-1]
            row.update(outcome="found", archive_url="http://web.archive.org/web/%s/%s" % (ts, original),
                       archive_timestamp=ts, archive_status=status, http_status="200", detail="cdx")
        else:
            row.update(outcome="none", http_status="200",
                       detail="no Internet Archive copy (IA-scoped); cdx")
        return row
    if not schema_ok(js):
        raise Stop("the archive's reply has an unexpected shape: %r" % (str(js)[:200],))
    via = "availability after cdx: %s" % client.cdx_why
    closest = (js.get("archived_snapshots") or {}).get("closest") or {}
    if closest.get("url"):
        row.update(outcome="found", archive_url=str(closest.get("url", "")),
                   archive_timestamp=str(closest.get("timestamp", "")),
                   archive_status=str(closest.get("status", "")), http_status="200", detail=via)
    else:
        row.update(outcome="none", http_status="200",
                   detail="no Internet Archive copy (IA-scoped); " + via)
    return row


def run(urls: Iterable[str], checkpoint: Path, client: LookupClient, *,
        probe_url: str = PROBE_URL, max_rows: Optional[int] = None,
        wait_for_probe: Optional[float] = None, wait_cap: float = WAIT_CAP,
        log: Callable[[str], None] = print) -> RunResult:
    """Look up every URL the checkpoint has not resolved, after the probe. Appends to checkpoint.

    ``wait_for_probe`` (minutes) sends the probe again at that interval until it is clean, up to
    ``wait_cap`` minutes (rule 3)."""
    checkpoint = Path(checkpoint)
    seen = set()
    ordered: List[str] = []
    for u in urls:
        u = (u or "").strip()
        if u and u not in seen:
            seen.add(u)
            ordered.append(u)
    done = load_checkpoint(checkpoint)
    res = RunResult()
    for u in ordered:
        if not is_http(u) and done.get(u, {}).get("outcome") != "skipped":
            row = {"url": u, "outcome": "skipped", "detail": "not an http(s) URL; never sent",
                   "looked_up_at": _stamp(client)}
            _append(checkpoint, row)
            done[u] = row
    unresolved = [u for u in ordered if done.get(u, {}).get("outcome") not in RESOLVED]
    pending = unresolved[:max_rows] if max_rows is not None else unresolved
    log("%d of %d URLs unresolved; asking %d this run" % (len(unresolved), len(ordered), len(pending)))
    res.open = len(unresolved)
    if not pending:
        res.probe = "not needed"
        return res
    try:
        return _run(pending, checkpoint, client, probe_url, log, res, wait_for_probe, wait_cap)
    finally:
        res.interval = client.min_interval
        res.throttles = client.throttles
        latest = load_checkpoint(checkpoint)
        res.open = sum(1 for u in ordered if latest.get(u, {}).get("outcome") not in RESOLVED)


def _probe(client: LookupClient, probe_url: str, log: Callable[[str], None], res: RunResult,
           every: Optional[float], cap: float) -> Optional[dict]:
    """The known-answer probe (rule 3): once, or once per ``every`` minutes until it is clean, up
    to ``cap`` minutes. Returns the probe's row, or None with ``res.stopped`` set."""
    started = client._clock()
    walled_before = False
    while True:
        try:
            probe = _ask(client, probe_url, tries=1 if every else None)
        except Stop as exc:
            res.stopped, res.probe, res.resumable = "probe: %s" % exc, "failed", exc.resumable
            log("STOP " + res.stopped)
            return None
        res.probes += 1
        if probe["outcome"] == "found":
            return probe
        network = probe["outcome"] == "deferred" and probe.get("detail", "").startswith("network")
        walled = probe["outcome"] == "deferred" and not network
        status = ("HTTP %s" % probe["http_status"]) if probe.get("http_status") else probe.get("detail", "")
        if every and (walled or (network and walled_before)):
            walled_before = True
            waited = (client._clock() - started) / 60.0
            if waited >= cap:
                res.probe = probe["outcome"]
                res.stopped = ("probe: still walled after %.0f min (%d probes, the last %s); the "
                               "wait cap of %.0f min has passed; run again later"
                               % (waited, res.probes, status, cap))
                res.resumable = True
                log("STOP " + res.stopped)
                return None
            log("probe %s: %s; next probe in %.0f min (%.0f of %.0f min waited)"
                % (_stamp(client), status, every, waited, cap))
            client._sleep(every * 60.0)
            continue
        res.probe = probe["outcome"]
        if network:
            res.stopped = ("probe: could not reach archive.org (%s). archive.org resets VPN exit "
                           "ranges, and sandbox proxies block it outright: run from the terminal "
                           "lane with the VPN off or archive.org split-tunnelled" % probe["detail"])
        elif walled:
            res.stopped = "probe: throttled (%s); %s" % (status, WAIT_ADVICE)
            res.resumable = True
        else:
            res.stopped = ("probe: the known-answer page came back '%s', so no zero this run could "
                           "write would mean anything" % probe["outcome"])
        log("STOP " + res.stopped)
        return None


def _run(pending: List[str], checkpoint: Path, client: LookupClient, probe_url: str,
         log: Callable[[str], None], res: RunResult, wait_for_probe: Optional[float],
         wait_cap: float) -> RunResult:
    if not is_http(probe_url):
        res.stopped, res.probe = "probe: %r is not an http(s) URL" % probe_url, "failed"
        log("STOP " + res.stopped)
        return res
    probe = _probe(client, probe_url, log, res, wait_for_probe, wait_cap)
    if probe is None:
        return res
    res.probe = "found %s" % probe.get("archive_timestamp", "")
    log("probe OK: %s has a copy (%s)" % (probe_url, probe.get("archive_timestamp", "")))

    streak = 0
    for u in pending:
        try:
            row = _ask(client, u)
        except Stop as exc:
            res.stopped, res.resumable = str(exc), exc.resumable
            log("STOP " + res.stopped)
            break
        _append(checkpoint, row)
        res.asked += 1
        res.counts[row["outcome"]] = res.counts.get(row["outcome"], 0) + 1
        streak = streak + 1 if row["outcome"] == "deferred" else 0
        if streak >= WALL_AFTER:
            res.stopped = ("the archive is walling: %d rows in a row deferred; answered rows are "
                           "kept, run again later to ask the rest" % streak)
            res.resumable = True
            log("STOP " + res.stopped)
            break
    return res
