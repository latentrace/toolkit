"""CourtListener REST v4 client. Free token (env COURTLISTENER_TOKEN) raises the
rate limit via the Authorization: Token header — works without one, just slower.

  search:  GET /search/?q="case"&type=r   -> RECAP dockets
  docket:  GET /dockets/{id}/
  parties: GET /parties/?docket={id}      -> parties (with nested attorneys)

Not exercised in the build sandbox (no courtlistener.com egress). First live run
is the validation gate: a known case must resolve to a docket.

Transport (the pace + retry loop) delegates to wt.sources._base.client.BaseClient
with court's exact policy: GET, tries=4, min_interval=1.0, retry on
{429, 502, 503}, linear 3*(attempt+1) backoff, and
RuntimeError(f"CourtListener GET failed: {url}") on exhaustion. ``time`` stays a
module-level name resolved at call time (via the sleep/clock lambdas below) so
harnesses can monkeypatch wt.sources.court.court_client.time, exactly as before.
"""
import os
import time
from urllib.parse import quote, urlparse
from wt.sources._base.client import BaseClient, linear_backoff
from wt.sources.court.court_resolver import Docket
from wt.sources.court.court_parse import normalize_docket, normalize_party, normalize_attorney

BASE = "https://www.courtlistener.com/api/rest/v4"
PIN_NETLOC = urlparse(BASE).netloc      # pagination is followed only on this host over https


class CourtClient(BaseClient):
    def __init__(self, token=None, min_interval=1.0, session=None, timeout=60):
        token = token or os.environ.get("COURTLISTENER_TOKEN")
        super().__init__(
            session, min_interval, timeout, tries=4,
            retry_statuses=(429, 502, 503), backoff=linear_backoff(3),
            exhaust_template="CourtListener GET failed: {url}",
            headers={"Authorization": f"Token {token}"} if token else None,
            sleep=lambda d: time.sleep(d), clock=lambda: time.monotonic())

    def search_dockets(self, case_label):
        data = self._get(f"{BASE}/search/?q={quote(case_label)}&type=r")
        out = []
        for res in (data.get("results", []) or []):
            d = normalize_docket(res)
            if d["docket_id"]:
                out.append(Docket(d["docket_id"], d["case_name"], d["court"],
                                  d["docket_number"], d["date_filed"]))
        return out

    def parties_with_counsel(self, docket_id):
        """[(party_dict, [attorney_dict, ...]), ...] for a docket."""
        out, url = [], f"{BASE}/parties/?docket={docket_id}"
        while url:
            data = self._get(url)
            for p in (data.get("results", []) or []):
                party = normalize_party(p)
                atts = [normalize_attorney(a) for a in (p.get("attorneys") or [])]
                out.append((party, atts))
            nxt = data.get("next")
            if nxt:
                u = urlparse(nxt)
                if u.scheme != "https" or u.netloc != PIN_NETLOC:
                    raise RuntimeError(
                        f"CourtListener pagination refused off-host/insecure "
                        f"next URL: {nxt} (pinned to https://{PIN_NETLOC})")
            url = nxt
        return out
