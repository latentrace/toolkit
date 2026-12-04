"""UK Find Case Law (The National Archives) Atom feed transport. Catalogue row LEGAL-27.

Find Case Law publishes the judgments of the senior courts and tribunals of England and Wales
since 2001 (Tier A at the custodian). Its Atom feed answers a full-text query with one page of
index entries (title, court, neutral citation, date, link), 50 to a page, newest first. This
client reads the feed and nothing else: it never fetches a judgment, because the Open Justice
Licence allows re-use with attribution but no computational analysis of the judgments without the
transactional licence. Operator guide: docs/sources/UKFCL_README.md.

Shape, read from the desk's own captures (a keyless sweep):

  GET https://caselaw.nationalarchives.gov.uk/atom.xml?query=%22<phrase>%22[&page=N]
  -> <feed> with <entry> children; <link rel="next"> while more pages remain and
     <link rel="last" href="...&page=N"> naming the final page (page=0 for an empty result).

The query MUST be a quoted phrase: bare words return word soup. Keyless. Pacing: one request a second.
"""
import time
import urllib.parse

from wt.sources._base.rawcache import PacedClient

API = "https://caselaw.nationalarchives.gov.uk/atom.xml"
# The control a run must pass first: a phrase the senior courts print weekly.
PROBE_PHRASE = "Supreme Court"
PROBE_MIN = 20


def feed_url(phrase, page=1, base=API):
    """The feed URL for a quoted-phrase query. A double quote inside the phrase is dropped, so
    the phrase stays one phrase; page 1 carries no page parameter, as the site's own links do."""
    q = '"%s"' % " ".join((phrase or "").replace('"', " ").split())
    params = {"query": q}
    if int(page) > 1:
        params["page"] = int(page)
    return base + "?" + urllib.parse.urlencode(params)


class UkfclClient(PacedClient):
    """Keyless, paced, bounded client. Inject ``fetch`` in tests; the default is urllib."""

    def __init__(self, fetch=None, min_interval=1.0, timeout=60, tries=4, sleep=time.sleep,
                 clock=time.monotonic, base=API):
        super().__init__(fetch=fetch, min_interval=min_interval, timeout=timeout, tries=tries,
                         sleep=sleep, clock=clock,
                         headers={"Accept": "application/atom+xml, application/xml;q=0.9"})
        self.base = base

    def feed(self, phrase, page=1):
        """The Atom bytes of one page of results for the quoted phrase. Bytes, not text: the
        parser decodes them strictly, so a reply in another encoding is refused and not repaired."""
        return self.get_bytes(feed_url(phrase, page, self.base))
