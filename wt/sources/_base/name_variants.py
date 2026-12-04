"""Search spellings of a person's name (NAME-VARIANTS, 2026-10-21).

Why this exists. A registry, a court portal or a news archive indexes a person under one
spelling, and the name in hand is in another: "Doe, John Q." against "John Doe", "J. Doe"
against "John Q. Doe", "Müller" against "Mueller", a Cyrillic register against a Latin filing.
A sweep that queries one spelling returns a zero it had no way to avoid. Bellingcat's Name Variant
Search (https://bellingcat.github.io/name-variant-search/, a web page, so nothing a script can
call) does this by hand; this module does it in code, from the desk's own fold.

What it makes, in this order, each as a Variant(text, kind, use):

  as_written  the name, whitespace collapsed
  order       "Doe, John Q." and "Doe John Q." (surname first, with and without the comma),
              and "John Q. Doe" when the input is "Doe, John Q."
  no_middle   given name and family name only
  initials    "J. Doe", "J Doe", "John Q. Doe", "J. Q. Doe" and their dotless forms
  punctuation hyphens as spaces, apostrophes removed or as spaces ("O'Dell": ODell, O Dell)
  fold        a non-ASCII name as lower-case Latin (fold.fold); the structural forms above are
              made on it as well
  reading     each alternate romanization fold.variants() carries (ё as yo, ж as j, the German
              ae/oe/ue), whole name only

What it does not make, on purpose.
  - A suffix is never dropped. "John Doe Jr." and "John Doe" can be father and son, so no
    variant omits Jr., Sr., II, III or IV.
  - No nicknames (Robert, Bob). The person/nickname matching of the FARA resolver stays there.
  - Nothing for a company. Legal forms and the screen key belong to names.norm_key.
  - No match, merge or equality test. A variant is a spelling to search, never evidence that two
    records are one person: "John A. Doe" and "John B. Doe" share "John Doe" and
    "J. Doe", and that overlap is the reason to search both, not a reason to join them
    (PROJECT_INSTRUCTIONS, ER evidence standard; the lt-entity-resolution procedure
    decides). Every Variant carries use="search" to say so, and tests/test_name_variants.py
    holds this module to having no function that compares two names.

Capped at MAX_VARIANTS, most useful first. Used by the UK Find Case Law driver
(wt/sources/ukfcl, run_ukfcl --variants). Stdlib and wt.sources._base.fold only; no IO beyond the
command line:

    python3 -m wt.sources._base.name_variants "Doe, John Q."
"""
from __future__ import annotations

import sys
from typing import NamedTuple

from wt.sources._base import fold as _fold

USE = "search"
MAX_VARIANTS = 40

# Tokens that end a personal name without being part of it (compared lower-case, dots removed).
_SUFFIX = frozenset({"jr", "sr", "ii", "iii", "iv", "md", "phd", "esq"})
# Particles that belong to the family name that follows them.
_PARTICLE = frozenset({"van", "von", "der", "den", "de", "del", "della", "di", "da", "dos",
                       "du", "la", "le", "bin", "ibn", "al", "el", "ter", "ten", "st"})
_APOSTROPHES = "'’ʼ"


class Variant(NamedTuple):
    text: str
    kind: str
    use: str = USE


def _key(token):
    return token.lower().replace(".", "")


def _parse(name):
    """(given, middles, family tokens, suffix tokens, comma_form) of a cleaned name, or None
    when it has fewer than two name tokens."""
    comma_form = False
    if name.count(",") == 1:
        left, right = (p.strip() for p in name.split(","))
        if left and right and _key(right.split()[0]) not in _SUFFIX:
            name, comma_form = f"{right} {left}", True
    toks = name.replace(",", " ").split()
    suffix = []
    while len(toks) > 2 and _key(toks[-1]) in _SUFFIX:
        suffix.insert(0, toks.pop())
    if len(toks) < 2:
        return None
    family = [toks.pop()]
    while len(toks) > 1 and _key(toks[-1]) in _PARTICLE:
        family.insert(0, toks.pop())
    given, middles = toks[0], toks[1:]
    return given, middles, family, suffix, comma_form


def _initial(token):
    """"John" -> "J."; an initial already written ("Q.", "Q") stays as "Q."."""
    return token[0] + "."


def _undot(text):
    return text.replace(".", "")


def _structural(name):
    """The (text, kind) forms of one spelling, most useful first."""
    parsed = _parse(name)
    if parsed is None:
        return []
    given, middles, family, suffix, comma_form = parsed
    fam = " ".join(family)
    tail = " ".join(suffix)

    def join(*parts):
        return " ".join(p for p in (*parts, tail) if p)

    rest = " ".join([given, *middles])
    out = []
    if comma_form:
        out.append((join(rest, fam), "order"))
    out.append((f"{fam}, {join(rest)}", "order"))
    out.append((join(fam, rest), "order"))
    if middles:
        out.append((join(given, fam), "no_middle"))
    gi = _initial(given)
    out.append((join(gi, fam), "initials"))
    out.append((join(_undot(gi), fam), "initials"))
    if middles:
        mi = [_initial(m) for m in middles]
        for first, mids in ((given, mi), (gi, mi)):
            full = join(first, *mids, fam)
            out.append((full, "initials"))
            out.append((_undot(full), "initials"))
    return out


def _punctuation(name):
    out = []
    if "-" in name:
        out.append((name.replace("-", " "), "punctuation"))
    if any(a in name for a in _APOSTROPHES):
        bare = name
        spaced = name
        for a in _APOSTROPHES:
            bare = bare.replace(a, "")
            spaced = spaced.replace(a, " ")
        out += [(bare, "punctuation"), (" ".join(spaced.split()), "punctuation")]
    return out


def variants(name):
    """The search spellings of a person's name, as written first, no duplicates (compared
    without regard to case), at most MAX_VARIANTS. An empty or missing name gives []."""
    s = " ".join((name or "").split())
    if not s:
        return []
    forms = [(s, "as_written")]
    forms += _structural(s)
    forms += _punctuation(s)
    if not s.isascii():
        readings = _fold.variants(s)
        base = readings[0]
        forms.append((base, "fold"))
        forms += _structural(base)
        forms += [(r, "reading") for r in readings[1:]]
    seen, out = set(), []
    for text, kind in forms:
        text = " ".join(text.split())
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            out.append(Variant(text, kind))
    return out[:MAX_VARIANTS]


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or not args[0].strip():
        print('usage: python3 -m wt.sources._base.name_variants "Name"', file=sys.stderr)
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    for v in variants(args[0]):
        print(f"{v.kind}\t{v.text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
