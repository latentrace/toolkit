"""The identifier lint: every registry identifier a deliverable prints is checked against the name its custodian
holds for it.

Data2Story's detective (arXiv 2606.11176, its instance_verification rules) copies an id from a fetched page, never
from recall, resolves it, compares the returned title with the label, and drops the instance on a mismatch rather
than editing the label to fit; its runs had produced 4 dead ids of 7. Our packages print FEC committee ids, CIKs
and LEIs beside the names they belong to, and until now nothing read one against its registry.

Three kinds, each from its tested-client driver (tools/identifier_receipt.py resolves them):

    fec  C00 and six digits                  INFL-02  FecClient.committee_by_id
    cik  after the word CIK, 1 to 10 digits  CORP-01  EdgarClient.submissions
    lei  after LEI, or any token passing     CORP-03  GleifClient.by_lei
         the ISO 17442 check digits

An EIN is not read here. The IRS's own record is catalogue row INFL-04 (docs/sources/IRS-TEOS_README.md): a driver
over it, with a row in _PATTERNS and CATALOGUE and a branch in tools/identifier_receipt.py, brings the kind back.

An id inside a URL is skipped. A label is read only where the id follows a name, as `Name (TYPE id` or
`Name, TYPE id`; the label is the trailing run of capitalized words in that clause. Labels and custodian names are
compared as token sets (names.norm_key): they agree when either contains the other. Agreement is a screen for a
typo or a wrong id; it decides no identity (lt-entity-resolution does).

The receipt `<stem>.identifiers.csv` sits beside the document, one row per id: kind, identifier, custodian_name,
catalogue_row, url, as_of, status (found, not_found, error), note, override, decided_by, reason. Lint
`identifiers` (fail class): lei_checksum (a labeled LEI whose check digits fail, receipt or not); and with a
receipt, identifier_unresolved (an id the receipt lacks), identifier_not_found (status other than found),
identifier_label_mismatch, and identifier_bad_override (override=yes without who and why). A valid override passes
its id whatever the status or label, so a later label edit on that id is not re-read. Lint
`identifiers_unreceipted` (warn class): ids and no receipt. Read-only, no network; ASCII-only stdout.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wt.sources._base.names import norm_key

SUFFIX = ".identifiers.csv"
COLUMNS = ("kind", "identifier", "custodian_name", "catalogue_row", "url", "as_of", "status", "note",
           "override", "decided_by", "reason")
CATALOGUE = {"fec": "INFL-02", "cik": "CORP-01", "lei": "CORP-03"}

_PATTERNS = [
    ("lei", re.compile(r"\bLEI[\s:#]*([0-9A-Z]{20})(?![0-9A-Za-z])"), True),
    ("cik", re.compile(r"\bCIK[\s:#]*0*(\d{1,10})(?!\d)"), True),
    ("fec", re.compile(r"(?<![0-9A-Za-z])(C00\d{6})(?![0-9A-Za-z])"), False),
    ("lei", re.compile(r"(?<![0-9A-Za-z])([0-9A-Z]{18}[0-9]{2})(?![0-9A-Za-z])"), False),
]
_URL = re.compile(r"https?://[^\s)\]>]+")
_TYPE_TAIL = re.compile(r"(?:\bFEC(?:\s+committee)?(?:\s+ID)?|\bcommittee\s+ID|\bLEI|\bCIK|\bEIN)[\s:#]*$", re.I)
_DELIMS = re.compile(r"[\[(|;:]|,\s|\.\s|\*\*")
_CONNECTORS = {"of", "for", "the", "and", "&", "de", "du", "la", "von", "van", "der", "y"}
_PAREN = re.compile(r"\([^()]*\)")
_POSSESSIVE = re.compile(r"['\u2019]s$")
_META = {"gleif", "sec", "fec", "irs", "lei", "cik", "ein", "edgar", "api", "id", "no", "number", "record",
         "ogrn", "inn", "kpp", "crn", "uei", "duns"}


@dataclass
class Ident:
    kind: str
    value: str
    label: str
    line: int
    labeled_kind: bool  # the kind's own word sat beside it (LEI, CIK, EIN)


def lei_valid(lei: str) -> bool:
    """ISO 17442 / ISO 7064 MOD 97-10: the letters as 10..35, the whole read as one number, remainder 1."""
    if not re.fullmatch(r"[0-9A-Z]{18}[0-9]{2}", lei or ""):
        return False
    return int("".join(str(int(c, 36)) for c in lei)) % 97 == 1


def _label(line_text: str) -> str:
    """The name an id follows: `Name (TYPE` or `Name, TYPE`; '' when the id is not in that shape."""
    pre = _TYPE_TAIL.sub("", line_text).rstrip()
    if pre.endswith("("):
        pre = pre[:-1]
    elif pre.endswith(","):
        pre = pre[:-1]
    else:
        return ""
    pre = _PAREN.sub(" ", pre)  # a source id or gloss in parentheses is never the name: "Foo Inc (S28), EIN"
    parts = _DELIMS.split(pre)
    toks = [_POSSESSIVE.sub("", t.strip("*_\"'`\u201c\u201d")) for t in (parts[-1] if parts else "").split()]
    run: List[str] = []
    for t in reversed(toks):
        if not t:
            continue
        head = t[0]
        capital = head.isdigit() or (head.isalpha() and head.isupper())
        if capital:
            run.append(t)
        elif t.lower() in _CONNECTORS and run:
            run.append(t)
        elif run:
            break
    while run and run[-1].lower() in _CONNECTORS:
        run.pop()
    words = list(reversed(run))
    # a registry word or a bare number beside an id is another id ("OGRN 0000000000000"), not a name
    if not [w for w in words if any(c.isalpha() for c in w) and w.lower().strip(".,") not in _META]:
        return ""
    label = " ".join(words)
    return label if tokens(label) else ""


def extract(text: str) -> List[Ident]:
    """Every identifier the text prints outside a URL, in reading order, each with its label ('' if none)."""
    urls = [m.span() for m in _URL.finditer(text)]
    taken: List[Tuple[int, int]] = []
    found: List[Tuple[int, Ident]] = []
    for kind, pat, labeled in _PATTERNS:
        for m in pat.finditer(text):
            s, e = m.span(1)
            if any(a <= s < b for a, b in urls) or any(a <= s < b for a, b in taken):
                continue
            value = m.group(1)
            if kind == "lei" and not labeled and not lei_valid(value):
                continue
            taken.append((s, e))
            start = m.start()
            line_start = text.rfind("\n", 0, start) + 1
            found.append((s, Ident(kind, value, _label(text[line_start:start]),
                                   text.count("\n", 0, start) + 1, labeled)))
    return [i for _, i in sorted(found, key=lambda t: t[0])]


def tokens(name: str) -> set:
    return set(norm_key(name or "").split())


def labels_agree(label: str, custodian: str) -> bool:
    a, b = tokens(label), tokens(custodian)
    return bool(a) and bool(b) and (a <= b or b <= a)


def receipt_path(md_path) -> Optional[Path]:
    if md_path is None:
        return None
    p = Path(md_path)
    return p.with_name(p.stem + SUFFIX)


def read_receipt(path: Path) -> Dict[Tuple[str, str], Dict[str, str]]:
    with io.open(path, encoding="utf-8-sig", newline="") as f:
        return {(r.get("kind", "").strip(), r.get("identifier", "").strip()):
                {k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)}


def write_receipt(path: Path, rows: List[Dict[str, str]]) -> None:
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(COLUMNS), lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLUMNS})


def check(text: str, md_path=None) -> List[Tuple[str, str]]:
    """The `identifiers` violations (fail class)."""
    found = extract(text)
    out = [("lei_checksum", "L%d: LEI %s fails the ISO 17442 check digits" % (i.line, i.value))
           for i in found if i.kind == "lei" and not lei_valid(i.value)]
    path = receipt_path(md_path)
    if path is None or not path.is_file():
        return out
    receipt = read_receipt(path)
    for i in found:
        if i.kind == "lei" and not lei_valid(i.value):
            continue
        row = receipt.get((i.kind, i.value))
        where = "L%d: %s %s" % (i.line, i.kind, i.value)
        if row is None:
            out.append(("identifier_unresolved", "%s is not in %s; run tools/identifier_receipt.py"
                        % (where, path.name)))
            continue
        if row.get("override", "").lower() == "yes":
            if row.get("decided_by") and row.get("reason"):
                continue
            out.append(("identifier_bad_override", "%s: override=yes needs decided_by and reason" % where))
        if row.get("status") != "found":
            out.append(("identifier_not_found", "%s: %s answered %s on %s %s"
                        % (where, row.get("catalogue_row") or "the custodian", row.get("status") or "nothing",
                           row.get("as_of") or "?", row.get("note") or "")))
        elif i.label and not labels_agree(i.label, row.get("custodian_name", "")):
            out.append(("identifier_label_mismatch", "%s: the page says '%s'; %s names '%s'"
                        % (where, i.label, row.get("catalogue_row") or "the custodian",
                           row.get("custodian_name", ""))))
    return out


def unreceipted(text: str, md_path=None) -> List[Tuple[str, str]]:
    """The `identifiers_unreceipted` warning: a document that prints ids and carries no receipt."""
    path = receipt_path(md_path)
    if path is None or path.is_file():
        return []
    found = [i for i in extract(text) if not (i.kind == "lei" and not lei_valid(i.value))]
    if not found:
        return []
    kinds = sorted({i.kind for i in found})
    return [("identifiers_unreceipted", "%d identifier(s) (%s) and no %s; run tools/identifier_receipt.py"
             % (len({(i.kind, i.value) for i in found}), ", ".join(kinds), path.name))]
