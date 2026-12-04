"""SEC enforcement releases: litigation releases and administrative proceedings. Catalogue row
LEGAL-06.

The SEC posts every litigation release (LR-nnnnn) and every administrative proceeding (release
and file number) on month listings at sec.gov, and the newest of each on an RSS feed (Tier A at
the custodian). This module reads both; it is a sibling of edgar_client (which serves EDGAR's
JSON APIs through `requests` under the golden round-trip contract) and rides the shared stdlib
transport instead. Operator guide: docs/sources/SEC-EDGAR_README.md, "Enforcement releases".

Shapes read from live pages on a local machine on 2026-09-30 (recon); the parsers
STOP on a departure:

  GET /enforcement-litigation/litigation-releases?year=YYYY&month=M[&page=N]
  GET /enforcement-litigation/administrative-proceedings?year=YYYY&month=M[&page=N]
      rows: <tr class="pr-list-page-row"> with <time datetime>, the respondents link, and
      "Release No." (and for proceedings "File Number:") subfields; 100 rows a page; the next
      page is the pager link with rel="next"; an empty month renders class="views-empty".
  GET /enforcement-litigation/litigation-releases/rss
  GET /enforcement-litigation/administrative-proceedings/rss
      RSS 2.0 items: title (respondents), link, pubDate, dc:creator (release number), guid.

SEC's fair-access policy asks for a descriptive User-Agent with an email and at most ten requests
a second: LT_SEC_UA (the EDGAR client's variable) is required, and the pace is five a
second. robots.txt allows these paths (it disallows /search/ and /cgi-bin, among others).
"""
import hashlib
import html
import os
import re
import time
import xml.etree.ElementTree as ET

from wt.sources._base.rawcache import PacedClient, SchemaMismatch
from wt.sources._base.searchlog import PagedResult
from wt.sources._base.xmlguard import Declaration, refuse_declarations

BASE = "https://www.sec.gov"
KINDS = {"lr": "/enforcement-litigation/litigation-releases",
         "ap": "/enforcement-litigation/administrative-proceedings"}
KIND_LABEL = {"lr": "litigation release", "ap": "administrative proceeding"}
COLUMNS = ["kind", "release_no", "file_no", "date", "respondents", "url", "source"]
DC = "{http://purl.org/dc/elements/1.1/}"
# Known answer (recon 2026-09-30): the January 2024 litigation-release listing.
PROBE = {"kind": "lr", "year": 2024, "month": 1, "release_no": "LR-25935",
         "respondent_words": 3,
         "respondents_sha256": "3779d14100787c71bc9b812f7446f61d60392387146b75c28e42db14b779dd56"}


def respondent_words(text):
    """The words of a respondents string as the probe compares them: upper case, punctuation dropped."""
    return re.sub(r"[^A-Z0-9]+", " ", (text or "").upper()).split()


def respondent_digest(words):
    return hashlib.sha256(" ".join(words).encode("utf-8")).hexdigest()


def probe_expectation(probe=None):
    """(word count, SHA-256) of the respondent the probe expects. A probe that carries the name gives its
    words' count and digest; one that carries `respondent_words` and `respondents_sha256` in the name's
    place gives those. A probe with neither expects nothing, and respondent_matches then refuses every row."""
    probe = PROBE if probe is None else probe
    if probe.get("respondents"):
        words = respondent_words(probe["respondents"])
        return len(words), respondent_digest(words)
    return int(probe.get("respondent_words") or 0), probe.get("respondents_sha256") or ""


def respondent_matches(text, probe=None):
    """True when the expected respondent's words stand together in `text`. The comparison is by digest of
    each run of that many words, so the expected name need not be written out. An empty `text` never
    matches, and neither does anything when the probe expects nothing."""
    n, want = probe_expectation(probe)
    words = respondent_words(text)
    return n > 0 and bool(want) and any(respondent_digest(words[i:i + n]) == want
                                        for i in range(len(words) - n + 1))

ROW_RE = re.compile(r'<tr class="pr-list-page-row">(.*?)</tr>', re.S)
TIME_RE = re.compile(r'<time datetime="([^"]+)"')
LINK_RE = re.compile(r"<div class='release-view__respondents'><a href='([^']+)'>(.*?)</a>", re.S)
SUB_RE = re.compile(r'view-table_subfield_label">\s*([^<]+?)\s*</span>\s*'
                    r'<span class="view-table_subfield_value">\s*([^<]*?)\s*</span>', re.S)
NEXT_RE = re.compile(r'<a[^>]*href="([^"]*page=(\d+)[^"]*)"[^>]*rel="next"', re.S)


def sec_user_agent(explicit=None):
    """The UA SEC requires: explicit, else LT_SEC_UA from the environment or the
    keyboard .env. ValueError when missing or lacking an email."""
    ua = explicit or os.environ.get("LT_SEC_UA")
    if not ua:
        from wt.graphdb._env import env
        ua = env("LT_SEC_UA")
    if not ua or "@" not in ua:
        raise ValueError("Set LT_SEC_UA to 'Name (email)'; SEC answers 403 to requests "
                         "without a descriptive User-Agent.")
    return ua


class EnforcementClient(PacedClient):
    def __init__(self, user_agent=None, fetch=None, min_interval=0.2, timeout=60, tries=4,
                 sleep=time.sleep, clock=time.monotonic, base=BASE):
        ua = user_agent if user_agent is not None else sec_user_agent()
        super().__init__(fetch=fetch, min_interval=min_interval, timeout=timeout, tries=tries,
                         sleep=sleep, clock=clock,
                         headers={"User-Agent": ua, "Accept": "text/html, application/rss+xml, */*"})
        self.base = base.rstrip("/")

    def listing_url(self, kind, year, month, page=0):
        if kind not in KINDS:
            raise ValueError("kind must be one of %s" % sorted(KINDS))
        url = "%s%s?year=%d&month=%d" % (self.base, KINDS[kind], int(year), int(month))
        return url + ("&page=%d" % page if page else "")

    def feed_url(self, kind):
        return "%s%s/rss" % (self.base, KINDS[kind])

    def month(self, kind, year, month, max_pages=10):
        """Every row of one month's listing, following rel=next. Returns (rows, pages_read); rows is
        a list that also says when rel=next was still set at max_pages (``capped``, ``stop_note``)."""
        rows, page = [], 0
        for _ in range(max_pages):
            text = self.get_text(self.listing_url(kind, year, month, page))
            got, nxt = parse_listing(text, kind)
            rows += got
            if nxt is None or nxt <= page:
                return PagedResult(rows, n_returned=len(rows), max_pages=max_pages), page + 1
            page = nxt
        return PagedResult(rows, capped=True, n_returned=len(rows), max_pages=max_pages), page

    def feed(self, kind):
        return parse_feed(self.get_text(self.feed_url(kind)), kind)

    def probe(self):
        rows, _ = self.month(PROBE["kind"], PROBE["year"], PROBE["month"])
        hits = [r for r in rows if r["release_no"] == PROBE["release_no"]
                and respondent_matches(r["respondents"])]
        return bool(hits), len(rows), hits[:1]


def _clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())


def parse_listing(text, kind):
    """(rows, next_page or None). A page with neither rows nor the empty-state marker is a
    SchemaMismatch STOP: the listing's markup changed."""
    blocks = ROW_RE.findall(text)
    if not blocks:
        if 'class="views-empty"' in text:
            return [], None
        raise SchemaMismatch("sec enforcement: listing has no pr-list-page-row and no views-empty")
    rows = []
    for b in blocks:
        t, link = TIME_RE.search(b), LINK_RE.search(b)
        subs = {_clean(k).rstrip(":").lower(): _clean(v) for k, v in SUB_RE.findall(b)}
        if not t or not link or "release no." not in subs:
            raise SchemaMismatch("sec enforcement: a listing row lacks its date, link or Release No.")
        href = html.unescape(link.group(1))
        rows.append({"kind": kind, "release_no": subs["release no."],
                     "file_no": subs.get("file number", ""), "date": t.group(1)[:10],
                     "respondents": _clean(link.group(2)),
                     "url": href if href.startswith("http") else BASE + href, "source": "listing"})
    m = NEXT_RE.search(text)
    return rows, (int(m.group(2)) if m else None)


def parse_feed(text, kind):
    # SEC's feeds carry no DTD. Refusing any DOCTYPE or ENTITY declaration before parsing closes
    # the external-entity and entity-expansion routes without a new dependency. expat reads the same
    # bytes the tree parser will, so a declaration in a UTF-16 feed is seen as well; a text search of a
    # lossy UTF-8 decode would not see it.
    data = text.encode("utf-8") if isinstance(text, str) else text
    try:
        refuse_declarations([data], "sec enforcement: feed")
    except Declaration as e:
        raise SchemaMismatch("sec enforcement: feed carries a DTD or entity declaration; refused") from e
    except ValueError as e:
        raise SchemaMismatch("sec enforcement: feed is not XML (%s)" % e) from e
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise SchemaMismatch("sec enforcement: feed is not XML (%s)" % e) from e
    items = root.findall("./channel/item")
    if root.tag != "rss" or root.find("./channel") is None:
        raise SchemaMismatch("sec enforcement: feed is not RSS 2.0")
    rows = []
    for it in items:
        rel = (it.findtext(DC + "creator") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not rel or not link:
            raise SchemaMismatch("sec enforcement: a feed item lacks dc:creator or link")
        rows.append({"kind": kind, "release_no": rel, "file_no": "",
                     "date": _rfc822_date(it.findtext("pubDate") or ""),
                     "respondents": " ".join((it.findtext("title") or "").split()),
                     "url": link, "source": "feed"})
    return rows


def _rfc822_date(s):
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except (TypeError, ValueError):
        return ""


def tokens(s):
    return set(re.findall(r"[A-Z0-9]+", (s or "").upper())) - {"AND", "THE", "OF", "INC", "LLC",
                                                               "LP", "LTD", "CO", "CORP"}


def screen(names, rows):
    """A name hits a release when every token of the name (legal forms dropped) is among the
    respondents' tokens. Returns (label, name, row) for each hit. A hit is a lead to read."""
    out = []
    idx = [(tokens(r["respondents"]), r) for r in rows]
    for label, name in names:
        want = tokens(name)
        if not want:
            continue
        out += [(label, name, r) for toks, r in idx if want <= toks]
    return out
