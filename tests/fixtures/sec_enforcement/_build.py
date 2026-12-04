"""Build the frozen SEC enforcement raw cache under tests/fixtures/sec_enforcement/raw/ (not a
test).

Synthetic. The pages are written here in the markup the parser reads: a month listing is a table
of `pr-list-page-row` rows, each with a `<time datetime>`, a respondents link and "Release No."
(and for proceedings "File Number:") subfields; a further page is the pager link with rel="next";
an empty month renders a `views-empty` cell; a feed is RSS 2.0 with dc:creator carrying the
release number. Every respondent is invented, from the demonstration case's cast, and the
release and file numbers sit in a fixture range (LR-9nnnn, 34-9nnnnn, 3-9nnnn). One number is
real: the January listing files a fixture respondent under the release number the client's probe
asks for. Nothing here was read from the live site.

    python3 tests/fixtures/sec_enforcement/_build.py
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "wt" / "sources").is_dir())
sys.path.insert(0, str(ROOT))

from wt.sources._base.rawcache import request_key, write_raw_cache  # noqa
from wt.sources.edgar.enforcement import EnforcementClient  # noqa

RAW = HERE / "raw"
SAMPLES = HERE / "samples"
PROBE_RELEASE = "LR-25935"          # the release number the client's probe asks for
PATHS = {"lr": "/enforcement-litigation/litigation-releases",
         "ap": "/enforcement-litigation/administrative-proceedings"}

ROW = """<tr class="pr-list-page-row">
  <td class="views-field views-field-field-publish-date"><time datetime="%(when)s" class="datetime">%(shown)s</time></td>
  <td class="views-field views-field-field-release-file-number"><div class='release-view__respondents'><a href='%(href)s'>%(respondents)s</a></div>
  <div class="view-table_subfield view-table_subfield_release_number">
    <span class="view-table_subfield_label">Release No.</span>
    <span class="view-table_subfield_value">%(release)s</span>
  </div>%(file)s
  </td>
</tr>
"""
FILE = """
  <div class="view-table_subfield view-table_subfield_file_number">
    <span class="view-table_subfield_label">File Number:</span>
    <span class="view-table_subfield_value">%s</span>
  </div>"""
NEXT = """<nav class="usa-pagination" role="navigation">
  <ul class="usa-pagination__list pager__items js-pager__items">
    <li class="usa-pagination__item usa-pagination__arrow">
      <a class="usa-pagination__link usa-pagination__next-page" aria-label="Next page" href="?year=%d&amp;month=%d&amp;page=%d" title="Go to next page" rel="next">Next</a>
    </li>
  </ul>
</nav>
"""
EMPTY = ('<tr class="odd"><td colspan="2" class="views-empty"><span class="no-results-text">'
         'No Results match the chosen filters.</span></td></tr>\n')
ITEM = """    <item>
      <title>%(respondents)s</title>
      <link>%(link)s</link>
      <description>%(respondents)s</description>
      <pubDate>%(pub)s</pubDate>
      <dc:creator>%(release)s</dc:creator>
      <guid isPermaLink="false">fixture-%(release)s</guid>
    </item>
"""

LR_JAN = [("2024-01-31T16:05:00Z", "Jan. 31, 2024", PROBE_RELEASE, "Harrow Mills Corp and Tobias Wrenfield"),
          ("2024-01-18T14:30:00Z", "Jan. 18, 2024", "LR-90002", "Merrowgate Marine LLC"),
          ("2024-01-09T11:00:00Z", "Jan. 9, 2024", "LR-90001", "Ines Varga")]
AP_SEP_0 = [("2024-09-27T12:52:00Z", "Sept. 27, 2024", "34-900005", "3-90005", "Dunmore Quay Loan Fund III LP"),
            ("2024-09-24T12:51:00Z", "Sept. 24, 2024", "34-900004", "3-90004", "Bartholomew Ixworth"),
            ("2024-09-19T09:15:00Z", "Sept. 19, 2024", "34-900003", "3-90003",
             "Ashgrove Kiln Services Ltd &amp; Ashgrove Kiln Group Ltd")]
AP_SEP_1 = [("2024-09-10T10:40:00Z", "Sept. 10, 2024", "34-900002", "3-90002", "Pennant Hollow Policy Inc"),
            ("2024-09-03T15:20:00Z", "Sept. 3, 2024", "IA-90001", "3-90001", "Quillmere GP LLC")]
LR_FEED = [("LR-90013", "Skerrowmere Ferry Operations Inc", "Wed, 30 Sep 2026 13:10:00 -0400"),
           ("LR-90012", "Teodor Hale", "Wed, 30 Sep 2026 12:40:00 -0400"),
           ("LR-90011", "Lindqvist Marine Engineering LLC and Avery Lindqvist", "Tue, 29 Sep 2026 17:45:00 -0400")]
AP_FEED = [("34-900013", "Harrow Mills Corp", "Wed, 30 Sep 2026 16:00:00 -0400"),
           ("34-900012", "Marisol Okafor", "Tue, 29 Sep 2026 11:30:00 -0400"),
           ("IA-90011", "Quillmere Capital Management LP", "Mon, 28 Sep 2026 09:05:00 -0400")]


def slug(release):
    return release.lower()


def listing(kind, rows, pager=""):
    out = []
    for r in rows:
        when, shown, release, respondents = r[0], r[1], r[2], r[-1]
        out.append(ROW % {"when": when, "shown": shown, "release": release, "respondents": respondents,
                          "href": "%s/%s" % (PATHS[kind], slug(release)),
                          "file": FILE % r[3] if kind == "ap" else ""})
    return page("".join(out), pager)


def page(body, pager=""):
    return ("<!DOCTYPE html>\n<html><body><table><tbody>\n%s</tbody></table>\n%s</body></html>\n"
            % (body, pager)).encode("utf-8")


def feed(kind, title, items):
    body = "".join(ITEM % {"respondents": who, "release": release, "pub": pub,
                           "link": "https://www.sec.gov%s/%s" % (PATHS[kind], slug(release))}
                   for release, who, pub in items)
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<rss xmlns:dc="http://purl.org/dc/elements/1.1/" version="2.0" xml:base="https://www.sec.gov/">\n'
            "  <channel>\n    <title>%s</title>\n    <link>https://www.sec.gov/</link>\n"
            "    <description>Fixture feed</description>\n    <language>en</language>\n%s"
            "  </channel>\n</rss>\n" % (title, body)).encode("utf-8")


def main():
    c = EnforcementClient(user_agent="fixture (fixture@example.org)")
    samples = {
        "lr_2024_01.html": (c.listing_url("lr", 2024, 1), listing("lr", LR_JAN)),
        "ap_2024_09_p0.html": (c.listing_url("ap", 2024, 9), listing("ap", AP_SEP_0, NEXT % (2024, 9, 1))),
        "ap_2024_09_p1.html": (c.listing_url("ap", 2024, 9, 1), listing("ap", AP_SEP_1)),
        "lr_2026_12_empty.html": (c.listing_url("lr", 2026, 12), page(EMPTY)),
        "lr_rss.xml": (c.feed_url("lr"), feed("lr", "Litigation Releases", LR_FEED)),
        "ap_rss.xml": (c.feed_url("ap"), feed("ap", "Administrative Proceedings", AP_FEED)),
    }
    SAMPLES.mkdir(parents=True, exist_ok=True)
    raw = {}
    for name, (url, data) in samples.items():
        (SAMPLES / name).write_bytes(data)
        raw[request_key(url)] = data
    index, _ = write_raw_cache(raw, RAW)
    print("wrote %d cached requests to %s" % (len(index), RAW))


if __name__ == "__main__":
    main()
