"""The derived-figure recompute lint: every figure a briefing computes is recomputed from its components and read
against the words around it.

The editorial judge's rule "Do the arithmetic, in writing" held in prose only, and a total given as "more than" a nine-figure sum survived three review rounds; its stated components sum to about a fifth less flat, and it holds only with a 2 percent escalator. Dossiers already recompute their counts (wt/dossier/fidelity.py);
this gives a partner briefing the same check, after Data2Story's self-asserting notebook (arXiv 2606.11176).

A briefing may carry `<stem>.derived.csv` beside it, one row per derived figure:

    figure_id, published, qualifier, expression, components, sources
    F1, $12 million, more than, upfront + annual * ((1 + rate) ** years - 1) / rate,
        upfront=$2 million [S1]; annual=$1 million [S1]; rate=0.02 [S2]; years=10 [S1], S1;S2

`published` is the figure as the document prints it. `qualifier` is what the arithmetic supports: exact (to the
published precision), about (within ABOUT_TOLERANCE), more than, at least or less than. `expression` combines the
named components with numbers, + - * / ** and parentheses, read by an AST walker, never eval. A percent figure's
expression yields percentage points. Every component carries its source id in brackets.

A component may carry a state word after its source id, observed or estimated (2026-11-03;
the deliverable standard's section 5, rec R): `lindqvist_2020=$10 million [S2] estimated`. No word means observed. A row
with both states is a mixed row and must be a plain sum of its components. The sentence that prints a mixed row's
figure (for a tile, its scope line) must also print the observed share, and, when the largest estimated component is
more than a quarter of the total, that component's own value.

A component may name rows in place of a value, a committed CSV by repo-relative
path, a count or a sum of one column, the key column that identifies one unit, and any number of filters, equality
(column:value) or substring (column~text):

    income=rows(path=tests/fixtures/derived_rows/lda_issues.csv, sum=income, key=filing_uuid, where=filing_year:2025) [S1]

The recount keeps one row per key, so a sum repeated by a join and a count taken from the wrong field both fail. A
count counts the distinct keys whose counted column is filled; a sum takes each key's value once, and a blank cell adds
nothing. A path under work/, or one git does not track, is refused, since a reader must be able to recount it.

check() returns (kind, snippet) pairs for the `derived_figures` lint (fail class): derived_mismatch (the components
do not support the published figure under its qualifier), derived_fanout (the figure fails on one row per key and
holds on all rows), derived_rows_conflict (rows sharing a key disagree on the summed column), derived_qualifier (an
occurrence in the document reads with another qualifier: a "more than" figure restated as exact, or an exact one
hedged), derived_state_split (a mixed row's split is missing on page one or in a tile), derived_not_found,
derived_unsourced and derived_bad_row. No sidecar, no check. state_split_body() returns the same miss in the body as
`derived_state_split_body` (warn class). unrecorded() returns the `derived_unrecorded` warning (warn class): a line that computes a money figure in a document with no sidecar, so the judge sees
it in render QA's warn list. Read-only, no network; ASCII-only stdout.
"""
from __future__ import annotations

import ast
import csv
import io
import operator
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Dict, List, NamedTuple, Optional, Tuple

from wt.paths import ROOT

SUFFIX = ".derived.csv"
COLUMNS = ("figure_id", "published", "qualifier", "expression", "components")
ABOUT_TOLERANCE = 0.05
MAX_EXPONENT = 1000

# the words a document puts before a figure, by the qualifier they express; the longest match wins
QUALIFIERS: Dict[str, Tuple[str, ...]] = {
    "exact": (),
    "about": ("about", "roughly", "approximately", "around", "some", "an estimated", "an approximate"),
    "more than": ("more than", "over", "above", "exceeding", "upwards of", "just over", "in excess of"),
    "at least": ("at least", "no less than", "a minimum of"),
    "less than": ("less than", "under", "below", "nearly", "almost", "just under", "fewer than"),
}
_PHRASES = sorted(((p, q) for q, ps in QUALIFIERS.items() for p in ps), key=lambda t: -len(t[0]))

_SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
_NUMBER = re.compile(r"^\s*\$?\s*(?P<num>\d[\d,]*(?:\.\d+)?|\.\d+)\s*"
                     r"(?P<scale>thousand|million|billion|trillion)?\s*(?:dollars|percent|%)?\s*$", re.I)
_COMPONENT = re.compile(r"^\s*(?P<name>[A-Za-z_]\w*)\s*=\s*(?P<value>[^\[\]]+?)\s*(?:\[(?P<src>[^\]]*)\])?"
                        r"(?:\s+(?P<state>observed|estimated))?\s*$")
# the estimated part a mixed row must name in its own sentence, as a share of the recomputed total (rec R)
LARGE_PART_SHARE = 0.25
# a figure as a sentence prints it, in the forms parse_number reads
_FIGURE = re.compile(r"(?<![\w.,$])(?:US)?\$?\s?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
                     r"(?:\s*(?:thousand|million|billion|trillion))?(?:\s*(?:dollars|percent|%))?", re.I)
_SENTENCE_END = re.compile(r"[.!?][\"')\]*_]*\s+")
_ABBREVIATIONS = {"inc", "corp", "co", "ltd", "llc", "no", "nos", "sec", "secs", "art", "mr", "ms", "mrs", "dr", "jr",
                  "sr", "st", "vs", "gen", "gov", "sen", "rep", "dept", "jan", "feb", "mar", "apr", "jun", "jul",
                  "aug", "sept", "oct", "nov", "dec"}

_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.Pow: operator.pow}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def parse_number(text: str) -> Tuple[float, float]:
    """(value, half a unit of the last printed digit). "$3.66 million" -> (3660000.0, 5000.0)."""
    m = _NUMBER.match(text or "")
    if not m:
        raise ValueError("not a figure: %r" % text)
    num = m.group("num").replace(",", "")
    decimals = len(num.split(".", 1)[1]) if "." in num else 0
    scale = _SCALES[m.group("scale").lower()] if m.group("scale") else 1.0
    return float(num) * scale, 0.5 * (10 ** -decimals) * scale


def evaluate(expression: str, names: Dict[str, float]) -> float:
    """The value of an arithmetic expression over `names`; anything but numbers, names and + - * / ** raises."""
    try:
        tree = ast.parse(expression or "", mode="eval")
    except SyntaxError as e:
        raise ValueError("unreadable expression: %s" % e) from None

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in names:
                raise ValueError("unknown name %r" % node.id)
            return float(names[node.id])
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return _UNARY[type(node.op)](walk(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError("exponent too large")
            try:
                return float(_BINOPS[type(node.op)](left, right))
            except (ZeroDivisionError, OverflowError) as e:
                raise ValueError(str(e)) from None
        raise ValueError("not arithmetic: %s" % type(node).__name__)

    return walk(tree)


def supports(value: float, published: float, half: float, qualifier: str) -> bool:
    """True iff the computed value supports the published figure under the qualifier."""
    eps = 1e-9 * max(1.0, abs(published))
    if qualifier == "exact":
        return abs(value - published) <= half + eps
    if qualifier == "about":
        return abs(value - published) <= max(half, ABOUT_TOLERANCE * abs(published)) + eps
    if qualifier == "more than":
        return value > published
    if qualifier == "at least":
        return value >= published - eps
    if qualifier == "less than":
        return value < published
    raise ValueError("unknown qualifier %r" % qualifier)


def qualifier_before(text: str, start: int) -> str:
    """The qualifier the words just before `start` express ("exact" when none)."""
    before = re.sub(r"\s+", " ", text[max(0, start - 40):start]).lower().rstrip()
    for phrase, q in _PHRASES:
        if before == phrase or before.endswith(" " + phrase) or before.endswith("(" + phrase):
            return q
    return "exact"


def occurrences(text: str, published: str) -> List[Tuple[int, int]]:
    """(offset, line number) of each place the document prints the figure, not inside a longer number."""
    pat = re.compile(r"(?<![\d.,$])" + re.escape(published.strip()) + r"(?![\d])")
    return [(m.start(), text.count("\n", 0, m.start()) + 1) for m in pat.finditer(text)]


def _fmt(value: float, published: str) -> str:
    m = _NUMBER.match(published)
    word = (m.group("scale") or "").lower() if m else ""
    if word:
        return "%s%.2f %s" % ("$" if "$" in published else "", value / _SCALES[word], word)
    return "%s%.2f" % ("$" if "$" in published else "", value)


def sidecar(md_path) -> Optional[Path]:
    if md_path is None:
        return None
    p = Path(md_path)
    side = p.with_name(p.stem + SUFFIX)
    return side if side.is_file() else None


def _rows(path: Path) -> List[Dict[str, str]]:
    with io.open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError("%s lacks column(s) %s" % (path.name, ", ".join(missing)))
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in reader]


class RowsConflict(ValueError):
    """Rows sharing a key disagree on the summed column."""


class RowsSpec(NamedTuple):
    path: str
    mode: str                       # count or sum
    column: str
    key: str
    where: List[Tuple[str, str, str]]   # (column, ":" or "~", value)


def _parse_rows(value: str) -> Optional[RowsSpec]:
    """The rows(...) form of a component's value; None when the value is a plain figure."""
    call = re.fullmatch(r"rows\((.*)\)", value.strip())
    if not call:
        return None
    args: Dict[str, str] = {}
    where: List[Tuple[str, str, str]] = []
    for part in [p.strip() for p in call.group(1).split(",") if p.strip()]:
        name, eq, val = part.partition("=")
        name, val = name.strip(), val.strip()
        if not eq or name not in ("path", "count", "sum", "key", "where"):
            raise ValueError("rows(): unknown argument %r" % part)
        if name != "where":
            args[name] = val
            continue
        op = re.search(r"[:~]", val)
        if not op or not val[:op.start()].strip():
            raise ValueError("rows(): where needs column:value or column~text, not %r" % val)
        where.append((val[:op.start()].strip(), op.group(0), val[op.end():].strip()))
    if ("count" in args) == ("sum" in args):
        raise ValueError("rows(): name a count or a sum of one column")
    if not args.get("key"):
        raise ValueError("rows(): name the key column that identifies one unit")
    mode = "count" if "count" in args else "sum"
    return RowsSpec(args.get("path", ""), mode, args[mode], args["key"], where)


def _git_tracked(rel: str) -> bool:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "ls-files", "--error-unmatch", "--", rel],
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _recount_path(path: str) -> Path:
    """The file behind a rows() component, once a reader could recount it; anything else raises."""
    rel = PurePosixPath(path.replace("\\", "/"))
    if not rel.parts or rel.is_absolute() or ".." in rel.parts or ":" in rel.parts[0]:
        raise ValueError("rows(): %r is not a repo-relative path" % path)
    if rel.parts[0] == "work":
        raise ValueError("rows(): %s is under work/, which a reader cannot recount" % path)
    if not _git_tracked(str(rel)):
        raise ValueError("rows(): git does not track %s, so a reader cannot recount it" % path)
    return ROOT.joinpath(*rel.parts)


def _recount(spec: RowsSpec) -> Tuple[float, float]:
    """(the recount on one row per key, the recount on every row), after the filters."""
    try:
        with io.open(_recount_path(spec.path), encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            fields = set(reader.fieldnames or [])
            for column in [spec.column, spec.key] + [c for c, _, _ in spec.where]:
                if column not in fields:
                    raise ValueError("rows(): %s has no column %s" % (spec.path, column))
            rows = [r for r in reader if all(
                (r[c] or "").strip() == v if op == ":" else v in (r[c] or "") for c, op, v in spec.where)]
    except (OSError, csv.Error) as e:
        raise ValueError("rows(): cannot read %s: %s" % (spec.path, e)) from None
    per_key: Dict[str, set] = {}
    total_rows = 0.0
    for r in rows:
        key, cell = (r[spec.key] or "").strip(), (r[spec.column] or "").strip()
        if not key:
            raise ValueError("rows(): %s has a blank %s, which identifies no unit" % (spec.path, spec.key))
        if spec.mode == "count":
            if cell:
                per_key.setdefault(key, set())
                total_rows += 1
            continue
        try:
            value = parse_number(cell)[0] if cell else None
        except ValueError:
            raise ValueError("rows(): %s holds %r in %s, not a number" % (spec.path, cell, spec.column)) from None
        per_key.setdefault(key, set()).add(value)
        total_rows += value or 0.0
    if spec.mode == "count":
        return float(len(per_key)), total_rows
    for key, values in per_key.items():
        if len(values) > 1:
            raise RowsConflict("%s: the rows of %s %s disagree on %s" % (spec.path, spec.key, key, spec.column))
    return sum(v for values in per_key.values() for v in values if v is not None), total_rows


class Components(NamedTuple):
    values: Dict[str, float]        # a rows() component holds its recount on one row per key
    unsourced: List[str]
    states: Dict[str, str]          # every component's state word; no word reads as observed
    all_rows: Dict[str, float]      # rows() components only: the same recount on every row
    keys: List[str]                 # the key columns those recounts ran on


def _components(spec: str) -> Components:
    """A row's parsed components; a malformed component raises."""
    values, unsourced, states, all_rows, keys = {}, [], {}, {}, []
    for part in [p for p in (spec or "").split(";") if p.strip()]:
        m = _COMPONENT.match(part)
        if not m:
            raise ValueError("malformed component %r" % part.strip())
        name, rows = m.group("name"), _parse_rows(m.group("value"))
        if rows is None:
            values[name] = parse_number(m.group("value"))[0]
        else:
            values[name], all_rows[name] = _recount(rows)
            keys.append(rows.key)
        states[name] = m.group("state") or "observed"
        if not (m.group("src") or "").strip():
            unsourced.append(name)
    return Components(values, unsourced, states, all_rows, keys)


def _mismatch(fid: str, row: Dict[str, str], comps: Components, value: float) -> Tuple[str, str]:
    """A figure the components do not support: a fan-out when it holds on every row, else a mismatch."""
    published, qualifier = row.get("published", ""), (row.get("qualifier") or "exact").lower()
    says = "%s: the page says %s%s" % (fid, "" if qualifier == "exact" else qualifier + " ", published)
    per_key = " on one row per %s" % ", ".join(comps.keys) if comps.keys else ""
    if comps.all_rows:
        target, half = parse_number(published)
        try:
            every = evaluate(row.get("expression", ""), {**comps.values, **comps.all_rows})
        except ValueError:
            every = None
        if every is not None and supports(every, target, half, qualifier):
            return ("derived_fanout", "%s, which holds only on every row, %s; the recount%s gives %s"
                    % (says, _fmt(every, published), per_key, _fmt(value, published)))
    return ("derived_mismatch", "%s, the components give %s%s" % (says, _fmt(value, published), per_key))


def _is_mixed(comps: Components) -> bool:
    return len(set(comps.states.values())) == 2


def _is_plain_sum(expression: str, names) -> bool:
    """True iff the expression adds each of `names` exactly once and does nothing else."""
    leaves: List[str] = []

    def walk(node) -> bool:
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return walk(node.left) and walk(node.right)
        if isinstance(node, ast.Name):
            leaves.append(node.id)
            return True
        return False

    return walk(ast.parse(expression, mode="eval").body) and sorted(leaves) == sorted(names)


def _sentence(text: str, start: int) -> str:
    """The sentence around offset `start`: bounded by its paragraph, or by its line in a table."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start)
    line_end = len(text) if line_end < 0 else line_end
    if text[line_start:line_end].lstrip().startswith("|"):
        return text[line_start:line_end]
    para_start = text.rfind("\n\n", 0, start)
    para_start = 0 if para_start < 0 else para_start + 2
    para_end = text.find("\n\n", start)
    para_end = len(text) if para_end < 0 else para_end
    begin, end = para_start, para_end
    for m in _SENTENCE_END.finditer(text, para_start, para_end):
        words = re.findall(r"[\w.]+", text[max(para_start, m.start() - 40):m.start()].lower())
        word = words[-1] if words else ""
        if word in _ABBREVIATIONS or re.fullmatch(r"(?:[a-z]\.)*[a-z]", word):   # Inc. No. U.S. and a lone initial
            continue
        if m.end() <= start:
            begin = m.end()
        elif m.start() >= start:
            end = m.start() + 1
            break
    return text[begin:end]


def _figures(sentence: str, published: str) -> List[Tuple[float, float]]:
    """(value, half a unit) of every figure the sentence prints, less one printing of the published figure itself."""
    out, skipped = [], False
    for m in _FIGURE.finditer(sentence):
        raw = m.group(0).strip()
        if not skipped and raw == published.strip():
            skipped = True
            continue
        try:
            out.append(parse_number(raw[2:] if raw.upper().startswith("US") else raw))
        except ValueError:
            pass
    return out


def _split_missing(sentence: str, published: str, comps: Components, total: float) -> List[str]:
    """What a mixed row's sentence fails to print. One printed figure cannot be both the share and the part."""
    observed = sum(v for n, v in comps.values.items() if comps.states[n] == "observed")
    part_name, part = max(((n, v) for n, v in comps.values.items() if comps.states[n] == "estimated"),
                          key=lambda t: (t[1], t[0]))
    figures = _figures(sentence, published)
    share_at = {i for i, (v, h) in enumerate(figures) if supports(observed, v, h, "about")}
    part_at = {i for i, (v, h) in enumerate(figures) if supports(part, v, h, "about")}
    missing = []
    if not share_at:
        missing.append("the observed share, about %s" % _fmt(observed, published))
    if part > LARGE_PART_SHARE * total and (not part_at or (share_at and len(share_at | part_at) < 2)):
        missing.append("the estimated part %s, %s" % (part_name, _fmt(part, published)))
    return missing


def _state_splits(published: str, comps: Components, total: float, text: str) -> List[Tuple[str, str]]:
    """(kind, snippet) for each printing of a mixed row's figure whose sentence does not carry the split."""
    from wt.checkers import deliverable    # local: deliverable imports this module for its registry
    doc = deliverable.parse(text)
    wm = doc.what_matters
    stop = next((n for n in doc.h2_lines if wm is not None and n > wm.line), None)
    out = []

    def miss(kind: str, where: str, sentence: str) -> None:
        missing = _split_missing(sentence, published, comps, total)
        if missing:
            out.append((kind, "%s: %s has an estimated part; its sentence must also print %s"
                        % (where, published, " and ".join(missing))))

    read_bands = set()
    for start, line in occurrences(text, published):
        band = next(((a, b) for a, b in doc.tile_ranges if a <= line < b), None)
        if band is None:
            on_page_one = line == doc.dek_line or (wm is not None and wm.line < line and (stop is None or line < stop))
            miss("derived_state_split" if on_page_one else "derived_state_split_body", "L%d" % line,
                 _sentence(text, start))
        elif band not in read_bands:    # every tile in a band shares a line, so each printing tile answers for itself
            read_bands.add(band)
            printing = [t for tiles in doc.tiles for t in tiles if band[0] <= t.line < band[1]
                        and any(occurrences(cell, published) for cell in (t.value, t.label, t.scope))]
            for t in printing:
                miss("derived_state_split", "L%d, tile %s" % (t.line, t.label), t.scope)
            if not printing:            # a band too malformed to read as tiles has no scope line to carry the split
                miss("derived_state_split", "L%d" % line, "")
    return out


def _read_row(row: Dict[str, str]) -> Tuple[float, float, Components, float]:
    """(published value, its half unit, the components, the recomputed value); a row that does not read raises."""
    target, half = parse_number(row.get("published", ""))
    comps = _components(row.get("components", ""))
    value = evaluate(row.get("expression", ""), comps.values)
    if _is_mixed(comps) and not _is_plain_sum(row.get("expression", ""), comps.values):
        raise ValueError("a mixed row must be a plain sum of its components")
    return target, half, comps, value


def check_row(row: Dict[str, str], text: str) -> List[Tuple[str, str]]:
    fid = row.get("figure_id") or "?"
    published = row.get("published", "")
    qualifier = (row.get("qualifier") or "exact").lower()
    if qualifier not in QUALIFIERS:
        return [("derived_bad_row", "%s: qualifier %r is not one of %s" % (fid, qualifier, ", ".join(QUALIFIERS)))]
    try:
        target, half, comps, value = _read_row(row)
    except RowsConflict as e:
        return [("derived_rows_conflict", "%s: %s" % (fid, e))]
    except ValueError as e:
        return [("derived_bad_row", "%s: %s" % (fid, e))]
    out = [("derived_unsourced", "%s: component %s carries no source id" % (fid, n)) for n in comps.unsourced]
    if not supports(value, target, half, qualifier):
        out.append(_mismatch(fid, row, comps, value))
    found = occurrences(text, published)
    if not found:
        out.append(("derived_not_found", "%s: %s does not appear in the document" % (fid, published)))
    for start, line in found:
        read = qualifier_before(text, start)
        if read != qualifier:
            out.append(("derived_qualifier", "L%d: %s reads as %s; the arithmetic supports %s"
                        % (line, published, read, qualifier)))
    if _is_mixed(comps):
        out += [v for v in _state_splits(published, comps, value, text) if v[0] == "derived_state_split"]
    return out


def check(text: str, md_path=None) -> List[Tuple[str, str]]:
    """The `derived_figures` violations for a document, read from its sidecar; [] when there is none."""
    side = sidecar(md_path)
    if side is None:
        return []
    try:
        rows = _rows(side)
    except (ValueError, csv.Error) as e:
        return [("derived_bad_row", str(e))]
    return [v for row in rows for v in check_row(row, text)]


def state_split_body(text: str, md_path=None) -> List[Tuple[str, str]]:
    """The `derived_state_split_body` warning: a mixed row's figure printed in the body without its split. A row that
    does not read is check()'s to report, not this warning's."""
    side = sidecar(md_path)
    if side is None:
        return []
    try:
        rows = _rows(side)
    except (ValueError, csv.Error):
        return []
    out: List[Tuple[str, str]] = []
    for row in rows:
        try:
            _, _, comps, value = _read_row(row)
        except ValueError:
            continue
        if _is_mixed(comps):
            out += [v for v in _state_splits(row.get("published", ""), comps, value, text)
                    if v[0] == "derived_state_split_body"]
    return out


# The warn that points an author at the sidecar. Calibrated on the 62 shipped
# deliverables: the annuity shape and the summing words fire 15 times, each a figure the writer computed; "totaling"
# fired only inside quotations, where it is the source's own total, and is left out.
_MONEY = r"(?:US)?\$\s?\d[\d,]*(?:\.\d+)?(?:\s*(?:thousand|million|billion|trillion))?"
_COMPUTED = [
    re.compile(_MONEY + r"\s+(?:a|per|each)\s+year\s+(?:for|over)\s+(?:\d+|[a-z-]+)\s+years", re.I),
    re.compile(r"\b(?:combined|altogether|in all|sums? to|adds? up to|comes? to|together)\b[^.\n|]{0,30}?" + _MONEY,
               re.I),
    re.compile(_MONEY + r"\s+(?:combined|altogether|in all|together)\b", re.I),
]


def unrecorded(text: str, md_path=None) -> List[Tuple[str, str]]:
    """The `derived_unrecorded` warning: a line that computes a money figure (an annual sum over years, or our own
    summing words) in a document with no sidecar. The judge reads it in render QA's warn list."""
    if md_path is None or sidecar(md_path) is not None:
        return []
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for pat in _COMPUTED:
            m = pat.search(line)
            if m:
                out.append(("derived_unrecorded", "L%d: '%s' computes a figure; give it a row in %s"
                            % (n, m.group(0)[:70], Path(md_path).stem + SUFFIX)))
                break
    return out


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python3 -m wt.checkers.derived <briefing.md>")
        return 2
    md = Path(args[0])
    text = io.open(md, encoding="utf-8").read()
    if sidecar(md) is None:
        print("DERIVED: no %s beside %s" % (SUFFIX, md.name))
        return 0
    found = check(text, md)
    for kind, snippet in found:
        print("  %s  %s" % (kind, snippet.encode("ascii", "replace").decode("ascii")))
    print("DERIVED: %s  %d violation(s)" % ("RED" if found else "GREEN", len(found)))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
