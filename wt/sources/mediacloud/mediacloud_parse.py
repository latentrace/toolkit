"""Media Cloud payloads -> normalized rows. PURE: no I/O, no egress, no canon write.

Shapes were read live on 2026-10-03; a payload that departs from them is a
SchemaMismatch STOP here, never a silently adapted zero. Tests run on frozen fixtures in the
live shapes with synthetic values.

What the rows are worth: Media Cloud is an index, so a count, a timeline or a term
list is Media Cloud's measurement of its own collections (cite it with the query, the collection,
the window and the run date), and a story row is a lead to an identified outlet. A story enters
a deliverable only after it is read at the outlet, chipped [Secondary] with byline and date.
Nothing here reaches data/*.csv; leads go to a kickoff like any other.

Two traps the rows are built to show:
* a zero in a collection whose own total is zero is structural (the collection ingests nothing
  for that window; the Mongolia national collection returned 0 of 0 for 2025-2026), not a
  finding that the press was silent. ``coverage_flag`` marks it.
* the index does not fold letters: on 2026-10-03 the Cyrillic surname with the letter yo
  matched 198 stories in the Russian national collection, the same surname spelled with ye
  matched 523, and the two together 714. ``build_query`` takes every variant explicitly.
"""
import re
import urllib.parse

from wt.sources._base.applyutil import wrap_external
from wt.sources._base.rawcache import SchemaMismatch

TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "yclid", "mc_cid", "mc_eid")
_COLL_NAME = re.compile(r"^(?P<place>.+?)\s+-\s+(?P<kind>National|State & Local)\s*$")

STORY_COLS = ["story_id", "publish_date", "indexed_date", "language", "outlet", "outlet_url",
              "title", "url", "url_clean"]
LEAD_COLS = ["story_id", "publish_date", "language", "outlet", "url_clean", "tier_on_read",
             "status", "note"]
COLLECTION_COLS = ["collection_id", "name", "place", "scope", "source_count", "public",
                   "featured", "monitored", "modified_at"]
SOURCE_COLS = ["source_id", "name", "label", "homepage", "pub_country", "pub_state",
               "primary_language", "media_type", "stories_per_week", "last_story",
               "stories_total", "collection_count"]


def _require(obj, keys, where):
    if not isinstance(obj, dict):
        raise SchemaMismatch("%s: expected an object, got %s" % (where, type(obj).__name__))
    missing = [k for k in keys if k not in obj]
    if missing:
        raise SchemaMismatch("%s: missing %s (keys seen: %s)" % (where, missing, sorted(obj)[:12]))


def _list(obj, key, where):
    _require(obj, [key], where)
    if not isinstance(obj[key], list):
        raise SchemaMismatch("%s: %s is not a list" % (where, key))
    return obj[key]


def _clean(text):
    return " ".join(str(text or "").split())


# -- directory ------------------------------------------------------------------------------

def collection_place(name):
    """'Moskva, Russia - State & Local' -> ('Moskva, Russia', 'state-local'); 'Russian
    Federation - National' -> ('Russian Federation', 'national'); anything else (a curated
    or topical collection) -> (name, 'other')."""
    m = _COLL_NAME.match(_clean(name))
    if not m:
        return _clean(name), "other"
    return m.group("place"), "national" if m.group("kind") == "National" else "state-local"


def normalize_collections(pages):
    rows = []
    for p in pages:
        for c in _list(p, "results", "collections"):
            _require(c, ["id", "name"], "collections.results[]")
            place, scope = collection_place(c["name"])
            rows.append({"collection_id": c["id"], "name": _clean(c["name"]), "place": place,
                         "scope": scope, "source_count": c.get("source_count"),
                         "public": c.get("public"), "featured": c.get("featured"),
                         "monitored": c.get("monitored"), "modified_at": c.get("modified_at")})
    return rows


def normalize_sources(pages):
    """Directory sources with their jurisdiction metadata. pub_country (ISO 3166-1 alpha-3),
    pub_state and primary_language are often blank in the directory; a blank is carried as
    blank, never guessed."""
    rows = []
    for p in pages:
        for s in _list(p, "results", "sources"):
            _require(s, ["id", "name"], "sources.results[]")
            rows.append({"source_id": s["id"], "name": s["name"], "label": _clean(s.get("label")),
                         "homepage": s.get("homepage") or "",
                         "pub_country": s.get("pub_country") or "",
                         "pub_state": s.get("pub_state") or "",
                         "primary_language": s.get("primary_language") or "",
                         "media_type": s.get("media_type") or "",
                         "stories_per_week": s.get("stories_per_week"),
                         "last_story": s.get("last_story") or "",
                         "stories_total": s.get("stories_total"),
                         "collection_count": s.get("collection_count")})
    return rows


# -- search ---------------------------------------------------------------------------------

def normalize_count(payload):
    """{"count": {"relevant", "total"}} -> (relevant, total)."""
    _require(payload, ["count"], "total-count")
    c = payload["count"]
    _require(c, ["relevant", "total"], "total-count.count")
    return int(c["relevant"]), int(c["total"])


def per_million(relevant, total):
    """Stories matching per million stories in the collection and window, or None when the
    collection holds nothing for the window (the structural zero)."""
    return None if not total else round(1e6 * relevant / total, 3)


def coverage_flag(relevant, total):
    if not total:
        return "NO-COVERAGE"        # the collection ingested nothing in the window
    if not relevant:
        return "zero"               # a hypothesis: check variants and spellings first
    return "hit"


def normalize_timeline(payload):
    _require(payload, ["count_over_time"], "count-over-time")
    rows = []
    for d in _list(payload["count_over_time"], "counts", "count-over-time.count_over_time"):
        _require(d, ["date", "count", "total_count"], "count-over-time.counts[]")
        rows.append({"date": str(d["date"])[:10], "count": int(d["count"]),
                     "total_count": int(d["total_count"]),
                     "per_million": per_million(int(d["count"]), int(d["total_count"]))})
    return rows


def strip_tracking(url):
    """The URL with utm_* and similar tracking parameters removed, for dedup and citation."""
    try:
        parts = urllib.parse.urlsplit(url or "")
    except ValueError:
        return url or ""
    if not parts.query:
        return url or ""
    keep = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
            if not k.lower().startswith(TRACKING_PREFIXES)]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(keep)))


def normalize_stories(pages):
    rows, seen = [], set()
    for p in pages:
        for s in _list(p, "stories", "story-list"):
            _require(s, ["id", "url", "media_name", "publish_date"], "story-list.stories[]")
            if s["id"] in seen:
                continue
            seen.add(s["id"])
            rows.append({"story_id": s["id"], "publish_date": str(s.get("publish_date") or "")[:10],
                         "indexed_date": str(s.get("indexed_date") or ""),
                         "language": s.get("language") or "", "outlet": s.get("media_name") or "",
                         "outlet_url": s.get("media_url") or "", "title": _clean(s.get("title")),
                         "url": s["url"], "url_clean": strip_tracking(s["url"])})
    return rows


def lead_row(story, query, collection_label, today):
    """A lead from one story. Tier C as returned; Tier B once read at the outlet."""
    note = "[MEDIACLOUD %s: q=%s; collection=%s; URL=%s] %s" % (
        today, query, collection_label, story["url_clean"], wrap_external(story.get("title", "")))
    return {"story_id": story["story_id"], "publish_date": story["publish_date"],
            "language": story["language"], "outlet": story["outlet"],
            "url_clean": story["url_clean"], "tier_on_read": "B",
            "status": "lead: read at the outlet before use", "note": note}


def normalize_languages(payload):
    rows = []
    for x in _list(payload, "languages", "languages"):
        _require(x, ["language", "value"], "languages[]")
        rows.append({"language": x["language"], "stories": int(x["value"]),
                     "share": x.get("ratio"), "sample_size": x.get("sample_size")})
    return rows


def normalize_words(payload):
    rows = []
    for x in _list(payload, "words", "words"):
        _require(x, ["term"], "words[]")
        rows.append({"term": x["term"], "term_count": x.get("term_count"),
                     "doc_count": x.get("doc_count"), "doc_share": x.get("doc_ratio"),
                     "sample_size": x.get("sample_size")})
    return rows


def normalize_attention(payload):
    rows = []
    for x in _list(payload, "sources", "sources"):
        _require(x, ["source", "count"], "sources[]")
        rows.append({"outlet": x["source"], "stories": int(x["count"])})
    return rows


# -- query building -------------------------------------------------------------------------

def quote_term(term):
    """One variant as a query term: a bare word stays bare, anything with a space or a query
    character is phrase-quoted; embedded double quotes are dropped, never escaped into the
    query grammar."""
    t = _clean(term).replace('"', "")
    if not t:
        return ""
    if re.fullmatch(r"[^\s():\"'*?~^\[\]{}\\/!+-]+", t) and t.upper() not in ("AND", "OR", "NOT"):
        return t
    return '"%s"' % t


def build_query(variants):
    """Every spelling, script and transliteration of one name, OR-joined. Media Cloud does not
    fold letters (yo and ye differ), translate or transliterate, so each form a press might print
    is listed. Order is kept and duplicates dropped."""
    terms, seen = [], set()
    for v in variants:
        q = quote_term(v)
        if q and q.lower() not in seen:
            seen.add(q.lower())
            terms.append(q)
    if not terms:
        raise ValueError("no usable variant")
    return " OR ".join(terms)


_RU_SURNAME = re.compile("^(.*(?:ов|ев|ёв|ин|ын))$")
_RU_CASE_ENDINGS = ("", "а", "у", "ым", "е")   # nom, gen, dat, instr, prep


def ru_surname_forms(term):
    """The masculine case forms of a Russian surname in -ov, -ev, -yov, -in or -yn: nominative,
    genitive, dative, instrumental, prepositional. The index does not stem (2026-10-04: the
    genitive matched 74 and 178 stories in the yo and ye spellings, apart from the nominative),
    and a wildcard over-matches (the ye stem with * matched 7,053, mostly the adjective for the
    Kremlin). The genitive is also the feminine nominative, so a hit on it can be a namesake.
    A term of more than one word, or with another ending, is returned once."""
    t = _clean(term)
    if " " in t or not _RU_SURNAME.match(t.lower()):
        return [t] if t else []
    return [t + e for e in _RU_CASE_ENDINGS]


_YO = {"ё": "е", "Ё": "Е"}


def yo_variants(term):
    """A Cyrillic form with the letter yo and its ye spelling, both kept (the 2026-10-03 counts
    show the press uses both). Other text is returned once."""
    plain = "".join(_YO[ch] if ch in _YO else ch for ch in term)
    return [term] if plain == term else [term, plain]
