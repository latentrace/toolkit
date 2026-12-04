"""FARA eFile DOCUMENT references (pure, network-free, unit-tested).

The gap this closes. `fara_client.py` speaks three Active JSON endpoints
(Registrants / ForeignPrincipals / ShortFormRegistrants) and knows nothing about
filings. Every filing canon holds arrived by hand: one job fetched
a registrant's supplementals on 2026-09-10, another 39 filings
on 2026-09-11, both by TLS-verified GET against `efile.fara.gov/docs/`. This
module is the offline half of that work made repeatable: name a filing, parse a
filing reference, read what canon already holds, and say what is still missing.

It does NOT fetch. The live pull is kickoff-gated (`lt-hydration-kickoff`)
and runs on a local machine: the remote container's proxy refuses `efile.fara.gov`
(measured 2026-09-10, 09-11 and 09-21). This module is also route-independent --
bulk files, a per-registrant document index, or Aleph dataset 712 all still need
a filing identified, named, de-duplicated and diffed against canon, which is
exactly what is here.

The URL grammar, measured not assumed. All 40 distinct document links in one
partner report conform, 40/40, with no exceptions:

    https://efile.fara.gov/docs/<reg>-<Doc-Type>-<YYYYMMDD>-<seq>.pdf

`<reg>` is the FARA registration number (canon keys registrants `FARA:<reg>`),
`<seq>` is that filing's sequence within the registration. The shape is
deterministic but NOT guessable: date and sequence are per filing, so a fetch
plan is built from an index or a bulk file, never by enumerating this pattern.

Two different eFile URLs live in `documents_v2.csv` and only one is a filing:
the `/docs/...pdf` document, and the ORDS registrant PAGE
(`/ords/fara/f?p=1381:201:::::P201_REG_NUMBER:<reg>`), which is a search result
for a registrant, not a filing. Counting the page as a filing overstates
holdings, so `parse_doc_url` returns None for it and `parse_registrant_page`
reads it separately.
"""
import re
from collections import Counter, namedtuple

# Filing types observed across those 40 links and canon's held rows. Not a
# closed set: eFile serves others (Exhibit-C, Dissemination-Report). Parsing is
# by grammar, not by this tuple; it is the vocabulary for reporting and for the
# worklist's coverage columns.
DOC_TYPES = (
    "Exhibit-AB",
    "Supplemental-Statement",
    "Informational-Materials",
    "Amendment",
    "Short-Form",
    # Added 2026-09-21. The first enumeration of the registrants' own
    # document indexes returned 23 Registration-Statement and 21 Exhibit-C filings --
    # types the source has always served and this tuple never named. Nothing was
    # broken: _DOC_RE matches any type token, so both parsed, and write_coverage
    # bucketed them under "other". But the vocabulary the coverage report and any
    # downstream minting read from was silently short by two, and the test below only
    # checked its own fixture urls, so the suite could not see it.
    "Registration-Statement",
    "Exhibit-C",
)

#: Filing types that carry declared payments. The amount-provenance rule
#: (declared | imputed | undisclosed) has no feeder without these.
#:
#: Registration-Statement is deliberately NOT here despite being added to DOC_TYPES on
#: 2026-09-21: Form NSD-1 registers the agent and names the principal, but the
#: six-month receipts and disbursements (items 14 and 15) live only on the supplemental,
#: Form NSD-2. A registration statement is an identity record, not a money record.
MONEY_TYPES = ("Supplemental-Statement",)

DOC_HOST = "efile.fara.gov"

_DOC_RE = re.compile(
    r"efile\.fara\.gov/docs/"
    r"(?P<reg>\d+)-"
    r"(?P<doc_type>[A-Za-z][A-Za-z-]*?)-"
    r"(?P<filed>\d{8})-"
    r"(?P<seq>\d+)\.pdf",
    re.IGNORECASE,
)

# The ORDS registrant page: a search result for one registration, not a filing.
_PAGE_RE = re.compile(
    r"efile\.fara\.gov/ords/fara/f\?p=[^:]*:[^:]*:*[^:]*:*P201_REG_NUMBER:(?P<reg>\d+)",
    re.IGNORECASE,
)

#: One filing on the eFile document host.
#: reg: registration number as printed (digits, no zero-padding applied).
#: doc_type: as printed, hyphenated ("Exhibit-AB").
#: filed: the filing date, "YYYYMMDD" as printed.
#: seq: sequence within the registration, int.
DocRef = namedtuple("DocRef", "reg doc_type filed seq")


def parse_doc_url(url):
    """A DocRef for an eFile FILING url, else None.

    None for the ORDS registrant page, for any other host, and for anything that
    does not match the grammar -- callers treat None as "not a filing reference",
    never as a parse failure to route around.
    """
    if not url:
        return None
    m = _DOC_RE.search(str(url))
    if not m:
        return None
    return DocRef(m.group("reg"), m.group("doc_type"), m.group("filed"), int(m.group("seq")))


def parse_registrant_page(url):
    """The registration number behind an ORDS registrant-page url, else None."""
    if not url:
        return None
    m = _PAGE_RE.search(str(url))
    return m.group("reg") if m else None


def doc_url(ref, scheme="https"):
    """The canonical document url for a DocRef (the inverse of parse_doc_url).

    Used to name a filing for a fetch the KEYBOARD performs, never to enumerate
    candidate filings: seq and filed are not derivable, so a url built for a
    filing nobody has indexed is a guess.
    """
    return "%s" "://%s/docs/%s-%s-%s-%d.pdf" % (
        scheme, DOC_HOST, ref.reg, ref.doc_type, ref.filed, ref.seq)


def doc_refs_from_text(text):
    """Every distinct DocRef mentioned in a blob of text, in first-seen order.

    For reading a report's extracted link list or a filing's own citations.
    """
    out, seen = [], set()
    for m in _DOC_RE.finditer(str(text or "")):
        ref = DocRef(m.group("reg"), m.group("doc_type"), m.group("filed"), int(m.group("seq")))
        if ref not in seen:
            seen.add(ref)
            out.append(ref)
    return out


def held_doc_refs(doc_rows, url_field="sourceUrl"):
    """DocRefs canon already holds, read from documents_v2 rows.

    Deliberately reads ONE field. A row's notes often repeat its own url inside a
    provenance tag, so scanning every column double-counts: on the 2026-09-21
    canon that reads 52 rows for 43 filings. The url of record is the url field.
    """
    out, seen = [], set()
    for row in doc_rows or ():
        ref = parse_doc_url(row.get(url_field) if hasattr(row, "get") else None)
        if ref is not None and ref not in seen:
            seen.add(ref)
            out.append(ref)
    return out


def coverage_by_registrant(refs):
    """{reg: Counter(doc_type)} -- what is held per registration, by filing type."""
    out = {}
    for ref in refs or ():
        out.setdefault(ref.reg, Counter())[ref.doc_type] += 1
    return out


def registrants_without(refs, doc_type):
    """Registrations present in refs that hold no filing of doc_type, sorted.

    The money question in one call: `registrants_without(held, "Supplemental-Statement")`
    names the registrations whose declared payments canon cannot see.
    """
    cov = coverage_by_registrant(refs)
    return sorted((reg for reg, c in cov.items() if not c.get(doc_type)), key=_reg_key)


def plan_fetch(wanted, held):
    """The DocRefs in `wanted` that `held` does not carry, de-duplicated.

    Stable order: registration, then filing date, then sequence -- so two runs
    over the same inputs produce the same worklist, and a diff of two plans is
    readable. This is the fetch plan handed to the keyboard leg; it performs no
    fetch and asserts nothing about whether a filing exists.
    """
    have = set(held or ())
    out, seen = [], set()
    for ref in wanted or ():
        if ref in have or ref in seen:
            continue
        seen.add(ref)
        out.append(ref)
    return sorted(out, key=lambda r: (_reg_key(r.reg), r.filed, r.seq))


def _reg_key(reg):
    """Sort registrations numerically where they are numeric, else by string."""
    return (0, int(reg), "") if str(reg).isdigit() else (1, 0, str(reg))
