"""Canaries for tools/deliverable_qa.py, the one-command render QA a Latent Trace document
runs before it ships (one report's retro): the checks one run did by
hand across four turns, in one place. Renders tiny documents under tmp_path; skips where the
renderer's fonts are absent (no canon, no network)."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from wt import print_fonts as pf

ROOT = Path(__file__).resolve().parents[1]
# the renderer's own lookup: the Linux path, then the Windows font folder
_MISSING_FONTS = pf.missing()
pytestmark = pytest.mark.skipif(bool(_MISSING_FONTS), reason="print fonts absent: %s" % ", ".join(_MISSING_FONTS))


from wt.checkers import judge as jd  # noqa
from tests.lt_render import build_pdf


def _qa():
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    spec = importlib.util.spec_from_file_location("deliverable_qa", ROOT / "tools" / "deliverable_qa.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_RENDERED = {}


def _render(tmp_path, name, body):
    """The source and its PDF under tmp_path. The renderer reads the text and never the file name, so
    a body already built in this run is written out again from its bytes."""
    src = tmp_path / f"{name}.md"
    src.write_text("<!-- meta: label=BRIEFING; series=Test; number=1; published=2026-09-08; asof=2026-09-08; version=1.0 -->\n"
                   "# Sample\n\n" + body + "\n## Methodology\nx\n", encoding="utf-8")
    out = tmp_path / f"{name}.pdf"
    if body in _RENDERED:
        out.write_bytes(_RENDERED[body])
        return src, out
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    _RENDERED[body] = out.read_bytes()
    return src, out


def test_a_clean_render_is_not_shippable_until_the_adversarial_pass_is_recorded(tmp_path):
    """`ok` and `shippable` are separate claims: the build can be clean
    while nobody has read the document adversarially. Keeping them separate is what stops every
    render canary from writing itself a receipt, which is the habit the row exists to stop."""
    qa = _qa()
    src, out = _render(tmp_path, "unreviewed", "A plain paragraph.")
    res = qa.qa(src, out)
    assert res["ok"] and res["standard"], res
    assert res["shippable"] is False
    assert res["judge_receipt"] == ["judge_receipt_missing"], res["judge_receipt_detail"]
    assert qa.main([str(src), str(out)]) == 1

    jd.write(src, src.read_text(encoding="utf-8"), reviewer="canary", verdicts={"publish": 1})
    res = qa.qa(src, out)
    assert res["shippable"] and res["judge_receipt"] is None
    assert qa.main([str(src), str(out)]) == 0

    # and an edit after the pass takes the ship verdict away again without touching the render
    src.write_text(src.read_text(encoding="utf-8") + "\nA line added after sign-off.\n", encoding="utf-8")
    res = qa.qa(src, out)
    assert res["ok"] and res["shippable"] is False
    assert res["judge_receipt"] == ["judge_receipt_stale"], res["judge_receipt_detail"]


def test_glyph_gaps_reads_the_body_font_wherever_this_box_holds_it():
    """A body font named by the Linux path alone is not found on Windows, and glyph_gaps
    then has no face to read. Where the renderer finds its body face, the check finds it too and reports a real gap."""
    qa = _qa()
    assert qa.BODY_FONT is not None and qa.BODY_FONT == pf.find(pf.SERIF)
    assert qa.glyph_gaps("A plain sentence.") == []
    assert qa.glyph_gaps("The token USA₮") == ["'₮' U+20AE"]


def test_clean_document_passes_and_reports_its_stamp(tmp_path):
    qa = _qa()
    src, out = _render(tmp_path, "clean", "A plain paragraph with a figure of $62.5 million.")
    res = qa.qa(src, out, png_dir=tmp_path)
    assert res["ok"], res
    assert res["pages"] >= 1 and res["version"] == "1.0" and res["stamp_on_cover"]
    assert res["page_numbers_ok"] and res["page_numbers"] == list(range(1, res["pages"] + 1))
    assert res["glyph_gaps"] == [] and res["dashes"] == 0 and res["codename"] is False
    if res.get("png"):
        assert Path(res["png"]).exists()


def test_missing_glyph_and_dash_and_codename_fail(tmp_path):
    qa = _qa()
    src, out = _render(tmp_path, "dirty", "The token USA\u20ae is issued; Latent Trace reads it \u2014 daily.")
    res = qa.qa(src, out)
    assert not res["ok"]
    assert any("U+20AE" in g for g in res["glyph_gaps"]), res["glyph_gaps"]
    assert res["dashes"] >= 1


def test_dash_inside_the_owners_verbatim_block_is_not_counted(tmp_path):
    """the maintainer's supplied text goes in as written (the judge skill, 'Supplied text is verbatim'), and
    when a check cannot take it the tool changes, not the text: the render's dash count leaves out
    the dashes inside his verbatim block and still counts any outside it (a date range in the
    owner's cover text)."""
    qa = _qa()
    assert qa.verbatim_dashes("a – b\n<!-- verbatim -->\nApril 7–8\n<!-- /verbatim -->\nc — d\n") == 1
    held = ("<!-- verbatim -->\nHis text runs April 7–8, 2026.\n<!-- /verbatim -->\n\n"
            "A plain paragraph.")
    src, out = _render(tmp_path, "held", held)
    assert qa.qa(src, out)["dashes"] == 0
    src, out = _render(tmp_path, "loose", held + " Ours runs — loose.")
    assert qa.qa(src, out)["dashes"] == 1


def test_cli_exit_code_follows_the_ship_verdict(tmp_path):
    """The CLI's exit code is the ship verdict, not the render verdict: a clean build that nobody
    has read adversarially still exits nonzero, and says which of the two is missing."""
    _qa()
    src, out = _render(tmp_path, "cli", "A plain paragraph.")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "deliverable_qa.py"), str(src), str(out)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "RENDER QA - PASS" in r.stdout and "SHIPPABLE no" in r.stdout
    assert "FAIL adversarial pass" in r.stdout

    jd.write(src, src.read_text(encoding="utf-8"), reviewer="canary", verdicts={"publish": 1})
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "deliverable_qa.py"), str(src), str(out)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RENDER QA - PASS" in r.stdout and "SHIPPABLE yes" in r.stdout


def test_figure_and_exhibit_image_paths_are_not_dead_links(tmp_path):
    """A figure's image line and its Data: line carry relative paths by design; the QA's prose
    pass must not read them as dead links (the template's three
    relative paths failed the QA while every lint was clean)."""
    import shutil
    qa = _qa()
    shutil.copy(ROOT / "tests" / "fixtures" / "checkers_deliverable" / "fig1.png", tmp_path / "fig1.png")
    body = ("A paragraph with a figure.\n\n![FIGURE 1: Who paid?](fig1.png)\n"
            "*All payers, counting only declared amounts.*\nData: [table](fig1.csv)\n\n"
            "The figure counts declared amounts.\n")
    src = tmp_path / "figured.md"
    src.write_text("<!-- meta: label=BRIEFING; series=Test; number=1; published=2026-09-08; asof=2026-09-08; version=1.0 -->\n"
                   "# Sample\n\n" + body + "\n## Methodology\nFigure 1 counts declared amounts only.\n", encoding="utf-8")
    out = tmp_path / "figured.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    res = qa.qa(src, out)
    assert res["prose_fails"] == {} and res["ok"], res


def test_paper_ground_is_read_back_and_white_stays_white(tmp_path):
    """A `ground=paper` document paints the warm-paper token under every page; the QA reads the
    ground off the render so a legacy document is reported white."""
    qa = _qa()
    src, out = _render(tmp_path, "white", "A plain paragraph.")
    assert qa.qa(src, out)["ground"] == "white"
    src2 = tmp_path / "paper.md"
    src2.write_text("<!-- meta: label=BRIEFING; series=Test; number=1; published=2026-09-08; asof=2026-09-08; version=1.0; ground=paper -->\n"
                    "# Sample\n\nA plain paragraph.\n\n## Methodology\nx\n", encoding="utf-8")
    out2 = tmp_path / "paper.pdf"
    r = build_pdf(str(src2), str(out2))
    assert r.returncode == 0, r.stderr
    res = qa.qa(src2, out2)
    assert res["ground"] == "paper" and res["dark_ok"] is None and res["ok"], res


def test_a_near_empty_body_page_is_reported_and_the_cover_is_exempt():
    """the orphaned eyebrow page and the half pages one report's render
    carried unseen until the pages were mapped by hand."""
    qa = _qa()
    pages = ["LATENT TRACE", "x" * 3000, "BACK MATTER", "y" * 2900]
    assert qa.sparse_pages(pages) == [3]
    assert qa.sparse_pages(["cover"]) == []
    assert qa.sparse_pages(["cover", "z" * 699, "w" * 700]) == [2]
    # a short LAST page is the tail of a continued column, ordinary in print; an eyebrow alone is not
    assert qa.sparse_pages(["cover", "x" * 3000, "tail " * 90]) == []
    assert qa.sparse_pages(["cover", "x" * 3000, "BACK MATTER  ·  CAUTIONS, METHOD, SOURCES"]) == [3]


def test_a_killed_claim_in_the_cover_email_withholds_the_ship_verdict(tmp_path):
    """Row 25 at the gate: the cover note in the same folder is read for killed claims, because
    one cover email carried every claim the report's rounds had removed."""
    qa = _qa()
    src, out = _render(tmp_path, "reviewed", "A plain paragraph.")
    jd.write(src, src.read_text(encoding="utf-8"), reviewer="canary", verdicts={"publish": 1})
    assert qa.qa(src, out)["shippable"]
    jd.kill_path(src).write_text("appropriated onward\n", encoding="utf-8")
    # an earlier package's sent email in the same folder is not this deliverable's companion
    (tmp_path / "Email_partner_2026-09-05.md").write_text("Money once in a fund can be appropriated onward.\n", encoding="utf-8")
    assert qa.qa(src, out)["shippable"]
    (tmp_path / "Email_partner_2026-09-08.md").write_text("Money once in a fund can be appropriated onward.\n", encoding="utf-8")
    res = qa.qa(src, out)
    assert res["ok"] and not res["shippable"], res
    assert res["killed"] and "Email_partner_2026-09-08.md" in res["killed"][0]
    assert qa.main([str(src), str(out)]) == 1


def test_a_locked_form_contradicted_in_the_cover_email_withholds_the_ship_verdict(tmp_path):
    """Row 34 at the gate: the locked form stays in the document, and
    no variant of it rides out in the cover note."""
    qa = _qa()
    src, out = _render(tmp_path, "reviewed", "A plain paragraph naming Marisol Okafor.")
    jd.write(src, src.read_text(encoding="utf-8"), reviewer="canary", verdicts={"publish": 1})
    jd.lock_path(src).write_text("Marisol Okafor | Marisol Okafur\n", encoding="utf-8")
    assert qa.qa(src, out)["shippable"]
    (tmp_path / "Email_partner_2026-09-08.md").write_text("The briefing names Marisol Okafur.\n", encoding="utf-8")
    res = qa.qa(src, out)
    assert res["ok"] and not res["shippable"], res
    assert res["locked"] and "Email_partner_2026-09-08.md" in res["locked"][0]


def _render_paper(tmp_path, name, cautions, method_paras, body_paras=4, caution_reps=4):
    """A paper-register document whose back matter is the two side-by-side sections; `body_paras`
    sets how much of the page before them is used, `caution_reps` how tall a caution runs."""
    src = tmp_path / f"{name}.md"
    body = ["# LATENT TRACE", "", "## T: a title", "",
            "<!-- meta: label=REPORT; series=T; number=1; published=2026-09-16; asof=2026-09-16; "
            "version=1.0; ground=paper; tagline=Follow the record. -->", "",
            "Source labels: [Primary] means we reviewed the underlying record; the labels describe source "
            "type and do not vouch for the truth of the statement.", "",
            "## 01 What happened?", "", "### One line", "", "**Why it matters:** a sentence.", ""]
    body += ["Body paragraph %d, long enough to fill lines of a page and then some more words to wrap it. " % i * 3
             for i in range(1, body_paras + 1)]
    body += ["", "## What not to conclude", ""] + ["- Caution %d: %s" % (i, "a sentence that runs on for a while. " * caution_reps)
                                                   for i in range(1, cautions + 1)]
    body += ["", "## Methodology", ""]
    for i in range(1, method_paras + 1):
        body += ["Method paragraph %d. %s" % (i, "The records were read and the dates noted. " * 9), ""]
    src.write_text("\n".join(body) + "\n", encoding="utf-8")
    out = tmp_path / f"{name}.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr[-1500:]
    return src, out


# (cautions, methodology paragraphs, body paragraphs before the back matter, lines a caution runs):
# the row's taller column from a third of a frame to more than two, crossing the frame's height by a
# few lines, by half a page and by pages, with the row that fits a page alone but not under the
# mid-page eyebrow among them; and the page before it from nearly blank (a spill of one paragraph)
# through the start-here threshold to mostly used. Which branch of the rule a shape takes depends on
# the machine's font metrics; the invariants asserted hold on any
BACK_MATTER_SHAPES = [(3, 2, 4, 4), (10, 2, 4, 4), (13, 2, 4, 3), (6, 5, 4, 4), (3, 6, 4, 4), (14, 2, 4, 4),
                      (16, 2, 4, 4), (12, 9, 4, 4), (16, 2, 1, 4), (16, 2, 6, 4), (3, 2, 9, 4), (16, 2, 9, 4),
                      (16, 2, 13, 4), (16, 2, 14, 4)]


@pytest.mark.parametrize("cautions,paras,body_paras,reps", BACK_MATTER_SHAPES)
def test_the_back_matter_eyebrow_is_never_alone_on_a_page(tmp_path, cautions, paras, body_paras, reps):
    """the renderer half. An eyebrow must not stand alone on a page
    because the row after it needs a whole frame, nor at the foot of a page over an inch and a
    half of white. In every shape: no short page, no widowed heading, no near-empty last
    page, the eyebrow on the page that opens the columns, and a continuation that is not a sliver."""
    qa = _qa()
    src, out = _render_paper(tmp_path, f"bm_{cautions}_{paras}_{body_paras}_{reps}", cautions, paras,
                             body_paras, reps)
    res = qa.qa(src, out)
    assert res["ok"], (res["lint_fails"], res["prose_fails"], res["short_pages"], res["widowed_headings"])
    assert res["short_pages"] == [] and res["widowed_headings"] == [], (res["page_fill"], res["pages"])
    assert res["sparse_pages"] == [], (res["sparse_pages"], res["pages"])
    from pypdf import PdfReader
    texts = [pg.extract_text() or "" for pg in PdfReader(str(out)).pages]
    eyebrow = [i for i, t in enumerate(texts, 1) if "BACK MATTER" in t]
    assert len(eyebrow) == 1 and "WHAT NOT TO CONCLUDE" in texts[eyebrow[0] - 1], (eyebrow, res["page_fill"])
    if res["pages"] > eyebrow[0]:
        assert res["page_fill"][-1] >= 0.15, res["page_fill"]      # the continuation carries a real block


def test_a_short_page_and_a_widowed_heading_are_named(tmp_path):
    """fail class. A body page whose content stops in the
    top quarter of the frame, and a page whose last line of body text is a heading, are the accidents
    the render QA refuses. The cover is exempt from both; the last page from the fill rule (its
    length is the document's); a rail over an image is not a widow, the image is its content."""
    qa = _qa()
    assert qa.short_pages([0.9, 0.2, 0.9, 0.1]) == [2]
    assert qa.short_pages([0.1]) == [] and qa.short_pages([0.9, 0.9]) == [] and qa.short_pages([0.1, 0.1]) == []
    chakra, serif = "AAAAAA+ChakraPetch-Bold", "AAAAAA+DejaVuSerif"
    cover = ([(120.0, "FOLLOW THE RECORD.", chakra, 9.0)], [])
    widowed = ([(700.0, "Body text.", serif, 9.3), (150.0, "BACK MATTER  \u00b7  CAUTIONS, METHOD, SOURCES", chakra, 7.4)], [])
    fine = ([(700.0, "01 WHAT HAPPENED?", chakra, 11.5), (150.0, "Body text.", serif, 9.3)], [])
    rail_over_image = ([(400.0, "EXHIBIT 1  \u00b7  THE DEED", chakra, 7.2)], [(120.0, 380.0)])
    two_runs = ([(700.0, "Body.", serif, 9.3), (150.0, "02", chakra, 11.5), (150.0, "WHO PAYS?", chakra, 11.5)], [])
    empty = ([], [])
    assert qa.widowed_headings([cover, widowed, fine, rail_over_image, two_runs, empty]) == [2, 5]


def test_the_page_geometry_is_read_from_the_render(tmp_path):
    """`page_lines` reads the renderer's own output: a heading set in the display face at the foot of
    a page is found there, a page whose text stops near the top measures short, and the running
    header and footer fall outside the frame."""
    qa = _qa()
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    pdfmetrics.registerFont(TTFont("QA-Chakra", str(ROOT / "tools" / "dossier_build" / "fonts" / "ChakraPetch-Bold.ttf")))
    out = tmp_path / "geometry.pdf"
    c = canvas.Canvas(str(out), pagesize=letter)
    for n, (y_text, y_head) in enumerate(((650, None), (650, 120), (700, None)), 1):
        c.setFont("QA-Chakra", 7.4)
        c.drawString(64.8, 756, "LATENT TRACE"); c.drawString(64.8, 39.6, "PAGE %d" % n)
        c.setFont("Helvetica", 9.3); c.drawString(70.8, y_text, "Body text on page %d." % n)
        if y_head:
            c.setFont("QA-Chakra", 7.4); c.drawString(70.8, y_head, "BACK MATTER  \u00b7  CAUTIONS, METHOD, SOURCES")
        c.showPage()
    c.save()
    from pypdf import PdfReader
    rd = PdfReader(str(out))
    pages = [qa.body_lines(pg)[:2] for pg in rd.pages]
    assert [len(runs) for runs, _ in pages] == [1, 2, 1], pages          # header and footer dropped
    assert qa.widowed_headings(pages) == [2]
    fills = [qa.page_fill(pg) for pg in rd.pages]
    assert fills[2] < qa.SHORT_PAGE_FILL < fills[1], fills
    assert qa.short_pages([1.0, fills[2], fills[1], 1.0]) == [2]


def test_a_short_page_or_a_widowed_heading_withholds_the_render_verdict(tmp_path, monkeypatch):
    """The two checks ride `ok`, the render's own verdict, and so `shippable` with it."""
    qa = _qa()
    src, out = _render(tmp_path, "wired", "A plain paragraph.")
    assert qa.qa(src, out)["ok"]
    monkeypatch.setattr(qa, "short_pages", lambda fills, threshold=qa.SHORT_PAGE_FILL: [2])
    assert qa.qa(src, out)["ok"] is False
    monkeypatch.setattr(qa, "short_pages", lambda fills, threshold=qa.SHORT_PAGE_FILL: [])
    monkeypatch.setattr(qa, "widowed_headings", lambda pages: [2])
    assert qa.qa(src, out)["ok"] is False


# ---------- the reader's pass on the render (2026-09-17) ----------

def test_small_text_orphans_and_the_page_budget_are_read_from_the_render():
    """Labels and furniture under 7.4pt are hard to read, a cover dek must not end on one word
    alone, and a briefing keeps to its page budget.
    The pure functions: `small_text` over runs, `orphan_blocks` over text blocks, `page_budget`
    over the meta line."""
    qa = _qa()
    serif = "AAAAAA+DejaVuSerif"
    runs = [[(700.0, "Body text at size.", serif, 10.0), (60.0, "LATENT TRACE", "Chakra", 6.8)],
            [(700.0, "More body.", serif, 10.0)]]
    assert qa.small_text(runs) == [(1, 6.8, "LATENT TRACE")]
    assert qa.small_text(runs, floor=6.0) == []
    frame = 468.0
    blocks = [(1, 460.0, 12.2, ["A dek that runs to the end of the line and", "afterward."]),     # the orphan
              (1, 140.0, 9.0, ["An adds cell whose last", "line"]),                                # narrow: a cell
              (2, 460.0, 8.5, ["A table cell of two lines", "Dubai"]),                             # small: a cell
              (2, 460.0, 9.0, ["A ledger row pymupdf merged", "bundle's"]),                      # a ledger cell
              (2, 300.0, 9.4, ["A side column paragraph that", "ends short."]),                    # side: read, fine
              (2, 460.0, 10.0, ["A paragraph whose last line", "carries two words."]),
              (3, 460.0, 10.0, ["One line only."])]
    assert qa.orphan_blocks(blocks, frame) == [(1, "afterward.")]
    assert qa.page_budget({"pages": "9-11"}, 11) == (9, 11, True)
    assert qa.page_budget({"pages": "9-11"}, 12) == (9, 11, False)
    assert qa.page_budget({"pages": "4"}, 4) == (4, 4, True)
    assert qa.page_budget({}, 12) == (None, None, None)


def test_the_render_verdict_reads_small_text_orphans_and_the_budget(tmp_path):
    """Wired into `ok`: a clean render reports no small text, no orphan (when pymupdf is present)
    and a budget it meets; a budget it misses withholds the verdict."""
    qa = _qa()
    src, out = _render(tmp_path, "budget", "A paragraph of body text long enough to wrap once on the page.\n")
    res = qa.qa(src, out)
    assert res["small_text"] == [], res["small_text"]
    assert res["orphan_lines"] == [], res["orphan_lines"]
    assert res["page_budget_ok"] is None and res["ok"], res
    text = src.read_text(encoding="utf-8").replace("version=1.0 -->", "version=1.0; pages=3-4 -->")
    src.write_text(text, encoding="utf-8")
    res2 = qa.qa(src, out)
    assert res2["page_budget_ok"] is False and not res2["ok"], (res2["pages"], res2["page_budget"])



def test_a_footer_that_overprints_the_page_number_is_caught():
    """The white ground sets the footer from the left gutter and the page number right-aligned, so a
    footer wider than the measure runs under the number and the two strings pile up.
    The renderer drops trailing footer fields to clear it; this is the gate for a colliding render
    arriving by any other path."""
    qa = _qa()
    fitted = [(64.8, 353.5, "THE NORTHMARCH COURIER  ·  DISCUSSION DRAFT"), (525.0, 547.2, "PAGE 1")]
    overrun = [(64.8, 549.1, "THE NORTHMARCH COURIER  ·  DISCUSSION DRAFT  ·  v3.1"), (525.0, 547.2, "PAGE 1")]
    touching = [(64.8, 525.5, "A footer that just grazes the number"), (525.0, 547.2, "PAGE 1")]
    assert qa.band_collisions(fitted) == []
    assert qa.band_collisions(overrun) == [("THE NORTHMARCH COURIER  ·  DISCUSSION DR", "PAGE 1")]
    assert qa.band_collisions(touching) == []          # within a point is kerning, not a collision
    assert qa.band_collisions([]) == []


def test_the_render_verdict_reads_the_footer_band(tmp_path):
    """Wired into `ok`: a render whose footer clears the page number reports no collision. The footer check reads
    the render with PyMuPDF and reports NOT RUN without it, so the test skips where PyMuPDF is absent, as it is
    on any machine that holds only the toolkit's own requirements."""
    qa = _qa()
    if qa.pymupdf_absent():
        pytest.skip("PyMuPDF absent: the footer check needs it, and the toolkit leaves it out because PyMuPDF is "
                    "AGPL-3.0 and the toolkit is Apache-2.0 (requirements-render.txt, tests/test_no_agpl.py)")
    src, out = _render(tmp_path, "footer", "A paragraph of body text long enough to wrap once on the page.\n")
    res = qa.qa(src, out)
    assert res["footer_check"] is True
    assert res["footer_collisions"] == [], res["footer_collisions"]
    assert res["ok"], res


def test_broken_words_names_the_fragments_a_narrow_column_leaves():
    qa = _qa()
    md = "Reviewed, correspondence; the announcement was June 2."
    assert qa.broken_words(md, "Reviewed, corr\nespondence; the announceme\nnt was June 2. CAUTIONS") == \
        ["announceme", "corr", "espondence"]
    assert qa.broken_words(md, "Reviewed, correspondence; the announcement was June 2.") == []


def test_an_unbound_transcript_quote_withholds_the_ship_verdict_from_the_gate_date(tmp_path):
    """A standard document published on or after the gate
    date that quotes a transcript ships only with its quotes bound and verified; binding them clears
    it, and a source edited under the binding takes the verdict away again."""
    from wt.checkers import quotes as qt
    qa = _qa()
    tx = tmp_path / "board-transcript.md"
    tx.write_text("[00:01:00] The chair said the board will meet on the first Tuesday of every month.\n",
                  encoding="utf-8")
    src = tmp_path / "bound.md"
    src.write_text("<!-- meta: label=BRIEFING; series=Test; number=1; published=2026-10-03; asof=2026-10-03; version=1.0 -->\n"
                   "# Sample\n\nSource labels: [Primary] means the record itself; [Secondary] means an identified "
                   "account of it.\n\nThe chair said the board \"will meet on the first Tuesday of every month\" "
                   "[Secondary, the October 1 transcript].\n\n## Methodology\nx\n", encoding="utf-8")
    out = tmp_path / "bound.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    jd.write(src, src.read_text(encoding="utf-8"), reviewer="canary", verdicts={"publish": 1})
    res = qa.qa(src, out)
    assert res["ok"] and res["shippable"] is False and res["quotes"] == ["quotes_unbound"], res["quotes_detail"]

    qt.write(src, qt.bind(src, [tx]))
    res = qa.qa(src, out)
    assert res["shippable"] and res["quotes"] is None

    tx.write_text("[00:01:00] The chair said the board will meet on the second Tuesday of every month.\n",
                  encoding="utf-8")
    res = qa.qa(src, out)
    assert res["shippable"] is False and res["quotes"] == ["quotes_unverified"], res["quotes_detail"]
    assert qa.main([str(src), str(out)]) == 1
