"""Shared HTTP transport for the wt.sources.* clients.

This is the rate-limit + retry loop that was copied near-verbatim across the
six *_client.py files (court, edgar, fara, fec, gleif, usa), with every
point of divergence lifted into a parameter. NO behavior is "improved" — the
loop ordering is byte-for-byte the original semantics:

    for attempt in range(tries):
        wait = min_interval - (monotonic() - self._last)   # sleep BEFORE request
        if wait > 0: sleep(wait)
        r = session.<verb>(url, ..., timeout=timeout)
        self._last = monotonic()                            # _last AFTER response
        if r.status_code == 200: return r.json()
        [optional: 404 + allow_404_json -> return r.json() if body parses]
        if retryable(status) and attempt < tries - 1: sleep(backoff(attempt, r)); continue
        r.raise_for_status()        # no-op for non-error statuses -> loop again
    raise RuntimeError(fail message)

Divergence matrix (verified against the sources 2026-06-11):

  source  verb  tries  min_interval  retryable statuses        backoff
  ------  ----  -----  ------------  ------------------------  ----------------------------
  edgar   GET   4      0.12          429,500,502,503,504       linear 1.5*(attempt+1)
  court   GET   4      1.0           429,502,503               linear 3*(attempt+1)
  fara    GET   5      2.1           429,503                   Retry-After(default 10)+1
  fec     GET   4      0.5           429,502,503               linear 3*(attempt+1)
  gleif   GET   5      1.05          429 OR any >=500          429: Retry-After(5)+1; 5xx: linear 2
  usa     POST  4      0.4           429,502,503               linear 2*(attempt+1)

All seven exhaust with RuntimeError; the message text differs per source (and
fec/usa/gleif deliberately use the path, not the full URL — fec's URL would
leak the api_key). Use ``fail_message=`` per call or ``exhaust_template=`` on
the client to reproduce each message exactly.

Session call signatures are preserved for fake-session compatibility: the
``params``/``json`` kwargs are only forwarded when the caller passes them
(court/fara/fec call ``s.get(url, timeout=...)`` with no params kwarg at
all, while edgar/gleif always pass ``params=`` — even ``params=None``).
"""
import time

_UNSET = object()


def linear_backoff(factor):
    """``factor * (attempt + 1)`` seconds.

    Used by: edgar (factor 1.5), court (3), fec (3), usa (2), and the
    gleif >=500 branch (2).
    """
    def _backoff(attempt, response):
        return factor * (attempt + 1)
    return _backoff


def retry_after_backoff(default):
    """``float(response.headers.get("Retry-After", default)) + 1`` seconds.

    Used by: fara (default 10, on 429/503), gleif 429 branch (default 5).
    """
    def _backoff(attempt, response):
        return float(response.headers.get("Retry-After", default)) + 1
    return _backoff


def per_status_backoff(mapping, default):
    """Dispatch to a backoff callable by response status code.

    Used by: gleif — ``per_status_backoff({429: retry_after_backoff(5)},
    linear_backoff(2))`` reproduces its two-branch 429-vs-5xx backoff.
    """
    def _backoff(attempt, response):
        return mapping.get(response.status_code, default)(attempt, response)
    return _backoff


def retry_on(statuses=(), any_5xx=False):
    """Build a ``retryable(status_code) -> bool`` predicate.

    Used by: gleif — ``retry_on({429}, any_5xx=True)`` reproduces its
    ``status == 429 or status >= 500`` rule. The other six clients can pass
    their literal status sets via ``retry_statuses=`` instead.
    """
    statuses = frozenset(statuses)

    def _retryable(status_code):
        return status_code in statuses or (any_5xx and status_code >= 500)
    return _retryable


class BaseClient:
    """Composable transport base for all 7 source clients.

    Used by: court, edgar, fara, fec, gleif, usa (their *_client.py
    classes subclass or compose this and keep their own endpoint methods,
    auth/header policy, and response-shaping static helpers local).

    Parameters
    ----------
    session : injected session (tests pass fakes; live code passes None to
        get a real ``requests.Session`` — imported lazily so tests never need
        requests at all).
    min_interval, timeout : pacing + per-request timeout, as in the originals.
    tries : default attempt count (edgar/court/fec/usa 4; fara/gleif 5);
        overridable per call, as in the originals' ``_get(url, tries=...)``.
    retry_statuses : collection of retryable status codes (ignored when
        ``retryable`` is given).
    retryable : optional predicate ``status_code -> bool`` (gleif).
    backoff : callable ``(attempt, response) -> seconds`` slept before a
        retry. See linear_backoff / retry_after_backoff / per_status_backoff.
    exhaust_template : ``str.format`` template with ``{tries}`` / ``{url}``
        for the post-loop RuntimeError; per-call ``fail_message`` overrides it
        (fec/usa/gleif build path-based messages per call).
    headers : optional dict merged into ``session.headers`` (edgar UA,
        court token, fara/gleif Accept, usa Content-Type).
    sleep, clock : injectable for tests; default ``time.sleep`` /
        ``time.monotonic`` exactly as the originals.
    search_log, source, count_results : the per-job search log. When ``search_log`` (a ``searchlog.SearchLog``) is given, every
        request writes one row: ``ok``/``empty`` from ``count_results(payload)``
        (default ``searchlog.count_results``), with the envelope's own total in
        ``n_total`` (``searchlog.total_results``), ``rate-limited`` when the loop
        exhausts on a 429, ``error`` on any other raise. With no log the transport
        is byte-for-byte the original.
    """

    def __init__(self, session=None, min_interval=0.5, timeout=60, *,
                 tries=4, retry_statuses=(429, 502, 503), retryable=None,
                 backoff=None, exhaust_template="GET failed after {tries} tries: {url}",
                 headers=None, sleep=time.sleep, clock=time.monotonic,
                 search_log=None, source=None, count_results=None):
        if session is None:
            import requests  # lazy: tests always inject fakes
            session = requests.Session()
        self.s = session
        if headers:
            self.s.headers.update(headers)
        self.min_interval = min_interval
        self.timeout = timeout
        self.tries = tries
        self._retryable = retryable if retryable is not None else retry_on(retry_statuses)
        self._backoff = backoff if backoff is not None else linear_backoff(2)
        self._exhaust_template = exhaust_template
        self._sleep = sleep
        self._clock = clock
        self._last = 0.0
        self._search_log = search_log
        self._source = source or self.__class__.__name__
        self._count_results = count_results

    # -- the search log: a thin wrapper so the loop below stays the
    # original byte-for-byte; nothing here runs when no log is set.
    def _log_query(self, url, params, json, verdict, payload=None, note=""):
        log = self._search_log
        if log is None:
            return
        query = url
        if params is not _UNSET and params:
            query += " " + repr(params)
        if json is not _UNSET and json:
            query += " " + repr(json)
        n = total = None
        if verdict == "ok":
            from wt.sources._base.searchlog import total_results
            counter = self._count_results
            if counter is None:
                from wt.sources._base.searchlog import count_results as counter
            n = counter(payload)
            total = total_results(payload)    # the source's own total, beside the rows returned
            if n is not None:
                verdict = None            # let record() derive ok/empty from the count
        try:
            log.record(self._source, query, verdict=verdict, n_results=n, note=note, n_total=total)
        except ValueError:
            log.record(self._source, query, verdict="error", note="log: " + note)

    def _request(self, method, url, *, params=_UNSET, json=_UNSET, tries=None,
                 allow_404_json=False, fail_message=None):
        """One transport loop: pace, send, retry, raise. ``method`` is the
        session attribute name ('get' or 'post') so injected fake sessions
        keep their existing .get/.post interfaces.

        ``allow_404_json`` is for a search that returns 404 with a
        valid zero-result JSON envelope; honor it only when the body parses
        (checked AFTER the 200 branch and BEFORE the retry branch).
        """
        if self._search_log is None:
            return self._request_raw(method, url, params=params, json=json, tries=tries,
                                     allow_404_json=allow_404_json, fail_message=fail_message)
        last_status = [None]
        try:
            payload = self._request_raw(method, url, params=params, json=json, tries=tries,
                                        allow_404_json=allow_404_json, fail_message=fail_message,
                                        _last_status=last_status)
        except Exception as e:
            verdict = "rate-limited" if last_status[0] == 429 else "error"
            self._log_query(url, params, json, verdict,
                            note="HTTP %s: %s" % (last_status[0], e.__class__.__name__))
            raise
        self._log_query(url, params, json, "ok", payload)
        return payload

    def _request_raw(self, method, url, *, params=_UNSET, json=_UNSET, tries=None,
                     allow_404_json=False, fail_message=None, _last_status=None):
        tries = self.tries if tries is None else tries
        kwargs = {"timeout": self.timeout}
        if params is not _UNSET:
            kwargs["params"] = params
        if json is not _UNSET:
            kwargs["json"] = json
        send = getattr(self.s, method)
        for attempt in range(tries):
            wait = self.min_interval - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
            r = send(url, **kwargs)
            self._last = self._clock()
            if _last_status is not None:
                _last_status[0] = r.status_code
            if r.status_code == 200:
                return r.json()
            if allow_404_json and r.status_code == 404:
                try:
                    return r.json()
                except ValueError:
                    pass
            if self._retryable(r.status_code) and attempt < tries - 1:
                self._sleep(self._backoff(attempt, r))
                continue
            r.raise_for_status()
            # non-error, non-200 (e.g. 3xx): raise_for_status no-ops and the
            # loop simply tries again WITHOUT a backoff sleep — original
            # semantics in all 7 clients.
        if fail_message is None:
            fail_message = self._exhaust_template.format(tries=tries, url=url)
        raise RuntimeError(fail_message)

    def _get(self, url, params=_UNSET, tries=None, allow_404_json=False,
             fail_message=None):
        """GET transport. Used by: court, edgar, fara, fec, gleif.

        Omit ``params`` entirely to call ``session.get(url, timeout=...)``
        with no params kwarg (court/fara/fec); pass it — even as None — to
        forward it (edgar/gleif).
        """
        return self._request("get", url, params=params, tries=tries,
                             allow_404_json=allow_404_json,
                             fail_message=fail_message)

    def _post(self, url, json=_UNSET, tries=None, fail_message=None):
        """POST transport. Used by: usa (POST-only client)."""
        return self._request("post", url, json=json, tries=tries,
                             fail_message=fail_message)
