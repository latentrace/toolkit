"""Every quoted passage in a Latent Trace document, found (or not) word for word in its source texts,
with its time mark and page, bound to its span, and audited.

A source that is replaced can change the wording of passages already quoted from it ("as long
as there's 24 hour notice" becomes "As long as there's 24-hour notice, then"), and checking each
quote by hand does not keep up. This makes the check one command, run before every receipt.

    python3 tools/quote_check.py <doc.md> --corpus <text> [<text> ...] [--strict] [--strict-pages]
        [--min-words 3]
    python3 tools/quote_check.py <doc.md> --corpus <text> ... --bind [--provenance FILE=KIND ...]
    python3 tools/quote_check.py <doc.md> --audit

A quote is text between straight or curly double quotes in the body, of at least --min-words words.
An ellipsis ("...") splits a quote into fragments that must appear in order in one file. Matching is
case-insensitive, with quotes and whitespace normalized and a trailing comma or period dropped. A PDF
text layer's compatibility forms are unfolded (its U+FB01 ligature reads as the letters "fi") and the
characters no reader sees (a soft hyphen, a zero-width space) are dropped (a PDF's text layer
can carry U+FB01 inside "files"). It is otherwise exact,
so a changed hyphen is a miss. Each hit names the file and, for a timestamped transcript, the time
mark before it: the block start of a "**(m:ss - m:ss)**" transcript, or the last "[hh:mm:ss]" marker.
With --strict the exit is 1 when a quote in a paragraph that cites a transcript ("[Secondary, the ...
transcript]") is found in no corpus file: those are the quotes a partner will print. Quotes from
reporting (a news outlet) are listed and never fail the run.

Pages (after Hagar's FieldGuide audit coded "the right document, the
wrong page" as its own error). A source text with page marks, the house capture's "[page N]" lines or
the form feed pdftotext writes between pages, gives each hit its page: the page the quote's first word
sits on, or both pages when it runs over a break. The chip that follows a quote is its cite; a page
named there ("page 3", "p. 3", "pp. 2-4") that the quote is not on prints a PAGE line, and
--strict-pages makes that exit 1. A cite with no page, or a source with no page marks, is never
flagged. A mark counts pages as the capture does, so a volume cited by its printed page and captured
by file page will disagree; that is why PAGE fails only under its own flag. A PDF in the corpus is
read page by page through tools/page_map.py, so its quotes carry pages too.

--bind writes <stem>.quotes.json beside the document: for each quote
the source file, its SHA-256, the raw offsets, a 16-hex span hash, the pages and the text's provenance
(native, ocr, human or model; --provenance lease-ocr.txt=ocr). --audit re-reads every bound source and
reports verified, moved, changed, missing or unlocated per row, and unbound for a quote added since;
exit 1 on anything but verified for a transcript-cited quote, and on a model-transcribed row with no
recorded human read (edit reviewed_by in the JSON after reading the page). tools/deliverable_qa.py runs
the same check and withholds the ship verdict. The matching core lives in
wt/checkers/quotes.py; this file is the command, and tools/page_map.py imports its primitives from here.

With no --corpus the corpus is
every source the .quotes.json receipts in the document's folder already bound, where it is still on
disk: quote binding went to the keyboard three times while the transcript sat committed beside the
bound documents. A new version of a document needs no corpus list. No receipt there, or none of its
sources on disk, and --corpus is required.

A counterfactual copy is never a source. A corpus file that
carries the counterfactual marker line, or whose sha256 is an altered copy's in any
work/<job>/cf/manifest.csv (tools/loops/counterfactual.py), is read after every real source, so a passage
both carry is found on the real one. A quote found only on such a copy prints REFUSED with the reason and
the run exits 1 whatever the flags; --bind binds nothing while one is refused; --audit fails a row bound
to one.
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CF_ROOT = ROOT          # whose work/*/cf/manifest.csv files are read; a test points it at tmp_path
sys.path.insert(0, str(ROOT))

from wt.checkers.quotes import (CHIP, PAGE_MARK, PROVENANCE, QUOTE, RECEIPT_SUFFIX, Corpus, Hit,  # noqa
                                _cited_label, _norm_map, _pages_label, _resolve_source, audit, bind,
                                cited_pages, norm, page_at, page_starts, quotes_in, receipt_path,
                                time_mark, transcript_cited, write)


def bound_corpus(md):
    """The sources the receipts beside ``md`` bound, resolved against their own folder, that exist on
    disk: [(path, receipt names)] in first-seen order, one entry per file. The document's own receipt
    comes first, so a quote it bound is found in the same source again before a sibling's."""
    md = Path(md)
    found = {}
    own = receipt_path(md)
    for rec in sorted(md.parent.glob("*" + RECEIPT_SUFFIX), key=lambda r: (r != own, r.name)):
        try:
            rows = json.loads(rec.read_text(encoding="utf-8")).get("rows") or []
        except (ValueError, OSError, AttributeError):
            continue
        for row in rows:
            if not isinstance(row, dict) or not row.get("source"):
                continue
            src = _resolve_source(row, rec)
            if src is None:
                continue
            key = src.resolve()
            found.setdefault(key, []).append(rec.name)
    return [(k, sorted(set(v))) for k, v in found.items()]


def _counterfactual():
    spec = importlib.util.spec_from_file_location("counterfactual", ROOT / "tools" / "loops" / "counterfactual.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def counterfactual_corpus(paths, root=None):
    """(real sources, {altered copy path: reason}) for a corpus list: the counterfactual copies by their
    marker line or by a hash any manifest under root/work/ records. Paths keep the form they came in."""
    cf = _counterfactual()
    index = cf.altered_index(CF_ROOT if root is None else root)
    real, altered = [], {}
    for p in paths:
        reason = cf.counterfactual_reason(p, index)
        if reason:
            altered[str(p)] = reason
        else:
            real.append(p)
    return real, altered


def _audit_counterfactual(row, md, cf, index):
    """Why an audited row's bound source is a counterfactual copy, or None."""
    if row.get("source_sha256") and row["source_sha256"] in index:
        return "bound to an altered copy recorded in a manifest"
    if row.get("source"):
        src = _resolve_source(row, md)
        if src is not None:
            return cf.counterfactual_reason(src, index)
    return None


def _parse_provenance(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise SystemExit("--provenance takes FILE=KIND, KIND one of %s" % ", ".join(PROVENANCE))
        f, k = it.rsplit("=", 1)
        if k not in PROVENANCE:
            raise SystemExit("provenance %r not in %s" % (k, ", ".join(PROVENANCE)))
        out[Path(f).name] = k
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("md")
    ap.add_argument("--corpus", nargs="+", help="source texts: transcripts, text captures, PDFs")
    ap.add_argument("--strict", action="store_true", help="exit 1 when a transcript-cited quote is found nowhere")
    ap.add_argument("--strict-pages", action="store_true",
                    help="exit 1 when a quote's cite names a page the quote is not on")
    ap.add_argument("--min-words", type=int, default=3)
    ap.add_argument("--bind", action="store_true", help="write <stem>.quotes.json binding each quote to its span")
    ap.add_argument("--provenance", action="append", metavar="FILE=KIND",
                    help="a source text's provenance (native, ocr, human, model); default native")
    ap.add_argument("--audit", action="store_true", help="re-verify <stem>.quotes.json against the sources")
    a = ap.parse_args(argv)
    md = Path(a.md)

    if a.audit:
        results = audit(md)
        if not results and not receipt_path(md).exists():
            print("AUDIT - no %s beside %s; run --bind first" % (receipt_path(md).name, md.name))
            return 1
        bad = 0
        cf = _counterfactual()
        index = cf.altered_index(CF_ROOT)
        for r in results:
            flag = r["status"].upper().ljust(10)
            where = ""
            if r.get("source"):
                where = " %s@%s-%s" % (r["source"], r.get("start"), r.get("end"))
                if r["status"] == "moved":
                    where += " -> @%s-%s" % (r.get("new_start"), r.get("new_end"))
            unreviewed = r.get("provenance") == "model" and not r.get("reviewed_by")
            altered = _audit_counterfactual(r, md, cf, index)
            fails = (r["status"] in ("changed", "moved", "missing")
                     or (r["status"] in ("unlocated", "unbound") and r.get("transcript_cited")) or unreviewed
                     or bool(altered))
            bad += fails
            print("%s L%s%s%s%s | %s" % (flag, r.get("line", "?"), where,
                                         " MODEL TRANSCRIPTION, NO REVIEWER" if unreviewed else "",
                                         " COUNTERFACTUAL COPY (%s), NEVER A SOURCE" % altered if altered else "",
                                         r["quote"][:80]))
        print("AUDIT - %d row(s), %d failing" % (len(results), bad))
        return 1 if bad else 0

    if not a.corpus:
        bound = bound_corpus(md)
        if not bound:
            ap.error("--corpus is required: no %s beside %s binds a source still on disk"
                     % (RECEIPT_SUFFIX, md.name))
        a.corpus = [str(p) for p, _r in bound]
        print("CORPUS - %d source(s) bound beside %s: %s" % (len(bound), md.name,
                                                           ", ".join(p.name for p, _r in bound)))
    real, altered = counterfactual_corpus(a.corpus)
    for p, reason in altered.items():
        print("COUNTERFACTUAL - %s %s; read after every real source, never a source" % (Path(p).name, reason))
    corpus = Corpus(real + [p for p in a.corpus if str(p) in altered])
    text = md.read_text(encoding="utf-8")
    rows = quotes_in(text, a.min_words)
    misses = found = page_misses = refused = 0
    for line, q, chips, cite in rows:
        hit = corpus.locate(q)
        cited = transcript_cited(chips)
        if hit and hit.path in altered:
            refused += 1
            print(f"REFUSED L{line}  {hit.name}  {altered[hit.path]}: found only on a counterfactual copy  "
                  f"| {q[:80]}")
        elif hit:
            found += 1
            where = (" @ " + hit.mark if hit.mark else "") + (" " + _pages_label(hit.pages) if hit.pages else "")
            print(f"FOUND  L{line}  {hit.name}{where}  | {q[:80]}")
            cited_set = cited_pages(cite)
            if hit.pages and cited_set and not cited_set & set(range(hit.pages[0], hit.pages[1] + 1)):
                page_misses += 1
                print(f"PAGE   L{line}  {hit.name}  cited {_cited_label(cited_set)}  found "
                      f"{_pages_label(hit.pages)}  | {q[:80]}")
        else:
            flag = "MISS " if cited else "none "
            misses += cited
            print(f"{flag}  L{line}  {'(cites a transcript)' if cited else ''}  | {q[:80]}")
    print(f"QUOTES - {len(rows)} checked, {found} found, {misses} transcript-cited quote(s) found nowhere, "
          f"{page_misses} cited to a page the quote is not on")
    if refused:
        print(f"REFUSED - {refused} quote(s) found only on a counterfactual copy: an altered page is never a "
              f"source (tools/loops/counterfactual.py)")
    if a.bind and refused:
        print("BIND REFUSED - nothing bound while a quote rests on a counterfactual copy")
    elif a.bind:
        bound = bind(md, real, provenance=_parse_provenance(a.provenance), min_words=a.min_words, text=text)
        out = write(md, bound)
        located = sum(1 for r in bound if r["source"])
        print("BOUND  %d of %d quote(s) to their spans -> %s" % (located, len(bound), out.name))
    return 1 if refused or (a.strict and misses) or (a.strict_pages and page_misses) else 0


if __name__ == "__main__":
    sys.exit(main())
