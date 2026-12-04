"""How much of a held PDF a text search can read.

A text search over a scanned exhibit with no text layer returns nothing, and nothing reads as
"no mention" unless the record says the pages were never read. muck's coverage verdict (native,
sparse, image_only per file) refuses to let an empty index pass as absence; our rule, "empty output
indicts the capture mechanism first", was prose in the terminal-jobs skill. This module makes it a
number on the search record: pages with at least MIN_PAGE_TEXT_CHARS of extractable text over all
pages, and a verdict the search log carries beside any zero that rests on the file
(wt/sources/_base/searchlog.py, ``pdf_coverage``).

    python3 -m wt.pdf_coverage <file.pdf> [<file.pdf> ...]

Thresholds: native at 0.7 and above (a real text layer on most pages), sparse from 0.1 (gaps a bad or
partial OCR layer leaves), image_only below (render and read the pages before any claim). The two
numbers are muck's and the rest is ours. Reads through wt.pypdf_guard; pypdf is a render extra, not
on the test manifest, so a caller without it gets the ImportError and the tests skip.
"""
import argparse
import sys
from pathlib import Path

from wt.pypdf_guard import import_pypdf

MIN_PAGE_TEXT_CHARS = 20
VERDICTS = ("native", "sparse", "image_only")


def verdict(ratio):
    """The route a file takes, from the fraction of its pages that carry text."""
    if ratio >= 0.7:
        return "native"
    if ratio >= 0.1:
        return "sparse"
    return "image_only"


def coverage(path):
    """pages, pages_with_text, coverage (0 to 1) and the verdict for one PDF."""
    reader = import_pypdf().PdfReader(str(path))
    pages = len(reader.pages)
    with_text = 0
    for pg in reader.pages:
        try:
            txt = pg.extract_text() or ""
        except Exception:        # a page the parser cannot read is a page the search cannot read
            txt = ""
        if len(txt.strip()) >= MIN_PAGE_TEXT_CHARS:
            with_text += 1
    ratio = round(with_text / pages, 4) if pages else 0.0
    return {"path": str(path), "pages": pages, "pages_with_text": with_text, "coverage": ratio,
            "verdict": verdict(ratio)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Text-layer coverage of held PDFs.")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    for f in a.files:
        r = coverage(Path(f))
        print("%-10s %3d/%-3d pages  %s" % (r["verdict"], r["pages_with_text"], r["pages"], f))
    return 0


if __name__ == "__main__":
    sys.exit(main())
