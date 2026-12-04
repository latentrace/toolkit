"""Parse a Find Case Law Atom feed into index entries (catalogue row LEGAL-27).

The feed is fetched content, so it is data and nothing in it is acted on. Python's XML parser
expands entities, which makes a hostile document a memory bomb, and an Atom feed has no use for
a DTD: a document that declares a DOCTYPE or an ENTITY is refused before it is parsed, so no new
dependency is needed. A reply that is not an Atom feed (a bot-verification page, an error page)
is a SchemaMismatch STOP, never an empty result: a page that was not read is not a zero.

An entry is an index line, not a judgment. Title and court are the court's own words.
"""
import re
import xml.etree.ElementTree as ET
from typing import NamedTuple

from wt.sources._base.rawcache import SchemaMismatch
from wt.sources._base.xmlguard import Declaration, refuse_declarations

ATOM = "{http://www.w3.org/2005/Atom}"
TNA = "{https://caselaw.nationalarchives.gov.uk}"
_DTD = re.compile(r"<!\s*(DOCTYPE|ENTITY)", re.I)
_PAGE = re.compile(r"[?&]page=(\d+)")

COLUMNS = ["query", "variant_of", "kind", "slug", "citation", "title", "court", "published", "url"]


class Entry(NamedTuple):
    slug: str
    citation: str
    title: str
    court: str
    published: str
    url: str


class Feed(NamedTuple):
    title: str          # the feed's own title, which echoes the query
    entries: list
    last_page: object   # int from rel="last", or None when the feed names none
    has_next: bool


def _text(el, path):
    found = el.find(path)
    return " ".join((found.text or "").split()) if found is not None else ""


def _entry(el):
    link = ""
    for lk in el.findall(ATOM + "link"):
        if lk.get("rel") == "alternate" and not lk.get("type"):
            link = lk.get("href") or ""
            break
    citation, slug = "", ""
    for ident in el.findall(TNA + "identifier"):
        if ident.get("type") == "ukncn":
            citation = " ".join((ident.text or "").split())
            slug = ident.get("slug") or slug
    if not slug and link:
        slug = link.split("caselaw.nationalarchives.gov.uk/", 1)[-1].strip("/")
    return Entry(slug=slug, citation=citation, title=_text(el, ATOM + "title"),
                 court=_text(el, ATOM + "author/" + ATOM + "name"),
                 published=_text(el, ATOM + "published")[:10], url=link)


def parse_feed(data):
    """The Feed of one Atom page. ``data`` is bytes or text."""
    # Strict UTF-8 text, parsed as text: a UTF-16 or EBCDIC document would hide "<!DOCTYPE" from a
    # byte search, and expat ignores a declared encoding when it is handed text.
    try:
        text = data.decode("utf-8") if isinstance(data, bytes) else (data or "")
    except UnicodeDecodeError as e:
        raise SchemaMismatch("ukfcl: the feed is not UTF-8; refused unparsed") from e
    if _DTD.search(text):
        raise SchemaMismatch("ukfcl: the feed declares a DOCTYPE or ENTITY; refused unparsed")
    # expat over the same text the tree parser reads, so a declaration the pattern above does not
    # spell is refused too.
    try:
        refuse_declarations([text], "ukfcl: the feed")
    except Declaration as e:
        raise SchemaMismatch("ukfcl: the feed declares a DOCTYPE or ENTITY; refused unparsed") from e
    except ValueError as e:
        raise SchemaMismatch("ukfcl: not parseable XML (%s); a page that was not read is not a zero"
                             % e) from e
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise SchemaMismatch("ukfcl: not parseable XML (%s); a page that was not read is not a zero"
                             % e) from e
    if root.tag != ATOM + "feed":
        raise SchemaMismatch("ukfcl: root element %r is not an Atom feed" % root.tag)
    last, has_next = None, False
    for lk in root.findall(ATOM + "link"):
        rel = lk.get("rel")
        if rel == "next":
            has_next = True
        elif rel == "last":
            m = _PAGE.search(lk.get("href") or "")
            last = int(m.group(1)) if m else None
    return Feed(title=_text(root, ATOM + "title"),
                entries=[_entry(e) for e in root.findall(ATOM + "entry")],
                last_page=last, has_next=has_next)
