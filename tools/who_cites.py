#!/usr/bin/env python3
"""who_cites -- list everything that rests on one source id.

    py -3.13 tools/who_cites.py S### [--json] [--claims-dir DIR ...] [--packages DIR ...]
        [--edges F] [--edges-leaf F] [--nodes F] [--documents F]      (POSIX container: python3)

A citation lives in four places, and the query reads each as written:

  edges           the source_ids column of data/edges_v2.csv and data/edges_v2_leaf.csv, never
                  notes, where rewires and dedups keep old ids. An edge touching a redirect node
                  is reported with the redirect marked.
  ledger claims   every claim in a *.jsonl under work/ledger_claims/ (tools/ledger_claims.py build
                  writes them) whose evidence names the id.
  quote bindings  every row of a *.quotes.json tied to the id. A binding names a held
                  file, not a source id, so a row is tied through the chip on its package sentence
                  or, where no sentence holds it (a table row), the chip on its own line.
  package chips   every source-strength chip in a delivered markdown package (docs/outreach/ and
                  the folders under docs/claude-code/) that names the id, flagged where
                  wt.dossier.ledger_claims.parse_chips would not read it as an id.

Then "Not read": every file or folder the query could not read, and why, and for each binding the
count of quote rows in no chipped sentence or table row. Prose citations outside chips, and package-local ids (B5-12) whose ledger row
stands for the document, are out of its reach, so a zero is never "nothing rests on it".

Read-only: canon through wt.paths, nothing written anywhere. Stdlib only; ASCII-only stdout.
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from wt.checkers.quotes import CHIP, RECEIPT_SUFFIX  # noqa
from wt.dossier.ledger_claims import iter_sentences, norm, parse_chips  # noqa
from wt.paths import DOCUMENTS, EDGES, EDGES_LEAF, NODES, WORK  # noqa

DOC_ID = re.compile(r"^S\d+$")
CLAIMS_DIR = WORK / "ledger_claims"
_TOKEN_SPLIT = re.compile(r"[;,\s]+")
SECTIONS = ("edges", "claims", "quotes", "chips", "not_read")


def default_package_roots() -> List[Path]:
    """docs/outreach/ and each folder under docs/claude-code/ (the briefs beside them are not packages)."""
    cc = ROOT / "docs" / "claude-code"
    folders = sorted(p for p in cc.iterdir() if p.is_dir()) if cc.is_dir() else []
    return [ROOT / "docs" / "outreach"] + folders


def _rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def _id_pattern(sid: str):
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(sid) + r"(?![A-Za-z0-9_])")


# ---------------------------------------------------------------- matching

def cites(source_ids: Optional[str], sid: str) -> bool:
    """True when ``sid`` is one token of a source_ids cell. Canon writes a bare id or a semicolon
    list, sometimes mixed with node ids and KEY:value pointers (the 2026-10-28 count); commas,
    whitespace, brackets and quotes are split off too, so a new encoding of a list still matches.
    A longer or shorter id is a different token."""
    return sid in (t.strip("[]()'\"") for t in _TOKEN_SPLIT.split(source_ids or ""))


def chip_hits(text: str, sid: str) -> List[dict]:
    """Each chip in ``text`` that names ``sid`` as a whole token: its line, the chip, and whether
    parse_chips reads the id (it does not in "[Primary, S73 and S74]" or "the minutes (S72)")."""
    pat = _id_pattern(sid)
    out = []
    for m in CHIP.finditer(text):
        chip = m.group(0)
        if not pat.search(chip):
            continue
        ids = {i for c in parse_chips(chip, {})[0] for i in c.ids}
        out.append({"line": text.count("\n", 0, m.start()) + 1, "chip": " ".join(chip.split()),
                    "parser_reads": sid in ids})
    return out


def _quote_chips(text: str, rows: Sequence[dict]) -> List[Tuple[str, List[str]]]:
    """For each quote row, how it joins to the package ('sentence', 'line' or '') and the chips that
    tie it. The sentence rule is ledger_claims': the row's line falls in the sentence and the quote
    is in its text. A row no sentence holds (tables are skipped by the sentence reader) takes the
    chips on its own line."""
    sentences = iter_sentences(text)
    lines = text.splitlines()
    out: List[Tuple[str, List[str]]] = []
    for r in rows:
        line, quote = r.get("line"), r.get("quote")
        if not (isinstance(line, int) and isinstance(quote, str) and quote.strip()):
            out.append(("", []))
            continue
        key = norm(quote)
        held = [s for s in sentences if s.line <= line <= s.end_line and key in norm(s.text)]
        if held:
            chips = [m.group(0) for s in held for m in CHIP.finditer(s.text)]
            out.append(("sentence" if chips else "", chips))
        elif 0 < line <= len(lines):
            chips = [m.group(0) for m in CHIP.finditer(lines[line - 1])]
            out.append(("line" if chips else "", chips))
        else:
            out.append(("", []))
    return out


def quote_hits(text: str, rows: Sequence[dict], sid: str) -> List[Tuple[int, str]]:
    """(row index, how it joined) for each quote row tied to ``sid`` through a chip."""
    pat = _id_pattern(sid)
    return [(i, via) for i, (via, chips) in enumerate(_quote_chips(text, rows))
            if any(pat.search(c) for c in chips)]


# ---------------------------------------------------------------- the four places

def _csv_rows(path: Path) -> List[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _pages(pages) -> str:
    if isinstance(pages, list) and pages and all(isinstance(p, int) for p in pages):
        a, b = min(pages), max(pages)
        return str(a) if a == b else "%d to %d" % (a, b)
    return ""


def _read_text(path: Path) -> Tuple[Optional[str], str]:
    """The file's text, or None and why it could not be read."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        return None, "unreadable (%s)" % exc.__class__.__name__
    try:
        return data.decode("utf-8"), ""
    except UnicodeDecodeError as exc:
        return None, "not UTF-8 (byte 0x%02x at offset %d)" % (data[exc.start], exc.start)


def _edges(sid, edges, edges_leaf, nodes, not_read) -> List[dict]:
    try:
        redirects = {r.get("id") for r in _csv_rows(nodes) if (r.get("status") or "").strip() == "redirect"}
    except (OSError, UnicodeDecodeError) as exc:
        redirects = set()
        not_read.append({"file": _rel(nodes), "why": "unreadable (%s); redirects are not marked"
                         % exc.__class__.__name__})
    out = []
    for label, path in (("core", edges), ("leaf", edges_leaf)):
        try:
            rows = _csv_rows(path)
        except (OSError, UnicodeDecodeError) as exc:
            not_read.append({"file": _rel(path), "why": "unreadable (%s); its edges were not read"
                             % exc.__class__.__name__})
            continue
        for r in rows:
            if cites(r.get("source_ids"), sid):
                out.append({"file": label, "edge_id": r.get("edge_id", ""), "source": r.get("source", ""),
                            "target": r.get("target", ""), "relationship": r.get("relationship_canonical", ""),
                            "tier": r.get("tier", ""),
                            "redirect": ["%s %s" % (end, r[end]) for end in ("source", "target")
                                         if r.get(end) in redirects]})
    return out


def _claims(sid, claims_dirs, not_read) -> List[dict]:
    out = []
    for d in claims_dirs:
        d = Path(d)
        if not d.is_dir():
            not_read.append({"file": _rel(d), "why": "no such folder: no claim ledger was read there"})
            continue
        for f in sorted(d.rglob("*.jsonl")):
            text, why = _read_text(f)
            if text is None:
                not_read.append({"file": _rel(f), "why": why + "; its claims were not read"})
                continue
            for n, line in enumerate(text.split("\n"), start=1):
                if not line.strip():
                    continue
                try:
                    c = json.loads(line)
                except ValueError:
                    not_read.append({"file": _rel(f), "why": "line %d is not JSON; the other lines were read" % n})
                    continue
                if not isinstance(c, dict):
                    continue
                if any(isinstance(e, dict) and e.get("source_id") == sid for e in c.get("evidence") or []):
                    lt = (c.get("ext") or {}).get("latent_trace") or {}
                    used = [u.get("ref", "") for u in c.get("used_in") or [] if isinstance(u, dict)]
                    out.append({"claim_id": str(c.get("claim_id", "")),
                                "statement": str(c.get("statement", ""))[:80],
                                "package": str(lt.get("package") or (used[0] if used else "")),
                                "file": _rel(f)})
    return out


def _packages(sid, roots, not_read) -> Tuple[List[dict], List[dict]]:
    chips, quotes = [], []
    texts: Dict[Path, Optional[str]] = {}
    seen_q = set()
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            not_read.append({"file": _rel(root), "why": "no such folder: no package was read there"})
            continue
        for md in sorted(root.rglob("*.md")):
            key = md.resolve()
            if key in texts:
                continue
            text, why = _read_text(md)
            texts[key] = text
            if text is None:
                not_read.append({"file": _rel(md), "why": why + "; its chips were not read"})
                continue
            for h in chip_hits(text, sid):
                chips.append(dict(h, file=_rel(md)))
        for q in sorted(root.rglob("*" + RECEIPT_SUFFIX)):
            if q.resolve() in seen_q:
                continue
            seen_q.add(q.resolve())
            raw, why = _read_text(q)
            try:
                data = json.loads(raw) if raw is not None else None
            except ValueError:
                data, why = None, "not JSON"
            if not isinstance(data, dict):
                not_read.append({"file": _rel(q), "why": (why or "not a binding") + "; its quotes were not read"})
                continue
            doc = data.get("document") or q.name[:-len(RECEIPT_SUFFIX)] + ".md"
            pkg = (q.parent / str(doc)).resolve()
            if pkg not in texts:
                texts[pkg] = _read_text(pkg)[0] if pkg.is_file() else None
            text = texts[pkg]
            if text is None:
                state = "is not UTF-8 or unreadable" if pkg.is_file() else "is not beside it"
                not_read.append({"file": _rel(q), "why": "its package %s %s, so its quotes cannot be tied "
                                 "to a source id" % (Path(str(doc)).name, state)})
                continue
            rows = [r for r in data.get("rows") or [] if isinstance(r, dict)]
            joins = _quote_chips(text, rows)
            pat = _id_pattern(sid)
            for i, (via, cs) in enumerate(joins):
                if any(pat.search(c) for c in cs):
                    r = rows[i]
                    quotes.append({"file": _rel(q), "row": i + 1, "pages": _pages(r.get("pages")),
                                   "quote": str(r.get("quote", ""))[:60], "bound": str(r.get("source") or ""),
                                   "via": via})
            loose = sum(1 for via, _cs in joins if not via)
            if loose:
                not_read.append({"file": _rel(q), "why": "%d of %d quote rows are in no chipped sentence or "
                                 "table row, so they cannot be tied to any source id" % (loose, len(rows))})
    return chips, quotes


def _document(sid, documents, not_read) -> Optional[dict]:
    try:
        for r in _csv_rows(documents):
            if r.get("id") == sid:
                return {"name": r.get("name", ""), "doc_type": r.get("doc_type", ""), "date": r.get("date", "")}
    except (OSError, UnicodeDecodeError) as exc:
        not_read.append({"file": _rel(documents), "why": "unreadable (%s)" % exc.__class__.__name__})
    return None


def report(sid: str, edges=EDGES, edges_leaf=EDGES_LEAF, nodes=NODES, documents=DOCUMENTS,
           claims_dirs: Optional[Sequence] = None, package_roots: Optional[Sequence] = None) -> dict:
    """Every dependent of ``sid`` in the four places, and what could not be read. Writes nothing."""
    not_read: List[dict] = []
    doc = _document(sid, Path(documents), not_read)
    edge_hits = _edges(sid, Path(edges), Path(edges_leaf), Path(nodes), not_read)
    claims = _claims(sid, [CLAIMS_DIR] if claims_dirs is None else claims_dirs, not_read)
    chips, quotes = _packages(sid, default_package_roots() if package_roots is None else package_roots, not_read)
    return {"id": sid, "document": doc, "edges": edge_hits, "claims": claims, "quotes": quotes,
            "chips": chips, "not_read": not_read}


# ---------------------------------------------------------------- output

def _ascii(s: str) -> str:
    return s.encode("ascii", "replace").decode("ascii")


def render(rep: dict) -> str:
    sid, d = rep["id"], rep["document"]
    lines = ["who_cites %s: what rests on this source id, read in the four places a citation lives." % sid,
             "Reads source_ids only (never edge notes, where rewires and dedups keep old ids), claim "
             "ledgers, quote bindings and chips. Prose citations outside chips, and package-local ids "
             "(B5-12) that stand for this document, are not read, so a zero below is not \"nothing "
             "rests on it\".",
             "Document: %s" % ("%s | %s | %s | %s" % (sid, d["name"], d["doc_type"], d["date"]) if d
                               else "%s is not in documents_v2.csv" % sid), ""]
    lines.append("Edges: %d" % len(rep["edges"]))
    for e in rep["edges"]:
        red = "  [redirect: %s]" % ", ".join(e["redirect"]) if e["redirect"] else ""
        lines.append("  %-4s  %-7s %s -> %s  %s  tier %s%s" % (e["file"], e["edge_id"], e["source"], e["target"],
                                                               e["relationship"], e["tier"], red))
    lines += ["", "Ledger claims: %d" % len(rep["claims"])]
    for c in rep["claims"]:
        lines.append("  %s  %s  \"%s\"  (%s)" % (c["claim_id"], c["package"], c["statement"], c["file"]))
    lines += ["", "Quote bindings: %d" % len(rep["quotes"])]
    for q in rep["quotes"]:
        lines.append("  %s  row %d%s  %s  \"%s\"  (via the %s chip)" % (
            q["file"], q["row"], "  p. " + q["pages"] if q["pages"] else "",
            "bound " + q["bound"] if q["bound"] else "unbound", q["quote"], q["via"]))
    lines += ["", "Package chips: %d" % len(rep["chips"])]
    for c in rep["chips"]:
        miss = "" if c["parser_reads"] else "  (parse_chips does not read this form as an id)"
        lines.append("  %s:%d  %s%s" % (c["file"], c["line"], c["chip"], miss))
    lines += ["", "Not read: %d" % len(rep["not_read"])]
    for n in rep["not_read"]:
        lines.append("  %s  %s" % (n["file"], n["why"]))
    return _ascii("\n".join(lines))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("id", help="a canon document id, S###")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    ap.add_argument("--claims-dir", action="append", metavar="DIR",
                    help="a folder of claim ledgers (default: work/ledger_claims/); repeat for more")
    ap.add_argument("--packages", action="append", metavar="DIR",
                    help="a folder of delivered packages (default: docs/outreach/ and the folders "
                         "under docs/claude-code/); repeat for more")
    ap.add_argument("--edges", default=str(EDGES))
    ap.add_argument("--edges-leaf", default=str(EDGES_LEAF))
    ap.add_argument("--nodes", default=str(NODES))
    ap.add_argument("--documents", default=str(DOCUMENTS))
    a = ap.parse_args(argv)
    if not DOC_ID.match(a.id):
        print("error: %s is not a document id (S###)" % _ascii(a.id))
        return 2
    rep = report(a.id, edges=a.edges, edges_leaf=a.edges_leaf, nodes=a.nodes, documents=a.documents,
                 claims_dirs=a.claims_dir, package_roots=a.packages)
    print(json.dumps(rep, indent=1, ensure_ascii=True) if a.json else render(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
