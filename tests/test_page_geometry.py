"""The render QA's page positions. One briefing went out with page 15 at 14
percent of its frame, under the 25 percent line that fails a build, and the QA read it as 0.545: pypdf's
visitor puts every line after the first in a paragraph too low. The position checks read PyMuPDF where
it is installed. These build their own small PDFs with the standard fonts, so they run wherever
reportlab, pypdf and pymupdf do (the keyboard included; tests/test_deliverable_qa.py needs the print
fonts at a Linux path and skips there)."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LINE = "A page that stops near its top is a layout accident and the reader sees a near-empty sheet. "


def _qa():
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    spec = importlib.util.spec_from_file_location("deliverable_qa_geometry", ROOT / "tools" / "deliverable_qa.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _three_pages(tmp_path, qa):
    """Page one full, page two one six-line paragraph at its top, page three a line: the page-two shape
    is a numbered list's tail before a forced break."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=15)
    out = tmp_path / "three.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=letter, topMargin=qa.FRAME_TOP_MARGIN,
                            bottomMargin=qa.FRAME_BOTTOM_MARGIN, leftMargin=70.8, rightMargin=70.8)
    six = Paragraph(LINE * 6, body)
    _, h = six.wrap(letter[0] - 141.6 - 12, 10 ** 6)
    assert round(h / 15) >= 5, "the planted paragraph must run several lines for the canary to mean anything"
    doc.build([Paragraph(LINE * 38, body), PageBreak(), six, PageBreak(), Paragraph("The end.", body)])
    from pypdf import PdfReader
    assert len(PdfReader(str(out)).pages) == 3, "page one must hold its filler, or the short page is not page two"
    return out, round(h / 15)


def test_a_multi_line_paragraph_at_the_top_of_a_page_measures_short(tmp_path):
    """The canary. Six lines of ten-point text at fifteen-point leading end about ninety points into a
    670-point frame. Read with PyMuPDF the page fills well under the 25 percent line and is named."""
    qa = _qa()
    pytest.importorskip("pymupdf")
    from pypdf import PdfReader
    pdf, lines = _three_pages(tmp_path, qa)
    pages = PdfReader(str(pdf)).pages
    framed, library = qa.page_geometry(pdf, pages)
    assert library == "pymupdf"
    fills = [qa.frame_fill(*f) for f in framed]
    frame = float(pages[1].mediabox.height) - qa.FRAME_TOP_MARGIN - qa.FRAME_BOTTOM_MARGIN
    expected = (lines * 15 + 6) / frame                  # the paragraph's height and the frame's top padding
    assert abs(fills[1] - expected) < 0.03, (fills[1], expected)
    assert fills[1] < qa.SHORT_PAGE_FILL < fills[0], fills
    assert qa.short_pages(fills) == [2]


def test_every_line_of_a_paragraph_is_read_at_its_own_baseline(tmp_path):
    """What the fill rests on: the paragraph's baselines step down by its leading, line after line."""
    qa = _qa()
    pytest.importorskip("pymupdf")
    pdf, lines = _three_pages(tmp_path, qa)
    runs, _ = qa.mu_page_lines(pdf)[1]
    ys = sorted({round(y, 1) for y, _text, _font, _size in runs}, reverse=True)
    assert len(ys) == lines, ys
    assert all(abs((a - b) - 15) < 0.6 for a, b in zip(ys, ys[1:])), ys


def test_without_pymupdf_the_checks_fall_back_and_name_the_library(tmp_path, monkeypatch):
    """The pypdf reading still runs where PyMuPDF is absent, and the result names the library, so the
    report can say a short page may have read as full."""
    qa = _qa()
    from pypdf import PdfReader
    pdf, _ = _three_pages(tmp_path, qa)
    pages = PdfReader(str(pdf)).pages
    monkeypatch.setattr(qa, "mu_page_lines", lambda _pdf: None)
    framed, library = qa.page_geometry(pdf, pages)
    assert library == "pypdf" and len(framed) == 3
    assert framed[1][:2] == qa.body_lines(pages[1])[:2]


def test_a_page_count_mismatch_falls_back_rather_than_misalign(tmp_path, monkeypatch):
    qa = _qa()
    from pypdf import PdfReader
    pdf, _ = _three_pages(tmp_path, qa)
    pages = PdfReader(str(pdf)).pages
    monkeypatch.setattr(qa, "mu_page_lines", lambda _pdf: [([], [])])
    assert qa.page_geometry(pdf, pages)[1] == "pypdf"


def test_an_image_block_counts_as_content(tmp_path):
    """A full-page exhibit is few characters and a fair page: the image's foot is the page's low point."""
    qa = _qa()
    runs = [(700.0, "EXHIBIT 1", "ChakraPetch-Bold", 7.2)]
    framed = qa.frame_lines(runs, [(120.0, 680.0)], 792.0)
    assert framed[1] == [(120.0, 680.0)] and qa.frame_fill(*framed) > 0.9
    assert qa.frame_fill(*qa.frame_lines(runs, [], 792.0)) < 0.1
    assert qa.frame_fill([], [], 738.0, 68.4) == 0.0
