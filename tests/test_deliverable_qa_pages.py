"""Canaries for the page-number check in tools/deliverable_qa.py (a published report's teardown,
2026-09-11, rec P): a rendered document's footer numbers read 1..N, once each, in order. Pure
function over page texts; no render, no fonts, no canon, no network."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _mod():
    spec = importlib.util.spec_from_file_location("deliverable_qa", ROOT / "tools" / "deliverable_qa.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pages(nums):
    return ["Body text.\nLATENT TRACE  ·  MEMO  ·  2026-09-11 PAGE %s" % n if n is not None else "Body only."
            for n in nums]


def test_in_order_passes():
    ok, found = _mod().page_numbers_ok(_pages([1, 2, 3]))
    assert ok and found == [1, 2, 3]


def test_the_leniency_lobby_pattern_fails():
    # printed 10, 12, 12, 14, 14, 15: two numbers doubled, two missing
    ok, found = _mod().page_numbers_ok(_pages([10, 12, 12, 14, 14, 15]))
    assert not ok and found == [10, 12, 12, 14, 14, 15]


def test_a_page_without_a_footer_fails():
    ok, found = _mod().page_numbers_ok(_pages([1, None, 3]))
    assert not ok and found == [1, None, 3]


def test_out_of_order_and_skipped_fail():
    assert not _mod().page_numbers_ok(_pages([1, 3, 2]))[0]
    assert not _mod().page_numbers_ok(_pages([1, 2, 4]))[0]


def test_last_page_marker_wins_over_body_mentions():
    # a body sentence that says "PAGE 7" must not override the footer's own number
    texts = ["See PAGE 7 of the annex.\nFOOTER PAGE 1", "FOOTER PAGE 2"]
    ok, found = _mod().page_numbers_ok(texts)
    assert ok and found == [1, 2]


def test_empty_document_fails():
    assert _mod().page_numbers_ok([]) == (False, [])


def test_bare_page_numbers_read_from_the_last_such_line():
    # the paper furniture (the maintainer's mockup): the bare number is the page's last line; body numerals before it do not count
    texts = ["LATENT TRACE\n41\n9\nFOLLOW THE RECORD.\n01", "WHAT MATTERS\n01\n02\n03\nLATENT TRACE · RIVERBEND\n02", "Body.\n03"]
    assert _mod().page_numbers_ok(texts) == (True, [1, 2, 3])
    # a legacy footer wins over a bare number that follows it
    assert _mod().page_numbers_ok(["Body PAGE 1\n07", "PAGE 2\n11"]) == (True, [1, 2])


def test_bare_page_numbers_past_ninety_nine_are_read():
    # the first annex past 99 pages; the paper furniture prints page 100 on as
    # three digits ('%02d'), and a two-digit pattern read pages 100 to 104 as unnumbered
    texts = ["Body.\n%02d" % n for n in range(1, 105)]
    assert _mod().page_numbers_ok(texts) == (True, list(range(1, 105)))


# ---------- the contents page is verified against the render ----------
# A published report's contents page was right and its footer numbers were wrong; ours are both
# generated from the render, and this check reads the rendered contents page back and looks for
# each entry's heading on the page it names.

def _contents_pages():
    return ["LATENT TRACE\nThe cover.\nFOOTER PAGE 1",
            "CONTENTS\n03  WHAT IS THE RECORD?  \u00b7  p. 3\n04  WHO ARE THE ACTORS?  \u00b7  p. 4\nMETHODOLOGY  \u00b7  p. 5\nFOOTER PAGE 2",
            "03   WHAT IS THE RECORD?\nBody of three.\nFOOTER PAGE 3",
            "04   WHO ARE THE ACTORS?\nBody of four.\nFOOTER PAGE 4",
            "METHODOLOGY\nBody of five.\nFOOTER PAGE 5"]


def test_contents_entries_found_on_their_pages():
    ok, entries, misses = _mod().contents_ok(_contents_pages())
    assert ok is True and misses == []
    assert [(t, p) for t, p in entries] == [("03 WHAT IS THE RECORD?", 3), ("04 WHO ARE THE ACTORS?", 4), ("METHODOLOGY", 5)]


def test_contents_entry_on_the_wrong_page_fails_and_names_it():
    pages = _contents_pages()
    pages[2], pages[3] = pages[3], pages[2]     # chapters swapped; the contents page unchanged
    ok, entries, misses = _mod().contents_ok(pages)
    assert ok is False and len(misses) == 2 and any("03" in m for m in misses)


def test_contents_entry_wrapped_over_two_lines_is_joined():
    pages = _contents_pages()
    pages[1] = "CONTENTS\n03  WHAT IS THE RECORD, AND WHAT\nARE THE RULES?  \u00b7  p. 3\nFOOTER PAGE 2"
    pages[2] = "03   WHAT IS THE RECORD, AND WHAT ARE THE RULES?\nBody.\nFOOTER PAGE 3"
    ok, entries, misses = _mod().contents_ok(pages)
    assert ok is True and entries == [("03 WHAT IS THE RECORD, AND WHAT ARE THE RULES?", 3)], (entries, misses)


def test_contents_entry_with_the_page_set_to_the_right_is_read():
    # the paper contents: number, serif title and 'p. N' as three cells on one line, no middle dot
    pages = ["Cover.\n01", "CONTENTS\n01 What did the parish sign, and with whom? p. 3\nLandmines p. 4\nRIVERBEND · BRIEFING · 02\n02",
             "01   WHAT DID THE PARISH SIGN, AND WITH WHOM?\nBody.\n03", "LANDMINES\nBody.\n04"]
    ok, entries, misses = _mod().contents_ok(pages)
    assert ok is True and misses == [], (entries, misses)
    assert entries == [("01 WHAT DID THE PARISH SIGN, AND WITH WHOM?", 3), ("LANDMINES", 4)]


def test_contents_lettered_annex_entry_is_read_back_as_its_annex_heading():
    # meta toc_letters=annex: the contents sets 'A  Title', the page carries 'ANNEX A: TITLE'
    pages = ["Cover.\nCONTENTS\nA Other places to start p. 2\nB The problem p. 3\n01",
             "ANNEX A: OTHER PLACES TO START\nBody.\n02", "ANNEX C: REFERENCE\nBody.\n03"]
    ok, entries, misses = _mod().contents_ok(pages)
    assert entries == [("A OTHER PLACES TO START", 2), ("B THE PROBLEM", 3)]
    assert ok is False and misses == ["'B THE PROBLEM' not found on page 3"], misses


def test_no_contents_page_is_not_applicable():
    assert _mod().contents_ok(["A memo with no contents page.\nFOOTER PAGE 1"]) == (None, [], [])


def test_contents_page_with_no_parseable_entries_fails():
    ok, entries, misses = _mod().contents_ok(["CONTENTS\nnothing here\nno page marker 4\nFOOTER PAGE 1"])
    assert ok is False and entries == []


# ---------- the dark fraction of a page, read from the PDF's own drawing operators ----------
# A dark field is a filled rectangle in the content stream (reportlab writes `rg`, then `re` and `f*`,
# under `q` / `cm` / `Q` translation, a negative height allowed); the check unions the dark
# rectangles on a coarse grid and reports the covered fraction, so the register's budget is read
# off the render and never off a plan.

W, H = 612.0, 792.0


def _ops(*items):
    return [(list(map(float, operands)), op.encode()) for operands, op in items]


def test_a_black_half_page_reads_as_half():
    ops = _ops(([0, 0, 0], "rg"), ([], "n"), ([0, 0, 612, 396], "re"), ([], "f*"))
    f = _mod().dark_fraction(ops, W, H)
    assert 0.49 <= f <= 0.51, f


def test_a_light_rectangle_is_not_a_dark_field():
    ops = _ops(([0.968627, 0.960784, 0.937255], "rg"), ([0, 0, 612, 792], "re"), ([], "f*"))
    assert _mod().dark_fraction(ops, W, H) == 0.0


def test_overlapping_dark_rectangles_are_not_double_counted():
    ops = _ops(([0, 0, 0], "rg"), ([0, 0, 612, 396], "re"), ([], "f*"), ([0, 0, 612, 396], "re"), ([], "f"))
    f = _mod().dark_fraction(ops, W, H)
    assert 0.49 <= f <= 0.51, f


def test_a_translated_rectangle_and_a_negative_height_land_where_the_page_shows_them():
    ops = _ops(([], "q"), ([1, 0, 0, 1, 100, 500], "cm"), ([0.109804, 0.109804, 0.133333], "rg"),
               ([0, 0, 100, 100], "re"), ([], "f*"), ([], "Q"),
               ([0, 0, 0], "rg"), ([0, 118, 300, -18], "re"), ([], "f*"))
    f = _mod().dark_fraction(ops, W, H)
    expected = (100 * 100 + 300 * 18) / (W * H)
    assert abs(f - expected) < 0.004, (f, expected)


def test_gray_and_cmyk_black_count_and_a_stroked_path_does_not():
    m = _mod()
    assert m.dark_fraction(_ops(([0], "g"), ([0, 0, 612, 792], "re"), ([], "f")), W, H) > 0.99
    assert m.dark_fraction(_ops(([0, 0, 0, 1], "k"), ([0, 0, 612, 792], "re"), ([], "f")), W, H) > 0.99
    assert m.dark_fraction(_ops(([0, 0, 0], "rg"), ([0, 0, 612, 792], "re"), ([], "S")), W, H) == 0.0
    assert m.dark_fraction(_ops(([0, 0, 0], "rg"), ([0, 0, 612, 792], "re"), ([], "n")), W, H) == 0.0


def test_dark_pages_budget_and_poster_refusal():
    m = _mod()
    assert m.dark_pages_ok([0.6, 0.1, 0.0, 0.0, 0.0, 0.0]) == (True, 2)      # a six-page report: two fields
    assert m.dark_pages_ok([0.6, 0.1, 0.1, 0.0, 0.0, 0.0]) == (False, 3)     # a third field is over the budget
    assert m.dark_pages_ok([0.8, 0.0, 0.0, 0.0, 0.0, 0.0]) == (False, 1)     # a poster page
    assert m.dark_pages_ok([0.0] * 6) == (None, 0)                            # no field: not applicable
    assert m.dark_pages_ok([0.6] + [0.0] * 11 + [0.2, 0.2]) == (True, 3)      # fourteen pages: three fields
    assert m.dark_pages_ok([0.6, 0.2, 0.2, 0.2] + [0.0] * 10) == (False, 4)


def test_dark_page_cap_is_two_for_any_document_and_three_from_ten_pages():
    m = _mod()
    assert [m.dark_page_cap(n) for n in (1, 4, 5, 6, 9, 10, 12, 13, 25)] == [2, 2, 2, 2, 2, 3, 3, 3, 3]
