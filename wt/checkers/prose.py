"""Rendered-prose lints for the dossier build (design spec 2026-06-17 s4).

Two static, read-only checks over a generated content.md (no network, no canon):

  * no_dash      - fails on any em-dash (U+2014) or en-dash (U+2013) in the prose.
                   The writing norm removes both; a hyphen-minus '-' is fine.
  * link_validation - every link renders as a real, resolvable hyperlink:
        - no bold-wrapped anchor (`**[x](url)**`) - the docx builder renders that
          as plain text, so it is a dead link in the output;
        - no dead link - a markdown `[anchor](url)` with an empty anchor or a url
          that is not http(s);
        - no plain link - a bare http(s) URL sitting outside a markdown link.

These are BUILD-TIME guards, not source checkers: they take rendered text, not a
subject, so they live beside the the checker framework SourceChecker framework but do not
subclass it (no probe / no presence verdict / no canon). The dossier CLI runs
`lint()` after rendering and STOPs on any violation; the projector itself emits
the unbolded, dash-free prose, so a green build is the steady state.

ASCII-only stdout (Windows cp1252 terminal lane); callers read/write UTF-8.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Tuple

EM_DASH = "—"        # em-dash
EN_DASH = "–"        # en-dash

# A markdown inline link: [anchor](url). url has no ')' in any dossier source, so a
# greedy-free [^)]+ is exact here (the link-validation check asserts that).
_MD_LINK = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")
# A bold span (non-greedy, so adjacent bold spans on one line do not merge and a link
# sitting BETWEEN two bold spans is not mis-flagged). A markdown link anywhere inside a
# bold span renders as plain text in the docx builder, so it is a dead link in output -
# this catches both the tight `**[x](url)**` and the trailing-punctuation `**[x](url):**`
# variant.
_BOLD_SPAN = re.compile(r"\*\*(.+?)\*\*")
_BARE_URL = re.compile(r"https?://\S+")

# A numbered body section header ("## 3. REVOLVING DOOR / CONFLICTS"); any '## '
# header is a section boundary. The so-what fold
# requires every numbered section to OPEN with a so-what lead-in, marked '**So
# what:**'. The unnumbered EXECUTIVE SUMMARY / Core-issue sections are exempt.
_H2 = re.compile(r"^##\s+\S")
_NUMBERED_SECTION = re.compile(r"^##\s+\d+\.\s+\S")
SOWHAT_MARK = "**So what:**"


@dataclass
class LintResult:
    """One lint's verdict. `violations` is a list of (kind, snippet) pairs; ok iff
    empty. `name` is the short lint id surfaced on the matrix / STOP line."""
    name: str
    violations: List[Tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.violations

    def finding(self) -> str:
        if self.ok:
            return "clean"
        head = "; ".join(f"{k}: {s}" for k, s in self.violations[:3])
        more = "" if len(self.violations) <= 3 else f" (+{len(self.violations) - 3} more)"
        return f"{len(self.violations)} violation(s) - {head}{more}"


# The owner's verbatim block (wt.checkers.deliverable.VERBATIM_OPEN, kept here to spare a circular import):
# text the maintainer supplies goes in as written, and when a check cannot take it the tool changes, not the text.
_VERBATIM_OPEN = re.compile(r"^\s*<!--\s*verbatim\s*-->\s*$", re.I)
_VERBATIM_CLOSE = re.compile(r"^\s*<!--\s*/verbatim\s*-->\s*$", re.I)


def dash_violations(text: str) -> List[Tuple[str, str]]:
    """Every line carrying an em-dash or en-dash, as (kind, 'Lnn: <snippet>'). A line inside the
    owner's verbatim block is his own text and passes."""
    out = []
    inside = False
    for i, line in enumerate(text.splitlines(), 1):
        if _VERBATIM_OPEN.match(line):
            inside = True
        elif _VERBATIM_CLOSE.match(line):
            inside = False
        if inside:
            continue
        if EM_DASH in line:
            out.append(("em_dash", f"L{i}: {line.strip()[:70]}"))
        if EN_DASH in line:
            out.append(("en_dash", f"L{i}: {line.strip()[:70]}"))
    return out


def _nav_keys(text: str) -> set:
    """The anchors tools/lt_doc_pdf.py sets on a document whose meta line carries nav= (2026-10-05): 'sec-2.1' for a numbered heading, 'ch-01' for a chapter, 'src-R1-24' for a ledger row's ID.
    Empty without nav, so every other document's internal links stay dead links."""
    if not re.search(r"<!--\s*meta:[^>]*\bnav=\d", text):
        return set()
    keys = set()
    for m in re.finditer(r"^#{2,3} (\d+(?:\.\d+)*)\.?\s", text, re.M):
        n = m.group(1)
        keys.add(f"ch-{n}" if re.fullmatch(r"\d{2}", n) else f"sec-{n}")
    for m in re.finditer(r"^\| ((?:B\d-\d+[a-z]?|S\d{3,4})(?:, (?:B\d-\d+[a-z]?|S\d{3,4}))*) \|", text, re.M):
        keys.update(f"src-{x}" for x in m.group(1).split(", "))
    return keys


def link_violations(text: str) -> List[Tuple[str, str]]:
    """Bold-wrapped anchors, dead markdown links, and bare/plain URLs."""
    out = []
    for m in _BOLD_SPAN.finditer(text):
        if _MD_LINK.search(m.group(1)):     # a link inside a bold span -> renders plain
            out.append(("bold_anchor", m.group(0)[:80]))
    keys = _nav_keys(text)
    for m in _MD_LINK.finditer(text):
        anchor, url = m.group(1).strip(), m.group(2).strip()
        if anchor and url.startswith("#") and url[1:] in keys:
            continue                        # an internal link to an anchor the nav render sets
        if not anchor or not url.startswith(("http://", "https://")):
            out.append(("dead_link", m.group(0)[:80]))
    # bare URL = an http(s) URL left after the markdown links are blanked out.
    stripped = _MD_LINK.sub(" ", text)
    for m in _BARE_URL.finditer(stripped):
        out.append(("plain_link", m.group(0)[:80]))
    return out


def sowhat_violations(text: str) -> List[Tuple[str, str]]:
    """Every numbered '## N. TITLE' section that lacks a so-what lead-in (no
    '**So what:**' line before the next '## ' header). The so-what fold: a rendered claim section must open with a so-what (why-matters /
    what-it-establishes / what-we-don't-yet-know). The unnumbered EXECUTIVE SUMMARY and
    Core-issue sections are synthesis / structural and exempt."""
    out = []
    lines = text.splitlines()
    heads = [i for i, l in enumerate(lines) if _H2.match(l)]
    for k, i in enumerate(heads):
        if not _NUMBERED_SECTION.match(lines[i]):
            continue
        end = heads[k + 1] if k + 1 < len(heads) else len(lines)
        if not any(SOWHAT_MARK in l for l in lines[i:end]):
            out.append(("missing_sowhat", lines[i].lstrip("#").strip()[:70]))
    return out


def lint(text: str) -> List[LintResult]:
    """Run every prose lint over `text`. Returns one LintResult per lint."""
    return [
        LintResult("no_dash", dash_violations(text)),
        LintResult("link_validation", link_violations(text)),
        LintResult("sowhat_coverage", sowhat_violations(text)),
    ]


def ok(text: str) -> bool:
    """True iff `text` passes every prose lint."""
    return all(r.ok for r in lint(text))


def report(text: str) -> str:
    """A short ASCII report (PASS/FAIL per lint), for the build runlog / STOP line."""
    results = lint(text)
    good = all(r.ok for r in results)
    lines = ["PROSE LINTS - %s (%d/%d clean)"
             % ("PASS" if good else "FAIL",
                sum(r.ok for r in results), len(results))]
    for r in results:
        lines.append("  [%s] %s - %s"
                     % ("PASS" if r.ok else "FAIL", r.name, r.finding()))
    return "\n".join(lines) + "\n"


__all__ = ["LintResult", "dash_violations", "link_violations", "sowhat_violations",
           "lint", "ok", "report", "EM_DASH", "EN_DASH", "SOWHAT_MARK"]
