"""Canaries for wt.checkers.deliverable, the build-time structure lints for a Latent
Trace evidence document.

Fixture-driven, no live data (no canon, no network): a clean briefing passes every
lint, a legacy memo with none of the new constructs is untouched, and a dirty pair
trips every rule by name. The renderer smoke test skips where reportlab or the
print fonts are absent (the suite manifest excludes reportlab on purpose).
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from wt import print_fonts as pf
from wt.checkers import deliverable as dl
from tests.lt_render import build_pdf

FIX = Path(__file__).parent / "fixtures" / "checkers_deliverable"
ROOT = Path(__file__).resolve().parents[1]


def _read(name):
    with open(FIX / name, encoding="utf-8", newline="") as f:
        return f.read()


def _kinds(results):
    return {k for r in results for k, _ in r.violations}


# ---------- the clean and legacy shapes ----------

def test_clean_briefing_has_no_fails_and_no_warns():
    results = dl.lint(_read("clean.md"), base_dir=FIX)
    assert _kinds(results) == set(), dl.report(_read("clean.md"), base_dir=FIX)
    assert dl.ok(_read("clean.md"), base_dir=FIX)


def test_legacy_memo_without_new_constructs_is_untouched():
    # A memo shaped like an early memo (no meta, no tiles, no figures)
    # owes nothing to the new lints: no stamps, no methods section, nothing.
    assert _kinds(dl.lint(_read("legacy.md"))) == set()


# ---------- tiles ----------

def test_dirty_tiles_trip_shape_scope_and_body_presence():
    kinds = _kinds(dl.lint(_read("dirty.md")))
    assert "tile_shape" in kinds            # a two-row tile table (no scope row)
    assert "tile_scope_empty" in kinds      # the empty middle scope cell
    assert "tile_value_not_in_body" in kinds  # 12 never substantiated; the two-row band trips tile_shape


def test_tile_value_substantiated_by_the_meta_asof_date():
    # "3 September 2026" on a tile matches meta asof=2026-09-03 even though the body
    # never spells the date out; the stamp is rendered from meta, not typed.
    text = _read("clean.md")
    doc = dl.parse(text)
    assert any(t.value == "3 September 2026" for row in doc.tiles for t in row)
    assert "tile_value_not_in_body" not in _kinds(dl.lint(text))


def test_tile_value_match_is_token_bounded():
    text = ("<!-- meta: published=2026-09-04; asof=2026-09-03 -->\n<!-- tiles -->\n"
            "| 37 |\n| entities |\n| all filings |\n\nThe year 2037 is not a count of 37.\n"
            "## Methodology\nNone.\n")
    kinds = _kinds(dl.lint(text))
    assert "tile_value_not_in_body" not in kinds     # "37" stands alone in the body
    text2 = text.replace("is not a count of 37.", "is not a count.")
    assert "tile_value_not_in_body" in _kinds(dl.lint(text2))   # only 2037 remains


# ---------- figures ----------

def test_dirty_figures_trip_number_subtitle_numbering_and_file():
    kinds = _kinds(dl.lint(_read("dirty.md"), base_dir=FIX))
    assert "figure_no_number" in kinds      # ![Concession volume ...](fig1.png)
    assert "figure_no_subtitle" in kinds    # FIGURE 4 has a Data: line, no subtitle
    assert "figure_numbering" in kinds      # 3, 4 with no 1 or 2
    assert "figure_file_missing" in kinds   # missing.png


def test_figure_file_check_only_runs_with_a_base_dir():
    assert "figure_file_missing" not in _kinds(dl.lint(_read("dirty.md")))


def test_figure_scope_words_and_data_links_are_warn_class():
    text = _read("dirty.md")
    kinds = _kinds(dl.lint(text))
    assert "figure_subtitle_no_scope" in kinds   # "Total paid by port." names no population word
    assert "figure_no_data_link" in kinds        # FIGURE 3 has no Data: line
    assert {"figure_subtitle_no_scope", "figure_no_data_link"} <= set(dl.WARN_LINT_KINDS)


# ---------- methods note names each figure ----------

def test_dirty_methods_note_misses_figure_4():
    kinds = _kinds(dl.lint(_read("dirty.md")))
    assert "figure_not_in_methods" in kinds


def test_methods_section_required_when_figures_exist():
    text = ("<!-- meta: published=2026-09-04; asof=2026-09-03 -->\n\n"
            "![FIGURE 1: Who pays?](fig1.png)\n*All payers, 2025 only.*\nData: [t](t.csv)\n")
    assert "methods_section_missing" in _kinds(dl.lint(text))


@pytest.mark.parametrize("phrase,expected", [
    ("Figure 3", {3}),
    ("Figures 1, 2 and 3", {1, 2, 3}),
    ("Figures 1 to 3", {1, 2, 3}),
    ("Figures 6-8", {6, 7, 8}),
    ("Figures 1 through 4 and 10", {1, 2, 3, 4, 10}),
    ("figures 2 and 5 exclude it", {2, 5}),
])
def test_figure_references_parse_lists_and_ranges(phrase, expected):
    assert dl.figures_named_in(phrase) == expected


# ---------- stamps ----------

def test_dirty_meta_trips_asof_after_published_and_briefing_without_number():
    kinds = _kinds(dl.lint(_read("dirty.md")))
    assert "meta_asof_after_published" in kinds
    assert "meta_briefing_no_number" in kinds


def test_tiles_without_a_meta_line_require_one():
    assert "meta_missing" in _kinds(dl.lint(_read("dirty_nometa.md")))


def test_meta_date_format_is_iso():
    text = "<!-- meta: published=4 Sep 2026; asof=2026-09-03 -->\n<!-- tiles -->\n| 1 |\n| a |\n| b |\n\n1 thing.\n## Methodology\nx\n"
    assert "meta_date_format" in _kinds(dl.lint(text))


def test_parse_meta_keeps_values_with_spaces():
    m = dl.parse(_read("clean.md")).meta
    assert m["series"] == "Example County port" and m["number"] == "1" and m["label"] == "BRIEFING"


# ---------- projections and chapters (warn class) ----------

def test_projection_without_a_condition_warns_and_with_one_does_not():
    bare = "Ridership could reach 9,000 a day by June.\n"
    assert "projection_without_condition" in _kinds(dl.lint(bare))
    conditioned = "Ridership could reach 9,000 a day by June if the two new routes open on time.\n"
    assert "projection_without_condition" not in _kinds(dl.lint(conditioned))


def test_numbered_chapter_without_a_claim_heading_warns():
    kinds = _kinds(dl.lint(_read("dirty.md")))
    assert "chapter_no_claim_heading" in kinds
    assert "chapter_no_claim_heading" not in _kinds(dl.lint(_read("clean.md")))


def test_ok_ignores_warn_class_lints():
    text = "Ridership could reach 9,000 a day by June.\n"   # a warn only
    assert dl.ok(text) is True
    assert not dl.ok(_read("dirty.md"))


def test_report_shape():
    rep = dl.report(_read("clean.md"), base_dir=FIX)
    assert rep.startswith("DELIVERABLE LINTS - PASS")
    rep2 = dl.report(_read("dirty.md"))
    assert rep2.startswith("DELIVERABLE LINTS - FAIL") and "[WARN]" in rep2 and "[FAIL]" in rep2


# ---------- the renderer refuses an unshippable document ----------

# the renderer's own lookup: the Linux path, then the Windows font folder
_MISSING_FONTS = pf.missing()
_PRINT_FONTS = pytest.mark.skipif(bool(_MISSING_FONTS),
                                  reason="print fonts absent: %s" % ", ".join(_MISSING_FONTS))


@_PRINT_FONTS
def test_renderer_builds_clean_and_refuses_dirty(tmp_path):
    pytest.importorskip("reportlab")
    script = ROOT / "tools" / "lt_doc_pdf.py"
    out = tmp_path / "clean.pdf"
    r = subprocess.run([sys.executable, str(script), str(FIX / "clean.md"), str(out)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert out.exists() and out.stat().st_size > 1000
    r2 = subprocess.run([sys.executable, str(script), str(FIX / "dirty.md"), str(tmp_path / "dirty.pdf")],
                        capture_output=True, text=True, timeout=120)
    assert r2.returncode == 2 and "DELIVERABLE LINTS - FAIL" in r2.stderr
    assert not (tmp_path / "dirty.pdf").exists()


# ---------- partner register and source rows (warn class) ----------

def test_process_narration_and_promises_warn_and_never_block():
    text = ("The receipts for each stop are listed here, and every id resolves to a record.\n"
            "We will pull the fleet file on request and send you a copy.\n")
    kinds = _kinds(dl.lint(text))
    assert {"process_narration", "promise_phrase"} <= kinds
    assert dl.ok(text)                                   # warn class never blocks a build
    assert {"process_narration", "unagreed_promises", "source_row_links"} <= dl.WARN_LINTS
    assert {"process_narration", "promise_phrase", "source_row_unlinked"} <= set(dl.WARN_LINT_KINDS)


def test_plain_register_and_a_recommendation_are_clean():
    text = ("This annex lists the records behind each stop and where each stands.\n"
            "Recommended: search the roll for the carrier and save the entry page.\n")
    assert not ({"process_narration", "promise_phrase"} & _kinds(dl.lint(text)))


def test_source_row_without_a_link_warns_and_a_linked_one_does_not():
    table = ("| ID | Record or source | Date | Status | Notes |\n|---|---|---|---|---|\n"
             "| S01 | Minutes, [notice](https://example.org/1) | March 2, 2027 | Reviewed, official record | file 01 |\n"
             "| S02 | A listing with no link | undated | Not reviewed, lead only | lead |\n")
    hits = [s for k, s in dl.source_row_links(dl.parse(table)) if k == "source_row_unlinked"]
    assert len(hits) == 1 and hits[0].startswith("body L") and "S02" in hits[0]
    other = "| Record | Custodian |\n|---|---|\n| The deed | The clerk |\n"   # not a source table
    assert dl.source_row_links(dl.parse(other)) == []
    assert dl.ok(table)


@_PRINT_FONTS
def test_renderer_keeps_numbered_items_as_separate_paragraphs(tmp_path):
    """A '1. ' line starts its own paragraph: the
    action list must not run together into one block when the items sit on consecutive lines."""
    pytest.importorskip("reportlab")
    pypdf = pytest.importorskip("pypdf")
    src = tmp_path / "numbered.md"
    src.write_text("# Sample\n\nAn opening paragraph.\n\n1. Alpha item, the first action.\n"
                   "2. Beta item, the second action.\n3. Gamma item, the third action.\n", encoding="utf-8")
    out = tmp_path / "numbered.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    text = "\n".join(page.extract_text() or "" for page in pypdf.PdfReader(str(out)).pages)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    assert not any("Alpha" in ln and "Beta" in ln for ln in lines), lines
    assert not any("Beta" in ln and "Gamma" in ln for ln in lines), lines
    assert any(ln.strip().startswith("2.") and "Beta" in ln for ln in lines), lines


# ---------- tile text lengths and the hero render (cover-band redesign) ----------

def test_long_tile_label_or_scope_warns_without_blocking():
    """A tile label over five words or a scope line over twenty-four words is the cover-band
    failure: the descriptor outgrows the numeral. Warn class."""
    head = "<!-- meta: published=2026-09-08; asof=2026-09-08 -->\n<!-- tiles -->\n| 7 |\n"
    tail = "\n\n7 things.\n## Methodology\nx\n"
    long_label = "a label that runs on to eight words"
    long_scope = " ".join(["word"] * 25)
    text = head + f"| {long_label} |\n| {long_scope} |" + tail
    kinds = _kinds(dl.lint(text))
    assert "tile_label_long" in kinds and "tile_scope_long" in kinds
    assert dl.ok(text)                                   # warn class: never blocks the build
    assert {"tile_label_long", "tile_scope_long"} <= set(dl.WARN_LINT_KINDS)
    assert "tile_text_length" in dl.WARN_LINTS
    fits = head + "| five words is the cap |\n| " + " ".join(["word"] * 24) + " |" + tail
    assert not {"tile_label_long", "tile_scope_long"} & _kinds(dl.lint(fits))


def test_renderer_leaves_no_one_word_last_line_in_the_dek_or_the_adds_strip(tmp_path):
    """A paragraph whose last line is a single word reads as a typesetting accident, and the
    cover is the page a desk reads first. The renderer already glues the last two words of a
    body paragraph with a non-breaking space; the dek and the adds strip's label and text
    lines get the same glue. The adds label 'Four depots, none beside Larchmont' must not render with
    'Larchmont' alone on its last line; the dek assertion guards the same helper on the dek path."""
    pytest.importorskip("reportlab")
    pypdf = pytest.importorskip("pypdf")
    src = tmp_path / "dek.md"
    # a dek whose length puts one short word alone on its last line at the dek measure
    dek = ("A first sentence long enough to fill the cover measure and wrap, and then a second "
           "sentence that carries the reader to the end of the line and leaves one word over "
           "before the full stop, and it ends here, with the word left over being afterward.")
    src.write_text(
        "# LATENT TRACE\n\n## A title: with a subhead\n\n**Prepared for a desk**\n\n"
        f"*{dek}*\n\n"
        "<!-- meta: label=BRIEFING; series=Test; number=1; published=2026-09-17; asof=2026-09-17; "
        "version=1.0; ground=paper; cover=dark; tagline=Follow the record. -->\n\n"
        "<!-- band: dark -->\n<!-- adds: From the record -->\n"
        "| One | Two | Three |\n"
        "| Four depots, none beside Larchmont | A short label | Another short label |\n"
        "| A line of text under the first label that wraps in its cell. | A line under the second. | A line under the third. |\n"
        "<!-- /band -->\n\n## What matters\n\n1. **A finding.** Established by a record [Primary]. Chapter 01.\n\n"
        "> A bottom line.\n\n## 01 A question?\n\n### A claim\n\nBody text.\n\n## Methodology\nx\n\n"
        "Source labels: [Primary] tags a record opened for this page; [Secondary] tags an account of one.\n",
        encoding="utf-8")
    out = tmp_path / "dek.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    lines = []

    def visit(text, cm, tm, font_dict, font_size):
        if text.strip():
            lines.append((text.strip(), round(float(font_size), 1)))

    pypdf.PdfReader(str(out)).pages[0].extract_text(visitor_text=visit)
    dek_lines = [t for t, s in lines if s == max(s for t, s in lines if "afterward" in t or "wrap" in t)]
    last = [t for t in dek_lines if "afterward" in t][-1]
    assert len(last.split()) >= 2, (last, dek_lines)
    label_lines = [t for t, s in lines if "Larchmont" in t]
    assert label_lines and all(len(t.split()) >= 2 for t in label_lines), (label_lines, lines)



def test_renderer_refuses_a_cover_band_pushed_off_page_one(tmp_path):
    """A dek long enough to push the cover band onto page two would draw the band's dark-register
    tokens on paper and lose the adds strip. The renderer refuses and names the cause."""
    pytest.importorskip("reportlab")
    src = tmp_path / "longdek.md"
    dek = " ".join(["This dek sentence is long enough to fill a line of the cover measure and then some more."] * 22)
    src.write_text(
        "# LATENT TRACE\n\n## A title: with a subhead\n\n**Prepared for a desk**\n\n"
        f"*{dek}*\n\n"
        "<!-- meta: label=BRIEFING; series=Test; number=1; published=2026-09-17; asof=2026-09-17; "
        "version=1.0; ground=paper; cover=dark; tagline=Follow the record. -->\n\n"
        "<!-- band: dark -->\n<!-- adds: From the record -->\n"
        "| One | Two | Three |\n| A label | A label | A label |\n"
        "| A line under the first label. | A line under the second. | A line under the third. |\n"
        "<!-- /band -->\n\n## What matters\n\n1. **A finding.** Established by a record [Primary]. Chapter 01.\n\n"
        "> A bottom line.\n\n## 01 A question?\n\n### A claim\n\nBody text.\n\n## Methodology\nx\n\n"
        "Source labels: [Primary] tags a record opened for this page; [Secondary] tags an account of one.\n",
        encoding="utf-8")
    out = tmp_path / "longdek.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode != 0 and "cover band does not fit on page one" in r.stderr, (r.returncode, r.stderr[-400:])



# ---------- the reader's pass ----------

_STD = ("<!-- meta: label=BRIEFING; series=Test; number=1; published=2026-09-17; asof=2026-09-17; version=1.0 -->\n"
        "# LATENT TRACE\n\n## A title\n\n")


def test_an_acronym_used_before_its_definition_fails_and_a_second_definition_fails():
    """An acronym used ahead of its definition: two PWB before "Pennant Wharf Board (PWB)"; the
    `acronyms` warn had passed because a definition existed somewhere on the page. Red before:
    `acronym_first_use` did not exist. Company names count: "Entity 1 NEB" ahead of the
    NEB definition is the same defect."""
    bad = _STD + ("The PWB's hearing came first. The Pennant Wharf Board (PWB) held it.\n\n"
                  "Entity 1 NEB holds a permit of the Northgate Enterprise Board (NEB).\n\n"
                  "The Regional Wharf Council (RWC) lists members; the Regional Wharf Council (RWC) again.\n")
    kinds = [k for k, _ in dl.acronym_first_use(dl.parse(bad))]
    msgs = " ".join(m for _, m in dl.acronym_first_use(dl.parse(bad)))
    assert kinds.count("acronym_before_definition") == 2 and "PWB" in msgs and "NEB" in msgs, msgs
    assert "acronym_redefined" in kinds and "RWC" in msgs
    good = _STD + ("The Pennant Wharf Board (PWB) held its hearing; the PWB's hearing came first.\n\n"
                   "A permit of the Northgate Enterprise Board (NEB) is held by Entity 1 NEB.\n")
    assert dl.acronym_first_use(dl.parse(good)) == []
    assert "acronym_first_use" not in dl.WARN_LINTS                     # fail class


def test_a_lowercase_sentence_after_a_lead_in_fails():
    """The renderer strips 'Why it matters:' into its own cell and sets the sentence beside it, so a
    source written to run on from the label rendered a sentence starting lowercase.
    Exhibit lines have the same shape."""
    bad = _STD + ("## 01 A question?\n\n### A claim\n\n**Why it matters:** the vote turns on this notice.\n\n"
                  "Establishes: that the minutes record it.\nDoes not establish: The terms.\n")
    hits = dl.leadin_case(dl.parse(bad))
    assert [k for k, _ in hits] == ["leadin_lowercase", "leadin_lowercase"], hits
    good = bad.replace("the vote turns", "The vote turns").replace("that the minutes", "The minutes")
    assert dl.leadin_case(dl.parse(good)) == []
    assert "leadin_case" in dl.WARN_LINTS            # the renderer holds the render; the source is read


def test_sentence_length_warns_past_45_words_and_fails_past_75():
    """A sentence past 45 words warns and one past 75 fails; neither reads as a
    sentence. Chips, link targets, abbreviations (Jr., U.S.) and decimals do not count or split."""
    long45 = "Word " + " ".join(["word"] * 49) + "."
    long80 = "Word " + " ".join(["word"] * 79) + "."
    doc = dl.parse(_STD + f"Halloran Jr. paid $0.9 million in the U.S. [Primary, the file]. {long45}\n\n{long80}\n")
    warns = dl.sentence_length(doc)
    fails = dl.sentence_overlong(doc)
    assert len(warns) == 1 and "50 words" in warns[0][1], warns
    assert len(fails) == 1 and "80 words" in fails[0][1], fails
    short = dl.parse(_STD + "Halloran Jr. paid $0.9 million in the U.S. on March 9, 2027 [Primary]. It was reported by the Northmarch Ledger.\n")
    assert dl.sentence_length(short) == [] and dl.sentence_overlong(short) == []
    listed = dl.parse(_STD + "They are " + "; ".join(" ".join(["name"] * 20) for _ in range(5)) + ".\n")
    assert dl.sentence_overlong(listed) == [], dl.sentence_overlong(listed)      # a semicolon list counts by segment
    assert "sentence_length" in dl.WARN_LINTS and "sentence_overlong" not in dl.WARN_LINTS


# ---------- the correction-pass vocabulary and negative claims ----------

def test_correction_pass_narration_warns():
    """Words that narrate the research machinery instead of the record, the ones a
    judge strikes on sight: each is a process_narration warn so the judge rules on it."""
    lines = ["Nothing passed the exact-name gate for the permit holder.",
             "The ledger was read afterward and added for this version.",
             "Two candidates fell in the review band and stayed capped at review.",
             "An empty answer comes back from the site as a page-not-found error.",
             "Logged from this lane at 09:30 UTC, with the canonical row left as it was.",
             "A spreadsheet library opened the tables at the keyboard.",
             "The contractor's name came from a search summary, and the fuzzy path kept a single survivor.",
             "The memo is at version 1.7."]
    for line in lines:
        kinds = _kinds(dl.lint(line + "\n"))
        assert "process_narration" in kinds, line
        assert dl.ok(line + "\n")                        # warn class: never blocks
    clean = "The county index lists the company, and its entry is dated March 4, 2011.\n"
    assert "process_narration" not in _kinds(dl.lint(clean))


def test_negative_claim_warns_so_the_search_is_stated():
    """A negative about a named party ('matches no registered entity') is a claim about the
    whole record; the lint surfaces every one so the search and the near-name reads get stated."""
    text = ("Tarn Hollow Freight and Sedgewick Cartage match no registered entity in the state's index.\n"
            "The hauler does not correspond to any company on the state's rolls.\n"
            "No record of the payment sits in the grant ledgers.\n"
            "The firm is not found in the licence register.\n")
    hits = [s for k, s in dl.negative_claims(dl.parse(text)) if k == "negative_claim"]
    assert len(hits) == 4, hits
    assert all(h.startswith("body L") for h in hits)
    kinds = _kinds(dl.lint(text))
    assert "negative_claim" in kinds and dl.ok(text)
    assert "negative_claims" in dl.WARN_LINTS and "negative_claim" in dl.WARN_LINT_KINDS
    stated = ("The state's name index was searched for Sedgewick on March 2, 2027, first page only; it "
              "holds Sedgewick Cartage Co. and two Sedgewick companies formed in another county.\n")
    assert "negative_claim" not in _kinds(dl.lint(stated))


def test_negative_claim_about_a_court_search_must_name_the_matching_rule():
    """A court portal may match a business name exactly, so that 'Hollin Row Joinery' returns no
    results while 'Hollin Row Joinery Inc' returns the case. A zero from a court or registry
    search that does not say how the portal matches reads as an absence when it is a zero for one string."""
    bare = "Hollin Row Joinery returned no results in the county court portal.\n"
    kinds = _kinds(dl.lint(bare))
    assert "negative_claim_rule" in kinds and "negative_claim" in kinds       # the old finding is unchanged
    assert dl.ok(bare)                                                       # warn class never blocks
    assert "negative_claim_rule" in dl.WARN_LINT_KINDS
    ruled = ("Hollin Row Joinery returned no results in an exact-match business search of "
             "the county court portal.\n")
    kinds = _kinds(dl.lint(ruled))
    assert "negative_claim_rule" not in kinds and "negative_claim" in kinds
    hit = [s for k, s in dl.negative_claims(dl.parse(bare)) if k == "negative_claim_rule"]
    assert len(hit) == 1 and hit[0].startswith("body L1")
    for cue in ("a starts-with search", "a contains search", "a partial match search", "an exact match search"):
        said = "Hollin Row Joinery returned no results in %s of the court docket.\n" % cue
        assert "negative_claim_rule" not in _kinds(dl.lint(said)), cue
    # not a court or registry search: no rule is owed
    elsewhere = "The hauler does not correspond to any company on the state's rolls.\n"
    assert "negative_claim_rule" not in _kinds(dl.lint(elsewhere))
    # a rule stated in the sentence just before the zero covers it
    before = ("The portal was queried by exact name. Hollin Row Joinery returned no results in "
              "the county court portal.\n")
    assert "negative_claim_rule" not in _kinds(dl.lint(before))


# ---------- the deliverable architecture ----------
# Adopted from a second read of a report: a decision layer that
# stands alone before the evidence layer, chapters as the next question a skeptic asks,
# the labels defined before their first use, exhibits that carry the record with what it
# establishes and what it leaves open, a contents page and cross-references that resolve, and
# a chronology that reads in order. tools/lt_doc_template/report.md is the exemplar.

TEMPLATE = ROOT / "tools" / "lt_doc_template" / "report.md"
_META = "<!-- meta: label=REPORT; series=T; number=1; published=2026-09-11; asof=2026-09-10; version=1.0 -->\n\n"
_LEGEND = ("Source labels in this report: [Primary] tags a record opened for it; [Secondary] tags "
           "somebody's account of one. A label points to the footing of a fact and never means we vouch for it.\n\n")


def _template():
    with open(TEMPLATE, encoding="utf-8", newline="") as f:
        return f.read()


def _hits(text, kind, base_dir=None):
    return [s for r in dl.lint(text, base_dir=base_dir) for k, s in r.violations if k == kind]


def test_template_is_the_clean_exemplar_with_no_fails_and_no_warns():
    text = _template()
    results = dl.lint(text, base_dir=TEMPLATE.parent)
    assert _kinds(results) == set(), dl.report(text, base_dir=TEMPLATE.parent)
    assert dl.ok(text, base_dir=TEMPLATE.parent)
    doc = dl.parse(text)
    assert doc.legend_line and doc.contents_line and doc.what_matters is not None
    assert len(doc.what_matters.items) == 3
    assert [e.number for e in doc.exhibits] == [1, 2]
    assert [c.number for c in doc.chapters] == ["01", "02", "03", "04", "05", "06", "07"]


def test_what_matters_items_bind_to_existing_chapters():
    doc = dl.parse(_template())
    chapters = {c.number for c in doc.chapters}
    for item in doc.what_matters.items:
        assert item.text.startswith("**"), item.text[:40]
        assert item.chapters and item.chapters <= chapters, item.chapters
        assert dl.CHIP.search(item.text), item.text[:60]


def test_dirty_arch_trips_every_architecture_fail_kind():
    text = _read("dirty_arch.md")
    kinds = _kinds(dl.lint(text, base_dir=FIX))
    for k in ("legend_after_chips", "what_matters_after_chapters", "finding_no_proposition",
              "finding_no_chip", "finding_no_chapter", "finding_chapter_missing",
              "xref_figure_missing", "xref_exhibit_missing", "xref_chapter_missing",
              "exhibit_no_number", "exhibit_numbering", "exhibit_line_missing",
              "exhibit_source_unresolved", "exhibit_shape", "exhibit_file_missing",
              "contents_after_chapters", "chronology_out_of_order"):
        assert k in kinds, k
    assert not dl.ok(text, base_dir=FIX)
    missing = _hits(text, "exhibit_line_missing")
    assert any("Does not establish" in m for m in missing), missing


def test_dirty_arch_raises_every_architecture_warn_kind_without_blocking_on_them():
    text = _read("dirty_arch.md")
    kinds = _kinds(dl.lint(text))
    warn_kinds = ("legend_no_inoculation", "chapter_title_not_question",
                  "no_next_records_chapter", "chapter_no_qualification", "chapter_no_next_record",
                  "tile_money_no_provenance", "acronym_undefined", "name_variant", "name_near_variant",
                  "right_of_reply_absent", "chronology_row_undated")
    for k in warn_kinds:
        assert k in kinds, k
    assert set(warn_kinds) <= set(dl.WARN_LINT_KINDS)
    assert {"decision_layer", "chapter_questions", "next_records", "chapter_blocks", "tile_money_provenance",
            "acronyms", "name_variants", "right_of_reply", "legend_inoculation", "chronology_dates"} <= dl.WARN_LINTS
    assert any("OFAC" in h for h in _hits(text, "acronym_undefined"))
    assert any("Ordones" in h or "Ord" in h for h in _hits(text, "name_variant"))
    assert any("Harbald" in h for h in _hits(text, "name_near_variant"))


def test_a_name_printed_with_and_without_its_diacritics_is_one_name_two_spellings():
    # the lint's fold maps the dotless i (Kıral -> Kiral) and its name pattern reaches past
    # U+00FF, so a document that prints one name both ways is flagged.
    text = (_META + _LEGEND + "The register lists Irena Kıral as a director [Primary]. A later filing "
            "names Irena Kiral as secretary [Primary]. The notice prints Dvořák beside Dvorak [Primary].\n")
    hits = _hits(text, "name_variant")
    assert any("Kıral" in h and "Kiral" in h for h in hits), hits
    assert any("Dvořák" in h and "Dvorak" in h for h in hits), hits


def test_legend_missing_when_chips_are_used_in_a_stamped_document():
    text = _META + "The fee was $10 [Primary].\n"
    assert "legend_missing" in _kinds(dl.lint(text))
    assert not dl.ok(text)


def test_legend_accepts_the_annex_form_and_the_memo_form():
    annex = (_META + "Source labels: Primary tags a record the desk opened itself. A label points to the footing "
             "of a fact and never means we vouch for it.\n\nThe fee was $10 [Primary].\n")
    assert not ({"legend_missing", "legend_after_chips", "legend_no_inoculation"} & _kinds(dl.lint(annex)))
    memo = (_META + "How to read this memo. A bracketed label gives the footing of a sentence: **[Primary]** a record "
            "opened for it; **[Secondary]** somebody's account of one; no label means we vouch for the fact.\n\nThe fee was $10 [Primary].\n")
    assert not ({"legend_missing", "legend_after_chips", "legend_no_inoculation"} & _kinds(dl.lint(memo)))


def test_architecture_lints_skip_a_document_without_a_meta_line():
    # A legacy memo owes nothing (the first contract): chips before any legend, an
    # undefined acronym and an adverse verb raise nothing without the stamp line.
    text = "HPB fined the firm [Primary].\n\nHow to read: [Primary] means we read it.\n"
    assert _kinds(dl.lint(text)) == set()


def test_chapter_references_ignore_bankruptcy_chapters_and_resolve_padded_ones():
    text = (_META + _LEGEND +
            "## 01 What happened?\n### The claim\nThe firm filed under Chapter 11 of the Bankruptcy Code and a "
            "chapter 7 trustee sold the plant; see chapter 05 for the sale. **Not established:** x. **Next record:** y.\n\n"
            "## 02 What remains unknown?\n### The claim\nText.\n")
    hits = _hits(text, "xref_chapter_missing")
    assert len(hits) == 1 and "05" in hits[0], hits


def test_cross_references_only_run_when_the_construct_exists():
    # "Figure 2" in a document with no figures is not a dangling reference (an external figure).
    text = _META + _LEGEND + "The GAO report's Figure 2 shows the trend.\n"
    assert "xref_figure_missing" not in _kinds(dl.lint(text))
    with_fig = text + "\n![FIGURE 1: What?](fig1.png)\n*All rows, counting only filed ones.*\nData: [t](t.csv)\n## Methodology\nFigure 1 counts filed rows.\n"
    assert "xref_figure_missing" in _kinds(dl.lint(with_fig))


def test_chronology_descending_is_in_order_and_mixed_is_not():
    head = _META + _LEGEND
    desc = head + "| Date | Event |\n|---|---|\n| June 1, 2026 | c |\n| May 5, 2025 | b |\n| March 3, 2024 | a |\n"
    assert "chronology_out_of_order" not in _kinds(dl.lint(desc))
    mixed = head + "| Date | Event |\n|---|---|\n| June 1, 2026 | c |\n| March 3, 2024 | a |\n| May 5, 2025 | b |\n"
    assert "chronology_out_of_order" in _kinds(dl.lint(mixed))
    undated = head + "| Date | Event |\n|---|---|\n| June 1, 2026 | c |\n| spring | b |\n"
    kinds = _kinds(dl.lint(undated))
    assert "chronology_row_undated" in kinds and "chronology_out_of_order" not in kinds
    other = head + "| ID | Date |\n|---|---|\n| S1 | June 1, 2026 |\n| S2 | March 3, 2024 |\n"   # not a chronology
    assert "chronology_out_of_order" not in _kinds(dl.lint(other))


def test_exhibit_excerpt_form_carries_the_quote_and_no_image():
    doc = dl.parse(_template())
    ex = doc.exhibits[1]
    assert ex.number == 2 and ex.path is None and "Payable to" in ex.excerpt
    assert set(ex.lines) == {"why it matters", "establishes", "does not establish", "source"}
    assert doc.exhibits[0].path == "exhibit1.png"


def test_exhibit_source_resolves_by_id_or_link():
    head = _META + _LEGEND + "<!-- exhibit -->\nEXHIBIT 1: A line\n> \"quoted\"\nWhy it matters: a.\nEstablishes: b.\nDoes not establish: c.\n"
    assert "exhibit_source_unresolved" not in _kinds(dl.lint(head + "Source: S90601\n"))
    assert "exhibit_source_unresolved" not in _kinds(dl.lint(head + "Source: [the file](https://example.org/f.pdf)\n"))
    assert "exhibit_source_unresolved" in _kinds(dl.lint(head + "Source: the file, from memory\n"))


def test_decision_layer_absence_warns_only_on_a_longer_report():
    def chapters(n):
        return "".join(f"## 0{i} What is question {i}?\n### The claim\nText. **Not established:** x. **Next record:** y.\n\n"
                       for i in range(1, n + 1))
    short = _META + _LEGEND + chapters(3)
    assert "no_decision_layer" not in _kinds(dl.lint(short))
    longer = _META + _LEGEND + chapters(4)
    assert "no_decision_layer" in _kinds(dl.lint(longer))


def test_contents_marker_needs_chapters_after_it():
    text = _META + _LEGEND + "<!-- contents -->\n\nNo chapters follow.\n"
    assert "contents_without_chapters" in _kinds(dl.lint(text))
    assert "contents_without_chapters" not in _kinds(dl.lint(_template()))


def test_contents_marker_takes_lettered_annexes_only_under_toc_letters():
    annexes = "<!-- contents -->\n\n## Annex A: Further reading\n\nText.\n"
    plain = "<!-- meta: published=2026-09-24; asof=2026-09-23 -->\n\n" + annexes
    lettered = "<!-- meta: published=2026-09-24; asof=2026-09-23; toc_letters=annex -->\n\n" + annexes
    assert "contents_without_chapters" in _kinds(dl.lint(plain))
    assert "contents_without_chapters" not in _kinds(dl.lint(lettered))


def test_money_tile_without_a_provenance_word_warns():
    head = "<!-- meta: published=2026-09-11; asof=2026-09-10 -->\n<!-- tiles -->\n| $5.0M |\n| spent |\n"
    tail = "\n\nThe body says $5.0M.\n## Methodology\nx\n"
    assert "tile_money_no_provenance" in _kinds(dl.lint(head + "| across the deal |" + tail))
    assert "tile_money_no_provenance" not in _kinds(dl.lint(head + "| declared in filings; none estimated |" + tail))


def test_right_of_reply_warn_clears_on_a_response_line():
    head = _META + _LEGEND
    naked = head + "The complaint alleges that the firm paid the fee [Primary].\n"
    assert "right_of_reply_absent" in _kinds(dl.lint(naked))
    answered = naked + "The firm denies the allegation in its answer [Primary].\n"
    assert "right_of_reply_absent" not in _kinds(dl.lint(answered))


def test_acronym_defined_in_parentheses_is_not_flagged():
    head = _META + _LEGEND
    assert "acronym_undefined" in _kinds(dl.lint(head + "The HPB listing is dated 2019.\n"))
    assert "acronym_undefined" not in _kinds(dl.lint(head + "The Harbor Pilots Board (HPB) listed the firm; the HPB listing is dated 2019.\n"))
    assert "acronym_undefined" not in _kinds(dl.lint(head + "The PDF holds the LLC's filing; part III lists the fee.\n"))


# ---------- the renderer: contents page, running header, findings rows, exhibits ----------

def _template_copy(tmp_path):
    dst = tmp_path / "template"
    shutil.copytree(TEMPLATE.parent, dst)
    return dst / "report.md"


def _page_texts(pdf_path):
    pypdf = pytest.importorskip("pypdf")
    return [pg.extract_text() or "" for pg in pypdf.PdfReader(str(pdf_path)).pages]


@pytest.fixture(scope="module")
def template_build(tmp_path_factory):
    """The report template as it ships, built once: (source, PDF). The tests that read this build
    do not write to it; a test that edits the template takes its own copy. The fixture runs before a test's own
    importorskip, so it skips here where reportlab is absent (the suite's lock leaves it out on purpose)."""
    pytest.importorskip("reportlab")
    tmp_path = tmp_path_factory.mktemp("template_build")
    src = _template_copy(tmp_path)
    out = tmp_path / "template.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    return src, out


@_PRINT_FONTS
def test_renderer_builds_the_template_with_a_contents_page_from_the_render(template_build):
    pytest.importorskip("reportlab")
    src, out = template_build
    pages = _page_texts(out)
    assert any("CONTENTS" in p for p in pages)
    import importlib.util
    spec = importlib.util.spec_from_file_location("deliverable_qa", ROOT / "tools" / "deliverable_qa.py")
    qa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qa)
    ok, entries, misses = qa.contents_ok(pages)
    assert ok is True and not misses, (entries, misses)
    assert any(e[0].startswith("01") for e in entries) and any("METHODOLOGY" in e[0] for e in entries), entries
    assert qa.page_numbers_ok(pages)[0]
    # the running head (series, label, page) on pages after the first, never on the cover
    assert re.search(r"\u00b7\s+02\s*$", pages[1], re.M), pages[1][:200]
    assert not re.search(r"\u00b7\s+01\s*$", pages[0], re.M)
    res = qa.qa(src, out)
    assert res["ok"] and res["contents_ok"] is True, res


@_PRINT_FONTS
def test_renderer_opens_a_new_page_at_the_pagebreak_mark_and_only_there(tmp_path):
    """`<!-- pagebreak -->`: the section after the mark opens a page of its own, and
    the mark never reaches the page as text. The oracle runs both ways: without the mark the two short
    sections share page one, so a break that fired everywhere, or nowhere, fails."""
    pytest.importorskip("reportlab")
    body = ("# LATENT TRACE\n\n## A short memo\n\nThe first section fits on page one.\n\n{mark}"
            "## Second section\n\nThe second section is just as short.\n")

    def pages_of(name, mark):
        src = tmp_path / f"{name}.md"
        src.write_text(body.format(mark=mark), encoding="utf-8")
        out = tmp_path / f"{name}.pdf"
        r = build_pdf(str(src), str(out))
        assert r.returncode == 0, r.stderr
        return _page_texts(out)

    together = pages_of("together", "")
    assert len(together) == 1 and "SECOND SECTION" in together[0]
    apart = pages_of("apart", "<!-- pagebreak -->\n\n")
    assert len(apart) == 2
    assert "SECOND SECTION" not in apart[0] and "SECOND SECTION" in apart[1]
    assert not any("pagebreak" in p.lower() for p in apart)
    assert dl.PAGEBREAK_MARK.match("<!-- pagebreak -->") and not dl.PAGEBREAK_MARK.match("<!-- contents -->")


@_PRINT_FONTS
def test_renderer_leaves_the_running_head_the_only_rule_at_a_body_page_top(tmp_path):
    """On paper the running head's hairline is the one rule at the top of a body page (seen as
    a chapter opening page two under two rules). A chapter's rule, and a status block's
    rule above its first row, give way there. The oracle runs both ways: page one keeps chapter 02's
    rule where it opens mid-page, and page three keeps the block's row separators, so a builder that
    dropped rules everywhere fails as surely as one that dropped none."""
    pytest.importorskip("reportlab")
    pymupdf = pytest.importorskip("pymupdf")
    src = tmp_path / "toprule.md"
    src.write_text(
        "# LATENT TRACE\n\n## A short memo on the county record\n\n"
        "<!-- meta: label=REPORT; series=Example; number=1; published=2026-09-25; asof=2026-09-25; "
        "version=1.0; ground=paper -->\n\n"
        "## 01 The first question\n\nThe first chapter fits on page one with room to spare.\n\n"
        "## 02 The second question\n\nThe second chapter opens mid-page, so its rule stands between.\n\n"
        "<!-- pagebreak -->\n\n## 03 The third question\n\nThe third chapter opens page two.\n\n"
        "<!-- pagebreak -->\n\n**Established:** the county signed three instruments. "
        "**Next record:** the authority's contract register.\n", encoding="utf-8")
    out = tmp_path / "toprule.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    doc = pymupdf.open(str(out))
    assert doc.page_count == 3

    def rules_above_first_line(page):
        first = min(b[1] for b in page.get_text("blocks") if b[1] > 50)          # below the running head
        return [d["rect"].y0 for d in page.get_drawings()
                if d["rect"].height < 2 and d["rect"].width > 200 and d["rect"].y0 < first]

    def rails(page, *numbers):                  # a chapter rail: its numeral and its title (not the folio)
        return [b[1] for b in page.get_text("blocks") if len(b[4].split()) > 1 and b[4].split()[0] in numbers]

    for n in (1, 2):                            # the head's hairline, and nothing under it before the text
        assert len(rules_above_first_line(doc[n])) == 1, n
    one = doc[0]
    top01, top02 = sorted(rails(one, "01", "02"))
    assert any(top01 < d["rect"].y0 < top02 for d in one.get_drawings()
               if d["rect"].height < 2 and d["rect"].width > 200)                   # 02's rule, mid-page
    three = doc[2]
    first = min(b[1] for b in three.get_text("blocks") if b[1] > 50)
    assert any(d["rect"].y0 > first for d in three.get_drawings()
               if d["rect"].height < 2 and d["rect"].width > 200)                   # the separators stay


@_PRINT_FONTS
def test_renderer_never_leaves_a_short_chapter_opening_alone_at_a_page_foot(tmp_path):
    """A chapter whose first paragraph is a line or two, then a subhead, opens where its first section
    can: the rail and that sentence never stand at a page's foot with the subhead overleaf (seen
    at one chapter, and again at another after a prose edit).
    Twenty-four chapters of varying length sweep the openings down through the page foot. Chapters 07,
    14, 17 and 21 are the ones a builder without the rule splits from their subheads here; the control
    holds the other side, that most chapters still open mid-page rather than being pushed to a fresh one."""
    pytest.importorskip("reportlab")
    pymupdf = pytest.importorskip("pymupdf")
    parts = ["# LATENT TRACE\n\n## A long memo on the county record\n\n"
             "<!-- meta: label=REPORT; series=Example; number=1; published=2026-09-25; asof=2026-09-25; "
             "version=1.0; ground=paper -->\n"]
    for k in range(1, 25):
        filler = " ".join(["The county file holds another dated entry for the record."] * (3 + (k * 5) % 9))
        parts.append(f"## {k:02d} Chapter {k}\n\nOne short opening line.\n\n### Section {k}\n\n{filler}\n")
    src = tmp_path / "strand.md"
    src.write_text("\n".join(parts), encoding="utf-8")
    out = tmp_path / "strand.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    where = {}
    for n, page in enumerate(pymupdf.open(str(out))):
        for b in page.get_text("blocks"):
            w = b[4].split()
            if len(w) >= 3 and w[1] == "Chapter":
                where.setdefault(("rail", int(w[0])), (n, b[1]))
            if len(w) >= 2 and w[0] == "Section":
                where.setdefault(("sub", int(w[1])), (n, b[1]))
    assert len(where) == 48
    assert [k for k in range(1, 25) if where[("rail", k)][0] != where[("sub", k)][0]] == []
    assert sum(where[("rail", k)][1] > 150 for k in range(1, 25)) >= 12       # mid-page openings remain


@_PRINT_FONTS
def test_renderer_carries_a_brand_override_through_every_piece_of_furniture(tmp_path, template_build):
    """meta brand=NAME replaces the house name in the masthead, the running head, the page footer
    and the PDF author, and nowhere else; without the key the house name still stands. The oracle
    runs both ways, because a furniture key that silently did nothing would pass a one-sided check."""
    pytest.importorskip("reportlab")
    pypdf = pytest.importorskip("pypdf")
    src = _template_copy(tmp_path)
    assert any("LATENT TRACE" in pg for pg in _page_texts(template_build[1]))   # the house name, unchanged

    text = src.read_text(encoding="utf-8")
    assert text.count("# LATENT TRACE") == 1
    text = text.replace("# LATENT TRACE", "# THE OPACITY DESK", 1)
    text = text.replace("label=REPORT;", "brand=The Opacity Desk; label=REPORT;", 1)
    text = text.replace("as Latent Trace and under its own name", "under the desk\u2019s own name")
    text = text.replace("built by Latent Trace from the records", "built by the desk from the records")
    # the template's fixed model-use line names the house too
    text = text.replace("Latent Trace is answerable for every sentence", "The desk is answerable for every sentence")
    # the legend in the third person names the house four times
    text = text.replace("Latent Trace's derivation", "the desk's derivation").replace("Latent Trace", "the desk")
    assert "Latent Trace" not in text and "LATENT TRACE" not in text
    branded_src = src.parent / "branded.md"
    branded_src.write_text(text, encoding="utf-8")
    out = tmp_path / "branded.pdf"
    r = build_pdf(str(branded_src), str(out))
    assert r.returncode == 0, r.stderr
    pages = _page_texts(out)
    assert not any("LATENT TRACE" in pg.upper() for pg in pages)           # nowhere in the text layer
    assert "THE OPACITY DESK" in pages[0]                                  # the masthead lockup
    assert "THE OPACITY DESK" in pages[1]                                  # the running head and foot
    assert pypdf.PdfReader(str(out)).metadata.author == "The Opacity Desk"


@_PRINT_FONTS
def test_renderer_sets_the_findings_numerals_large_and_renders_exhibits(template_build):
    pytest.importorskip("reportlab")
    pypdf = pytest.importorskip("pypdf")
    src, out = template_build
    reader = pypdf.PdfReader(str(out))
    spans = []

    def visit(text, cm, tm, font_dict, font_size):
        if text.strip():
            spans.append((text.strip(), float(font_size)))

    for pg in reader.pages:
        pg.extract_text(visitor_text=visit)
    import statistics
    body = statistics.median([s for t, s in spans if len(t) >= 60])
    numerals = [s for t, s in spans if t in ("01", "02", "03") and s >= 15]   # the rails' small "01" excluded
    assert len(numerals) >= 3 and min(numerals) >= 1.8 * body, (numerals, body)
    text = "\n".join(_page_texts(out))
    assert "EXHIBIT 1" in text and "EXHIBIT 2" in text and "DOES NOT ESTABLISH" in text
    assert "Payable to Example Port Holdings" in text


@_PRINT_FONTS
def test_renderer_refuses_the_dirty_architecture_fixture(tmp_path):
    pytest.importorskip("reportlab")
    r = build_pdf(str(FIX / "dirty_arch.md"), str(tmp_path / "dirty_arch.pdf"))
    assert r.returncode == 2 and "DELIVERABLE LINTS - FAIL" in r.stderr
    assert not (tmp_path / "dirty_arch.pdf").exists()


# ---------- the dark-field register ----------
# A brainstorm on a report's tonal fields, adopted as a rule with a frequency budget:
# a dark field means orientation (the cover plinth) or synthesis (the What-matters closer, the
# closing chapter's opener), never decoration; the evidence lives on paper. The lint holds the
# positions and the budget; the renderer sets the field inset on the sheet; the render QA reads
# the dark fraction of every page back from the PDF's own drawing operators.

def test_dirty_band_trips_every_band_fail_kind_by_name():
    text = _read("dirty_band.md")
    kinds = _kinds(dl.lint(text, base_dir=FIX))
    for k in ("band_nested", "band_close_without_open", "band_repeat", "band_position",
              "band_carries_evidence", "band_carries_heading", "band_empty", "band_unclosed"):
        assert k in kinds, k
    assert not dl.ok(text, base_dir=FIX)
    assert "bands" not in dl.WARN_LINTS


def test_dirty_band_raises_the_budget_and_tile_repeat_warns_without_blocking_on_them():
    text = _read("dirty_band.md")
    kinds = _kinds(dl.lint(text, base_dir=FIX))
    assert "band_over_budget" in kinds and "tile_value_in_findings" in kinds
    assert {"band_budget", "tile_repeat"} <= dl.WARN_LINTS
    assert {"band_over_budget", "tile_value_in_findings"} <= set(dl.WARN_LINT_KINDS)
    assert any("$5.0 million" in h for h in _hits(text, "tile_value_in_findings", base_dir=FIX))


def test_bands_parse_with_their_positions():
    doc = dl.parse(_read("dirty_band.md"))
    positions = [b.position for b in doc.bands]
    assert positions[0] == "cover" and positions[1] == "what_matters" and positions[2] == "what_matters"
    assert positions[3] is None and positions[4] is None and positions[5] == "closing"
    assert doc.bands[5].close_line is None
    assert doc.meta.get("ground") == "paper"


def test_a_band_in_the_closing_chapter_is_accepted_and_one_in_an_evidence_chapter_is_not():
    clean = _read("clean.md")
    marker = "### Two records close the gap, and the draw schedule is the cheaper of the two\n"
    band = marker + "\n<!-- band: dark -->\nThe two records, in the order to pull them.\n<!-- /band -->\n"
    assert marker in clean
    text = clean.replace(marker, band)
    results = dl.lint(text, base_dir=FIX)
    assert not any(k.startswith("band_") for k in _kinds(results)), dl.report(text, base_dir=FIX)
    assert dl.ok(text, base_dir=FIX)
    marker2 = "### The board announced the expansion with one counterparty and no lender\n"
    text2 = clean.replace(marker2, marker2 + "\n<!-- band: dark -->\nA band inside chapter 01.\n<!-- /band -->\n")
    assert "band_position" in _kinds(dl.lint(text2, base_dir=FIX))
    assert not dl.ok(text2, base_dir=FIX)


def test_band_budget_follows_the_chapter_count():
    # two fields for any document (orientation and synthesis), a third from eight chapters, never more
    assert dl.band_budget_for(0) == 2 and dl.band_budget_for(3) == 2
    assert dl.band_budget_for(4) == 2 and dl.band_budget_for(7) == 2
    assert dl.band_budget_for(8) == 3 and dl.band_budget_for(40) == 3


def test_band_lints_skip_a_document_without_a_meta_line():
    text = "# Memo\n\n<!-- band: dark -->\nA band in a legacy memo.\n\n## 01 Chapter\n\nBody.\n"
    assert not any(k.startswith("band_") for k in _kinds(dl.lint(text)))


def test_template_carries_the_cover_plinth_and_the_what_matters_closer():
    doc = dl.parse(_template())
    assert [b.position for b in doc.bands] == ["cover", "what_matters"]
    assert doc.meta.get("ground") == "paper"
    # the cover's numbers are coordinates, the findings are propositions: no cover value repeats
    assert "tile_value_in_findings" not in _kinds(dl.lint(_template(), base_dir=TEMPLATE.parent))


def test_a_findings_list_numeral_is_not_a_repeated_cover_value():
    # a tile "3" does not match the third finding's own "3." numeral
    text = (_META + "<!-- tiles -->\n| 3 | 9 |\n| open questions | entities |\n| each named below | filings read |\n\n"
            + _LEGEND + "## What matters\n\n1. **One.** The record [Primary]. Chapter 01.\n2. **Two.** The record [Primary]. Chapter 01.\n"
            "3. **Three.** The record [Primary]. Chapter 01.\n\n## 01 What is it?\n\n### It is\n\nThe 3 questions and the 9 entities.\n")
    assert "tile_value_in_findings" not in _kinds(dl.lint(text))
    text2 = text.replace("3. **Three.** The record", "3. **Three of the 9 entities.** The record")
    assert "tile_value_in_findings" in _kinds(dl.lint(text2))


def test_publish_language_in_the_decision_layer_warns_and_the_template_is_clean():
    # house rule: be leery of 'publishable now'; the record supports, the newsroom decides
    text = (_META + _LEGEND + "## What matters\n\n1. **One.** The record [Primary]. Chapter 01.\n\n"
            "## Reporting value\n\nPublishable now: the finding above. It is safe to say the board voted.\n\n"
            "## 01 What is it?\n\n### It is\n\nThe county published the agenda in 2024.\n")
    hits = _hits(text, "handoff_publish_word")
    assert len(hits) == 2 and any("Publishable" in h for h in hits) and any("safe to say" in h for h in hits), hits
    assert "handoff_language" in dl.WARN_LINTS and "handoff_publish_word" in dl.WARN_LINT_KINDS
    assert dl.ok(text)
    assert "handoff_publish_word" not in _kinds(dl.lint(_template(), base_dir=TEMPLATE.parent))


def _qa_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("deliverable_qa", ROOT / "tools" / "deliverable_qa.py")
    qa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qa)
    return qa


@_PRINT_FONTS
def test_renderer_sets_the_cover_plinth_and_the_qa_reads_the_dark_pages_back(template_build):
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    src, out = template_build
    qa = _qa_module()
    res = qa.qa(src, out)
    assert res["ok"], res
    fractions = res["dark_pages"]
    assert len(fractions) == res["pages"]
    assert 0.12 <= fractions[0] <= 0.45, fractions          # the cover band: a field sized to its metrics, never a poster
    assert 0.04 <= fractions[1] <= 0.45, fractions          # the What-matters closer: a band, not a page
    assert all(f < 0.02 for f in fractions[2:]), fractions   # the evidence pages are paper
    assert res["dark_fields"] == 2 and res["dark_ok"] is True
    assert res["ground"] == "paper"
    pages = _page_texts(out)
    assert "PUBLIC RECORDS REVIEWED" in re.sub(r"\s+", " ", pages[0]) and "WHAT MATTERS" in pages[1]   # the band's text extracts (a label may wrap); the findings open page two
    # the semantic lead-ins and the reporting scan labels render as small capitals
    # the cover title is set in the display face, as on the site, the dek in serif
    fonts = {}

    def visit(text, cm, tm, font_dict, font_size):
        if text.strip():
            fonts.setdefault(text.strip(), set()).add(str((font_dict or {}).get("/BaseFont", "")))

    pytest.importorskip("pypdf").PdfReader(str(out)).pages[0].extract_text(visitor_text=visit)
    title_fonts = {f for t, fs in fonts.items() if "Example County" in t for f in fs}
    assert title_fonts and all("Chakra" in f for f in title_fonts), title_fonts
    dek_fonts = {f for t, fs in fonts.items() if "port deal" in t.lower() and "signed" in t.lower() for f in fs}
    assert dek_fonts and all("Serif" in f for f in dek_fonts), dek_fonts
    flat = [pg.replace("\u00a0", " ") for pg in pages]
    assert "ESTABLISHED" in flat[1] and "TO RESOLVE" in flat[1]      # the two labelled columns (the template critique)
    spans = []

    def visit_size(text, cm, tm, font_dict, font_size):
        if text.strip():
            spans.append((text.strip(), float(font_size)))

    pytest.importorskip("pypdf").PdfReader(str(out)).pages[1].extract_text(visitor_text=visit_size)
    prop = max(s for t, s in spans if "side of the bargain" in t)
    prov = max(s for t, s in spans if "Established by the two bond resolutions" in t)
    assert prov < prop, (prop, prov)                                 # a finding row: the proposition dominates its provenance
    assert "PUBLISHABLE" not in "\n".join(flat).upper()      # the handoff never says publish
    assert "Not established" in "\n".join(flat[2:]) and "Next record" in "\n".join(flat[2:])   # the status block's bold serif labels
    assert "WHAT NOT TO CONCLUDE" in "\n".join(flat) and "METHODOLOGY" in "\n".join(flat)
    assert res["contents_ok"] is True and res["page_numbers_ok"]


@_PRINT_FONTS
def test_renderer_refuses_a_band_outside_its_positions(tmp_path):
    pytest.importorskip("reportlab")
    clean = _read("clean.md")
    marker = "### The board announced the expansion with one counterparty and no lender\n"
    src = tmp_path / "misplaced.md"
    src.write_text(clean.replace(marker, marker + "\n<!-- band: dark -->\nA band inside chapter 01.\n<!-- /band -->\n"),
                   encoding="utf-8")
    shutil.copy(FIX / "fig1.png", tmp_path / "fig1.png")
    r = build_pdf(str(src), str(tmp_path / "misplaced.pdf"))
    assert r.returncode == 2 and "DELIVERABLE LINTS - FAIL" in r.stderr and "band_position" in r.stderr
    assert not (tmp_path / "misplaced.pdf").exists()


@_PRINT_FONTS
def test_renderer_refuses_a_band_taller_than_a_page(tmp_path):
    pytest.importorskip("reportlab")
    clean = _read("clean.md")
    marker = "### Two records close the gap, and the draw schedule is the cheaper of the two\n"
    tall = "\n".join("A dark field carries a handful of words, and this one carries far too many of them to fit." for _ in range(90))
    src = tmp_path / "tall.md"
    src.write_text(clean.replace(marker, marker + "\n<!-- band: dark -->\n" + tall + "\n<!-- /band -->\n"), encoding="utf-8")
    shutil.copy(FIX / "fig1.png", tmp_path / "fig1.png")
    r = build_pdf(str(src), str(tmp_path / "tall.pdf"))
    assert r.returncode == 2 and "taller than a page" in r.stderr, r.stderr[-300:]


@_PRINT_FONTS
def test_legacy_document_renders_white_with_no_dark_field(tmp_path):
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    src = tmp_path / "legacy.md"
    src.write_text(_read("legacy.md"), encoding="utf-8")
    out = tmp_path / "legacy.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    res = _qa_module().qa(src, out)
    assert res["dark_ok"] is None and res["dark_fields"] == 0 and all(f == 0 for f in res["dark_pages"])
    assert res["ground"] == "white"


# ---------- the template critique ----------
# The third read of the template, over a four-page briefing: a reporter
# answers four questions from any Latent Trace document (what did you find, how do you know,
# what does it not establish, what should I do next), and every rule below serves one. The
# cover's slots carry substance before research volume, the dek is a one-sentence finding, at
# most three findings each dominated by its proposition, the closer is the bottom line, each
# chapter says why it matters, the cautions are what-not-to-conclude lines, and the ledger names
# what each source establishes. All warn class; tools/lt_doc_template/briefing.md is the second
# exemplar and passes every one.

BRIEFING = ROOT / "tools" / "lt_doc_template" / "briefing.md"
_WM3 = ("## What matters\n\n1. **One.** The record [Primary]. Chapter 01.\n2. **Two.** The record [Primary]. Chapter 01.\n"
        "3. **Three.** The record [Primary]. Chapter 01.\n\n")
_CLOSER = "> The record shows the award and the price; the owner remains unknown.\n\n"
_CH = "## 01 What is it?\n\n### It is\n\n**Why it matters:** the vote turns on it.\n\nText. **Not established:** x. **Next record:** y.\n\n"
_CAUTIONS = "## What not to conclude\n\n- The date does not establish favoritism.\n\n"


def _briefing():
    with open(BRIEFING, encoding="utf-8", newline="") as f:
        return f.read()


def test_dirty_critique_raises_every_critique_warn_kind_without_blocking():
    text = _read("dirty_critique.md")
    kinds = _kinds(dl.lint(text, base_dir=FIX))
    warn_kinds = ("tile_count_off", "tile_record_base_first", "tile_record_base_many", "dek_not_a_finding",
                  "what_matters_count", "finding_support_long", "bottom_line_shape", "chapter_no_why",
                  "cautions_no_negation", "ledger_no_claim_column", "ledger_id_missing")
    for k in warn_kinds:
        assert k in kinds, k
    assert set(warn_kinds) <= set(dl.WARN_LINT_KINDS)
    assert {"tile_roles", "dek_finding", "finding_support", "bottom_line", "cautions", "ledger"} <= dl.WARN_LINTS
    assert dl.ok(text, base_dir=FIX), dl.report(text, base_dir=FIX)   # warn class only: a critique rule never refuses a build
    assert any("41" in h for h in _hits(text, "tile_record_base_first", base_dir=FIX))
    assert any("S90901" in h for h in _hits(text, "ledger_id_missing", base_dir=FIX))


def test_what_matters_carries_at_most_three_findings():
    def wm(n):
        items = "".join(f"{k}. **Finding {k}.** The record [Primary]. Chapter 01.\n" for k in range(1, n + 1))
        return _META + _LEGEND + "## What matters\n\n" + items + "\n" + _CLOSER + _CH
    assert "what_matters_count" not in _kinds(dl.lint(wm(3)))
    assert "what_matters_count" not in _kinds(dl.lint(wm(2)))
    assert "what_matters_count" in _kinds(dl.lint(wm(4)))
    assert "what_matters_count" in _kinds(dl.lint(wm(0)))
    assert dl.WHAT_MATTERS_MAX == 3


def test_finding_support_past_the_cap_warns_and_the_established_by_form_is_clean():
    long_support = " ".join(["word"] * 25)
    text = _META + _LEGEND + f"## What matters\n\n1. **A proposition.** {long_support} [Primary]. Chapter 01.\n\n" + _CLOSER + _CH
    hits = _hits(text, "finding_support_long")
    assert len(hits) == 1 and "item 1" in hits[0], hits
    short = _META + _LEGEND + "## What matters\n\n1. **A proposition.** Established by the registry filing and the council minutes [Primary]. Chapter 01.\n\n" + _CLOSER + _CH
    assert "finding_support_long" not in _kinds(dl.lint(short))


def test_cover_tiles_lead_with_substance_and_number_two_to_four():
    def cover(values, labels):
        vals = " | ".join(values); labs = " | ".join(labels); scopes = " | ".join(["as recorded in the filings"] * len(values))
        body = " ".join(values)
        return (f"<!-- meta: published=2026-09-11; asof=2026-09-10 -->\n<!-- tiles -->\n| {vals} |\n| {labs} |\n| {scopes} |\n\n"
                f"The body says {body}.\n## Methodology\nx\n")
    kinds = _kinds(dl.lint(cover(["41", "9", "$5.0 million"], ["public records reviewed", "entities examined", "declared spend"])))
    assert {"tile_record_base_first", "tile_record_base_many"} <= kinds
    good = cover(["$5.0 million", "14", "41", "3"], ["declared spend", "people with a vote", "public records reviewed", "open questions"])
    assert not ({"tile_record_base_first", "tile_record_base_many", "tile_count_off"} & _kinds(dl.lint(good)))
    five = cover(["1", "2", "3", "4", "5"], ["a", "b", "c", "d", "e"])
    assert "tile_count_off" in _kinds(dl.lint(five))
    one = cover(["7"], ["things"])
    assert "tile_count_off" in _kinds(dl.lint(one))
    assert dl.RECORD_BASE.search("public records reviewed") and dl.RECORD_BASE.search("sources cited")
    assert not dl.RECORD_BASE.search("owners no filing names") and not dl.RECORD_BASE.search("record current through")


def test_dek_states_the_finding_and_owes_no_gap():
    """The unresolved clause is allowed when the gap is the finding and never required
    (no hedging up front)."""
    head = "# LATENT TRACE\n\n## A title\n\n"
    tail = _META + _LEGEND + "Body.\n"
    finding = head + "*Records show three signed instruments on the public side; who owns the payee remains unresolved.*\n\n" + tail
    assert "dek_not_a_finding" not in _kinds(dl.lint(finding))
    plain = head + "*Records show three signed instruments on the public side, each naming the same payee.*\n\n" + tail
    assert "dek_not_a_finding" not in _kinds(dl.lint(plain))
    teaser = head + "*A teaser line that asks the question and leaves it there.*\n\n" + tail
    assert "dek_not_a_finding" in _kinds(dl.lint(teaser))
    assert "dek_not_a_finding" not in _kinds(dl.lint(head + tail))      # no dek, nothing owed
    assert dl.parse(finding).dek and dl.parse(head + tail).dek is None


def test_bottom_line_is_owed_and_names_what_is_established():
    base = _META + _LEGEND + _WM3
    assert "bottom_line_missing" in _kinds(dl.lint(base + _CH))
    assert not ({"bottom_line_missing", "bottom_line_shape"} & _kinds(dl.lint(base + _CLOSER + _CH)))
    no_gap = base + "> The record shows the award, the price and the officer who signed both.\n\n" + _CH
    assert not ({"bottom_line_missing", "bottom_line_shape"} & _kinds(dl.lint(no_gap)))
    flourish = base + "> A closing line that restates the findings and adds a flourish.\n\n" + _CH
    assert "bottom_line_shape" in _kinds(dl.lint(flourish))
    band = base + "<!-- band: dark -->\n" + _CLOSER + "<!-- /band -->\n\n" + _CH
    assert not ({"bottom_line_missing", "bottom_line_shape"} & _kinds(dl.lint(band)))


def test_a_hedge_on_the_front_page_warns_and_a_chapter_limit_does_not():
    """The house rule: no hedge anywhere up front in a report, and a limit goes
    at the end. Each red string below is invented in a shape the rule strikes from a
    front page; each
    green string states the subject's silence instead."""
    head = "# LATENT TRACE\n\n## A title\n\n"
    wm = lambda item: ("## What matters\n\n1. **" + item + "** The registry [Primary]. Chapter 01.\n\n")
    for red in ("The records do not establish which depot the buses left from.",
                "The cost of the repairs is not established in the records reviewed.",
                "Who ordered the second audit is not established.",
                "The minutes establish most of the route changes.",
                "It is possible to establish who signed.",
                "The transfers appear lawful."):
        text = head + _META + _LEGEND + wm(red) + _CLOSER + _CH + _CAUTIONS
        assert "front_hedge" in _kinds(dl.lint(text)), red
        assert dl.ok(text), red                                    # warn class: never refuses a build
    for green in ("Neither carrier publishes how many of its routes run daily.",
                  "The ledger gives no reason for either transfer.",
                  "The carrier describes most of the route changes in its own notices.",
                  "A reporter can establish who signed from the clerk's roll."):
        text = head + _META + _LEGEND + wm(green) + _CLOSER + _CH + _CAUTIONS
        assert "front_hedge" not in _kinds(dl.lint(text)), green
    # the dek, the closer and a cover tile are front page too
    dek = head + "*Records show the contract; the records do not establish any delivery.*\n\n" + _META + _LEGEND + "Body.\n"
    assert "front_hedge" in _kinds(dl.lint(dek))
    closer = _META + _LEGEND + _WM3 + "> The contract sets the deliveries. The records do not establish that one was made.\n\n" + _CH
    assert "front_hedge" in _kinds(dl.lint(closer))
    tile = ("<!-- meta: published=2026-09-11; asof=2026-09-10 -->\n<!-- tiles -->\n| $700 | 36 |\n"
            "| renewal fee | buses the contract covers |\n| per the contract; the full cost is not established | per the contract |\n\n"
            "The body says $700 and 36.\n## Methodology\nx\n")
    assert "front_hedge" in _kinds(dl.lint(tile))
    # a limit in a chapter's Not established line binds there and is not a front-page hedge
    chapter = _META + _LEGEND + _WM3 + _CLOSER + _CH.replace(
        "**Not established:** x.", "**Not established:** The records do not establish that any payment was made.")
    assert "front_hedge" not in _kinds(dl.lint(chapter))
    assert "front_hedge" in dl.WARN_LINTS and "front_hedge" in dl.WARN_LINT_KINDS


def test_chapter_without_why_it_matters_warns_and_the_closing_chapter_is_exempt():
    text = (_META + _LEGEND + "## 01 What happened?\n\n### It happened\n\nText. **Not established:** x. **Next record:** y.\n\n"
            "## 02 What remains unknown, and which record settles it?\n\n### One record\n\nThe file.\n")
    hits = _hits(text, "chapter_no_why")
    assert len(hits) == 1 and "01" in hits[0], hits
    assert "chapter_no_why" not in _kinds(dl.lint(_META + _LEGEND + _CH))
    # the exhibit's own 'Why it matters:' line is the exhibit's, never the chapter's
    with_exhibit = text.replace("Text. **Not established:**",
                                "<!-- exhibit -->\nEXHIBIT 1: A line\n> \"quoted\"\nWhy it matters: a.\nEstablishes: b.\n"
                                "Does not establish: c.\nSource: S90601\n\nText. **Not established:**")
    assert "chapter_no_why" in _kinds(dl.lint(with_exhibit))


def test_cautions_section_is_owed_with_what_matters_and_reads_as_what_not_to_conclude():
    base = _META + _LEGEND + _WM3 + _CLOSER + _CH
    assert "cautions_missing" in _kinds(dl.lint(base))
    assert not ({"cautions_missing", "cautions_no_negation"} & _kinds(dl.lint(base + _CAUTIONS)))
    prose = base + "## Landmines\n\nThe strongest innocent reading is that the vendors are ordinary.\n"
    kinds = _kinds(dl.lint(prose))
    assert "cautions_no_negation" in kinds and "cautions_missing" not in kinds
    assert "cautions_missing" not in _kinds(dl.lint(base + "## Cautions\n\n- The count is not evidence of misconduct.\n"))
    assert "cautions_missing" not in _kinds(dl.lint(_META + _LEGEND + _CH))    # no decision layer, nothing owed


def test_prose_that_announces_its_logic_is_flagged():
    """Prose that announces its logic. Each string below is invented in a shape the lint strikes
    on one objection: memorable, and calling attention to the writing rather than the evidence."""
    base = _META + _LEGEND + _WM3 + _CLOSER + _CH + _CAUTIONS
    for tell in ("The whole clause is one line.\n",
                 "Three things follow from the vote and a fourth does not.\n",
                 "The second schedule points back rather than ahead.\n",
                 "The invoice gives no dates, and the dates are the point.\n",
                 "Asking the clerk is the quickest route to the answer.\n",
                 "The payments run the other way.\n",
                 "The clause sets the trustee over the fund rather than beside it.\n",
                 "The change of wording is not cosmetic.\n",
                 "The footnotes do real work.\n"):
        assert "prose_tell" in _kinds(dl.lint(base + tell)), tell

    # literal reporting prose is clean
    plain = ("The county was not a signatory. Its own minutes say it kept no copy of the bid. "
             "No reviewed record states what the winning bid was.\n")
    assert "prose_tell" not in _kinds(dl.lint(base + plain))

    # the mandated findings heading is not a tell (it contains "What matters")
    assert "prose_tell" not in _kinds(dl.lint(base))


def test_a_cited_statute_owes_a_line_saying_whether_it_was_read():
    """A statute can be cited and never read, and the unread one may close a gap the document calls open. Citing is not reading."""
    cite = "The deed recites La. R.S. 12:404(A)(7) as the authority, and R.S. 9:1203 for the notice.\n"
    base = _META + _LEGEND + _WM3 + _CLOSER + _CH + _CAUTIONS
    assert "statute_reading_unstated" in _kinds(dl.lint(base + cite))

    # a document that cites nothing owes nothing
    assert "statute_reading_unstated" not in _kinds(dl.lint(base))

    # either answer clears it: the statute was read, or it explicitly was not
    read = cite + "R.S. 12:404(A)(7) was read in full on the legislature's own pages on March 9, 2027.\n"
    assert "statute_reading_unstated" not in _kinds(dl.lint(base + read))
    unread = cite + "No statute was read by the desk; each is cited for what the instrument reciting it says.\n"
    assert "statute_reading_unstated" not in _kinds(dl.lint(base + unread))

    # a reading verb about something else does not clear it (the board minutes were not read)
    decoy = cite + "The board minutes of June 9 were not read by the desk.\n"
    assert "statute_reading_unstated" in _kinds(dl.lint(base + decoy))

    # a legacy memo with no meta stamp owes nothing
    assert "statute_reading_unstated" not in _kinds(dl.lint(cite))


def test_ledger_names_the_claim_and_holds_every_exhibit_id():
    exhibit = ("<!-- exhibit -->\nEXHIBIT 1: A line\n> \"quoted\"\nWhy it matters: a.\nEstablishes: b.\n"
               "Does not establish: c.\nSource: S90601, [the file](https://example.org/f.pdf)\n\n")
    base = _META + _LEGEND + exhibit
    assert "ledger_missing" in _kinds(dl.lint(base))
    five = base + ("## Source ledger\n\n| ID | Record or source | Date | Status | Notes |\n|---|---|---|---|---|\n"
                   "| S90601 | The file, [link](https://example.org/f.pdf) | May 5, 2026 | Reviewed, official record | file 01 |\n")
    kinds = _kinds(dl.lint(five))
    assert "ledger_no_claim_column" in kinds and "ledger_id_missing" not in kinds and "ledger_missing" not in kinds
    seven = base + ("## Source ledger\n\n| ID | Record | Custodian | Date | Establishes | Status | Location |\n|---|---|---|---|---|---|---|\n"
                    "| S90602 | The file, [link](https://example.org/f.pdf) | The clerk | May 5, 2026 | The fee | Reviewed, official record | file 01 |\n")
    kinds = _kinds(dl.lint(seven))
    assert "ledger_id_missing" in kinds and "ledger_no_claim_column" not in kinds
    assert any("S90601" in h for h in _hits(seven, "ledger_id_missing"))
    held = seven.replace("| S90602 |", "| S90601 |")
    assert not ({"ledger_missing", "ledger_no_claim_column", "ledger_id_missing"} & _kinds(dl.lint(held)))


def test_established_is_the_status_lead_in_and_observed_still_reads():
    for lead in ("Established", "Observed", "Inferred", "Not established", "Next record", "Why it matters"):
        assert dl.STATUS_LEADIN.search(f"**{lead}:** text"), lead
    assert dl.STATUS_LEADIN.split("**Established:** a. **Not established:** b.")[1::2] == ["Established", "Not established"]
    assert dl.CAUTIONS_H2.match("What not to conclude") and dl.CAUTIONS_H2.match("Landmines") and dl.CAUTIONS_H2.match("Evidence boundaries") and not dl.CAUTIONS_H2.match("Methodology")


def test_briefing_is_the_second_clean_exemplar():
    """The briefing's page one (the judge skill's "Page one's shape"): a short headline, a
    synopsis dek of about 85 words and three From-the-record columns; the contents and the legend on page two;
    one answers page, a section per question; no metric tiles and no Reporting value repeating the front."""
    text = _briefing()
    results = dl.lint(text, base_dir=BRIEFING.parent)
    assert _kinds(results) == set(), dl.report(text, base_dir=BRIEFING.parent)
    doc = dl.parse(text)
    assert doc.meta.get("label") == "BRIEFING" and doc.meta.get("ground") == "paper"
    assert doc.meta.get("cover") == "black" and doc.meta.get("nav") == "1"
    assert doc.dek and 70 <= len(doc.dek.split()) <= 100 and dl.ESTABLISHED_CUE.search(doc.dek)
    assert [b.position for b in doc.bands] == ["cover"] and not doc.tiles
    assert "<!-- adds: From the record -->" in text and len(doc.adds) == 1 and len(doc.adds[0]) == 3
    assert all(a.category and a.label and a.text for a in doc.adds[0])
    assert doc.what_matters is not None and doc.legend_line is not None
    units = dl.front_sections(doc)
    assert not doc.what_matters.items and [u.kind for u in units] == ["section"] * 3
    assert [u.questions for u in units] == [["Q1"], ["Q2"], ["Q3"]]
    lines = text.split("\n")
    at = lambda s: next(n for n, ln in enumerate(lines, 1) if ln.startswith(s))
    assert at("<!-- /band -->") < at("<!-- contents -->") < doc.legend_line < at("## What matters")
    assert "## Reporting value" not in text
    assert [c.number for c in doc.chapters] == ["01", "02", "03"]
    assert [e.number for e in doc.exhibits] == [1]
    assert "| ID | Record | Custodian | Date | Establishes | Status | Location |" in text


@_PRINT_FONTS
def test_renderer_sets_the_critique_constructs_on_the_briefing(tmp_path):
    """The briefing's page one: page one is the black cover with the From-the-record
    columns and no legend; page two opens on the contents, then the newsroom's questions and the legend;
    page three is the answers page alone, with no BOTTOM LINE box restating
    it; the status block sets its labels as their own cells; the back-matter divider marks the turn to
    What not to conclude, Methodology and a ledger with an Establishes column; the QA passes."""
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    dst = tmp_path / "template"
    shutil.copytree(TEMPLATE.parent, dst)
    src, out = dst / "briefing.md", tmp_path / "briefing.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    pages = [re.sub(r"\s+", " ", pg.replace("\u00a0", " ")) for pg in _page_texts(out)]
    assert "vouch" not in pages[0] and "CONTENTS" not in pages[0]                 # the legend is off page one
    assert "FROMTHERECORD" in pages[0].replace(" ", "") and "Owner not named" in pages[0]       # the three columns
    assert pages[1].index("CONTENTS") < 80 and "vouch" in pages[1]                # page two: the contents, then the key
    assert pages[1].index("The newsroom asked three questions") < pages[1].index("How to read")
    assert pages[2].index("WHAT MATTERS") < 80 and "BOTTOM LINE" not in pages[2]  # the answers page
    assert "What did the parish sign" not in pages[2]                            # alone: the chapters open page four
    later = "\n".join(_page_texts(out)[3:])
    for label in ("Why it matters", "Established", "Inferred", "Not established", "Next record"):
        assert re.search(r"^%s$" % re.escape(label), later, re.M), label              # a label cell of the status block
    back = next(pg for pg in pages if "BACK MATTER" in pg)
    assert "WHAT NOT TO CONCLUDE" in back and "METHODOLOGY" in back
    assert "does not establish favoritism" in back
    ledger = next(pg for pg in pages if "SOURCE LEDGER" in pg)
    assert "Establishes" in ledger and "Custodian" in ledger and "S72" in ledger
    res = _qa_module().qa(src, out)
    assert res["ok"] and res["contents_ok"] is True and res["page_numbers_ok"], res
    qa = _qa_module()
    assert res["dark_cover"] is True and res["dark_pages"][0] > qa.POSTER_MAX        # the black cover is page one
    assert all(f < 0.02 for f in res["dark_pages"][1:]), res["dark_pages"]          # and no field after it


# ---------- the editorial cover band (the adds strip) ----------

ADDS_BAND = (
    "<!-- band: dark -->\n"
    "<!-- adds: What this adds -->\n"
    "| Alpha | Beta | Gamma |\n"
    "| The first thing the package adds. | The second thing it adds. | The third thing it adds. |\n"
    "<!-- /band -->\n"
)


def _with_adds_cover(strip=ADDS_BAND):
    """The clean briefing with its metric tile band replaced by an editorial adds strip."""
    lines = _read("clean.md").split("\n")
    i = lines.index("<!-- tiles -->")
    j = i + 1
    while j < len(lines) and (not lines[j].strip() or lines[j].startswith("|")):
        j += 1
    return "\n".join(lines[:i] + strip.rstrip("\n").split("\n") + lines[j:])


def test_an_adds_strip_parses_as_labels_over_lines():
    doc = dl.parse(_with_adds_cover())
    assert [a.label for a in doc.adds[0]] == ["Alpha", "Beta", "Gamma"]
    assert doc.adds[0][0].text == "The first thing the package adds."
    assert doc.adds_ranges and doc.adds_faults == []


def test_an_adds_strip_is_the_cover_plinth_content_and_not_evidence():
    text = _with_adds_cover()
    results = dl.lint(text, base_dir=FIX)
    assert not any(k.startswith(("band_", "adds_")) for k in _kinds(results)), dl.report(text, base_dir=FIX)
    assert dl.ok(text, base_dir=FIX)
    doc = dl.parse(text)
    assert [b.position for b in doc.bands][0] == "cover"


def test_a_malformed_adds_strip_fails_the_build():
    four_rows = (
        "<!-- band: dark -->\n"
        "<!-- adds -->\n"
        "| Alpha | Beta |\n"
        "| One. | Two. |\n"
        "| Three. | Four. |\n"
        "| Five. | Six. |\n"
        "<!-- /band -->\n"
    )
    assert "adds_shape" in _kinds(dl.lint(_with_adds_cover(four_rows), base_dir=FIX))
    assert not dl.ok(_with_adds_cover(four_rows), base_dir=FIX)
    empty_label = (
        "<!-- band: dark -->\n"
        "<!-- adds -->\n"
        "| Alpha |  |\n"
        "| One. | Two. |\n"
        "<!-- /band -->\n"
    )
    assert "adds_label_empty" in _kinds(dl.lint(_with_adds_cover(empty_label), base_dir=FIX))


def test_adds_length_and_count_are_warn_class():
    assert "adds_text_length" in dl.WARN_LINTS
    assert {"adds_count_off", "adds_label_long", "adds_text_long"} <= set(dl.WARN_LINT_KINDS)
    long_one = (
        "<!-- band: dark -->\n"
        "<!-- adds -->\n"
        "| One two three four five six | Beta |\n"
        "| " + "word " * 40 + "|" + " Two. |\n"
        "<!-- /band -->\n"
    )
    kinds = _kinds(dl.lint(_with_adds_cover(long_one), base_dir=FIX))
    assert {"adds_label_long", "adds_text_long"} <= kinds
    assert dl.ok(_with_adds_cover(long_one), base_dir=FIX)   # warn class never blocks the build
    one_cell = (
        "<!-- band: dark -->\n"
        "<!-- adds -->\n"
        "| Alpha |\n"
        "| One. |\n"
        "<!-- /band -->\n"
    )
    assert "adds_count_off" in _kinds(dl.lint(_with_adds_cover(one_cell), base_dir=FIX))


def test_the_adds_mark_carries_an_optional_eyebrow():
    assert dl.ADDS_MARK.match("<!-- adds -->").group(1) is None
    assert dl.ADDS_MARK.match("<!-- adds: What this adds -->").group(1) == "What this adds"


# ---------- the dark cover ----------

def test_a_legend_after_its_first_chip_warns_and_still_ships():
    """A cover that is all orientation puts the legend in the back matter; the labels are still
    defined, so the build goes on and the placement is a warning, not a refusal."""
    clean = _read("clean.md")
    legend = next(ln for ln in clean.split("\n") if ln.startswith("Source labels used"))
    moved = clean.replace(legend + "\n", "") .rstrip() + "\n\n## Methodology\n\n" + legend + "\n"
    results = dl.lint(moved, base_dir=FIX)
    kinds = _kinds(results)
    assert "legend_after_chips" in kinds and "legend_missing" not in kinds
    assert dl.ok(moved, base_dir=FIX), dl.report(moved, base_dir=FIX)
    assert "legend_placement" in dl.WARN_LINTS
    assert "legend_after_chips" in set(dl.WARN_LINT_KINDS)


def test_a_document_with_chips_and_no_legend_still_fails():
    clean = _read("clean.md")
    legend = next(ln for ln in clean.split("\n") if ln.startswith("Source labels used"))
    gone = clean.replace(legend + "\n", "")
    assert "legend_missing" in _kinds(dl.lint(gone, base_dir=FIX))
    assert not dl.ok(gone, base_dir=FIX)


@_PRINT_FONTS
def test_a_dark_cover_renders_page_one_as_one_field_and_page_two_on_paper(tmp_path):
    """meta cover=dark: page one is charcoal closing on the band, with no legend and no stamp strip
    on it, and the QA reads the ground off page two rather than calling the document white. The
    template ships cover=black, so the test swaps in the charcoal variant."""
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    import importlib.util
    spec = importlib.util.spec_from_file_location("deliverable_qa", ROOT / "tools" / "deliverable_qa.py")
    qa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qa)
    dst = tmp_path / "template"
    shutil.copytree(TEMPLATE.parent, dst)
    src, out = dst / "briefing.md", tmp_path / "briefing.pdf"
    text = src.read_text(encoding="utf-8")
    assert "cover=black" in text
    text = text.replace("cover=black", "cover=dark", 1)
    src.write_text(text, encoding="utf-8")
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    pages = _page_texts(out)
    assert "vouch" not in pages[0]          # the legend is off the cover entirely
    assert "PUBLISHED" not in pages[0]      # the masthead already carries the dates
    res = qa.qa(str(src), str(out))
    assert res["dark_cover"] is True and res["ground"] == "paper"
    assert res["dark_pages"][0] > qa.POSTER_MAX          # page one is the declared field
    assert res["dark_ok"], res


def test_an_adds_strip_takes_an_optional_category_row():
    """Three rows read as categories over findings over their qualifying lines: subject, then the
    new fact, then what it does not carry."""
    with_cat = (
        "<!-- band: dark -->\n"
        "<!-- adds: New in the record -->\n"
        "| Routes | Fleet |\n"
        "| Two new routes | A second depot |\n"
        "| The first thing it adds. | The second thing it adds. |\n"
        "<!-- /band -->\n"
    )
    doc = dl.parse(_with_adds_cover(with_cat))
    assert [a.category for a in doc.adds[0]] == ["Routes", "Fleet"]
    assert [a.label for a in doc.adds[0]] == ["Two new routes", "A second depot"]
    assert doc.adds[0][0].text == "The first thing it adds."
    assert not any(k.startswith("adds_") for k in _kinds(dl.lint(_with_adds_cover(with_cat), base_dir=FIX)))
    # the two-row strip keeps working and carries no category
    assert dl.parse(_with_adds_cover()).adds[0][0].category == ""


def test_a_long_category_warns_and_still_ships():
    long_cat = (
        "<!-- band: dark -->\n"
        "<!-- adds -->\n"
        "| One two three words | Beta |\n"
        "| Alpha | Beta |\n"
        "| One. | Two. |\n"
        "<!-- /band -->\n"
    )
    assert "adds_category_long" in _kinds(dl.lint(_with_adds_cover(long_cat), base_dir=FIX))
    assert "adds_category_long" in set(dl.WARN_LINT_KINDS)
    assert dl.ok(_with_adds_cover(long_cat), base_dir=FIX)


# ---------- the document talks about the records, not about the page ----------

def test_self_reference_catches_layout_deixis_and_our_own_earlier_drafts():
    clean = _read("clean.md")
    marker = "## 01 What has been announced?\n"
    assert marker in clean
    leak = clean.replace(marker, marker + "\nThe line below settles it, and an earlier draft said otherwise.\n", 1)
    hits = [v for _, v in dl.self_reference(dl.parse(leak))]
    assert any("line below" in h for h in hits) and any("earlier draft" in h for h in hits)
    assert "self_reference" in dl.WARN_LINTS
    assert dl.ok(leak, base_dir=FIX)          # warn class never blocks the build


def test_self_reference_spares_the_legend_scope_lines_and_link_targets():
    """A document may name itself: the legend tells a reader how to read the labels and a scope line
    says what a classification rests on. Only what is wrong every time belongs in the lint."""
    assert dl.self_reference(dl.parse(_read("clean.md"))) == []
    assert dl.self_reference(dl.parse(_template())) == []
    scoped = _read("clean.md").replace(
        "## 01 What has been announced?\n",
        "## 01 What has been announced?\n\nEvery classification in this briefing rests on a stated"
        " criterion. See [the handbook](https://x.test/Handbook-v1.0-earlier-draft.pdf).\n", 1)
    assert dl.self_reference(dl.parse(scoped)) == []


def test_founder_mention_blocks_every_reference_to_latent_traces_founder():
    """House rule: Latent Trace's founder is never named or described in a deliverable, in
    prose, tables, methodology or ledger. Fail class: the build refuses."""
    clean = _read("clean.md")
    marker = "## 01 What has been announced?\n"
    for leak in ("Latent Trace's founder signed off on the draft.",
                 "The founder reviewed the pages in a browser.",
                 "| Opened on the founder's laptop | held |",
                 "Our founder made the comparisons."):
        doc = clean.replace(marker, marker + "\n" + leak + "\n", 1)
        assert [k for k, _ in dl.founder_mention(dl.parse(doc))] == ["founder_mention"], leak
        assert not dl.ok(doc, base_dir=FIX), leak
    assert "founder_mention" not in dl.WARN_LINTS


def test_founder_mention_spares_a_subjects_own_founding():
    clean = _read("clean.md")
    marker = "## 01 What has been announced?\n"
    ok_lines = ("Marchetti calls herself the founder of Greywater Transit.",
                "The prospectus lists Halloran Jr. as a co-founder.",
                "Lindqvist, the Tarn Hollow founder, and the founder and chief executive of Greywater.")
    doc = clean.replace(marker, marker + "\n" + " ".join(ok_lines) + "\n", 1)
    assert dl.founder_mention(dl.parse(doc)) == []


def test_a_subject_s_founder_is_named_and_a_bare_founder_fails_in_every_document():
    """No heuristic can tell whom a bare "the founder" means (a founder who acts, the desk's work as a
    possessed noun, "the founder's paper review"), so a bare "the founder" fails whoever it means, and a
    subject's founder is named."""
    clean = _read("clean.md")
    marker = "## 01 What has been announced?\n"
    intro = "Greta Lindqvist founded Greywater with two buses. "
    named = ("Greywater's founder kept a route diary. The founder of Greywater lists 40 stops. "
             "Lindqvist's own diary says fares are logged by hand.")
    doc = clean.replace(marker, marker + "\n" + intro + named + "\n", 1)
    assert dl.founder_mention(dl.parse(doc)) == []
    for bare in ("The fullest account is the founder's own.",          # a subject's, unnamed
                 "| Opened on the founder's laptop | held |",
                 "The founder approved the final draft.",
                 "The founder's final review approved the draft.",
                 "The desk relied on the founder's paper review."):
        doc = clean.replace(marker, marker + "\n" + intro + "\n\n" + bare + "\n", 1)
        assert [k for k, _ in dl.founder_mention(dl.parse(doc))] == ["founder_mention"], bare


def test_founder_mention_blocks_latent_trace_s_founder_in_every_grammatical_form():
    """A description need not be possessive."""
    clean = _read("clean.md")
    marker = "## 01 What has been announced?\n"
    for leak in ("Latent Trace was founded by Jane Doe.", "A Latent Trace co-founder checked it.",
                 "Jane Doe, the founder of Latent Trace, read it.", "Jane Doe founded Latent Trace in 2026.",
                 "Latent Trace, founded by Jane Doe, published the report.",      # appositives
                 "Latent Trace (founded by Jane Doe) published it."):
        doc = clean.replace(marker, marker + "\n" + leak + "\n", 1)
        assert dl.founder_mention(dl.parse(doc)), leak


def test_a_statute_claimed_as_read_owes_its_url_and_date_in_the_ledger():
    """The Tier A laundering guard.

    Tier A lets a primary record at its official custodian be retrieved without asking. The risk
    that moves with that permission is not injection, it is laundering: a claim that a statute was
    read, with nothing recording where it was read or when. So a document that says it READ a
    statute owes a ledger row carrying that citation with a URL and a date. A document that says
    the statute is UNREAD owes nothing, which is the honest state."""
    meta = ("<!-- meta: label=REPORT; series=T; number=1; published=2026-09-16; asof=2026-09-16; "
            "version=1.0; ground=paper; tagline=Follow the record. -->")
    head = "# LATENT TRACE\n\n## T: a title\n\n" + meta + "\n\n"
    ledger_head = "\n## Record ledger\n\n| Record | Date | Establishes | Source | Status |\n| --- | --- | --- | --- | --- |\n"

    # unread is clean: no row owed
    unread = head + "The deed cites R.S. 12:404(A)(7). The statute itself is unread.\n"
    assert "statute_read_unsourced" not in _kinds(dl.lint(unread, base_dir=FIX))

    # claimed as read with a bare ledger row: the citation is there, the provenance is not
    bare = (head + "We read R.S. 12:404(A)(7) for this report.\n" + ledger_head
            + "| R.S. 12:404(A)(7) | as cited in the deed | The authority | Primary | Read |\n")
    hits = _kinds(dl.lint(bare, base_dir=FIX))
    assert "statute_read_unsourced" in hits, hits

    # claimed as read with a URL and a retrieval date: clean
    sourced = (head + "We read R.S. 12:404(A)(7) for this report.\n" + ledger_head
               + "| [R.S. 12:404(A)(7)](https://legis.example.org/law?d=90001) | "
                 "read September 16, 2026 | The authority | Primary | Read |\n")
    assert "statute_read_unsourced" not in _kinds(dl.lint(sourced, base_dir=FIX))


def test_a_disclaimed_reading_is_not_a_claimed_one():
    """Caught by the lint firing on its own package: "No statute below was read" carries the verb
    intact, so a naive claim pattern reads a disclaimer as an assertion and demands provenance for
    a reading that was never claimed."""
    meta = ("<!-- meta: label=ANNEX; series=T; number=1; published=2026-09-16; asof=2026-09-16; "
            "version=1.0; ground=paper; tagline=Follow the record. -->")
    head = "# LATENT TRACE\n\n## T: a title\n\n" + meta + "\n\n"
    for disclaimer in ("No statute below was read.",
                       "None of the statutes cited here was read.",
                       "Neither statute was read for this annex."):
        doc = head + "The deed cites R.S. 12:404(A)(7). " + disclaimer + "\n"
        assert "statute_read_unsourced" not in _kinds(dl.lint(doc, base_dir=FIX)), disclaimer


def test_a_statute_the_document_says_it_did_not_read_owes_no_url():
    """A document may name R.S. 33:2218 only because
    R.S. 41:1310 cross-references it, and say so. Demanding provenance for a statute
    the document explicitly disclaims would push it toward citing a page nobody opened, which is
    the laundering the rule exists to prevent, arrived at from the other direction."""
    meta = ("<!-- meta: label=REPORT; series=T; number=1; published=2026-09-16; asof=2026-09-16; "
            "version=1.0; ground=paper; tagline=Follow the record. -->")
    head = "# LATENT TRACE\n\n## T: a title\n\n" + meta + "\n\n"
    doc = (head
           + "We read [R.S. 41:1310](https://www.legis.example.org/law?d=90002) on "
             "September 16, 2026.\n\n"
           + "It cross-references R.S. 33:2218, which the desk left unread.\n")
    hits = _kinds(dl.lint(doc, base_dir=FIX))
    assert "statute_read_unsourced" not in hits, hits


def test_a_ledger_row_marked_not_reviewed_owes_no_url():
    """The annex ledger separates Source (the kind of record) from Status (what was done with it),
    so an unread statute reads "Primary | Not reviewed" rather than "not read". That is a
    disclaimer too, and without it the lint would push the row toward a date nobody read on."""
    meta = ("<!-- meta: label=ANNEX; series=T; number=1; published=2026-09-16; asof=2026-09-16; "
            "version=1.0; ground=paper; tagline=Follow the record. -->")
    head = "# LATENT TRACE\n\n## T: a title\n\n" + meta + "\n\n"
    doc = (head
           + "| Record | Date | Establishes | Source | Status |\n| --- | --- | --- | --- | --- |\n"
           + "| [R.S. 9:1203](https://www.legis.example.org/law?d=90003) | as cited | "
             "The recording provision | Primary | Not reviewed |\n")
    hits = _kinds(dl.lint(doc, base_dir=FIX))
    assert "statute_read_unsourced" not in hits, hits


def test_silence_read_as_permission_is_a_warn(tmp_path):
    """A sentence such as "neither bars a second charge for it", said
    of a fund whose statute confines it to the purpose it names, has the shape: a negative
    about the law offered as settling what it allows, is the tell."""
    meta = ("<!-- meta: label=REPORT; series=T; number=1; published=2026-09-16; asof=2026-09-16; "
            "version=1.0; ground=paper; tagline=Follow the record. -->")
    head = "# LATENT TRACE\n\n## T: a title\n\n" + meta + "\n\n"
    doc = head + "Neither statute names the transit agency, and neither bars a second charge for it.\n"
    hits = [r for r in dl.lint(doc, base_dir=FIX) if r.name == "permission_by_silence"]
    assert hits and not hits[0].ok, hits
    assert "permission_by_silence" in dl.WARN_LINTS
    clean = head + "Neither statute names the transit agency; whether a bus depot could qualify is not resolved here.\n"
    hits = [r for r in dl.lint(clean, base_dir=FIX) if r.name == "permission_by_silence"]
    assert hits and hits[0].ok


def test_a_bare_mention_count_is_a_warn():
    """Row 18. A document engine can draw
    a mentioned-only tie as its own class (a name in a chain is not necessarily a sender
    or recipient), and a desk can code clippings and shared digests out before ranking a name. A count
    of how often a name appears in a release measures appearances; stated bare, it reads as a tie."""
    meta = ("<!-- meta: label=REPORT; series=T; number=1; published=2026-09-29; asof=2026-09-29; "
            "version=1.0; ground=paper; tagline=Follow the record. -->")
    head = "# LATENT TRACE\n\n## T: a title\n\n" + meta + "\n\n"
    for line in ("The carrier is named more than 85 times in the released files.\n",
                 "Its manager appears in about 14 documents in the [production](https://example.org/a.b).\n",
                 "The release holds 85+ mentions of the carrier.\n"):
        hits = [r for r in dl.lint(head + line, base_dir=FIX) if r.name == "mention_counts"]
        assert hits and not hits[0].ok, line
        assert {k for k, _ in hits[0].violations} == {"mention_count_bare"}
    assert "mention_counts" in dl.WARN_LINTS and "mention_count_bare" in dl.WARN_LINT_KINDS
    for line in ("Its manager appears in about 14 documents in the production, all of them one insurer's "
                 "client file on the carrier's fleet, duplicates removed.\n",
                 "The board cited the statute 3 times in its resolution.\n"):
        hits = [r for r in dl.lint(head + line, base_dir=FIX) if r.name == "mention_counts"]
        assert hits and hits[0].ok, line


def test_what_matters_item_keeps_an_indented_sources_paragraph():
    # One accepted form: the finding, a blank line, then an indented "Sources:" paragraph
    # that carries the chip and the chapter reference. The blank line must not end the item.
    text = _read("dirty_band.md")
    doc = dl.parse(text)
    assert doc.what_matters is not None and doc.what_matters.items
    first = doc.what_matters.items[0]
    src_line = doc.source_lines[first.line - 1]
    head, sep, tail = src_line.partition("** ")
    assert sep, src_line
    replaced = head + "**\n\n   Sources: " + tail
    text2 = text.replace(src_line, replaced, 1)
    doc2 = dl.parse(text2)
    kinds = {k for k, _ in dl.what_matters(doc2)}
    assert "finding_no_chip" not in kinds and "finding_no_chapter" not in kinds
    # and a blank line followed by an UNINDENTED paragraph still ends the item
    text3 = text.replace(src_line, head + "**\n\nSources: " + tail, 1)
    kinds3 = {k for k, _ in dl.what_matters(dl.parse(text3))}
    assert "finding_no_chip" in kinds3


# ---------- the handoff gate (lt-prepublication-review) ----------

def test_comment_status_wants_the_desks_own_posture_not_a_quoted_denial():
    """A subject's denial quoted in a chapter clears right_of_reply and must not clear this:
    the partner is deciding whether to publish, and whether the subjects were put on notice is
    the first question its editors and its counsel ask."""
    assert "comment_status" in dl.WARN_LINTS
    text = _template()
    doc = dl.parse(text)
    assert doc.what_matters is not None and doc.has_methods
    # strike the posture sentence and leave a quoted denial in its place
    posture = [ln for ln in doc.source_lines if ln.startswith("Comment was sought on")]
    assert len(posture) == 1, posture
    stripped = text.replace(posture[0], "The engineer denies that any vote was required.")
    assert _hits(stripped, "comment_status_absent", TEMPLATE.parent)
    assert not _hits(stripped, "right_of_reply_absent", TEMPLATE.parent)
    # and the template itself, which carries the posture, is clean
    assert not _hits(text, "comment_status_absent", TEMPLATE.parent)


def test_exhibit_rights_asks_who_holds_the_rights_in_anything_reproduced():
    """A fair-use argument comes after publication and is no permission beforehand, so the
    partner's picture desk learns from the package whether there is anything to clear."""
    assert "exhibit_rights" in dl.WARN_LINTS
    text = _template()
    doc = dl.parse(text)
    assert doc.exhibits
    rights = [ln for ln in doc.source_lines if ln.startswith("The two exhibits set out lines")]
    assert len(rights) == 1, rights
    stripped = text.replace(rights[0], "The ledger below lists every record cited.")
    assert _hits(stripped, "exhibit_rights_absent", TEMPLATE.parent)
    assert not _hits(text, "exhibit_rights_absent", TEMPLATE.parent)


def test_acquisition_route_fires_on_a_capture_with_no_route_in_the_methodology():
    """Newsgathering conduct is judged on the conduct, not on what was published, so it stays
    with the desk and never transfers to the partner; the partner cannot weigh what it cannot see."""
    assert "acquisition_route" in dl.WARN_LINTS
    text = _template()
    doc = dl.parse(text)
    route = [ln for ln in doc.source_lines if ln.startswith("Every record was asked of its custodian")]
    assert len(route) == 1, route
    # a capture in the body, and the route paragraph struck from the methodology
    body_line = "Press accounts were read for leads and never counted."
    assert text.count(body_line) == 1
    capture = " The authority's meeting video was downloaded on March 2, 2027."
    captured = (text.replace(route[0], "The ledger below lists every record cited.")
                    .replace(body_line, body_line + capture))
    hits = _hits(captured, "acquisition_route_absent", TEMPLATE.parent)
    assert hits and "downloaded" in hits[0], hits
    # the route paragraph alone clears it
    assert not _hits(text.replace(body_line, body_line + capture),
                     "acquisition_route_absent", TEMPLATE.parent)


def test_the_handoff_gate_lints_never_block_a_build():
    """Warn class on purpose: a gate that refuses a send on a missing sentence gets routed
    around the first time it is wrong."""
    text = _template()
    doc = dl.parse(text)
    posture = [ln for ln in doc.source_lines if ln.startswith("Comment was sought on")][0]
    rights = [ln for ln in doc.source_lines if ln.startswith("The two exhibits set out lines")][0]
    stripped = text.replace(posture, "").replace(rights, "")
    kinds = _kinds(dl.lint(stripped, base_dir=TEMPLATE.parent))
    assert {"comment_status_absent", "exhibit_rights_absent"} <= kinds
    assert dl.ok(stripped, base_dir=TEMPLATE.parent)


def test_a_legacy_memo_owes_the_handoff_gate_nothing():
    kinds = _kinds(dl.lint(_read("legacy.md")))
    assert not ({"comment_status_absent", "exhibit_rights_absent",
                 "acquisition_route_absent"} & kinds)


@_PRINT_FONTS
def test_an_adds_strip_off_the_band_keeps_air_under_it(tmp_path):
    """A document that opens on its title carries the adds strip on the paper ground, where the
    band's padding is not there to separate it from the paragraph below. Without the tail spacer
    the last cell's final line and the next paragraph's first line sit a body leading apart."""
    pytest.importorskip("reportlab")
    pymupdf = pytest.importorskip("pymupdf")
    src = tmp_path / "strip.md"
    src.write_text(
        "# LATENT TRACE\n\n## A title that opens the document\n\n"
        "**Prepared for a partner newsroom · Note 1 · September 20, 2026**\n\n"
        "*Records show the strip renders; the air beneath it remains the question.*\n\n"
        "<!-- meta: label=NOTE; series=Test; number=1; published=2026-09-20; asof=2026-09-20; "
        "version=1.0; ground=paper -->\n\n"
        "<!-- adds: What this proposes -->\n"
        "| The first | The second |\n"
        "| A sentence of what the package adds. | A second sentence of what it adds. |\n\n"
        "A following paragraph that must not sit on top of the strip above it.\n", encoding="utf-8")
    out = tmp_path / "strip.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    page = pymupdf.open(str(out))[0]
    ys = {}
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                for key, needle in (("cell", "second sentence of what it adds"),
                                    ("after", "must not sit on top")):
                    if needle in sp["text"]:
                        ys[key] = sp["bbox"][3] if key == "cell" else sp["bbox"][1]
    assert {"cell", "after"} <= set(ys), ys
    assert ys["after"] - ys["cell"] >= 16, ys      # a body leading is ~13.6; the tail adds 14


def test_qa_reads_cover_black_as_the_declared_dark_cover(tmp_path):
    """meta cover=black is the renderer's true-black page one (the report on black,
    the annex on charcoal), and its own docstring calls it the same cover as cover=dark on a
    different ground. The QA reads both as the declared dark cover, so a black-cover
    briefing passes the poster test on page one and reports its ground from the right page."""
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    src = tmp_path / "briefing.md"
    src.write_text(
        "# LATENT TRACE\n\n## A case: the black cover\n\n**Prepared for a desk**\n\n"
        "*The records behind the note, in four parts.*\n\n"
        "<!-- meta: label=ANNEX; series=Test; number=1; published=2026-09-20; asof=2026-09-20; "
        "version=1.0; ground=paper; cover=black; tagline=Follow the record. -->\n\n"
        "Source labels: [Primary] tags a record opened to carry one point; [Secondary] tags somebody's account of one.\n\n"
        "## A. The registers\n\nA register entry [Primary].\n\n## Methodology\nx\n", encoding="utf-8")
    out = tmp_path / "briefing.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    qa = _qa_module()
    res = qa.qa(src, out)
    assert res["dark_cover"] is True, res["dark_cover"]
    assert res["dark_pages"][0] >= 0.75, res["dark_pages"]           # page one is the black field
    assert res["dark_ok"] is True, (res["dark_ok"], res["dark_pages"])
    assert res["ground"] == "paper", res["ground"]                    # read from page two, not the cover


def test_the_white_footer_clears_the_page_number_column(tmp_path):
    """On the white ground the footer and the page number share one line, the footer set from the
    left gutter and the number right-aligned. With brand, label, published, as-of and version all
    present the footer is wider than the measure and the two strings overprint (seen
    on a white-ground summary: the footer piled up at the right edge). Trailing fields drop
    until it clears."""
    pytest.importorskip("reportlab")
    pymupdf = pytest.importorskip("pymupdf")
    src = tmp_path / "wide_footer.md"
    src.write_text(
        "# A DELIBERATELY LONG HOUSE NAME\n\n## A title for the white ground\n\n"
        "**Prepared for a partner newsroom · 20 September 2026**\n\n"
        "<!-- meta: brand=A Deliberately Long House Name; label=DISCUSSION DRAFT; series=Test; "
        "published=2026-09-20; asof=2026-09-20; version=3.1; ground=white -->\n\n"
        "One paragraph of body copy, so the page carries a footer and a page number.\n",
        encoding="utf-8")
    out = tmp_path / "wide_footer.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    page = pymupdf.open(str(out))[0]
    foot, number = None, None
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            text = "".join(sp["text"] for sp in ln["spans"])
            if ln["bbox"][1] < 730:
                continue
            if text.startswith("PAGE "):
                number = ln["bbox"]
            elif "DELIBERATELY LONG HOUSE NAME" in text:
                foot = ln["bbox"]
    assert foot is not None and number is not None, page.get_text()
    assert foot[2] < number[0], (foot, number)          # the footer ends before the number begins
    assert "DISCUSSION DRAFT" in page.get_text()        # and the fields that survive are the first ones


def test_stamp_verb_replaces_published_on_the_stamp_and_in_the_footer(tmp_path):
    """`stamp_verb=ISSUED` changes the word before the publication date wherever it is drawn (on
    a discussion draft, 'published' and 'discussion draft' pull in opposite
    directions). Absent the key the word is PUBLISHED and every shipped document renders as before."""
    pytest.importorskip("reportlab")
    pymupdf = pytest.importorskip("pymupdf")
    body = ("# LATENT TRACE\n\n## A title for the stamp\n\n"
            "**Prepared for a partner newsroom · 21 September 2026**\n\n"
            "<!-- meta: label=DISCUSSION DRAFT; series=Test; published=2026-09-21; asof=2026-09-21; "
            "version=1.0; ground=white{extra} -->\n\n"
            "One paragraph of body copy, so the page carries a stamp and a footer.\n")

    def render(name, extra):
        src = tmp_path / (name + ".md")
        src.write_text(body.format(extra=extra), encoding="utf-8")
        out = tmp_path / (name + ".pdf")
        r = build_pdf(str(src), str(out))
        assert r.returncode == 0, r.stderr
        return pymupdf.open(str(out))[0].get_text()

    default = render("default", "")
    assert "PUBLISHED 21 SEPTEMBER 2026" in default
    assert "ISSUED" not in default

    issued = render("issued", "; stamp_verb=ISSUED")
    assert "ISSUED 21 SEPTEMBER 2026" in issued
    assert "PUBLISHED" not in issued


# ---------- final form and house style ----------

_STD = "<!-- meta: label=REPORT; series=T; number=4; published=2026-09-22; asof=2026-09-22 -->\n# T\n\n"


def test_revision_narration_warns_and_final_form_is_clean():
    dirty = ("A partial transcript breaks off before the roll call; it was supplied on March 2.\n"
             "The earlier version quoted it, and in the transcribed portion no one mentions the fare.\n")
    kinds = _kinds(dl.lint(dirty))
    assert "revision_narration" in kinds
    assert dl.ok(dirty)                                   # warn class never blocks
    clean = "The transcript of April 14 records the motion, the debate and the tally.\n"
    assert "revision_narration" not in _kinds(dl.lint(clean))
    assert "revision_narration" in dl.WARN_LINTS and "revision_narration" in dl.WARN_LINT_KINDS


def test_a_cover_tile_in_the_labs_language_warns():
    lab = (_STD + "<!-- tiles -->\n| 7 of 8 |\n| posted copies match byte for byte |\n"
           "| the checksum of the contract has not been compared |\n\n7 of 8 copies.\n")
    assert _hits(lab, "tile_process_term")
    reader = (_STD + "<!-- tiles -->\n| 13 |\n| records from the district |\n"
              "| the ten documents and three recordings the district gave The Ledger |\n\n13 records.\n")
    assert not _hits(reader, "tile_process_term")


def test_a_commitment_tile_names_when_it_applies():
    riddle = (_STD + "<!-- tiles -->\n| 36 |\n| buses owed |\n"
              "| the district's notice says about thirty |\n\n36 buses.\n")
    assert _hits(riddle, "tile_no_timeframe")
    timed = (_STD + "<!-- tiles -->\n| 36 |\n| buses the contract targets |\n"
             "| Due within two school years of the contract's start; no start date is set |\n\n36 buses.\n")
    assert not _hits(timed, "tile_no_timeframe")
    count = (_STD + "<!-- tiles -->\n| 27 |\n| sources behind the report |\n"
             "| each record and statute the report cites |\n\n27 sources.\n")
    assert not _hits(count, "tile_no_timeframe")         # an inventory count owes no timeframe


def test_the_next_records_agenda_is_ranked_and_names_custodians():
    head = _STD + "## 01 What did the district sign?\n\nText.\n\n## 02 Which records come next?\n\n"
    unranked = head + "- The contract.\n- The inspection logs.\n"
    assert _hits(unranked, "next_records_unranked")
    no_custodian = head + "1. **The contract.** Whether the renewal is automatic.\n"
    assert _hits(no_custodian, "next_record_no_custodian")
    ranked = head + ("1. **The contract.** Whether the renewal is automatic. Custodian: the district.\n"
                     "2. **The inspection logs.** The summary is held; the logs behind it are not. Custodian: the carrier.\n")
    assert not (_hits(ranked, "next_records_unranked") or _hits(ranked, "next_record_no_custodian"))


def test_a_tile_value_found_only_as_the_day_of_a_date_is_not_in_the_body():
    only_a_date = (_STD + "<!-- tiles -->\n| 31 |\n| sources |\n| every record behind the report |\n\n"
                   "The payment is due December 31 each year.\n")
    assert _hits(only_a_date, "tile_value_not_in_body")
    as_a_count = only_a_date + "This annex lists all 31 sources.\n"
    assert not _hits(as_a_count, "tile_value_not_in_body")


def test_stamp_off_drops_the_strip_and_keeps_the_lockup_date(tmp_path):
    """`stamp=off` removes the ISSUED / RECORDS CURRENT THROUGH strip under the title (with
    the date already in the lockup it is a redundant dateline). Absent the key the
    strip renders as before; with it, the date survives in the masthead lockup."""
    pytest.importorskip("reportlab")
    pymupdf = pytest.importorskip("pymupdf")
    body = ("# THE NORTHMARCH COURIER\n\n## A title for the strip\n\n**Discussion draft · Report**\n\n"
            "<!-- meta: brand=The Northmarch Courier; label=REPORT; series=Test; number=1; "
            "published=2026-09-22; asof=2026-09-22; version=1.0; ground=paper; stamp_verb=ISSUED{extra} -->\n\n"
            "One paragraph of body copy.\n")

    def render(name, extra):
        src = tmp_path / (name + ".md")
        src.write_text(body.format(extra=extra), encoding="utf-8")
        out = tmp_path / (name + ".pdf")
        r = build_pdf(str(src), str(out))
        assert r.returncode == 0, r.stderr
        return pymupdf.open(str(out))[0].get_text()

    default = render("default", "")
    assert "CURRENT THROUGH" in default
    off = render("off", "; stamp=off")
    assert "CURRENT THROUGH" not in off and "ISSUED 22 SEPTEMBER" not in off
    assert "22 SEPTEMBER 2026" in off                     # the lockup keeps the date


def test_lede_compact_tightens_only_the_opening(tmp_path):
    """`lede=compact` sets the paragraphs before the contents mark in the tighter lede style and
    leaves the body after it alone (page one should be on page one)."""
    pytest.importorskip("reportlab")
    pymupdf = pytest.importorskip("pymupdf")
    para = "An opening sentence long enough to wrap across the measure of the page more than once. " * 3
    body = ("# THE NORTHMARCH COURIER\n\n## A title\n\n**Discussion draft · Report**\n\n"
            "<!-- meta: brand=The Northmarch Courier; label=REPORT; series=Test; number=1; "
            "published=2026-09-22; asof=2026-09-22; version=1.0; ground=paper{extra} -->\n\n"
            + "\n\n".join([para] * 12) + "\n\n<!-- contents -->\n\n## 01 After\n\nBody copy.\n")

    def opening_size(name, extra):
        src = tmp_path / (name + ".md")
        src.write_text(body.format(extra=extra), encoding="utf-8")
        out = tmp_path / (name + ".pdf")
        r = build_pdf(str(src), str(out))
        assert r.returncode == 0, r.stderr
        doc = pymupdf.open(str(out))
        sizes = {round(s["size"], 1) for pg in doc for b in pg.get_text("dict")["blocks"]
                 for l in b.get("lines", []) for s in l["spans"] if "An opening sentence" in s["text"]}
        after = {round(s["size"], 1) for pg in doc for b in pg.get_text("dict")["blocks"]
                 for l in b.get("lines", []) for s in l["spans"] if "Body copy" in s["text"]}
        return sizes, after

    default, default_after = opening_size("default", "")
    compact, compact_after = opening_size("compact", "; lede=compact")
    assert default == {10.0} and compact == {9.3}, (default, compact)
    assert default_after == compact_after == {10.0}          # the body after the contents is untouched


def test_a_small_count_written_as_a_word_in_the_body_is_in_the_body():
    text = (_STD + "<!-- tiles -->\n| 6 |\n| records reviewed in full |\n| the records The Ledger obtained |\n\n"
            "The clerk released six records. The June 9 minutes were not read.\n")
    assert not _hits(text, "tile_value_not_in_body")


# ---------- limit vs failure ----------

_LEDGER = ("<!-- meta: published=2026-09-26; asof=2026-09-25 -->\n\n"
           "## 10 Negative searches\n\n"
           "| Negative finding | Database or source searched | Query or review | Date; basis |\n"
           "|---|---|---|---|\n"
           "| A notice for Project X | the parish index | two searches, exact phrase; nothing returned | 2026-09-25; full review |\n"
           "| A federal docket naming the board | CourtListener | the API returned HTTP 429 twice and the query was not re-run; not found | 2026-09-25; search results only |\n"
           "| A state filing | the state registry | the record set does not hold this filing | 2026-09-25; full review |\n")


def test_failure_presented_as_absence_warns_and_names_the_row():
    kinds = _kinds(dl.lint(_LEDGER))
    assert "failure_as_absence" in kinds          # the 429 row says "not found"
    assert "limit_vs_failure" in dl.WARN_LINTS and "failure_as_absence" in dl.WARN_LINT_KINDS
    hits = [v for r in dl.lint(_LEDGER) if r.name == "limit_vs_failure" for v in r.violations]
    assert any("CourtListener" in msg for _, msg in hits)
    assert dl.ok(_LEDGER)                        # warn class never blocks


def test_absence_row_with_no_search_stated_warns():
    kinds = _kinds(dl.lint(_LEDGER))
    assert "absence_no_search" in kinds          # "does not hold" states no search, no query
    hits = [msg for r in dl.lint(_LEDGER) if r.name == "limit_vs_failure"
            for k, msg in r.violations if k == "absence_no_search"]
    assert any("state registry" in m for m in hits)
    assert not any("parish index" in m for m in hits)   # "two searches ... nothing returned" is fine


def test_clean_and_dirty_fixtures_do_not_trip_limit_vs_failure():
    for name in ("clean.md", "legacy.md"):
        assert not {"failure_as_absence", "absence_no_search"} & _kinds(dl.lint(_read(name), base_dir=FIX))


# ---------- the owner's verbatim block ----------

_VB_STD = ("<!-- meta: label=REPORT; series=T; number=1; published=2026-10-03; asof=2026-10-03; "
           "version=1.0 -->\n# T\n\n")


def test_an_owner_verbatim_block_is_skipped_by_the_voice_lints_and_nothing_else():
    """The editorial-judge skill's verbatim rule: a block the maintainer supplies goes in as written, and when a
    lint cannot take it the tool changes, not the text. Between the markers the voice warns (a prose
    tell, a long sentence, a front-page hedge) do not fire; outside them the same lines still do, and
    a fail-class lint still runs inside. SCMP's proofreader protects approved text the same way, with
    a lock list its checkers cannot rewrite (Cao et al., C+J '26)."""
    tell = "The whole clause is one line.\n"
    long50 = "Word " + " ".join(["word"] * 49) + ".\n"
    outside = _VB_STD + tell + long50
    inside = _VB_STD + "<!-- verbatim -->\n" + tell + long50 + "<!-- /verbatim -->\n"
    assert {"prose_tell", "sentence_long"} <= _kinds(dl.lint(outside))
    assert not {"prose_tell", "sentence_long"} & _kinds(dl.lint(inside))
    long80 = "Word " + " ".join(["word"] * 79) + ".\n"
    assert "sentence_overlong" in _kinds(dl.lint(_VB_STD + "<!-- verbatim -->\n" + long80 + "<!-- /verbatim -->\n"))
    # a What matters item supplied whole: the parser still reads it, the hedge warn stays quiet
    head = "# LATENT TRACE\n\n## A title\n\n"
    red = "The records do not establish which depot the buses left from."
    item = "1. **" + red + "** The registry [Primary]. Chapter 01.\n"
    plain = head + _META + _LEGEND + "## What matters\n\n" + item + "\n" + _CLOSER + _CH + _CAUTIONS
    held = head + _META + _LEGEND + "## What matters\n\n<!-- verbatim -->\n" + item + "<!-- /verbatim -->\n\n" + _CLOSER + _CH + _CAUTIONS
    assert "front_hedge" in _kinds(dl.lint(plain))
    assert "front_hedge" not in _kinds(dl.lint(held))
    assert [it.text for it in dl.parse(held).what_matters.items] == [it.text for it in dl.parse(plain).what_matters.items]


def test_a_verbatim_block_that_never_closes_fails_the_build():
    """An open marker with no close would exempt the rest of the document from the voice lints."""
    closed = _VB_STD + "<!-- verbatim -->\nThe owner's line.\n<!-- /verbatim -->\n"
    assert "verbatim_unclosed" not in _kinds(dl.lint(closed))
    for bad in (_VB_STD + "<!-- verbatim -->\nThe owner's line.\n",
                _VB_STD + "<!-- verbatim -->\na\n<!-- verbatim -->\nb\n<!-- /verbatim -->\n",
                _VB_STD + "a\n<!-- /verbatim -->\n"):
        assert "verbatim_unclosed" in _kinds(dl.lint(bad)), bad
    assert "verbatim_blocks" not in dl.WARN_LINTS


@_PRINT_FONTS
def test_renderer_drops_the_verbatim_markers_and_keeps_the_owner_text(tmp_path):
    """An unrecognised comment line falls through to a paragraph and prints, markers and all."""
    pytest.importorskip("reportlab")
    pypdf = pytest.importorskip("pypdf")
    src = tmp_path / "vb.md"
    src.write_text("# Sample\n\nFirst paragraph.\n\n<!-- verbatim -->\nThe owner wrote this line.\n"
                   "<!-- /verbatim -->\n\nLast paragraph.\n", encoding="utf-8")
    out = tmp_path / "vb.pdf"
    r = build_pdf(str(src), str(out))
    assert r.returncode == 0, r.stderr
    text = "\n".join(page.extract_text() or "" for page in pypdf.PdfReader(str(out)).pages)
    assert "The owner wrote this line." in text, text
    assert "verbatim" not in text and "<!--" not in text, text


def test_the_package_described_as_a_graph_warns_and_graphs_as_a_subject_do_not():
    """The first mined proposal (tools/loops/findings_mine.py over a judge's rounds):
    the judge struck "graph" for "map" wherever a package described its own
    structure. The pattern holds those shapes only; a report about the method may name graphs."""
    for struck in ("Every carrier and contract, drawn as a single graph.",
                   "Every carrier and contract, drawn as one graph and read for the overlaps.",
                   "Part A sets out the fleet as a graph: which depot runs which route.",
                   "Part A's graph comes from the contracts on file."):
        assert "process_narration" in _kinds(dl.lint(struck + "\n")), struck
    for subject in ("Search indexes, knowledge graphs and language models are built from filings like these.",
                    "A graph can show that two firms share a director; it cannot say what the director did.",
                    "An entity graph improves once a reporter has told two similar names apart.",
                    "The paragraph and the photograph are both in the annex."):
        assert "process_narration" not in _kinds(dl.lint(subject + "\n")), subject


# ---------- the voice check ----------
# Hedging, mannered prose and long sentences in a deliverable. Word tells are rare in
# practice and long sentences are not, so the checks below
# hold the sentence length as a rate, with a cap of 25
# words, and the two precise tells as hits.

_VSTD = "<!-- meta: label=REPORT; series=T; number=5; published=2026-10-05; asof=2026-10-05 -->\n# T\n\n"


def test_a_negation_reveal_and_mannered_prose_warn_and_a_quoted_source_does_not():
    text = _VSTD + ("The notice was not posted. It is a draft kept in a drawer.\n\n"
                    "The roster is not only a roster but a map of the routes.\n\n"
                    "The contract is the spine of chapter 4.\n\n"
                    'The manager said "this isn\'t a delay, it\'s a schedule" in 2023.\n\n'
                    "The lease lists the bursar as the one who signed it.\n")
    hits = dl.voice_tells(dl.parse(text))
    kinds = [k for k, _ in hits]
    assert kinds.count("negation_reveal") == 2 and kinds.count("mannered") == 1, hits
    assert all("L" in d for _, d in hits)
    plain = _VSTD + "The lease lists the bursar. The term began on April 14, 2027.\n"
    assert dl.voice_tells(dl.parse(plain)) == []


def test_a_hedge_word_on_a_stated_fact_warns_and_possession_does_not():
    """The voice rule's Hard no: "Appears to", "may have", "possibly" and "potentially" on a fact a held
    record states. "may have" alone is not counted: "the clerk may have the route maps" is possession."""
    text = _VSTD + ("The company appears to be the payee. The vote was possibly unanimous.\n\n"
                    "The funds may have been moved twice.\n\n"
                    "The clerk and the bursar may have the route maps.\n\n"
                    'The filing says the firm "appears to have" moved the funds.\n')
    hits = [k for k, _ in dl.voice_tells(dl.parse(text))]
    assert hits.count("hedge_word") == 3, hits


def _sentences(n_long, n_short):
    long = "The " + " ".join(["record"] * 27) + "."
    short = "The invoice states the amount."
    return "\n\n".join([long] * n_long + [short] * n_short) + "\n"


def test_the_long_sentence_share_warns_past_a_quarter_and_names_the_longest():
    """STE rule 6.3 caps a description at 25 words. The check is a rate, not a hit per sentence:
    a sentence that earns its length keeps it, and a page where a third run long is the fault."""
    over = dl.voice_register(dl.parse(_VSTD + _sentences(6, 14)))          # 30 percent
    assert [k for k, _ in over] == ["voice_long_share"], over
    assert "6 of 20" in over[0][1] and "L" in over[0][1]
    assert dl.voice_register(dl.parse(_VSTD + _sentences(4, 16))) == []   # 20 percent
    assert dl.voice_register(dl.parse(_VSTD + _sentences(5, 5))) == []    # too few sentences to rate


def test_the_voice_checks_are_warn_class_and_run_in_the_lint():
    assert {"voice_tells", "voice_register"} <= dl.WARN_LINTS
    assert {"negation_reveal", "mannered", "hedge_word", "voice_long_share"} <= set(dl.WARN_LINT_KINDS)
    text = _VSTD + "The notice was not posted. It is a draft kept in a drawer.\n"
    assert "negation_reveal" in _kinds(dl.lint(text))


def test_the_passive_rate_warns_in_the_chapters_and_not_in_methodology():
    """ASD-STE100 rule 3.6. Chapter prose is rated in
    passives per 1,000 words once Methodology and the un- adjectives ("is unsigned") are set
    aside. Methodology keeps its passive ("Comment was sought"),
    because that is where the house template's fixed wording sits."""
    filler = " ".join("The invoice states the amount and the day of the billing." for _ in range(60))
    passive = " ".join(("The transfer was approved by the board. The shares were sold in 2019. "
                        "The fee was paid twice. The notice was quietly filed.") for _ in range(2))
    hits = dl.voice_register(dl.parse(_VSTD + filler + " " + passive + "\n"))
    assert "voice_passive" in [k for k, _ in hits], hits
    in_methods = dl.parse(_VSTD + filler + "\n\n## Methodology\n\n" + passive + "\n")
    assert "voice_passive" not in [k for k, _ in dl.voice_register(in_methods)]
    unsigned = " ".join("The copy is unsigned and the deed is undated." for _ in range(8))
    assert "voice_passive" not in [k for k, _ in dl.voice_register(dl.parse(_VSTD + filler + " " + unsigned + "\n"))]
    short = dl.parse(_VSTD + "The fee was paid twice. The notice was filed. The shares were sold.\n")
    assert dl.voice_register(short) == []            # too few words to rate
    assert "voice_passive" in dl.WARN_LINT_KINDS


def test_joined_clauses_warn_as_a_rate_and_a_semicolon_list_does_not():
    """ASD-STE100 rule 8.1. A semicolon that joins two
    full clauses ("The contract sets the rates; the invoice carries the total.") is two sentences
    run together. The check is a rate per 1,000 words; a list
    whose items a semicolon separates is not counted."""
    filler = " ".join("The invoice states the amount and the day of the billing." for _ in range(60))
    joined = " ".join("The contract sets the rates for the route; the invoice carries the total that was billed."
                      for _ in range(4))
    hits = dl.voice_register(dl.parse(_VSTD + filler + " " + joined + "\n"))
    assert "voice_joined" in [k for k, _ in hits], hits
    listed = " ".join("The records are the deed of sale; the lease; the bond resolution; the grant award."
                      for _ in range(4))
    assert "voice_joined" not in [k for k, _ in dl.voice_register(dl.parse(_VSTD + filler + " " + listed + "\n"))]
    assert "voice_joined" in dl.WARN_LINT_KINDS


def test_a_limit_stated_three_times_warns_and_twice_does_not():
    """A limit is stated once, where it binds. A document can
    state one limit three times, in the exhibit line, the chapter and What not to conclude. Two statements, a chapter's Not established line and the bullet under What
    not to conclude, are the template's own structure and do not warn."""
    exhibit = 'Does not establish: Whether "Dr. Ines Marchetti", who signed here, is the fleet manager of the Larchmont depot.\n\n'
    chapter = ("**Not established:** Whether the Dr. Ines Marchetti signed on the waiver is the fleet manager of the "
               "Larchmont depot.\n\n")
    caution = ('- A "Dr. Ines Marchetti" named on a waiver is not an identification, by itself, of the fleet manager of the Larchmont '
               "depot.\n\n")
    three = dl.parse(_VSTD + exhibit + chapter + "## What not to conclude\n\n" + caution)
    hits = dl.limit_repeats(three)
    assert [k for k, _ in hits] == ["limit_repeated"], hits
    assert "3 times" in hits[0][1]
    two = dl.parse(_VSTD + chapter + "## What not to conclude\n\n" + caution)
    assert dl.limit_repeats(two) == []
    other = dl.parse(_VSTD + exhibit + "**Not established:** Who paid for the repairs.\n\n"
                     "## What not to conclude\n\n- The lease does not establish the rent paid.\n")
    assert dl.limit_repeats(other) == []
    assert "limit_repeats" in dl.WARN_LINTS and "limit_repeated" in dl.WARN_LINT_KINDS


# ---------- the partner register and the control bound ----------
# The partner-register rulings. The fixtures are invented lines before each ruling and the same passages as accepted.

def test_partner_person_fails_the_second_person_jkr_struck():
    before = _read("partner_register_before.md")
    hits = dl.partner_person(dl.parse(before))
    assert {k for k, _ in hits} == {"second_person"} and len(hits) >= 10, hits
    assert any("'your'" in m for _, m in hits)
    assert dl.partner_person(dl.parse(_read("partner_register_after.md"))) == []
    # a document published before the ruling is never failed retroactively
    shipped = before.replace("published=2026-11-02", "published=2026-10-03")
    assert dl.partner_person(dl.parse(shipped)) == []
    # the source's words in quotation marks are the source's
    head = before.split("<!-- Frozen")[0]
    assert dl.partner_person(dl.parse(head + 'The broker wrote "your file is ready" [Secondary, S20].\n')) == []
    assert dl.partner_person(dl.parse(head + "The broker sent your file [Secondary, S20].\n")) != []
    assert "partner_person" not in dl.WARN_LINTS
    assert "second_person" not in dl.WARN_LINT_KINDS


def test_partner_register_warns_on_each_form_jkr_struck_and_passes_the_accepted_text():
    hits = dl.partner_register(dl.parse(_read("partner_register_before.md")))
    kinds = {k for k, _ in hits}
    assert kinds == {"first_person", "reader_imperative", "desk_commitment", "newsroom_holdings",
                     "desk_translation"}, hits
    found = " ".join(m for _, m in hits)
    for struck in ("'Read the'", "'| Owner and status |'", "'| Research desk;'", "'the newsroom holds'",
                   "'on the Northmarch Ledger's authorisation'", "'our translation'"):
        assert struck in found, struck
    # the accepted text: "Read against" is a participle, and custodians replace owners
    assert dl.partner_register(dl.parse(_read("partner_register_after.md"))) == []
    assert "partner_register" in dl.WARN_LINTS and kinds <= set(dl.WARN_LINT_KINDS)


def test_control_absence_surfaces_an_absence_read_off_a_control():
    hits = dl.control_absence(dl.parse(_read("control_absence_before.md")))
    assert [k for k, _ in hits] == ["control_absence", "control_absence"], hits
    assert not any("proves neither" in m for _, m in hits)
    assert "control_absence" in dl.WARN_LINTS and "control_absence" in dl.WARN_LINT_KINDS


def test_mannered_holds_killed_and_feed_from_a_deck():
    lines = [l for l in _read("deck_voice.md").split("\n") if l and not l.startswith("<!--")]
    flagged = [l for l in lines if dl.MANNERED.search(l)]
    assert flagged == ["Killed the theory about the invoice.", "The filings feed the next search."]


# ---------- the ledger promise and the count against a cited range ----------
# Synthetic documents. Each stands for a class of error,
# never for a case.

LEDGER_HEAD = "| ID | Record | Class | Status | What it establishes | Locator |\n|---|---|---|---|---|---|\n"
LEDGER_ROWS = ("| R01 | The example registry's entry for Alpha Ltd | Primary | reviewed | Alpha Ltd's registration | "
               "[entry](https://example.org/r01) |\n")


def _promise_doc(sentence):
    return ("# An example update\n\n" + sentence + "\n\nAlpha Ltd registered in 2020 [Primary, R01].\n\n"
            "## Ledger\n\n" + LEDGER_HEAD + LEDGER_ROWS)


def test_ledger_promise_flags_each_attribute_no_ledger_column_carries():
    text = _promise_doc("Each source below sits in the ledger with its review status, its custodian, "
                        "its source class and the date read.")
    found = {r.name: r for r in dl.lint(text)}
    v = found["ledger_promise"].violations
    assert [k for k, _ in v] == ["ledger_promise", "ledger_promise"]
    joined = " ".join(m for _, m in v)
    assert "custodian" in joined and "date read" in joined
    assert "source class" not in joined and "review status" not in joined
    assert "ledger_promise" in dl.WARN_LINTS and "ledger_promise" in dl.WARN_LINT_KINDS
    assert not dl.parse(text).standard          # it runs without the standard stamp


def test_ledger_promise_is_quiet_when_the_header_carries_every_attribute_named():
    text = _promise_doc("Each source below sits in the ledger with its review status and source class, "
                        "as read on April 14, 2027 unless stated.")
    assert dl.ledger_promise(dl.parse(text)) == []
    listed = _promise_doc("Each source is in the ledger below with its record, class, status and locator.")
    assert dl.ledger_promise(dl.parse(listed)) == []
    # a companion file's columns, not the ledger's
    index = _promise_doc("A companion file sent beside this note, `index.csv`, gives each ledger ID "
                         "its record, holder, address, kind and checksum.")
    assert dl.ledger_promise(dl.parse(index)) == []
    no_ledger = "# A note\n\nEvery record is in the ledger with its custodian.\n"
    assert dl.ledger_promise(dl.parse(no_ledger)) == []


def test_ledger_promise_reads_an_unprefixed_list_item():
    text = _promise_doc("Each source is in the ledger below with its record, custodian, class and hash.")
    msgs = [m for _, m in dl.ledger_promise(dl.parse(text))]
    assert len(msgs) == 2 and any("custodian" in m for m in msgs) and any("hash" in m for m in msgs)


def test_count_range_flags_a_count_the_cited_range_does_not_hold():
    text = ("# An example\n\nThe crew. Eleven people give Alpha Ltd as their workplace in the listings read "
            "[Secondary, listing, P03 to P11]. Four give another.\n")
    v = {r.name: r for r in dl.lint(text)}["count_range"].violations
    assert [k for k, _ in v] == ["count_range"]
    assert "Eleven people" in v[0][1] and "P03 to P11" in v[0][1] and "9" in v[0][1]
    assert "count_range" in dl.WARN_LINTS and "count_range" in dl.WARN_LINT_KINDS


def test_count_range_is_quiet_on_a_matching_count_and_off_a_chip():
    agree = "Nine people give Alpha Ltd as their workplace [Secondary, listing, P03 to P11].\n"
    assert dl.count_range(dl.parse(agree)) == []
    # a numeral inside a name, a range in a parenthesis and not in a chip, a table cell
    cell = ("| C-12 | The trade roll, by title: Beta 47 and Gamma | three entities found (P03 to P05) | "
            "No entity under the Beta 47 titles in either spelling | [Primary] |\n")
    assert dl.count_range(dl.parse(cell)) == []
    # the count sits in an earlier sentence than the one the chip closes
    earlier = "Twelve people were listed. Three of them name Alpha Ltd [Secondary, profile, P03 to P05].\n"
    assert dl.count_range(dl.parse(earlier)) == []
    # two ranges of one prefix and a single id: the chip cites 3 + 2 + 1 = 6
    joined = "Six profiles name Alpha Ltd [Secondary, profile, P03 to P05, P08 to P09, P12].\n"
    assert dl.count_range(dl.parse(joined)) == []



def test_count_range_skips_a_hyphenated_compound_count_rather_than_read_its_suffix():
    # "Twenty-three" is read whole: read as "three" it would warn on a correct citation and pass a wrong one
    right = "Twenty-three people name Alpha Ltd [Secondary, profile, P01 to P23].\n"
    wrong = "Twenty-three people name Alpha Ltd [Secondary, profile, P01 to P03].\n"
    assert dl.count_range(dl.parse(right)) == []
    assert all("three people" not in m for _, m in dl.count_range(dl.parse(wrong)))
