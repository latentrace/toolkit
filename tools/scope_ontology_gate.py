#!/usr/bin/env python3
"""scope_ontology_gate: a scoping brief names its link kinds and the schema its atoms fill.

    python3 tools/scope_ontology_gate.py                       every bound scoping brief under docs/claude-code/
    python3 tools/scope_ontology_gate.py <brief.md> [...]      these files, whatever their date
    python3 tools/scope_ontology_gate.py --vocab <csv> ...     check verbs against another vocabulary

A scoping brief's lead hypothesis turns on link kinds that satisfy it and link kinds that rule it out. Named only in
prose, with none mapped to a verb, the kinds the vocabulary keeps apart and the kinds it has no verb for read
alike, and an atoms table can name no FtM property although the skill's checklist asks for one. The skill carries a
LINK KINDS block (skills/lt-investigation-scoping/SKILL.md, method step 2a), and this lint refuses a scoping
brief that leaves it out.

What it refuses, each finding with its line:

1. no LINK KINDS table, which is a markdown table with a "Link kind" column;
2. a LINK KINDS table without the columns Hypothesis, Link kind, Satisfies or rules out, Record field that carries
   it, Verb and FtM edge;
3. a Verb cell that is neither an active ``pref_label`` of ``inputs/vocab/relationship_canonical.csv`` nor
   ``model gap: <the decision it needs>`` nor ``property: <column>`` (a property comparison with no edge, such as a
   shared address read off the node columns); a deprecated label is refused with its replacement named;
4. atoms with no FtM property: no atoms table (a table with an "Atom" column) carries an FtM or schema column, an atom
   in a table without one has no row in a table with one, or an atom's FtM cell is empty. A brief written in the
   skill's list form passes this check on its ``ATOMS -> RECORDS -> SCHEMA`` label;
5. a LINK KINDS row whose Verb cell is an active label and whose FtM edge cell names a schema the projector never
   emits for that verb. The routes are read from ``wt.ftm_export.project.route`` over
   ROUTE_SCHEMAS at both ends, the office-holding roles of ROUTE_ROLES, with and without a post node and a deal end,
   so a cell agrees when some endpoint pair the projector can see routes the verb to it; UnknownLink agrees only for a
   verb with no other route, since the range guard sends every verb there off its range. The cell's first word is the
   schema (``Directorship (an officer of a company)`` reads Directorship). A model-gap or property row is not read.

A scoping brief is a file ``docs/claude-code/*-SCOPE_*.md`` that carries a hypothesis heading (``## 3. Hypotheses``,
or the template's ``HYPOTHESIS`` label). A job brief that shares the suffix, such as an earlier job's own, carries none and
is passed over. The lint binds a scoping brief dated on or after FROM, and an older one that has added a LINK KINDS
table. A path passed on the command line is read whatever its date or headings. Tables inside fenced blocks are not
read, so a pasted template with placeholders is no table.

Exit codes: 0 clean, 1 a finding, 2 usage. Stdlib only, pure apart from reading the vocabulary and importing the
repository's own projector for check 5; ASCII output.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
FROM = datetime.date(2026, 11, 28)
VOCAB = ROOT / "inputs" / "vocab" / "relationship_canonical.csv"
PATTERN = "docs/claude-code/*-SCOPE_*.md"
LINK_COLUMNS = ("Hypothesis", "Link kind", "Satisfies or rules out", "Record field that carries it", "Verb",
                "FtM edge")
DATE_RE = re.compile(r"(20\d\d)-(\d\d)-(\d\d)")
HEADING_HYPOTHESIS_RE = re.compile(r"^#+\s.*\bhypothes[ei]s\b", re.I)
TEMPLATE_HYPOTHESIS_RE = re.compile(r"^\**HYPOTHES[EI]S\b")   # the template's label: capitals only, so a
                                                                # wrapped prose line that starts "hypothesis" is not one
LIST_FORM_RE = re.compile(r"ATOMS\s*->\s*RECORDS\s*->\s*SCHEMA")
# check 5: the endpoint schemas and roles the route grid walks (projected FtM schema names)
# CourtCase: a court-party verb routes to CourtCaseParty only with a case target
ROUTE_SCHEMAS = ("Person", "Organization", "Company", "LegalEntity", "PublicBody", "Security", "Document", "Event",
                 "CryptoWallet", "CourtCase")
ROUTE_ROLES = ("", "director", "employee", "secretary")
FTM_EDGE_RE = re.compile(r"^([A-Z][A-Za-z]+(?::[a-z][A-Za-z]*)?)\b")
_ROUTES = {}


def _ascii(text):
    return str(text).encode("ascii", "replace").decode("ascii")


def load_vocab(path=None):
    """{pref_label: (status, replaced_by)} from the relationship vocabulary."""
    path = pathlib.Path(path) if path else VOCAB
    with path.open(encoding="utf-8", newline="") as fh:
        return {(r.get("pref_label") or "").strip(): ((r.get("status") or "").strip(),
                                                       (r.get("replaced_by") or "").strip())
                for r in csv.DictReader(fh) if (r.get("pref_label") or "").strip()}


def doc_date(path):
    """The last date in the file name, else None."""
    hits = DATE_RE.findall(pathlib.PurePath(str(path)).name)
    if not hits:
        return None
    try:
        return datetime.date(*(int(x) for x in hits[-1]))
    except ValueError:
        return None


def _unfenced(text):
    """(line number, stripped line) for every line outside a fenced block."""
    out, fenced = [], False
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.startswith("```") or line.startswith("~~~"):
            fenced = not fenced
            continue
        if not fenced:
            out.append((n, line))
    return out


def _cells(line):
    """A table row's cells, the outer pipes dropped and an escaped pipe kept inside its cell."""
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", body)]


def tables(text):
    """Each markdown table outside a fence as {"line": header line, "header": [...], "rows": [(line, cells)]}."""
    out, block = [], []

    def flush():
        if len(block) >= 2 and re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?", block[1][1]):
            out.append({"line": block[0][0], "header": _cells(block[0][1]),
                        "rows": [(n, _cells(l)) for n, l in block[2:]]})
        del block[:]

    for n, line in _unfenced(text):
        if line.startswith("|"):
            block.append((n, line))
        else:
            flush()
    flush()
    return out


def _col(header, name):
    """The index of the column whose header starts with `name`, case and markup aside, else None."""
    want = name.lower()
    for i, h in enumerate(header):
        if re.sub(r"[*`_]", "", h).strip().lower().startswith(want):
            return i
    return None


def is_scoping_brief(text):
    return any(HEADING_HYPOTHESIS_RE.match(line) or TEMPLATE_HYPOTHESIS_RE.match(line) for _n, line in _unfenced(text))


def has_link_kinds(text):
    return any(_col(t["header"], "Link kind") is not None for t in tables(text))


def scoping_path(path):
    return pathlib.PurePosixPath(str(path).replace("\\", "/")).match(PATTERN)


def binds(path, text, start=FROM):
    """A scoping brief under PATTERN, dated from `start` on (or undated), or older with a LINK KINDS table."""
    if not scoping_path(path) or not is_scoping_brief(text):
        return False
    d = doc_date(path)
    return d is None or d >= start or has_link_kinds(text)


def _verb_finding(cell, vocab):
    v = re.sub(r"[`*]", "", cell).strip()
    low = v.lower()
    if not v:
        return ("the Verb cell is empty: write an active label, 'model gap: <the decision it needs>' or "
                "'property: <column>'")
    if low.startswith("model gap:"):
        return None if v[len("model gap:"):].strip() else "'model gap:' names no decision"
    if low.startswith("property:"):
        return None if v[len("property:"):].strip() else "'property:' names no column"
    if v not in vocab:
        return ("%r is not a label of the vocabulary: write an active label, or 'model gap: <the decision it "
                "needs>'" % _ascii(v))
    status, replaced = vocab[v]
    if status != "active":
        return "%r is %s in the vocabulary%s" % (_ascii(v), status or "not active",
                                                 " (replaced by %s)" % replaced if replaced else "")
    return None


def routes_for(verb):
    """Every schema ``wt.ftm_export.project.route`` returns for `verb` over the grid of ROUTE_SCHEMAS at both ends,
    ROUTE_ROLES, a post node or none, a leaf edge or a core one, and a deal end or none. None (an edge the projector
    skips) is left out. The range guard sends any verb to UnknownLink on an endpoint pair outside its range, so
    UnknownLink counts as a route only for a verb with no other edge route (the wallet fold and the deal fold, which
    give CryptoWallet:holder and Event, are added after and do not count): a LINK KINDS row that writes UnknownLink for OWNS
    names the projector's refusal, not the verb's route."""
    if verb not in _ROUTES:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from wt.ftm_export.project import route
        got = set()
        for src in ROUTE_SCHEMAS:
            for tgt in ROUTE_SCHEMAS:
                for role in ROUTE_ROLES:
                    for post in (False, True):
                        for leaf in (False, True):
                            got.add(route(verb, src, tgt, is_leaf=leaf, role=role, has_post=post))
        folds = {r for r in got if r == "CryptoWallet:holder"}
        folds.add(route(verb, "Person", "Event", deal_end=True))
        got -= folds
        got.discard(None)
        if got - {"UnknownLink"}:
            got.discard("UnknownLink")
        got |= folds - {None}
        _ROUTES[verb] = frozenset(got)
    return set(_ROUTES[verb])


def ftm_edge_schema(cell):
    """The schema an FtM edge cell names: its first word, markup aside, or "" when it names none."""
    m = FTM_EDGE_RE.match(re.sub(r"[`*]", "", cell or "").strip())
    return m.group(1) if m else ""


def _route_finding(verb_cell, ftm_cell, vocab):
    v = re.sub(r"[`*]", "", verb_cell).strip()
    if v not in vocab or vocab[v][0] != "active":
        return None
    routes = routes_for(v)
    got = ftm_edge_schema(ftm_cell)
    if got in routes:
        return None
    return ("the FtM edge cell %r is not a route the projector emits for %s (its routes: %s)"
            % (_ascii(ftm_cell.strip() or "(empty)"), _ascii(v), ", ".join(sorted(routes))))


def link_kind_findings(text, vocab):
    found = []
    link = [t for t in tables(text) if _col(t["header"], "Link kind") is not None]
    if not link:
        return [(0, "no LINK KINDS table: add one with the columns %s, one row per link kind each hypothesis turns "
                    "on" % " | ".join(LINK_COLUMNS))]
    for t in link:
        missing = [c for c in LINK_COLUMNS if _col(t["header"], c.split(" that ")[0]) is None]
        if missing:
            found.append((t["line"], "the LINK KINDS table lacks the column(s) %s" % ", ".join(missing)))
        vi = _col(t["header"], "Verb")
        if vi is None:
            continue
        fi = _col(t["header"], "FtM edge")
        for n, cells in t["rows"]:
            verb = cells[vi] if vi < len(cells) else ""
            msg = _verb_finding(verb, vocab)
            if msg:
                found.append((n, msg))
            elif fi is not None:
                msg = _route_finding(verb, cells[fi] if fi < len(cells) else "", vocab)
                if msg:
                    found.append((n, msg))
    return found


def _ftm_col(header):
    for i, h in enumerate(header):
        low = h.lower()
        if "ftm" in low or "schema" in low:
            return i
    return None


def _atom_id(header, cells):
    i = _col(header, "#")
    key = cells[i] if i is not None and i < len(cells) else (cells[0] if cells else "")
    return re.sub(r"[*`]", "", key).strip()


def atom_findings(text):
    atoms = [t for t in tables(text) if any(re.sub(r"[*`]", "", h).strip().lower() == "atom" for h in t["header"])]
    if not atoms:
        if any(LIST_FORM_RE.search(line) for _n, line in _unfenced(text)):
            return []
        return [(0, "no atoms table: add one with an 'Atom' column and an FtM or schema column")]
    with_ftm = [t for t in atoms if _ftm_col(t["header"]) is not None]
    if not with_ftm:
        return [(atoms[0]["line"], "the atoms table has no FtM or schema column: name the FtM property a hit fills")]
    found, mapped = [], set()
    for t in with_ftm:
        fi = _ftm_col(t["header"])
        for n, cells in t["rows"]:
            aid = _atom_id(t["header"], cells)
            mapped.add(aid)
            if not (cells[fi] if fi < len(cells) else "").strip():
                found.append((n, "atom %s names no FtM property" % _ascii(aid)))
    for t in atoms:
        if t in with_ftm:
            continue
        for n, cells in t["rows"]:
            aid = _atom_id(t["header"], cells)
            if aid and aid not in mapped:
                found.append((n, "atom %s is in no atoms table with an FtM or schema column" % _ascii(aid)))
    return found


def findings(text, vocab):
    """Every finding for one scoping brief's text, as (line, message), in line order; line 0 is the whole file."""
    return sorted(link_kind_findings(text, vocab) + atom_findings(text), key=lambda f: f[0])


def discover(root=ROOT, start=FROM):
    out = []
    for p in sorted((pathlib.Path(root) / "docs" / "claude-code").glob("*-SCOPE_*.md")):
        rel = p.relative_to(root).as_posix()
        if binds(rel, p.read_text(encoding="utf-8"), start):
            out.append(p)
    return out


def check_files(paths, vocab, out=print):
    total = 0
    for p in paths:
        p = pathlib.Path(p)
        try:
            shown = p.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            shown = p.as_posix()
        for n, msg in findings(p.read_text(encoding="utf-8"), vocab):
            total += 1
            out("scope_ontology_gate: REFUSED %s%s: %s" % (_ascii(shown), ":%d" % n if n else "", msg))
    return total


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="*", help="scoping briefs to read; none reads every bound brief")
    ap.add_argument("--vocab", default=None, help="the relationship vocabulary (default %s)" % VOCAB.relative_to(ROOT))
    ap.add_argument("--all-dates", action="store_true", help="bind scoping briefs dated before %s too" % FROM)
    a = ap.parse_args(argv)
    vocab = load_vocab(a.vocab)
    paths = a.paths or discover(start=datetime.date.min if a.all_dates else FROM)
    n = check_files(paths, vocab)
    if not n:
        print("scope_ontology_gate: clean (%d file(s))" % len(paths))
    return 1 if n else 0


if __name__ == "__main__":
    raise SystemExit(main())
