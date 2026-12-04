"""two layout faults on the partner documents' opening pages, read from the
built PDF's geometry with PyMuPDF. Like every build through tests/lt_render.py, they skip on a box that lacks a
face of the print set.

1. The answers page (What matters, a section per question) set its first section as a chapter claim and the
   rest as subsections, because a `##` head on paper leaves itself pending above the first `###`.
2. On a paper cover with a band and a footer key, the key was drawn upward from 0.75 inch while the band's
   black began at the frame bottom, so every line past the first printed dark ink on black.
"""
import shutil
from pathlib import Path

import pytest
from tests.lt_render import build_pdf

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "tools" / "lt_doc_template"

_ITEMS = (
    "1. **The county's side of the bargain is signed in full and the private side is not signed at all.** "
    "Established by the two bond resolutions, the grant award and the term sheet as filed [Primary]. Chapter 03.\n"
    "2. **Four of the fourteen people with a vote also sit on a counterparty, and the file holds no conflict form "
    "for any of them.** Established by the rosters and the clerk's file [Primary]. Chapter 04.\n"
    "3. **The money moves through one vehicle whose owner no filing names.** Established by the registry filing "
    "and the bond resolution [Primary]. Chapter 05.\n")
_SECTIONS = (
    "### Signed on one side: the county's three instruments, and no signature for the private side\n"
    "<!-- q: Q1 -->\n\n"
    "The two bond resolutions, the grant award and the term sheet as filed show it [Primary]. Chapter 03.\n\n"
    "### Dual seats: four of the fourteen people with a vote also sit on a counterparty\n"
    "<!-- q: Q2 -->\n\n"
    "The rosters and the clerk's file show it, and the file holds no conflict form for any of them [Primary]. "
    "Chapter 04.\n\n"
    "### One vehicle: the money moves through a company whose owner no filing names\n"
    "<!-- q: Q3 -->\n\n"
    "The registry filing and the bond resolution show it [Primary]. Chapter 05.\n")
_HEADS = ("Signed on one side", "Dual seats", "One vehicle")
_SHORT_KEY = ("How to read this report: [Primary] the record itself; [Secondary] an account of one; "
              "[Inferred] a derivation, basis stated.")


def _build(tmp_path, edit=None):
    pymupdf = pytest.importorskip("pymupdf")
    pytest.importorskip("reportlab")
    dst = tmp_path / "template"
    shutil.copytree(TEMPLATES, dst)
    src = dst / "report.md"
    if edit:
        src.write_text(edit(src.read_text(encoding="utf-8")), encoding="utf-8", newline="")
    out = tmp_path / "report.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr[-600:]
    return pymupdf.open(str(out))


def _span_size(page, start):
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"])
            if text.strip().startswith(start):
                return max(s["size"] for s in line["spans"])
    raise AssertionError(f"no line starts with {start!r}")


def _band_and_key(page):
    """The cover band's black rectangle (the widest black fill on the page) and the top of the key's first
    word ('How to read'), both in PyMuPDF's coordinates, y growing down the page."""
    fills = [d["rect"] for d in page.get_drawings()
             if d.get("fill") and all(c < 0.05 for c in d["fill"][:3]) and d["rect"].width > page.rect.width * 0.9]
    assert fills, "no full-width black band on the cover"
    band = max(fills, key=lambda r: r.height)
    words = page.get_text("words")
    k = next(i for i, w in enumerate(words) if w[4] == "How" and words[i + 1][4] == "to" and words[i + 2][4] == "read")
    return band, words[k][1]


def test_every_answers_page_section_takes_one_heading_style_and_a_chapter_claim_keeps_its_own(tmp_path):
    with _build(tmp_path, lambda t: t.replace(_ITEMS, _SECTIONS, 1) if t.count(_ITEMS) == 1 else pytest.fail("items moved")) as d:
        wm = next(p for p in d if "WHAT MATTERS" in p.get_text())
        sizes = [_span_size(wm, h) for h in _HEADS]
        assert len(set(sizes)) == 1, dict(zip(_HEADS, sizes))           # the first section is not a chapter claim
        claim_page = next(p for p in d if "The record is 126 county" in p.get_text())
        assert _span_size(claim_page, "The record is 126 county") > sizes[0]   # the chapter's claim outranks them


@pytest.fixture(scope="module")
def plain_report(tmp_path_factory):
    """The template as it ships, built once. Two tests read its cover."""
    with _build(tmp_path_factory.mktemp("plain_report")) as d:
        return d.name


def test_the_cover_key_sits_on_the_ivory_strip_under_the_band(plain_report):
    with pytest.importorskip("pymupdf").open(plain_report) as d:
        band, key_top = _band_and_key(d[0])
        assert key_top >= band.y1 - 0.5, (band, key_top)                  # no line of the key on the black


def test_a_one_line_key_leaves_the_band_on_the_bottom_margin(tmp_path, plain_report):
    long_band = None
    with pytest.importorskip("pymupdf").open(plain_report) as d:
        long_band, _ = _band_and_key(d[0])

    def short(t):
        start = t.index("How to read this report:")
        end = t.index("\n", start)
        return t[:start] + _SHORT_KEY + t[end:]

    with _build(tmp_path / "short", short) as d:
        band, key_top = _band_and_key(d[0])
        assert key_top >= band.y1 - 0.5, (band, key_top)
        assert band.y1 >= d[0].rect.height - (0.95 * 72 + 6 + 2)          # the band still stops on the margin
        assert band.y1 >= long_band.y1                                     # lifted only as far as the key needs


_LONG_DEK = "\n\n".join(
    f"*Paragraph {n} of the owner's cover sets out who the two men are, what was reported about them, what the "
    f"earlier briefings traced and why the window matters now, in his own words and at his own length, so the "
    f"reader meets the bottom line before the record that carries it, with no word of it trimmed to fit.*"
    for n in range(1, 6)) + "\n\n*The cover's last line stays on page one.*"


def _cover(tmp_path, meta_extra):
    pymupdf = pytest.importorskip("pymupdf")
    pytest.importorskip("reportlab")
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / "cover.md"
    src.write_text("# LATENT TRACE\n\n## Two Men: A long cover in the owner's words\n\n"
                   "**Prepared for Test · Briefing 1 · November 8, 2026**\n\n" + _LONG_DEK + "\n\n"
                   "<!-- meta: label=BRIEFING; series=Test; number=1; published=2026-11-08; asof=2026-11-08; "
                   f"version=1.0; ground=paper; cover=black{meta_extra} -->\n\n"
                   "## What matters\n\nThe body opens here.\n", encoding="utf-8", newline="")
    out = tmp_path / "cover.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr[-600:]
    return pymupdf.open(str(out))


def test_meta_dek_compact_keeps_a_long_owners_cover_on_page_one(tmp_path):
    """The owner's own cover text ran past page one at the reversed-out dek's size,
    and the overflow printed in the cover's light ink on page two's paper. Supplied text is verbatim, so
    the tool changes: meta dek=compact sets the dek a step smaller at the full measure. Since 2026-12-03 a
    band-less dark cover that still runs over is built again in the fit mode, its type a step smaller a
    pass, so the cover is one black page with or without the meta key ("no two page black. get to
    one page."). The canary that the default ran over is therefore gone: both hold page one, and the body
    never shares it."""
    last = "The cover's last line stays on page one."
    with _cover(tmp_path / "plain", "") as d:
        page_one = " ".join(d[0].get_text().split())
        assert last in page_one                                        # the fit mode holds the default too
        assert "The body opens here." not in page_one
        assert "The body opens here." in " ".join(d[1].get_text().split())
    with _cover(tmp_path / "compact", "; dek=compact") as d:
        assert last in " ".join(d[0].get_text().split())
