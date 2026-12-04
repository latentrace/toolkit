#!/usr/bin/env python3
"""Render QA for a Latent Trace document: the checks a deliverable passes before it ships, in one
command, so none is done by hand across several turns.

    python3 tools/deliverable_qa.py <doc.md> <doc.pdf> [--png-dir work/qa]

Over the markdown: the deliverable lints (a fail-class hit fails the QA; warn-class hits are listed
for the judge) and the prose lints. Over the rendered PDF: page count, the codename absent, no em or
en dash, link annotations counted, the version stamp on the cover, every character of the source
covered by the body font (a missing glyph prints as a box: a currency sign the body font lacked shipped that way once), the cover band's values set as hero figures, at least twice the body size, the
contents page read back against the render (each entry's heading found on the page it names), and the dark fields read back from the PDF's own drawing operators
(the dark fraction of every page, the page ground, no poster page, the count within the budget).
With --png-dir and PyMuPDF present, page one is rasterized to <stem>_p1.png for the human look the
text checks cannot replace. Exit 0 on PASS, 1 on FAIL. Importable: qa(md, pdf, png_dir=None) -> dict.
Each failing check and each warning class in the result is counted once per run under the gate name
render_qa (tools/gate_firings.py, job B11); the count never changes the result or the exit code.

A partner briefing (wt/checkers/finding_memo.py::gated) owes more:
the memo with its assignment table and the maintainer's Decision (a FAIL, where any other document gets a
warning), the frame gate over What matters (a lint, `front_frame`), the reader's record against the
current front (`<stem>.reader.md`), a declared page budget (`pages=` in the meta line, the one the
memo's Decision records) and a front within its own (`front=`, default four pages). The needle table
prints each of the partner's questions beside the front section that carries it, the chapter and the
sentence that names the next record or person.
"""
import argparse
import importlib.util
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYMUPDF_NOTICE = ("the checks marked NOT RUN need PyMuPDF, which is AGPL-3.0, so this toolkit neither requires nor ships "
                  "it. Install it yourself if its licence suits your work: python -m pip install pymupdf")


def pymupdf_absent():
    return not (importlib.util.find_spec("pymupdf") or importlib.util.find_spec("fitz"))

sys.path.insert(0, str(ROOT))

from wt.checkers import deliverable as dl  # noqa
from wt.checkers import prose as pr  # noqa
from wt.checkers import judge as jd  # noqa
from wt.checkers import quotes as qt  # noqa
from wt.checkers import finding_memo as fm  # noqa
from wt.pypdf_guard import import_pypdf  # noqa  (a broken system cryptography wheel, 2026-09-17)
from wt import print_fonts as pf  # noqa

# the renderer's body face, by the renderer's own lookup (the Linux path, then the Windows font folder);
# None where this box holds it nowhere (the Linux path alone left the glyph
# check silent on a local machine)
BODY_FONT = pf.find(pf.SERIF)
CODENAME = ""  # a tree with a private name to keep out names it here; this one has none
COMMENT = re.compile(r"<!--.*?-->", re.S)
LINK_TARGET = re.compile(r"\]\([^)]*\)")
NUMERAL = re.compile(r"[$€£]?\d[\d,]*(?:\.\d+)?")


def _read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def glyph_gaps(text):
    """Characters of the rendered source the body font cannot set, as 'c U+XXXX' strings;
    None when reportlab (the renderer's own font reader) or the body font is absent."""
    try:
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        return None
    if BODY_FONT is None:
        return None
    cmap = TTFont("QA-Serif", str(BODY_FONT)).face.charToGlyph
    shown = LINK_TARGET.sub("]", COMMENT.sub("", text))
    gaps = sorted({c for c in shown if not c.isspace() and ord(c) not in cmap})
    return [f"'{c}' U+{ord(c):04X}" for c in gaps]


def _spans(page):
    spans = []

    def visit(text, cm, tm, font_dict, font_size):
        if text.strip():
            spans.append((text.strip(), float(font_size)))

    page.extract_text(visitor_text=visit)
    return spans


def hero_ratio(doc, page):
    """Smallest (hero size / body size) across the first tile row; None without tiles."""
    if not doc.tiles or not doc.tiles[0]:
        return None
    spans = _spans(page)
    long_sizes = [s for t, s in spans if len(t) >= 30]
    body = statistics.median(long_sizes) if long_sizes else None
    if not body:
        return None
    ratios = []
    for tile in doc.tiles[0]:
        m = NUMERAL.search(tile.value)
        token = m.group(0) if m else tile.value.split()[-1]
        hits = [s for t, s in spans if token in t]
        if hits:
            ratios.append(max(hits) / body)
    return min(ratios) if ratios else None


PAGE_RX = re.compile(r"PAGE\s+(\d+)")
BARE_PAGE_RX = re.compile(r"^\s*(\d{2,3})\s*$")        # the paper furniture: the bare number, the page's last line ('%02d': three digits from page 100)


def page_numbers_ok(page_texts):
    """Rendered footer numbers must read 1..N, one per page, in order (numbers that come
    from a plan, not the render, can skip a page and print another twice). Reads the last
    'PAGE n' on each page (the legacy footer), or, where a page shows none, the last line that is
    only a two- or three-digit number (the paper furniture draws the bare number after the body, so it is
    the page's last such line). Returns (ok, found) where found holds the number read per page,
    None where a page shows none."""
    found = []
    for t in page_texts:
        hits = PAGE_RX.findall(t or "")
        if hits:
            found.append(int(hits[-1]))
            continue
        bare = [m.group(1) for m in (BARE_PAGE_RX.match(ln) for ln in (t or "").splitlines()) if m]
        found.append(int(bare[-1]) if bare else None)
    ok = bool(found) and found == list(range(1, len(found) + 1))
    return ok, found


CONTENTS_ENTRY = re.compile(r"^(.*?\S)\s+(?:\u00b7\s*)?p\.\s*(\d{1,3})\s*$")   # 'NN  TITLE  ·  p. N' or 'NN TITLE p. N'
ANNEX_ENTRY = re.compile(r"^([A-Z]) (\S.*)$")      # a lettered annex entry, read back as its 'ANNEX X: TITLE' heading
FOOTER_LINE = re.compile(r"(?:\bPAGE\s+\d+|\u00b7\s+\d{2,3})\s*$")   # the legacy footer or the running head; the bare number only as the page's last line
_WS = re.compile(r"\s+")


def _norm(s):
    return _WS.sub(" ", s.replace("\u00a0", " ")).strip().upper()


def contents_ok(page_texts):
    """The rendered contents page against the render (one report's contents page named
    the right pages while its footer numbers were wrong; ours are generated from one render and
    this reads them back). Finds the page holding a 'CONTENTS' line, parses each entry as
    '<heading>  ·  p. <page>' (the renderer's LTContents form; an entry wrapped over two lines is
    joined until one ends that way; footer lines are skipped),
    and looks for the heading, whitespace-normalized, on the page it names. Returns (ok, entries,
    misses): ok None when the document has no contents page, False when an entry is missing from
    its page or the contents page yields no entries."""
    start = None
    for k, t in enumerate(page_texts):
        if any(ln.strip() == "CONTENTS" for ln in (t or "").splitlines()):
            start = k
            break
    if start is None:
        return None, [], []
    lines = (page_texts[start] or "").splitlines()
    after = lines[[ln.strip() for ln in lines].index("CONTENTS") + 1:]
    while after and not after[-1].strip():
        after.pop()
    if after and BARE_PAGE_RX.match(after[-1]):      # the paper footer's bare page number, the page's last line
        after.pop()
    entries, carry = [], ""
    for ln in after:
        if not ln.strip() or FOOTER_LINE.search(ln):
            continue
        candidate = (carry + " " + ln.strip()).strip() if carry else ln.strip()
        m = CONTENTS_ENTRY.match(candidate)
        if m:
            entries.append((_norm(m.group(1)), int(m.group(2))))
            carry = ""
        else:
            carry = candidate
            if len(carry) > 240:      # a footer or body line, not an entry
                carry = ""
    misses = []
    for title, page in entries:
        text = _norm(page_texts[page - 1]) if 1 <= page <= len(page_texts) else ""
        lettered = ANNEX_ENTRY.match(title)     # meta toc_letters=annex: 'A  Title' names the heading 'ANNEX A: TITLE'
        if title not in text and not (lettered and f"ANNEX {lettered.group(1)}: {lettered.group(2)}" in text):
            misses.append(f"'{title}' not found on page {page}")
    ok = bool(entries) and not misses
    return ok, entries, misses


# ---------- the dark-field register, read back from the render ----------
# A dark field is a filled rectangle in the page's content stream (reportlab writes the fill color,
# then `re` and `f*`, under `q` / `cm` / `Q` translation; a table background carries a negative
# height). The check walks the operators with the graphics state, unions the dark rectangles on a
# coarse grid, and reports the covered fraction per page, so the register's budget and the poster
# refusal are read off the render and never off a plan. No rasterizer, no new dependency.

DARK_LUMINANCE = 0.25        # a fill at or under this relative luminance is a dark field
DARK_FIELD_MIN = 0.05        # a page carrying at least this fraction of dark fill holds a field
POSTER_MAX = 0.75            # a page darker than this is a poster page, which the register refuses
PAPER_MIN_COVER = 0.95       # a light fill over this much of the page is the ground
FILL_OPS = (b"f", b"f*", b"F", b"B", b"B*", b"b", b"b*")
PATH_END_OPS = (b"n", b"S", b"s")


def _lin(c):
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(rgb):
    r, g, b = rgb
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _color(operands, op):
    v = [float(x) for x in operands]
    if op in (b"g", b"G") or len(v) == 1:
        return (v[0], v[0], v[0])
    if op in (b"k", b"K") or len(v) == 4:
        c, m, y, k = v
        return ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
    if len(v) >= 3:
        return (v[0], v[1], v[2])
    return None


def _mul(m, n):
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + b * c2, a * b2 + b * d2, c * a2 + d * c2, c * b2 + d * d2,
            e * a2 + f * c2 + e2, e * b2 + f * d2 + f2)


def _apply(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def filled_rects(operations, width, height):
    """Every `re` rectangle a fill operator paints, as (x0, y0, x1, y1, luminance) in page
    coordinates, clipped to the page; the graphics state (fill color, CTM) tracked through q / Q."""
    ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    fill = (0.0, 0.0, 0.0)
    stack = []
    pending = []
    out = []
    for operands, op in operations:
        if op == b"q":
            stack.append((ctm, fill))
        elif op == b"Q":
            if stack:
                ctm, fill = stack.pop()
        elif op == b"cm" and len(operands) == 6:
            ctm = _mul(tuple(float(x) for x in operands), ctm)
        elif op in (b"rg", b"g", b"k", b"sc", b"scn"):
            c = _color(operands, op)
            if c is not None:
                fill = c
        elif op == b"re" and len(operands) == 4:
            x, y, w, h = (float(v) for v in operands)
            xs, ys = zip(*[_apply(ctm, px, py) for px, py in ((x, y), (x + w, y), (x, y + h), (x + w, y + h))])
            pending.append((max(0.0, min(xs)), max(0.0, min(ys)), min(width, max(xs)), min(height, max(ys))))
        elif op in FILL_OPS:
            lum = _luminance(fill)
            out.extend((x0, y0, x1, y1, lum) for x0, y0, x1, y1 in pending if x1 > x0 and y1 > y0)
            pending = []
        elif op in PATH_END_OPS:
            pending = []
    return out


def dark_fraction(operations, width, height, cell=2.0):
    """The fraction of the page a dark fill covers: the dark rectangles unioned on a grid of
    `cell`-point squares (overlaps counted once)."""
    rects = [r for r in filled_rects(operations, width, height) if r[4] <= DARK_LUMINANCE]
    if not rects:
        return 0.0
    cols, rows = max(1, int(round(width / cell))), max(1, int(round(height / cell)))
    grid = bytearray(cols * rows)
    for x0, y0, x1, y1, _ in rects:
        c0, c1 = max(0, int(x0 / cell)), min(cols, int(round(x1 / cell)))
        r0, r1 = max(0, int(y0 / cell)), min(rows, int(round(y1 / cell)))
        if c1 <= c0 or r1 <= r0:
            continue
        for r in range(r0, r1):
            grid[r * cols + c0:r * cols + c1] = b"\x01" * (c1 - c0)
    return sum(grid) / float(cols * rows)


def _page_ops(page):
    import_pypdf()
    from pypdf.generic import ContentStream
    contents = page.get_contents()
    if contents is None:
        return []
    return ContentStream(contents, page.pdf).operations


def _page_box(page):
    box = page.mediabox
    return float(box.width), float(box.height)


def page_dark_fraction(page):
    w, h = _page_box(page)
    return dark_fraction(_page_ops(page), w, h)


def page_ground(page):
    """'paper' when a light fill (the warm-paper token, not white) covers the page; else 'white'."""
    w, h = _page_box(page)
    for x0, y0, x1, y1, lum in filled_rects(_page_ops(page), w, h):
        if (x1 - x0) * (y1 - y0) >= PAPER_MIN_COVER * w * h and 0.5 <= lum < 0.995:
            return "paper"
    return "white"


DARK_CAP_BASE, DARK_CAP_THIRD_AT = 2, 10


def dark_page_cap(pages):
    """Two dark fields for any document (orientation and synthesis), three from ten pages, never
    more (the register's budget: at most three in a twelve-page report)."""
    return 3 if pages >= DARK_CAP_THIRD_AT else DARK_CAP_BASE


def dark_pages_ok(fractions, dark_cover=False):
    """(ok, fields): ok None when no page carries a field; False on a poster page (darker than
    POSTER_MAX) or more fields than dark_page_cap allows; True otherwise. A cover=dark document
    declares page one a full dark field (charcoal closing on the band, 2026-09-16), so that page is
    read out of both the poster test and the budget; every page after it is held as before, which is
    what stops the register spreading."""
    rest = fractions[1:] if dark_cover else fractions
    fields = sum(1 for f in rest if f >= DARK_FIELD_MIN)
    if dark_cover and fractions and fractions[0] < POSTER_MAX:
        return False, fields            # cover=dark and page one is not the declared dark field
    if fields == 0:
        return (True, 0) if dark_cover else (None, 0)
    if any(f > POSTER_MAX for f in rest):
        return False, fields
    return fields <= dark_page_cap(len(fractions)), fields


SPARSE_PAGE_CHARS = 700     # below this a body page is a layout accident, not a page
SPARSE_LAST_PAGE_CHARS = 200   # the last page may run short; under this it holds an eyebrow or a heading alone


def sparse_pages(page_texts, threshold=SPARSE_PAGE_CHARS):
    """Body pages carrying almost no text. The cover is exempt.

    One report rendered at 15 pages with a page holding 123 characters (the
    back-matter eyebrow, orphaned because the row after it needed a whole frame) and two pages
    at half depth (an exhibit's keep-together block pushed off them). Nobody saw it until the
    pages were mapped by hand. A page like that is what a keep-together or a conditional break
    does when the text above it is a few lines too long, and it costs a page a reader notices."""
    n = len(page_texts)
    out = []
    for i, t in enumerate(page_texts, 1):
        if i == 1:
            continue                              # the cover
        chars = len(t.strip())
        if i == n and n > 1:
            # a short last page is ordinary in print (the tail of a continued column); only a last
            # page with nothing but a heading or the eyebrow on it is the accident
            if chars < SPARSE_LAST_PAGE_CHARS:
                out.append(i)
        elif chars < threshold:
            out.append(i)
    return out


DISPLAY_FONT = "ChakraPetch"       # the house display face (the renderer's Chakra / Chakra-Bold): headings,
                                   # eyebrows, rails, column heads; body text is the serif
FRAME_TOP_MARGIN = 54.0            # the renderer's letter frame: page height less 1.7in, of which 0.95in is
FRAME_BOTTOM_MARGIN = 68.4         # below (tools/lt_doc_pdf.py FRAME_H and BOTTOM_MARGIN)
SHORT_PAGE_FILL = 0.25             # a body page whose content stops above this share of the frame is a
                                   # layout accident (fail class); the renderer never leaves a
                                   # page under 30% used before the back matter, so the two agree


def page_lines(page):
    """The page's text runs as (y, text, font, size), y in points from the page's bottom edge where the
    renderer set the baseline, and the y-extents (bottom, top) of the images drawn on it. The running
    header and footer sit outside the frame; `body_lines` drops them."""
    runs, images = [], []

    def visit(text, cm, tm, font_dict, font_size):
        if text.strip():
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            runs.append((y, text.strip(), str((font_dict or {}).get("/BaseFont", "")), float(font_size or 0)))

    def before(op, args, cm, tm):
        if op == b"Do":
            y0, h = cm[5], cm[3]
            images.append((min(y0, y0 + h), max(y0, y0 + h)))

    page.extract_text(visitor_text=visit, visitor_operand_before=before)
    return runs, images


def body_lines(page):
    """`page_lines` restricted to the frame: the runs between the header and the footer, the images
    that reach into it, and the frame's top and bottom in the page's coordinates."""
    h = float(page.mediabox.height)
    top, bottom = h - FRAME_TOP_MARGIN, FRAME_BOTTOM_MARGIN
    runs, images = page_lines(page)
    return ([r for r in runs if bottom < r[0] < top],
            [im for im in images if im[1] > bottom and im[0] < top], top, bottom)


def page_fill(page):
    """How far down the frame the page's content reaches, 0.0 to 1.0: the lowest text baseline or
    image bottom against the frame's height. The reader's measure of a short page, which a character
    count is not (a ledger's tail is few characters and a fair page; a full-page exhibit is fewer)."""
    runs, images, top, bottom = body_lines(page)
    lows = [r[0] for r in runs] + [im[0] for im in images]
    if not lows:
        return 0.0
    return max(0.0, min(1.0, (top - min(lows)) / (top - bottom)))


def mu_page_lines(pdf):
    """Every page's text runs and image extents in `page_lines`' shape, read with PyMuPDF, or None
    when the package is absent. pypdf's visitor places the first line of a paragraph or a list item
    where the renderer set it and every later line too low (its text matrix advances by the leading
    times the font size), so a page that stopped near its top measured half full: one briefing's page 15, 14 percent used, read 0.545 and passed the short-page rule. PyMuPDF reads
    each line's own baseline."""
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            return None
    out = []
    with fitz.open(str(pdf)) as d:
        for pg in d:
            h = float(pg.rect.height)
            runs, images = [], []
            for b in pg.get_text("dict")["blocks"]:
                if b.get("type") == 1:
                    images.append((h - b["bbox"][3], h - b["bbox"][1]))
                    continue
                for ln in b.get("lines", []):
                    for sp in ln.get("spans", []):
                        if sp["text"].strip():
                            runs.append((h - sp["origin"][1], sp["text"].strip(), str(sp.get("font", "")),
                                         float(sp.get("size") or 0)))
            out.append((runs, images))
    return out


def frame_lines(runs, images, height):
    """`body_lines` for lines already read: the runs and images inside the frame of a page `height`
    points tall, and the frame's top and bottom."""
    top, bottom = height - FRAME_TOP_MARGIN, FRAME_BOTTOM_MARGIN
    return ([r for r in runs if bottom < r[0] < top],
            [im for im in images if im[1] > bottom and im[0] < top], top, bottom)


def frame_fill(runs, images, top, bottom):
    """`page_fill` for lines already framed."""
    lows = [r[0] for r in runs] + [im[0] for im in images]
    if not lows:
        return 0.0
    return max(0.0, min(1.0, (top - min(lows)) / (top - bottom)))


def page_geometry(pdf, pages):
    """Each page's framed lines for the position checks (page fill, short pages, widowed headings),
    and the library they were read with: 'pymupdf' where it is installed, else 'pypdf', whose later
    lines sit too low (see `mu_page_lines`), so the report says which it was."""
    heights = [float(pg.mediabox.height) for pg in pages]
    mu = mu_page_lines(pdf)
    if mu is not None and len(mu) == len(pages):
        return [frame_lines(r, im, h) for (r, im), h in zip(mu, heights)], "pymupdf"
    return [body_lines(pg) for pg in pages], "pypdf"


def short_pages(fills, threshold=SHORT_PAGE_FILL):
    """Body pages whose content stops in the top part of the frame (fail
    class). The cover is exempt, and so is the last page, whose
    length is the document's; a last page holding only a heading is `widowed_headings`' case."""
    n = len(fills)
    return [i for i, f in enumerate(fills, 1) if 1 < i < n and f < threshold]


def widowed_headings(pages):
    """Pages whose last line of body text is a heading: a caps line in the display face with nothing
    under it, no image included (fail class). The first fix for one
    annex's blank page 17 left the back-matter eyebrow at the foot of page 16 over an inch and a half
    of white, which no character count sees. `pages` holds (runs, images) per page as `body_lines`
    returns them; the cover is exempt."""
    out = []
    for i, (runs, images) in enumerate(pages, 1):
        if i == 1 or not runs:
            continue
        low = min(r[0] for r in runs)
        if any(im[0] < low - 1 for im in images):
            continue                                  # an image sits under the line: it is not last
        last = [r for r in runs if abs(r[0] - low) < 1.0]
        letters = re.sub(r"[^A-Za-z]", "", " ".join(r[1] for r in last))
        if len(letters) >= 3 and letters.isupper() and any(DISPLAY_FONT in r[2] for r in last):
            out.append(i)
    return out


def companion_notes(md, published=None):
    """The cover notes that travel with a deliverable and are never linted on their own: the
    `Email_*.md` drafts in its folder dated the day the deliverable was published (the house
    names them `Email_<who>_<date>.md`). Row 25 reads them for killed claims, because one email carried every claim the report's rounds had killed. The date
    keeps an earlier package's sent email out of a later package's gate: the first run of this
    check fired on an earlier send for a phrase a later annex had killed."""
    notes = sorted(p for p in Path(md).parent.glob("Email_*.md") if p.is_file())
    if published:
        notes = [p for p in notes if published in p.name]
    return notes


# --- the reader's pass on the render (the maintainer's render reads of one briefing) --------------------
MIN_TEXT_PT = 7.4            # nothing a reader is meant to read sets under this (the
                             # chapter question at 8.2pt caps and labels at 6.8 to 7.2 were "hard to read")
ORPHAN_MIN_PT = 9.2          # a paragraph (10), a side column (9.4), a dek, a claim or a finding; a table cell
                             # (8.5) and a ledger cell (9.0) set under it, and pymupdf merges a row's cells into one block
ORPHAN_MIN_WIDTH = 0.45      # of the text frame: a column of a table or an adds cell is narrower


def small_text(page_runs, floor=MIN_TEXT_PT):
    """(page, size, text) for every text run set under `floor`, page furniture included: the running
    header, the footer, a stamp and a label are read too. `page_runs` is a list of run lists as
    `page_lines` returns them, one per page."""
    out = []
    for i, runs in enumerate(page_runs, 1):
        for _, text, _, size in runs:
            if 0 < size < floor:
                out.append((i, round(size, 1), text[:40]))
    return out


def orphan_blocks(blocks, frame_width):
    """(page, last_word) for every text block of two or more lines whose last line is a single word:
    the orphan a desk reads as a typesetting accident (over the cover's dek ending on
    "afterward."). `blocks` is a list of (page, width, size, lines) with `lines` the block's text
    lines; blocks narrower than ORPHAN_MIN_WIDTH of the frame (table cells, adds cells) and text under
    ORPHAN_MIN_PT (cells, furniture) are not read. The renderer glues the last two words of every
    paragraph it sets, so a hit here is a path the renderer forgot."""
    out = []
    for page, width, size, lines in blocks:
        if size < ORPHAN_MIN_PT or width < ORPHAN_MIN_WIDTH * frame_width:
            continue
        lines = [ln.strip() for ln in lines if ln.strip()]
        if len(lines) >= 2 and len(lines[-1].split()) == 1 and len(lines[-1]) < 30:
            out.append((page, lines[-1]))
    return out


def pdf_blocks(pdf):
    """The text blocks of a render as `orphan_blocks` reads them, from pymupdf, or None when the
    package is absent (the check then reports itself as not run rather than clean)."""
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            return None
    blocks = []
    with fitz.open(str(pdf)) as d:
        for i, page in enumerate(d, 1):
            for b in page.get_text("dict")["blocks"]:
                if b.get("type") != 0:
                    continue
                lines, sizes = [], []
                for l in b["lines"]:
                    lines.append("".join(s["text"] for s in l["spans"]))
                    sizes.extend(s["size"] for s in l["spans"])
                if lines:
                    x0, _, x1, _ = b["bbox"]
                    blocks.append((i, x1 - x0, max(sizes), lines))
    return blocks


FOOTER_BAND_PT = 54.0         # the bottom 0.75 inch, where the footer and the page number share a line
FOOTER_OVERLAP_PT = 1.0       # touching within a point is a collision, not kerning


def footer_collisions(pdf):
    """(page, left_text, right_text) for every page whose footer band holds two text lines that
    overprint. The footer is set from the left gutter and the page number right-aligned, so a footer
    wider than the measure runs under the number and the two strings pile up (on the
    white executive summary: brand, label, published, as-of and version together ran to x=549 while
    'PAGE 1' starts at x=525). The renderer now drops trailing footer fields to clear it; this is the
    gate for a colliding render arriving by any other path. None when pymupdf is absent."""
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            return None
    out = []
    with fitz.open(str(pdf)) as d:
        for i, page in enumerate(d, 1):
            floor = page.rect.height - FOOTER_BAND_PT
            band = []
            for b in page.get_text("dict")["blocks"]:
                if b.get("type") != 0:
                    continue
                for l in b["lines"]:
                    text = "".join(sp["text"] for sp in l["spans"]).strip()
                    if text and l["bbox"][1] >= floor:
                        band.append((l["bbox"][0], l["bbox"][2], text))
            out.extend((i, at, bt) for at, bt in band_collisions(band))
    return out


def band_collisions(band):
    """(left_text, right_text) for every adjacent pair in one page's footer band whose x-ranges
    overlap by more than FOOTER_OVERLAP_PT. `band` is (x0, x1, text) per line, in any order."""
    out = []
    ordered = sorted(band)
    for (_, ax1, at), (bx0, _, bt) in zip(ordered, ordered[1:]):
        if ax1 - bx0 > FOOTER_OVERLAP_PT:
            out.append((at[:40], bt[:40]))
    return out


def broken_words(md_text, pdf_text):
    """Words in the render that the source never wrote: a narrow table column breaking a word
    mid-line ("corr" / "espondence", "announceme" / "nt") shows up here as two fragments that are
    not words of the document (one annex's read, 2026-09-23). All-capital tokens are the
    renderer's own furniture (running heads, eyebrows) and are skipped. Case-insensitive."""
    src = {w.lower() for w in re.findall(r"[A-Za-z]+", md_text)}
    out = set()
    for w in re.findall(r"[A-Za-z]{3,}", pdf_text):
        if w.isupper() or w.lower() in src:
            continue
        out.add(w)
    return sorted(out)


def page_budget(meta, pages):
    """(low, high, ok): the meta line's `pages=9-11` (or `pages=4`) against the render's count; ok is
    None when the document sets no budget. The maintainer's standing range for a briefing is nine to eleven
    pages; a rewrite pushed one briefing to twelve twice before the count was checked."""
    spec = (meta or {}).get("pages") or ""
    m = re.match(r"^\s*(\d+)\s*(?:-\s*(\d+))?\s*$", spec)
    if not m:
        return None, None, None
    low = int(m.group(1))
    high = int(m.group(2) or low)
    return low, high, (low <= pages <= high)


FRONT_PAGES_DEFAULT = 4      # the maintainer's rewritten front for one briefing ran four pages


def budget_declaration(meta, memo_text, gated):
    """Fail lines for a partner briefing's page budget (keep nine to eleven as the
    default and let the memo's Decision set each briefing's budget, which the document then matches).
    The budget is declared by the Decision's `Pages:` line or the meta line's `pages=`; when both are
    there they agree. [] for any other document. Pure."""
    if not gated:
        return []
    spec = re.sub(r"\s+", "", (meta or {}).get("pages") or "")
    agreed = fm.budget(memo_text).get("pages") if memo_text else None
    if not spec and not agreed:
        return ["no page budget declared: the memo's Decision carries the one the maintainer agreed (Pages: 9-11, the house "
                "default, or the briefing's own), and the meta line's pages=, if given, matches it"]
    if agreed and spec and spec != agreed:
        return ["pages=%s in the meta line is not the budget the memo's Decision records (Pages: %s)" % (spec, agreed)]
    return []


def declared_meta(meta, memo_text):
    """The meta the page count is read against: the meta line's own, with the memo's `Pages:` budget
    standing in when the meta line names none. Pure."""
    out = dict(meta or {})
    if not out.get("pages") and memo_text:
        agreed = fm.budget(memo_text).get("pages")
        if agreed:
            out["pages"] = agreed
    return out


def front_budget(meta, memo_text):
    """The pages What matters may fill: the meta line's `front=`, else the memo's `Front:`, else four."""
    for spec in ((meta or {}).get("front"), fm.budget(memo_text).get("front") if memo_text else None):
        if spec and str(spec).strip().isdigit():
            return int(str(spec).strip())
    return FRONT_PAGES_DEFAULT


def front_pages(page_texts, doc):
    """How many pages the What matters block fills in the render, or None when the render does not say:
    from the page that carries its heading to the page before the next section's heading, or that page
    itself when the next heading does not open it. Pure."""
    wm = doc.what_matters
    if wm is None:
        return None
    nxt = next((n for n in doc.h2_lines if n > wm.line), None)
    if nxt is None:
        return None
    head = dl.H2_LINE.match(doc.source_lines[wm.line - 1].rstrip())
    then = dl.H2_LINE.match(doc.source_lines[nxt - 1].rstrip())
    if not (head and then):
        return None
    a, b = dl.strip_bold(head.group(1)).upper(), dl.strip_bold(then.group(1)).upper()
    start = next((i for i, t in enumerate(page_texts) if a in (t or "")), None)
    if start is None:
        return None
    end = next((i for i in range(start, len(page_texts)) if b in (page_texts[i] or "")), None)
    if end is None:
        return None
    opens = (page_texts[end] or "").lstrip().startswith(b)
    last = end - 1 if (opens and end > start) else end
    return last - start + 1


NEXT_CUE = re.compile(
    r"\b(?:would (?:show|identify|establish|say|settle)|could (?:say|identify|establish|show|settle)"
    r"|can (?:say|identify|show|settle|trace)|is (?:another|a second) (?:contact|operator)"
    r"|(?:is|are) (?:now )?a priority|records? to (?:pull|read|ask for))\b", re.I)
_SENTENCE = re.compile(r"(?<=[.?!])\s+(?=[A-Z*])")


def next_sentence(text):
    """The last sentence of a front section that names who or what can move it ('X would show',
    'Y could identify'), or ''. Pure."""
    hits = [s.strip() for s in _SENTENCE.split(text or "") if NEXT_CUE.search(s)]
    return hits[-1] if hits else ""


def needle_rows(doc, assignment):
    """One row per question of the memo's assignment: the front sections that carry it (or its
    no-advance line), the chapter(s) whose q mark names it (else the chapters its sections cite), and
    the first carrying section's next record or person. Pure."""
    units = [u for u in dl.front_sections(doc) if not u.correction]
    adv = dl.no_advance_lines(doc)
    marked = {c.number: dl.question_marks(doc, c.line) for c in doc.chapters}
    rows = []
    for r in assignment or []:
        carry = [u for u in units if r["id"] in u.questions]
        chapters = sorted(n for n, qs in marked.items() if r["id"] in qs) or \
            sorted({m.group(1) for u in carry for m in dl.CHAPTER_REF.finditer(u.text)})
        front = "; ".join(u.title for u in carry)
        if not front:
            front = ("no advance, L%d" % adv[r["id"]]) if r["id"] in adv else "ABSENT"
        rows.append({"id": r["id"], "question": r.get("question", ""), "tier": r.get("tier"),
                     "front": front, "chapters": chapters,
                     "next": next((s for s in (next_sentence(u.text) for u in carry) if s), "")})
    return rows


def _ascii(s):
    return str(s).encode("ascii", "replace").decode("ascii")


def _page_list(items):
    """'pages 3,5' from page numbers, or from tuples whose first member is the page."""
    pages = sorted({i[0] if isinstance(i, (tuple, list)) else i for i in items})
    return "pages " + ",".join(str(p) for p in pages)


def firing_rows(res):
    """(rule, level, detail) for every check a QA result reports as failed or warned (job B11, counted
    by tools/gate_firings.py). The rule is the result's own name for the check, or a lint's own name;
    the detail is a count or a page list, never a path or a sentence. A check that held, or did not
    run, yields no row. Pure."""
    rows = []
    for name in res.get("lint_fails") or []:
        rows.append((name, "FAIL", ""))
    for name, n in (res.get("prose_fails") or {}).items():
        rows.append((name, "FAIL", str(n)))
    if res.get("codename"):
        rows.append(("codename", "FAIL", ""))
    if res.get("dashes"):
        rows.append(("dashes", "FAIL", str(res["dashes"])))
    if res.get("glyph_gaps"):
        rows.append(("glyph_gaps", "FAIL", str(len(res["glyph_gaps"]))))
    for flag in ("hero_ok", "page_numbers_ok", "contents_ok", "dark_ok", "links_ok", "page_budget_ok",
                 "front_pages_ok"):
        if res.get(flag) is False:
            rows.append((flag, "FAIL", ""))
    for key in ("finding_memo_fails", "page_budget_declared"):
        if res.get(key):
            rows.append((key, "FAIL", str(len(res[key]))))
    if res.get("reader_record"):
        rows.append(("reader_record", "FAIL", ",".join(res["reader_record"])))
    if res.get("stamp_on_cover") is False:
        rows.append(("stamp_on_cover", "FAIL", ""))
    for key in ("short_pages", "widowed_headings", "small_text", "orphan_lines", "footer_collisions"):
        if res.get(key):
            rows.append((key, "FAIL", _page_list(res[key])))
    for key in ("judge_receipt", "quotes"):
        if res.get(key):
            rows.append((key, "FAIL", ",".join(str(k) for k in res[key])))
    for key in ("killed", "locked"):
        if res.get(key):
            rows.append((key, "FAIL", str(len(res[key]))))
    for name, n in (res.get("lint_warns") or {}).items():
        rows.append((name, "WARN", str(n)))
    for key in ("judge_findings_open", "finding_memo", "broken_words"):
        if res.get(key):
            rows.append((key, "WARN", str(len(res[key]))))
    if res.get("sparse_pages"):
        rows.append(("sparse_pages", "WARN", _page_list(res["sparse_pages"])))
    return rows


def record_firings(res):
    """Count a QA result's failures and warnings under the gate name render_qa. Nothing here can change
    the verdict, the printed report or the exit code: a counter that cannot write is not a QA failure."""
    try:
        from tools import gate_firings
        for rule, level, detail in firing_rows(res):
            gate_firings.record("render_qa", rule, level, detail)
    except Exception:  # noqa: BLE001 - the counter must never stop the gate it counts
        pass


def verbatim_dashes(text):
    """The dashes inside the owner's verbatim blocks. The maintainer's supplied text goes in as written (the
    editorial-judge skill, 'Supplied text is verbatim'; dl.VERBATIM_OPEN), and when a check cannot
    take it the tool changes, not the text: the render's dash count leaves these out and still counts
    every dash outside them (a date range in the owner's cover text). Pure."""
    lines = text.splitlines()
    return sum(lines[n - 1].count(c) for n in dl.verbatim_lines(lines) for c in "–—")


def qa(md, pdf, png_dir=None):
    md, pdf = Path(md), Path(pdf)
    text = _read(md)
    doc = dl.parse(text)
    meta = getattr(doc, "meta", None) or {}
    lints = dl.lint(text, base_dir=md.parent, md_path=md)
    # a partner briefing's own gates, read against the memo beside it
    gated, assignment = dl.partner_context(text, md)
    memo_text = fm.load(md)
    fails = [r for r in lints if not r.ok and r.name not in dl.WARN_LINTS]
    warns = [r for r in lints if not r.ok and r.name in dl.WARN_LINTS]
    # the prose lints read the prose: a figure's or exhibit's image line and a Data: line carry
    # relative paths by design, not links (the link lint would read each as a dead link)
    prose_text = "\n".join(ln for ln in text.split("\n")
                           if not (dl.IMAGE_LINE.match(ln.rstrip()) or dl.DATA_LINE.match(ln.rstrip())))
    prose = [r for r in pr.lint(prose_text) if not r.ok]
    # the adversarial pass is recorded against this document's own bytes.
    # A standard-stamped deliverable does not ship on the strength of an instruction nobody ran.
    standard = bool(getattr(doc, "standard", False))
    judge_fails = jd.check(md, text, standard=standard)
    # what a pass killed stays killed, here and in the cover note.
    companions = [(p.name, _read(p)) for p in companion_notes(md, meta.get("published"))]
    killed_fails = jd.killed(md, text, companions=companions)
    # a locked form stays in the document and no variant of it appears there
    # or in the cover note.
    lock_fails = jd.locks(md, text, companions=companions)
    # the finding ledger (2026-10-03): findings from an earlier round with no outcome. Warn class: it
    # asks for the record of what became of each finding, and the ship verdict never waits on it.
    findings_open = jd.findings_check(md, text)
    # the finding memo: the page written before the draft, where the lead
    # is picked. Warn class, like the ledger above, for a document in general; for a partner briefing
    # under its rule date every memo code is a FAIL and rides `shippable`.
    memo_fails, memo_warns = fm.gate_for(md, text)
    # the reader's record: the judge's reader's pass over the current front
    reader_fails = jd.reader_check(md, text, assignment) if (gated and assignment) else []
    budget_fails = budget_declaration(meta, memo_text, gated)
    # a quoted passage is bound to a span of its held source and re-derived at
    # every receipt, and a model transcription never verifies without a recorded human read of the page.
    quote_fails = qt.check(md, text, standard=standard)
    PdfReader = import_pypdf().PdfReader
    rd = PdfReader(str(pdf))
    pages = rd.pages
    txt = "".join((pg.extract_text() or "") for pg in pages)
    rendered_uris = set()
    links = 0
    for pg in pages:
        for a in (pg.get("/Annots") or []):
            obj = a.get_object()
            if obj.get("/Subtype") != "/Link":
                continue
            links += 1
            uri = (obj.get("/A") or {}).get("/URI")
            if uri:
                rendered_uris.add(str(uri))
    # every link the source writes should survive into the render. A construct the renderer sets
    # without inline() silently drops its links, and the document then makes a false claim about
    # itself ("every record cited is linked where it is cited", 2026-09-16). reportlab can split one
    # wrapped link into two annotations, so the render may carry MORE; fewer means links were lost.
    source_uris = set(re.findall(r"\]\(\s*(https?://[^\s)]+)\s*\)", text))
    lost_links = sorted(source_uris - rendered_uris)
    source_links = len(source_uris)
    links_ok = None if not source_uris else not lost_links
    version = meta.get("version") or ""
    page1 = pages[0].extract_text() or ""
    stamp = (f"VERSION {version}" in page1 or f"V{version}" in page1) if version else None   # the strip, or the lockup's V1.0
    ratio = hero_ratio(doc, pages[0])
    gaps = glyph_gaps(text)
    page_texts = [pg.extract_text() or "" for pg in pages]
    framed, geometry = page_geometry(pdf, pages)
    fills = [round(frame_fill(*f), 3) for f in framed]
    bodies = [f[:2] for f in framed]
    pages_ok, page_numbers = page_numbers_ok(page_texts)
    toc_ok, toc_entries, toc_misses = contents_ok(page_texts)
    fractions = [round(page_dark_fraction(pg), 3) for pg in pages]
    # cover=black is the renderer's true-black page one, the same declared dark cover on a
    # different ground (2026-09-18: the report on black, the annex on charcoal)
    dark_cover = (meta.get("cover") or "").lower() in ("dark", "black")
    dark_ok, dark_fields = dark_pages_ok(fractions, dark_cover=dark_cover)
    # the reader's pass on the render (2026-09-17)
    all_runs = [page_lines(pg)[0] for pg in pages]
    # the floor is the paper register's (its scale was raised on 2026-09-17); a legacy white render
    # keeps its flow and its metadata sizes by design
    smalls = small_text(all_runs) if (meta.get("ground") or "").lower() == "paper" else []
    frame_w = float(pages[0].mediabox.width) - 1.8 * 72          # the renderer's AVAIL
    blocks = pdf_blocks(pdf)
    orphans = orphan_blocks(blocks, frame_w) if blocks is not None else []
    foots = footer_collisions(pdf)
    budget_low, budget_high, budget_ok = page_budget(declared_meta(meta, memo_text) if gated else meta, len(pages))
    front_n = front_pages(page_texts, doc) if gated else None
    front_limit = front_budget(meta, memo_text)
    front_ok = None if front_n is None else front_n <= front_limit
    try:
        import pymupdf as _fz
    except ImportError:
        try:
            import fitz as _fz
        except ImportError:
            _fz = None
    if _fz is not None:
        with _fz.open(str(pdf)) as _d:
            breaks = broken_words(text, "".join(pg.get_text() for pg in _d))
    else:
        breaks = None
    res = {
        "md": str(md), "pdf": str(pdf), "pages": len(pages), "chars": len(txt),
        "page_numbers": page_numbers, "page_numbers_ok": pages_ok,
        "contents_ok": toc_ok, "contents_entries": len(toc_entries), "contents_misses": toc_misses,
        "dark_pages": fractions, "dark_fields": dark_fields, "dark_ok": dark_ok,
        "dark_cap": dark_page_cap(len(pages)),
        "ground": page_ground(pages[1] if (dark_cover and len(pages) > 1) else pages[0]),
        "dark_cover": dark_cover,
        "version": version, "stamp_on_cover": stamp,
        "codename": bool(CODENAME) and CODENAME in txt.lower(),
        "dashes": max(0, sum(txt.count(c) for c in "–—") - verbatim_dashes(text)),
        "link_annotations": links, "source_links": source_links, "links_ok": links_ok,
        "lost_links": lost_links,
        "glyph_gaps": gaps if gaps is not None else [],
        "glyph_check": gaps is not None,
        "hero_ratio": ratio, "hero_ok": (ratio is None) or ratio >= 2.0,
        "lint_fails": [r.name for r in fails],
        "lint_warns": {r.name: len(r.violations) for r in warns},
        "prose_fails": {r.name: len(r.violations) for r in prose},
        "standard": standard,
        "judge_receipt": [k for k, _ in judge_fails] or None,
        "judge_receipt_detail": [m for _, m in judge_fails],
        "judge_post_pass": [] if judge_fails else jd.post_pass_edits(md, text),
        "killed": [m for _, m in killed_fails],
        "locked": [m for _, m in lock_fails],
        "judge_findings_open": [m for _, m in findings_open],
        "finding_memo": [m for _, m in memo_warns],
        "finding_memo_fails": [m for _, m in memo_fails],
        "partner_gated": gated,
        "reader_record": [k for k, _ in reader_fails] or None,
        "reader_record_detail": [m for _, m in reader_fails],
        "page_budget_declared": budget_fails,
        "front_pages": front_n, "front_budget": front_limit, "front_pages_ok": front_ok,
        "needle": needle_rows(doc, assignment) if assignment else [],
        "quotes": [k for k, _ in quote_fails] or None,
        "quotes_detail": [m for _, m in quote_fails],
        "sparse_pages": sparse_pages(page_texts),
        "page_fill": fills, "page_geometry": geometry,
        "short_pages": short_pages(fills),
        "widowed_headings": widowed_headings(bodies),
        "small_text": smalls,
        "orphan_lines": orphans, "orphan_check": blocks is not None,
        "footer_collisions": foots or [], "footer_check": foots is not None,
        "page_budget": (budget_low, budget_high), "page_budget_ok": budget_ok,
        "broken_words": breaks or [], "broken_words_check": breaks is not None,
        "png": None,
    }
    if png_dir is not None:
        try:
            import pymupdf as fitz
        except ImportError:
            try:
                import fitz
            except ImportError:
                fitz = None
        if fitz is not None:
            out = Path(png_dir) / f"{pdf.stem}_p1.png"
            out.parent.mkdir(parents=True, exist_ok=True)
            with fitz.open(str(pdf)) as d:
                d[0].get_pixmap(dpi=110).save(str(out))
                if len(d) > 2:          # a chapter opening as well as the cover: the two pages a reader judges first
                    d[2].get_pixmap(dpi=110).save(str(Path(png_dir) / f"{pdf.stem}_p3.png"))
            res["png"] = str(out)
    res["ok"] = (not fails and not prose and not res["codename"] and res["dashes"] == 0
                 and not res["glyph_gaps"] and res["hero_ok"] and stamp is not False
                 and pages_ok and toc_ok is not False and dark_ok is not False
                 and links_ok is not False
                 and not res["short_pages"] and not res["widowed_headings"]
                 and not res["small_text"] and not res["orphan_lines"] and not res["footer_collisions"]
                 and budget_ok is not False and not budget_fails and front_ok is not False)
    # `ok` is about the render; `shippable` is about the render AND the adversarial pass. They are
    # separate because a clean build and a reviewed document are separate claims, and because
    # folding the second into the first would make every render canary write itself a receipt,
    # which is the habit (a receipt with no reviewer behind it) the whole row exists to stop.
    # A killed claim coming back is the same class of claim as a stale receipt: the pass said
    # this text may not ship, so it rides `shippable`, not `ok`.
    res["shippable"] = bool(res["ok"] and not judge_fails and not killed_fails and not lock_fails and not quote_fails
                            and not memo_fails and not reader_fails)
    record_firings(res)       # B11: the one place the result is final
    return res


def main(argv):
    ap = argparse.ArgumentParser(description="Render QA for a Latent Trace document.")
    ap.add_argument("md")
    ap.add_argument("pdf")
    ap.add_argument("--png-dir", default=None, help="rasterize the cover and page three here for the human look")
    ap.add_argument("--render", action="store_true", help="build the PDF with tools/lt_doc_pdf.py first")
    a = ap.parse_args(argv)
    if a.render:
        import subprocess
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("lt_doc_pdf.py")), a.md, a.pdf],
                           capture_output=True, text=True)
        sys.stderr.write(r.stderr)
        if r.returncode != 0:
            print("RENDER QA - FAIL  the build was refused; fix the lines above")
            return 2
    r = qa(a.md, a.pdf, png_dir=a.png_dir)
    print("RENDER QA - %s  %s" % ("PASS" if r["ok"] else "FAIL", Path(r["pdf"]).name))
    if r.get("judge_receipt"):
        for m in r["judge_receipt_detail"]:
            print("  FAIL adversarial pass - %s" % m)
    elif r.get("standard") and r.get("judge_post_pass"):
        print("  adversarial pass recorded; %d edit(s) after it, not judged:" % len(r["judge_post_pass"]))
        for e in r["judge_post_pass"]:
            print("    %s %s: %s" % (e.get("date", ""), e.get("by", ""), _ascii(e.get("note", ""))))
    elif r.get("standard"):
        print("  adversarial pass recorded against this text (ok)")
    for m in r.get("killed") or []:
        print("  FAIL killed claim - %s" % m)
    for m in r.get("locked") or []:
        print("  FAIL locked fact - %s" % m)
    for m in r.get("judge_findings_open") or []:
        print("  WARN judge findings - %s" % m)
    for m in r.get("finding_memo") or []:
        print("  WARN finding memo - %s" % m)
    for m in r.get("finding_memo_fails") or []:
        print("  FAIL finding memo - %s" % _ascii(m))
    for m in r.get("reader_record_detail") or []:
        print("  FAIL reader's record - %s" % _ascii(m))
    for m in r.get("quotes_detail") or []:
        print("  FAIL quote binding - %s" % m)
    print("  SHIPPABLE %s" % ("yes" if r["shippable"] else "no"))
    if r.get("needle"):
        print("  NEEDLE TABLE (the partner's questions against the front)")
        for n in r["needle"]:
            print("    %s tier %s  %s" % (n["id"], n["tier"] if n["tier"] is not None else "?",
                                         _ascii(n["question"])[:90]))
            print("        front: %s" % _ascii(n["front"])[:160])
            print("        chapter: %s   next: %s" % (", ".join(n["chapters"]) or "-",
                                                   _ascii(n["next"])[:150] or "-"))
    for m in r.get("page_budget_declared") or []:
        print("  FAIL page budget - %s" % m)
    if r.get("front_pages_ok") is False:
        print("  FAIL front: What matters fills %d pages against front=%d" % (r["front_pages"], r["front_budget"]))
    elif r.get("front_pages_ok"):
        print("  front ok (What matters fills %d of %d pages)" % (r["front_pages"], r["front_budget"]))
    elif r.get("partner_gated"):
        print("  front check NOT RUN (the render does not show where What matters ends)")
    if r.get("small_text"):
        print("  FAIL text under %.1fpt: %s" % (MIN_TEXT_PT, r["small_text"][:6]))
    if r.get("orphan_lines"):
        print("  FAIL one-word last line(s): %s" % r["orphan_lines"][:6])
    elif not r.get("orphan_check"):
        print("  orphan check NOT RUN (pymupdf absent)")
    if r.get("footer_collisions"):
        print("  FAIL footer overprints the page number: %s" % r["footer_collisions"][:4])
    elif not r.get("footer_check"):
        print("  footer check NOT RUN (pymupdf absent)")
    if r.get("broken_words"):
        print("  WARN words the source never wrote (a word broken across lines, or a renderer string): %s"
              % r["broken_words"][:12])
    elif not r.get("broken_words_check"):
        print("  word-break check NOT RUN (pymupdf absent)")
    if pymupdf_absent():
        print("  " + PYMUPDF_NOTICE)
    if r.get("page_budget_ok") is False:
        print("  FAIL page budget: %d pages against the declared %d-%d" % (r["pages"], *r["page_budget"]))
    elif r.get("page_budget_ok"):
        print("  page budget ok (%d of %d-%d)" % (r["pages"], *r["page_budget"]))
    if r.get("short_pages"):
        print("  FAIL short page(s) %s: content stops above %d%% of the frame (fills %s); a block pushed "
              "to the next page left it behind"
              % (r["short_pages"], SHORT_PAGE_FILL * 100, [r["page_fill"][i - 1] for i in r["short_pages"]]))
    if r.get("widowed_headings"):
        print("  FAIL widowed heading on page(s) %s: the last line of body text is a heading with "
              "nothing under it" % r["widowed_headings"])
    body = r.get("page_fill", [])[1:-1]
    if body:
        k = min(range(len(body)), key=lambda i: body[i])
        print("  page fill: lowest %d%% on page %d (body pages; the cover and the last page exempt)"
              % (round(body[k] * 100), k + 2))
    if r.get("page_geometry") == "pypdf":
        print("  page positions read with pypdf (pymupdf absent): lines after the first in a paragraph "
              "sit too low, so a short page can read as full")
    if r.get("sparse_pages"):
        print("  WARN sparse page(s) %s: under %d characters; a keep-together block or a conditional "
              "break landed badly, and the reader sees a near-empty page"
              % (r["sparse_pages"], SPARSE_PAGE_CHARS))
    print("  pages %d, chars %d, link annotations %d, version %s, stamp on cover %s"
          % (r["pages"], r["chars"], r["link_annotations"], r["version"] or "none", r["stamp_on_cover"]))
    print("  page numbers %s (%s)"
          % ("1..%d in order" % r["pages"] if r["page_numbers_ok"] else r["page_numbers"],
             "ok" if r["page_numbers_ok"] else "FAIL: footer numbers must read 1..N once each"))
    if r["contents_ok"] is not None:
        print("  contents page %s (%d entries%s)"
              % ("ok" if r["contents_ok"] else "FAIL", r["contents_entries"],
                 "" if not r["contents_misses"] else "; " + "; ".join(r["contents_misses"])))
    if r["dark_ok"] is not None:
        held = ", ".join("p%d %.2f" % (k, f) for k, f in enumerate(r["dark_pages"], 1) if f >= DARK_FIELD_MIN)
        print("  dark fields %s (%d on %d page(s), cap %d; poster over %.2f): %s"
              % ("ok" if r["dark_ok"] else "FAIL", r["dark_fields"], r["pages"], r["dark_cap"], POSTER_MAX, held))
    if r["links_ok"] is not None:
        print("  links %s (%d url(s) in the source, %d annotation(s) in the render)%s"
              % ("ok" if r["links_ok"] else "FAIL: dropped in the build",
                 r["source_links"], r["link_annotations"],
                 "" if r["links_ok"] else "; lost: " + ", ".join(u[:60] for u in r["lost_links"])))
    print("  ground %s%s" % (r["ground"], " (cover dark)" if r.get("dark_cover") else ""))
    print("  codename %s, dashes %d, glyph gaps %s, hero ratio %s"
          % (r["codename"], r["dashes"], r["glyph_gaps"] or "none",
             "n/a" if r["hero_ratio"] is None else "%.2f" % r["hero_ratio"]))
    print("  lint fails %s, lint warns %s, prose fails %s"
          % (r["lint_fails"] or "none", r["lint_warns"] or "none", r["prose_fails"] or "none"))
    if r["png"]:
        print("  page one rasterized: %s" % r["png"])
    return 0 if r["shippable"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
