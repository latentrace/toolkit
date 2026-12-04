"""searchlog -- the per-job search log and the search record rendered from it.

Three desks at one conference
converged on the same artifact (recon 2.1, 2.8, 2.14) and the workshop kit shipped it
(recon 2.1a): every query a run fires goes to one CSV, whether or not it returned
anything, and a record is rendered from that CSV by code, never by a model, so an
absence on the page can show the searches that produced it.

    work/<job>/search_log.csv     one row per query: ts, source, query, variant_of,
                                  n_results, reviewed_ids, verdict, note, match_rule,
                                  pdf_coverage, n_total
    work/<job>/search_record.md   rendered from the log at the end of the run

Three rules the file enforces rather than states:

* A rate limit is never an empty result. ``verdict`` is a closed vocabulary
  (ok, empty, error, rate-limited, skipped) and ``record()`` refuses ``empty`` when the
  note says a limit was hit. ``BaseClient`` writes ``rate-limited`` itself when its retry
  loop exhausts on a 429.
* What was read travels with the record. ``reviewed`` takes ``(id, read_level)`` pairs
  from a closed vocabulary (the kit's honesty field): ``the full document``, ``the index
  entry``, ``summary fields only``, ``the headline and snippet``, ``the citation only``.
* A zero carries the source's matching rule. ``match_rule`` is a closed vocabulary (exact,
  starts-with, contains, token, fuzzy, unknown, n/a; default n/a for sources keyed by an
  identifier, where the question does not arise), because a portal that matches a name
  exactly answers a company name without its suffix with no results and the name with "Inc"
  with the case (one state court portal). The record states an ``empty`` row
  under ``exact`` as a zero for that exact string, and one under ``unknown`` as a zero of
  unknown width, not an absence. A log written before the column existed reads as n/a, and the
  first row appended to one brings its header current.

A repeated question in the same log is marked REPEAT in ``note`` (the kit's rule), so a
run that asks twice cannot count the answer twice.

A zero for one string shows whether its spellings were tried: an ``empty`` row under ``exact`` or ``starts-with`` reads "variants not tried" until
the log holds a row on that source with the query as its ``variant_of``. ``names.spelling_variants``
proposes them, and the record's variant section reports what each one found.

A paged fetch says when it stopped short. ``n_results`` is
the rows returned; ``n_total`` keeps the source's own total beside them, and a log written before
the column reads it as blank. The record prints "R returned of T" when T is larger than R, and a
client that stops at its page cap with pages left says so in ``note`` through ``capped_note``, so
a row marked capped is never read as a list, a ranking or a total.

Where a name was searched with variants (``variant_of``), the record adds what each query
alone surfaced among the records read (``variant_exclusivity``, one newsroom's exclusivity count
from a conference session on a large document release, 2026-09-29): a variant that added nothing is dropped
next run, and a record only a variant found is read before it counts.

Stdlib only; UTF-8; LF. Connector searches (Exa, Firecrawl, Tavily, Decodo, a browser) use
the same ``SearchLog.record`` by hand -- one line per query.
"""
import csv
import io
from datetime import date, datetime, timezone
from pathlib import Path

from wt.paths import WORK

SEARCH_LOG_COLUMNS = ["ts", "source", "query", "variant_of", "n_results",
                      "reviewed_ids", "verdict", "note", "match_rule", "pdf_coverage", "n_total"]
VERDICTS = ("ok", "empty", "error", "rate-limited", "skipped")
# How the source matched the query string. "n/a" is the default and what a log written before
# the column reads as; "unknown" is for a portal whose rule was not established.
MATCH_RULES = ("exact", "starts-with", "contains", "token", "fuzzy", "unknown", "n/a")
# How much of a held PDF the search could read (wt/pdf_coverage.py), for a zero that rests on one.
# "n/a" is the default and what a log written before the column reads as; "mixed" is a set of files
# with more than one verdict. An image-only file was never read, so it cannot carry an empty result.
PDF_COVERAGE = ("native", "sparse", "image_only", "mixed", "n/a")
READ_LEVELS = ("the full document", "the index entry", "summary fields only",
               "the headline and snippet", "the citation only")
_LIMIT_CUES = ("429", "rate limit", "rate-limit", "throttl", "too many requests")
_CAPPED = "capped:"


def search_log_path(job):
    """``work/<job>/search_log.csv`` (the folder is created by ``SearchLog``)."""
    return WORK / job / "search_log.csv"


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class SearchLog:
    """Append-only CSV writer over one job's search log."""

    def __init__(self, path):
        self.path = Path(path)

    # -- reading ---------------------------------------------------------------------
    def rows(self):
        """Every row as a dict. ``match_rule`` is always present: a log written before the column
        existed (or a blank cell) reads as ``n/a``, and a value outside MATCH_RULES, which only a
        hand edit can leave, reads as ``unknown`` so it can never pass for a stated rule."""
        if not self.path.exists():
            return []
        with io.open(self.path, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            rule = (r.get("match_rule") or "").strip()
            r["match_rule"] = "n/a" if not rule else (rule if rule in MATCH_RULES else "unknown")
            cov = (r.get("pdf_coverage") or "").strip()
            r["pdf_coverage"] = cov if cov in PDF_COVERAGE else "n/a"
            r["n_total"] = (r.get("n_total") or "").strip()
        return rows

    def _asked_before(self, source, query):
        return any(r.get("source") == source and r.get("query") == query for r in self.rows())

    def _bring_header_current(self):
        """A log begun before a column existed (``match_rule``, ``pdf_coverage``, then ``n_total``) has
        a shorter header; appending a current row under it would misalign every later read. Rewrite it
        once with the columns added (``n/a`` on the old rows, blank for ``n_total``) before the first
        new row goes in."""
        if not self.path.exists() or self.path.stat().st_size == 0:
            return
        with io.open(self.path, encoding="utf-8", newline="") as fh:
            header = next(csv.reader(fh), [])
        if header == SEARCH_LOG_COLUMNS:
            return
        rows = self.rows()
        with io.open(self.path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=SEARCH_LOG_COLUMNS, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)

    # -- writing ---------------------------------------------------------------------
    def record(self, source, query, *, verdict=None, n_results=None, variant_of="",
               reviewed=None, note="", ts=None, match_rule="n/a", pdf_coverage="n/a", n_total=None):
        """Append one row and return it as a dict.

        ``verdict`` may be omitted when ``n_results`` is given: 0 is ``empty``, more is
        ``ok``. It is refused outside VERDICTS, and ``empty`` is refused when the note
        carries a rate-limit cue (a throttle is a fact about the run, not the world).
        ``reviewed`` is a list of ``(id, read_level)`` pairs, read_level from READ_LEVELS.
        ``match_rule`` is how the source matched ``query`` (MATCH_RULES, refused outside it);
        the default ``n/a`` keeps every caller that predates the column working. A name search
        against a portal that matches exactly must say ``exact``, or ``unknown`` when it was
        not established, so the zero is never read as an absence in the world.
        ``pdf_coverage`` is how much of a held PDF the search could read (PDF_COVERAGE, refused
        outside it); ``empty`` over ``image_only`` is refused, because a file with no text layer
        was never read and an unread file is never an empty result.
        ``n_total`` is the source's own total when it reports one, beside the rows ``n_results``
        counts.
        """
        if verdict is None:
            if n_results is None:
                raise ValueError("record: give a verdict or an n_results count")
            verdict = "empty" if int(n_results) == 0 else "ok"
        if verdict not in VERDICTS:
            raise ValueError("verdict %r not in %s" % (verdict, VERDICTS))
        if match_rule not in MATCH_RULES:
            raise ValueError("match_rule %r not in %s" % (match_rule, MATCH_RULES))
        if pdf_coverage not in PDF_COVERAGE:
            raise ValueError("pdf_coverage %r not in %s" % (pdf_coverage, PDF_COVERAGE))
        if verdict == "empty" and pdf_coverage == "image_only":
            raise ValueError("an image-only PDF is unread, never an empty result; record verdict='skipped' "
                             "(render and read the pages first) or the coverage after OCR")
        low = (note or "").lower()
        if verdict == "empty" and any(c in low for c in _LIMIT_CUES):
            raise ValueError("a rate limit is never an empty result; use verdict='rate-limited'")
        pairs = []
        for rid, level in (reviewed or []):
            if level not in READ_LEVELS:
                raise ValueError("read level %r not in %s" % (level, READ_LEVELS))
            pairs.append("%s:%s" % (rid, level))
        if self._asked_before(source, query):
            note = ("REPEAT; " + note) if note else "REPEAT"
        row = {"ts": ts or _now(), "source": source, "query": query,
               "variant_of": variant_of or "",
               "n_results": "" if n_results is None else str(int(n_results)),
               "reviewed_ids": ";".join(pairs), "verdict": verdict, "note": note or "",
               "match_rule": match_rule, "pdf_coverage": pdf_coverage,
               "n_total": "" if n_total is None else str(int(n_total))}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._bring_header_current()
        new = not self.path.exists() or self.path.stat().st_size == 0
        with io.open(self.path, "a", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=SEARCH_LOG_COLUMNS, lineterminator="\n")
            if new:
                w.writeheader()
            w.writerow(row)
        return row


# -- the transport hook ------------------------------------------------------------------

def count_results(payload):
    """A best-effort result count from a JSON envelope; None when the shape is unknown.

    Lists count themselves; a dict counts its first list-valued field among the usual
    names, else an integer ``count``/``total``-style field. Sources with another shape
    pass their own ``count_results`` to ``BaseClient``.
    """
    if isinstance(payload, list):
        return len(payload)
    if isinstance(payload, dict):
        for k in ("results", "data", "hits", "items", "filings", "organizations", "records"):
            v = payload.get(k)
            if isinstance(v, list):
                return len(v)
            if isinstance(v, dict) and isinstance(v.get("hits"), list):   # efts: hits.hits
                return len(v["hits"])
        for k in ("count", "total", "totalCount", "total_count"):
            v = payload.get(k)
            if isinstance(v, int):
                return v
    return None


def total_results(payload):
    """The source's own total from a JSON envelope (``count``, ``total``, ``totalCount``,
    ``total_count``, or Elasticsearch's ``hits.total`` as an integer or as ``{value}``); None when
    it reports none. ``count_results`` stays the rows returned."""
    if not isinstance(payload, dict):
        return None
    hits = payload.get("hits")
    es = hits.get("total") if isinstance(hits, dict) else None
    es = es.get("value") if isinstance(es, dict) else es
    for v in [payload.get(k) for k in ("count", "total", "totalCount", "total_count")] + [es]:
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def capped_note(max_pages, returned, total=None):
    """The ``note`` for the row a paged fetch stopped on with pages left."""
    got = "%d returned of %d" % (returned, total) if total is not None else "%d returned, total not reported" % returned
    return "%s stopped at max_pages=%d with pages left; %s" % (_CAPPED, max_pages, got)


def is_capped(row):
    """True for a row whose note says the fetch stopped with pages left (a REPEAT prefix may precede it)."""
    return _CAPPED in (row.get("note") or "")


def log_page(log, source, url, payload, note=""):
    """One row for one fetched page, for a client outside ``BaseClient``. A row carrying a note is
    ``ok`` whatever it counted, because a capped row is never an absence. None when there is no log."""
    if log is None:
        return None
    n = count_results(payload)
    return log.record(source, url, verdict="ok" if (note or n is None) else None, n_results=n,
                      n_total=total_results(payload), note=note)


class PagedResult(list):
    """What a paged fetch returned, as the plain list its callers already read, that also says
    where it stopped: ``capped`` (pages left at the cap), ``n_returned``, ``n_total`` and
    ``max_pages`` (by default the length, for a list of pages; a list of rows passes its cap)."""

    def __init__(self, items=(), *, capped=False, n_returned=None, n_total=None, max_pages=None):
        super().__init__(items)
        self.capped, self.n_returned, self.n_total = capped, n_returned, n_total
        self.max_pages = len(self) if max_pages is None else max_pages

    @property
    def stop_note(self):
        """The capped note for a ``note`` cell, "" when the fetch did not stop short."""
        return capped_note(self.max_pages, self.n_returned or 0, self.n_total) if self.capped else ""


def stop_of(result):
    """A fetch's stop note, "" for a plain list (a caller's duck-typed fake reads as uncapped)."""
    return getattr(result, "stop_note", "")


# -- the record ----------------------------------------------------------------------------

def _ids(cell):
    """The record ids in a ``reviewed_ids`` cell, read level stripped. The level is split off at
    the LAST colon, since no read level holds one and an id may (``urn:lei:...``)."""
    return {p.rsplit(":", 1)[0] for p in (cell or "").split(";") if p.strip()}


def variant_exclusivity(rows):
    """What each query in a name-variant family surfaced that no other query in it did, among the
    records read: one newsroom's "documents exclusive to search" column (a conference
    session, 2026-09-29). A family is one source's base query and every row whose ``variant_of``
    names it; only a family with at least one variant is returned, since a lone query has nothing
    to be exclusive of. A repeated question counts once. Pure; one dict per query: source, query,
    variant_of, read (distinct records read), only (the sorted ids no other query found)."""
    families = {}
    for r in rows:
        base = r.get("variant_of") or r.get("query") or ""
        fam = families.setdefault((r.get("source", ""), base), {})
        entry = fam.setdefault(r.get("query", ""), {"variant_of": r.get("variant_of") or "", "ids": set()})
        entry["ids"] |= _ids(r.get("reviewed_ids"))
    out = []
    for (source, _base), fam in families.items():
        if not any(e["variant_of"] for e in fam.values()):
            continue
        for query, e in fam.items():
            others = set().union(*(o["ids"] for q, o in fam.items() if q != query))
            out.append({"source": source, "query": query, "variant_of": e["variant_of"],
                        "read": len(e["ids"]), "only": sorted(e["ids"] - others)})
    return out


def _coverage_clause(r):
    """How much of a held PDF a zero rests on; "" for n/a or a native text layer."""
    cov = r.get("pdf_coverage") or "n/a"
    if cov in ("sparse", "mixed"):
        return "over a %s text layer: pages the search could not read" % cov
    if cov == "image_only":
        return "over an image-only file: nothing was read"
    return ""


def _zero_width(r):
    """What an ``empty`` row's zero covers, from its matching rule and the PDF coverage it rests on;
    "" for n/a on both (the older rendering). ``exact`` is a zero for that one string, ``unknown`` is
    a zero whose width was not established (not an absence), and the other rules name themselves."""
    rule = r.get("match_rule") or "n/a"
    q = r.get("query") or ""
    if rule == "exact":
        base = 'zero for the exact string "%s"' % q
    elif rule == "unknown":
        base = "zero, matching rule unknown; not an absence"
    elif rule in MATCH_RULES and rule != "n/a":
        base = 'zero under a %s match for "%s"' % (rule, q)
    else:
        base = ""
    cov = _coverage_clause(r)
    if base and cov:
        return base + "; " + cov
    return base or cov


def _variants_not_tried(r, rows):
    """True for a zero under a rule that one spelling can miss, when the log holds no variant of its
    query on the same source. A row that is itself a variant belongs to a family that was tried."""
    if (r.get("match_rule") or "n/a") not in ("exact", "starts-with") or r.get("variant_of"):
        return False
    return not any(o.get("source") == r.get("source") and o.get("variant_of") == r.get("query") for o in rows)


def _returned_of(r):
    """"R returned of T" when the source's total is known and larger than the rows returned, else ""."""
    try:
        got, total = int(r.get("n_results") or ""), int(r.get("n_total") or "")
    except ValueError:
        return ""
    return "%d returned of %d" % (got, total) if total > got else ""


def read_cell(r):
    """How much of what a search returned the run opened, from ``reviewed_ids`` and ``n_results``:
    "2 of 40 (1 in full)", "none of 5", or without a count "1 (1 in full)" (coverage on the page, not left to the reader to infer), and "; 25 returned of 60"
    when the source's total is larger than what came back."""
    pairs = [p.rsplit(":", 1) for p in (r.get("reviewed_ids") or "").split(";") if p.strip()]
    read = {p[0] for p in pairs}
    full = {p[0] for p in pairs if len(p) == 2 and p[1] == "the full document"}
    n = r.get("n_results") or ""
    tail = "; " + _returned_of(r) if _returned_of(r) else ""
    if not read:
        return ("none of %s" % n if n else "none") + tail
    return "%d%s (%d in full)%s" % (len(read), " of " + n if n else "", len(full), tail)


def _table(rows, extra, zero_width=False, logged=()):
    results = extra == "Results"
    out = ["| Source | What was asked | %s |%s" % (extra, " Read |" if results else ""),
           "|---|---|---|" + ("---|" if results else "")]
    for r in rows:
        cell = (r.get("n_results") or "not reported") if results else (r.get("note") or "")
        if results and is_capped(r):
            note = r.get("note") or ""
            cell += "; " + note[note.index(_CAPPED):]
        if zero_width and _returned_of(r):
            cell = _returned_of(r) + (("; " + cell) if cell else "")
        if zero_width and _zero_width(r):
            width = _zero_width(r) + ("; variants not tried" if _variants_not_tried(r, logged) else "")
            cell = width + (("; " + cell) if cell else "")
        out.append("| %s | %s | %s |%s" % (r.get("source", ""), (r.get("query") or "")[:90].replace("|", "/"),
                                           cell.replace("|", "/"), (" %s |" % read_cell(r)) if results else ""))
    return "\n".join(out)


def render_search_record(rows, entity="", today=None):
    """The record's markdown, from log rows. Pure; every section is a verdict class."""
    today = today or date.today().isoformat()
    by = lambda v: [r for r in rows if r.get("verdict") == v]
    parts = ["# Search record%s, %s" % ((" -- " + entity) if entity else "", today), "",
             "**Written by `wt.sources._base.searchlog` from `search_log.csv`, not by a model.** "
             "It is the list of questions this run asked and what came back. Read it before "
             "treating any empty result as an absence in the world.", "",
             "A search that never ran and a search that found nothing look identical in a "
             "summary and mean opposite things. That is the whole reason this file exists.", ""]
    sections = [("error", "Searches that failed", "Why"),
                ("rate-limited", "Searches that hit a rate limit", "Note"),
                ("skipped", "Not asked, by design", "Why"),
                ("empty", "Searched, and nothing came back", "Note"),
                ("ok", "Searched, and something came back", "Results")]
    notes = {"rate-limited": "Recorded as a limit rather than as an empty result, deliberately.",
             "empty": "These ran. An empty result here is real, within the coverage of that "
                      "database and the terms used.",
             "ok": "The count is whatever that database reports. Read is what this run opened of it, "
                   "by read level; the rest came back and was not opened, so it is unread, not "
                   "reviewed and found wanting. Where the source reports a larger total, Read says how "
                   "much of it came back, and a row marked capped stopped with pages left: rows that "
                   "are short of the total cannot prove a list, a ranking or a total."}
    for verdict, heading, extra in sections:
        parts += ["## " + heading, ""]
        if verdict in notes:
            parts += [notes[verdict], ""]
        got = by(verdict)
        if verdict == "empty" and any(_zero_width(r) for r in got):
            parts += ["A zero is only as wide as the source's own matching rule; each row below says how wide.", ""]
        parts += [_table(got, extra, zero_width=(verdict == "empty"), logged=rows) if got else "(none)", ""]
    families = variant_exclusivity(rows)
    if families:
        parts += ["## What each name variant added", "",
                  "Among the records read, what each query surfaced that no other query in its family did "
                  "(one newsroom's exclusivity count). A variant with nothing of its own added no record: drop it "
                  "next run. A record only a variant found is where a namesake is likeliest: read it before "
                  "it counts, because a name match is never merge evidence.", "",
                  "| Source | What was asked | Variant of | Records read | Only this query |",
                  "|---|---|---|---|---|"]
        for f in families:
            only = ", ".join(f["only"][:8]) + ((" and %d more" % (len(f["only"]) - 8)) if len(f["only"]) > 8 else "")
            if not f["only"]:
                only = "(none: drop it next run)" if f["variant_of"] else "(none)"
            parts.append("| %s | %s | %s | %d | %s |" % (
                f["source"], f["query"][:90].replace("|", "/"), f["variant_of"][:90].replace("|", "/"),
                f["read"], only.replace("|", "/")))
        parts.append("")
    parts += ["---", "",
              "**What is NOT in this file:** which whole kinds of record were never searched. "
              "That is a judgment about the subject, not a fact about this run, and it belongs "
              "in the deliverable's own gaps section.", ""]
    return "\n".join(parts)


def write_search_record(log_path, entity="", today=None):
    """Render ``search_record.md`` beside the log. Rewritten whole, so it is the same file
    whichever phase wrote it last. Returns the path."""
    log_path = Path(log_path)
    out = log_path.parent / "search_record.md"
    text = render_search_record(SearchLog(log_path).rows(), entity, today)
    with io.open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return out


def absences_table(log_path, today=None):
    """The annex's negative-searches table rendered from the log's
    ``empty`` rows: Negative finding | Database or source searched | Query or review |
    Date; basis. Rate-limited, errored and skipped searches are not absences and never
    appear here. Where a matching rule was stated (anything but n/a) the finding reads as a zero
    under that rule rather than "No record", and the query cell names the rule, so the table never
    shows a zero for one string as an absence. The same cell says when its variants were not tried."""
    today = today or date.today().isoformat()
    logged = SearchLog(log_path).rows()
    rows = [r for r in logged if r.get("verdict") == "empty"]
    out = ["| Negative finding | Database or source searched | Query or review | Date; basis |",
           "|---|---|---|---|"]
    for r in rows:
        q = (r.get("query") or "").replace("|", "/")
        basis = "search results only" if not r.get("reviewed_ids") else "records read: " + r["reviewed_ids"]
        when = (r.get("ts") or today)[:10]
        rule = r.get("match_rule") or "n/a"
        rule_clause = ("; matching rule: " + rule) if rule != "n/a" else ""
        cov = r.get("pdf_coverage") or "n/a"
        rule_clause += ("; pdf coverage: " + cov) if cov not in ("n/a", "native") else ""
        rule_clause += "; variants not tried" if _variants_not_tried(r, logged) else ""
        src = r.get("source", "")
        if rule == "n/a":
            finding = "No record for %s in %s" % (q, src)
        elif rule == "unknown":
            finding = "Zero for %s in %s; matching rule unknown, not an absence" % (q, src)
        elif rule == "exact":
            finding = 'Zero for the exact string "%s" in %s' % (q, src)
        else:
            finding = 'Zero under a %s match for "%s" in %s' % (rule, q, src)
        out.append("| %s | %s | %s%s%s | %s; %s |" % (
            finding, src, q, rule_clause,
            ("; " + r["note"].replace("|", "/")) if r.get("note") else "", when, basis))
    return "\n".join(out)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="render the search record or the absences table from a search log")
    ap.add_argument("log")
    ap.add_argument("--entity", default="")
    ap.add_argument("--absences", action="store_true", help="print the annex table instead of writing the record")
    a = ap.parse_args(argv)
    if a.absences:
        print(absences_table(a.log))
    else:
        print(write_search_record(a.log, a.entity))


if __name__ == "__main__":
    main()
