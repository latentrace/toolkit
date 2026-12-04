"""Canaries for wt.checkers.derived, the derived-figure recompute lint.

no live data: each case writes a small briefing and its `<stem>.derived.csv` into tmp_path. The red case is a line that
survives review: "$5 million up front and $6 million a year for 20 years, more than $160 million" sums to $125 million
flat, and the figure holds only with the concession's 3 percent escalator.
"""
import csv
import io
from pathlib import Path

import pytest

from wt.checkers import deliverable as dl
from wt.checkers import derived as dv

HEADER = ["figure_id", "published", "qualifier", "expression", "components", "sources"]
CONCESSION = ("upfront=$5 million [S90101]; annual=$6 million [S90101]; "
          "rate=0.03 [S90102]; years=20 [S90101]")
FLAT = "upfront + annual * years"
ESCALATED = "upfront + annual * ((1 + rate) ** years - 1) / rate"
TEXT = ("# Briefing\n\nThe agreement is worth more than $160 million to the port, the authority says.\n\n"
        "The flat schedule alone comes to $125 million.\n")


def _write(tmp_path, text, rows):
    md = tmp_path / "LatentTrace_Test_Briefing_1_2026-10-30.md"
    md.write_text(text, encoding="utf-8")
    if rows is not None:
        with io.open(md.with_name(md.stem + ".derived.csv"), "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            w.writerows(rows)
    return md


def _kinds(violations):
    return [k for k, _ in violations]


@pytest.mark.parametrize("text,value,half", [
    ("$160 million", 160e6, 0.5e6),
    ("$3.66 million", 3.66e6, 0.005e6),
    ("3.66 million dollars", 3.66e6, 0.005e6),
    ("$1.2 billion", 1.2e9, 0.05e9),
    ("$1,250,000", 1250000, 0.5),
    ("27", 27, 0.5),
    ("45 percent", 45, 0.5),
    ("12.5%", 12.5, 0.05),
])
def test_a_published_figure_parses_to_its_value_and_precision(text, value, half):
    v, h = dv.parse_number(text)
    assert v == pytest.approx(value) and h == pytest.approx(half)


def test_the_evaluator_reads_arithmetic_and_refuses_anything_else():
    names = {"a": 2.0, "b": 3.0}
    assert dv.evaluate("a + b * 2 ** 2 - (a / b)", names) == pytest.approx(2 + 12 - 2 / 3)
    for bad in ["__import__('os')", "a.real", "[a]", "a if b else 0", "c + 1", "abs(a)"]:
        with pytest.raises(ValueError):
            dv.evaluate(bad, names)


def test_the_concession_line_fails_flat_and_passes_with_the_escalator(tmp_path):
    md = _write(tmp_path, TEXT, [["F1", "$160 million", "more than", FLAT, CONCESSION, "S90101;S90102"]])
    v = dv.check(md.read_text(encoding="utf-8"), md)
    assert _kinds(v) == ["derived_mismatch"]
    assert "125" in v[0][1] and "160" in v[0][1]

    md = _write(tmp_path, TEXT, [["F1", "$160 million", "more than", ESCALATED, CONCESSION, "S90101;S90102"],
                                 ["F2", "$125 million", "exact", FLAT, CONCESSION, "S90101"]])
    assert dv.check(md.read_text(encoding="utf-8"), md) == []


def test_a_more_than_figure_restated_as_exact_fails(tmp_path):
    text = TEXT.replace("worth more than $160 million", "worth $160 million")
    md = _write(tmp_path, text, [["F1", "$160 million", "more than", ESCALATED, CONCESSION, "S90101"]])
    assert _kinds(dv.check(text, md)) == ["derived_qualifier"]


def test_an_exact_figure_hedged_with_about_fails(tmp_path):
    text = TEXT.replace("comes to $125 million", "comes to about $125 million")
    md = _write(tmp_path, text, [["F2", "$125 million", "exact", FLAT, CONCESSION, "S90101"]])
    assert _kinds(dv.check(text, md)) == ["derived_qualifier"]


def test_a_qualifier_synonym_counts_as_the_same_qualifier(tmp_path):
    text = TEXT.replace("worth more than $160 million", "worth over $160 million")
    md = _write(tmp_path, text, [["F1", "$160 million", "more than", ESCALATED, CONCESSION, "S90101"]])
    assert dv.check(text, md) == []


def test_about_allows_five_percent_and_no_more(tmp_path):
    text = "# B\n\nThe schedule is about $130 million.\n"
    md = _write(tmp_path, text, [["F1", "$130 million", "about", FLAT, CONCESSION, "S90101"]])
    assert dv.check(text, md) == []
    text = "# B\n\nThe schedule is about $140 million.\n"
    md = _write(tmp_path, text, [["F1", "$140 million", "about", FLAT, CONCESSION, "S90101"]])
    assert _kinds(dv.check(text, md)) == ["derived_mismatch"]


def test_a_published_figure_missing_from_the_document_fails(tmp_path):
    md = _write(tmp_path, TEXT, [["F1", "$999 million", "exact", FLAT, CONCESSION, "S90101"]])
    assert "derived_not_found" in _kinds(dv.check(TEXT, md))


def test_a_component_without_a_source_fails(tmp_path):
    comps = CONCESSION.replace("annual=$6 million [S90101]", "annual=$6 million")
    md = _write(tmp_path, TEXT, [["F2", "$125 million", "exact", FLAT, comps, "S90101"]])
    assert _kinds(dv.check(TEXT, md)) == ["derived_unsourced"]


def test_a_malformed_row_is_reported_not_raised(tmp_path):
    md = _write(tmp_path, TEXT, [["F2", "$125 million", "exact", "upfront + nothing", CONCESSION, "S90101"],
                                 ["F3", "$125 million", "roughly-ish", FLAT, CONCESSION, "S90101"]])
    assert _kinds(dv.check(TEXT, md)) == ["derived_bad_row", "derived_bad_row"]


def test_no_sidecar_and_no_path_mean_no_check(tmp_path):
    md = _write(tmp_path, TEXT, None)
    assert dv.check(TEXT, md) == []
    assert dv.check(TEXT, None) == []


def test_the_lint_rides_the_deliverable_registry_as_fail_class(tmp_path):
    md = _write(tmp_path, TEXT, [["F1", "$160 million", "more than", FLAT, CONCESSION, "S90101"]])
    results = {r.name: r for r in dl.lint(TEXT, base_dir=tmp_path, md_path=md)}
    assert "derived_figures" in results and "derived_figures" not in dl.WARN_LINTS
    assert [k for k, _ in results["derived_figures"].violations] == ["derived_mismatch"]


# the warn that points an author at the sidecar. Its triggers were calibrated on
# the 62 shipped deliverables: the annuity shape and our own summing words fire 15 times, each a computed figure;
# "totaling" fired only inside quotations, where it is the source's own total, and is left out.
@pytest.mark.parametrize("line", [
    "The authority puts them at $5 million up front and $6 million a year for 20 years, more than $160 million.",
    "The two grants (S12, S14) sum to $41.4 million.",
    "Registrations for the 2019 forum, $320 in all.",
    "They raised their combined registered capital by about $1.05 million.",
])
def test_a_computed_figure_with_no_sidecar_warns(tmp_path, line):
    md = _write(tmp_path, "# B\n\n" + line + "\n", None)
    v = dv.unrecorded(md.read_text(encoding="utf-8"), md)
    assert _kinds(v) == ["derived_unrecorded"] and v[0][1].startswith("L3:")


@pytest.mark.parametrize("line", [
    'The filing reports "program expenses, totaling $2.6 million".',
    "The PAC gave more than $160 million, per its report (S3).",
    "The port received $6 million in 2024.",
])
def test_a_quoted_or_single_figure_does_not_warn(tmp_path, line):
    md = _write(tmp_path, "# B\n\n" + line + "\n", None)
    assert dv.unrecorded(md.read_text(encoding="utf-8"), md) == []


def test_a_sidecar_or_no_path_silences_the_warn(tmp_path):
    md = _write(tmp_path, TEXT, [["F1", "$160 million", "more than", ESCALATED, CONCESSION, "S90101"]])
    text = TEXT + "\n$6 million a year for 20 years.\n"
    assert dv.unrecorded(text, md) == [] and dv.unrecorded(text, None) == []


def test_the_warn_rides_the_registry_as_warn_class(tmp_path):
    text = "# B\n\nThe fees sum to $145 per name.\n"
    md = _write(tmp_path, text, None)
    results = {r.name: r for r in dl.lint(text, base_dir=tmp_path, md_path=md)}
    assert "derived_unrecorded" in dl.WARN_LINTS
    assert [k for k, _ in results["derived_unrecorded"].violations] == ["derived_unrecorded"]


# A headline sum with an estimated part states its observed share and names the estimated part above a quarter of the total.
MIXED_PARTS = ("observed=$9.3 million [S1]; single_2021=$14 million [S2] estimated; "
              "other_estimated=$3.96 million [S1] estimated")
MIXED_SUM = "observed + single_2021 + other_estimated"
MIXED_ROW = ["F1", "$27.2 million", "about", MIXED_SUM, MIXED_PARTS, "S1;S2"]
SMALL_PARTS = "observed=$23 million [S1]; est_a=$3 million [S2] estimated; est_b=$1.26 million [S1] estimated"
SMALL_ROW = ["F1", "$27.2 million", "about", "observed + est_a + est_b", SMALL_PARTS, "S1;S2"]
MIXED_MISS = "Spending under the first concession was about $27.2 million."
MIXED_FULL = ("Spending under the first concession was about $27.2 million, of which about $9.3 million is "
             "observed payment and $14 million is one 2021 contract with no recorded payment.")


def _front(sentence):
    return "# Briefing\n\n## What matters\n\n" + sentence + "\n\n## 1. The record\n\nThe body says nothing of it.\n"


def _tiled(value, scope):
    return "# Briefing\n\n<!-- tiles -->\n\n| %s |\n|---|\n| Spending under the first concession |\n| %s |\n" % (value, scope)


def test_a1_the_mixed_headline_without_its_observed_share_fails(tmp_path):
    text = _front(MIXED_MISS)
    v = dv.check(text, _write(tmp_path, text, [MIXED_ROW]))
    assert _kinds(v) == ["derived_state_split"]
    assert "9.30" in v[0][1] and "14.00" in v[0][1]


def test_a1_the_mixed_headline_with_its_share_and_its_large_part_passes(tmp_path):
    text = _front(MIXED_FULL)
    assert dv.check(text, _write(tmp_path, text, [MIXED_ROW])) == []


def test_a1_the_share_alone_fails_when_an_estimated_part_is_over_a_quarter(tmp_path):
    text = _front("Spending was about $27.2 million, of which about $9.3 million is observed payment.")
    assert _kinds(dv.check(text, _write(tmp_path, text, [MIXED_ROW]))) == ["derived_state_split"]


def test_a1_a_large_part_alone_fails_without_the_share(tmp_path):
    text = _front("Spending was about $27.2 million, and $14 million is one 2021 contract.")
    assert _kinds(dv.check(text, _write(tmp_path, text, [MIXED_ROW]))) == ["derived_state_split"]


def test_a1_under_a_quarter_only_the_share_is_required(tmp_path):
    text = _front("Spending was about $27.2 million, of which about $23 million is observed payment.")
    assert dv.check(text, _write(tmp_path, text, [SMALL_ROW])) == []
    text = _front("Spending was about $27.2 million.")
    assert _kinds(dv.check(text, _write(tmp_path, text, [SMALL_ROW]))) == ["derived_state_split"]


def test_a1_the_share_must_sit_in_the_sentence_that_prints_the_figure(tmp_path):
    text = _front("Spending was about $27.2 million. About $9.3 million is observed and $14 million is one contract.")
    assert _kinds(dv.check(text, _write(tmp_path, text, [MIXED_ROW]))) == ["derived_state_split"]


@pytest.mark.parametrize("lead", ["The U.S. Treasury paid", "Acme Inc. Holdings reported", "Under Sec. 3 it was"])
def test_a1_an_abbreviation_does_not_end_the_sentence(tmp_path, lead):
    text = _front(lead + " about $27.2 million, of which about $9.3 million is observed and $14 million is estimated.")
    assert dv.check(text, _write(tmp_path, text, [MIXED_ROW])) == []


def test_a1_the_published_figure_is_not_its_own_observed_share(tmp_path):
    row = ["F1", "$27.2 million", "about", "observed + est", "observed=$27 million [S1]; est=$0.26 million [S2] estimated",
           "S1;S2"]
    text = _front("Spending was about $27.2 million.")
    assert _kinds(dv.check(text, _write(tmp_path, text, [row]))) == ["derived_state_split"]


def test_a1_one_printed_figure_cannot_be_both_the_share_and_the_estimate(tmp_path):
    row = ["F1", "$10 million", "about", "observed + est", "observed=$5 million [S1]; est=$5 million [S2] estimated",
           "S1;S2"]
    text = _front("Spending was about $10 million, of which $5 million is observed.")
    assert _kinds(dv.check(text, _write(tmp_path, text, [row]))) == ["derived_state_split"]
    text = _front("Spending was about $10 million, of which $5 million is observed and $5 million is one contract.")
    assert dv.check(text, _write(tmp_path, text, [row])) == []


@pytest.mark.parametrize("expression", [
    "observed * 2 + single_2021 + other_estimated",
    "observed + single_2021",
    "observed + single_2021 + other_estimated + 1",
    "observed + observed + single_2021 + other_estimated",
    "observed + single_2021 - other_estimated",
])
def test_a1_a_mixed_row_must_be_a_plain_sum_of_its_components(tmp_path, expression):
    text = _front(MIXED_FULL)
    v = dv.check(text, _write(tmp_path, text, [["F1", "$27.2 million", "about", expression, MIXED_PARTS, "S1;S2"]]))
    assert _kinds(v) == ["derived_bad_row"] and "plain sum" in v[0][1]


def test_a1_a_tile_reads_its_scope_line(tmp_path):
    row = ["F1", "$27.26 million", "exact", MIXED_SUM, MIXED_PARTS, "S1;S2"]
    text = _tiled("$27.26 million", "Federal contracts, the first concession")
    assert _kinds(dv.check(text, _write(tmp_path, text, [row]))) == ["derived_state_split"]
    text = _tiled("$27.26 million", "About $9.3 million observed; $14 million is one 2021 contract")
    assert dv.check(text, _write(tmp_path, text, [row])) == []


def _band(*tiles):
    """A tile band of (value, scope) pairs; every tile in it shares one line number."""
    return ("# Briefing\n\n<!-- tiles -->\n\n| %s |\n|%s|\n| %s |\n| %s |\n" % (
        " | ".join(v for v, _ in tiles), "|".join("---" for _ in tiles),
        " | ".join("Label %d" % i for i, _ in enumerate(tiles)), " | ".join(s for _, s in tiles)))


TILE_GOOD = "About $9.3 million observed; $14 million is one 2021 contract"


@pytest.mark.parametrize("scopes", [(TILE_GOOD, "Federal contracts"), ("Federal contracts", TILE_GOOD)])
def test_a1_each_tile_in_a_band_answers_for_its_own_scope(tmp_path, scopes):
    row = ["F1", "$27.26 million", "exact", MIXED_SUM, MIXED_PARTS, "S1;S2"]
    text = _band(("$27.26 million", scopes[0]), ("$27.26 million", scopes[1]))
    v = dv.check(text, _write(tmp_path, text, [row]))
    assert _kinds(v) == ["derived_state_split"] and "Label %d" % scopes.index("Federal contracts") in v[0][1]


def test_a1_two_tiles_that_both_carry_the_split_pass(tmp_path):
    row = ["F1", "$27.26 million", "exact", MIXED_SUM, MIXED_PARTS, "S1;S2"]
    text = _band(("$27.26 million", TILE_GOOD), ("$27.26 million", TILE_GOOD))
    assert dv.check(text, _write(tmp_path, text, [row])) == []


def test_a1_a_tile_that_only_contains_the_digits_is_not_a_printing_of_the_figure(tmp_path):
    row = ["F1", "4", "exact", "seen + est", "seen=1 [S1]; est=3 [S2] estimated", "S1;S2"]
    text = _band(("14", "Other filings"), ("4", "1 observed and 3 estimated"))
    assert dv.check(text, _write(tmp_path, text, [row])) == []


def test_a1_the_dek_counts_as_page_one(tmp_path):
    text = "# Briefing\n\n*" + MIXED_MISS + "*\n\n<!-- meta: label=BRIEFING -->\n\n## 1. The record\n\nNothing.\n"
    assert _kinds(dv.check(text, _write(tmp_path, text, [MIXED_ROW]))) == ["derived_state_split"]


def test_a1_a_miss_in_the_body_is_a_warn_and_never_a_fail(tmp_path):
    text = _front(MIXED_FULL) + "\nThe chapter repeats about $27.2 million.\n"
    md = _write(tmp_path, text, [MIXED_ROW])
    assert dv.check(text, md) == []
    v = dv.state_split_body(text, md)
    assert _kinds(v) == ["derived_state_split_body"] and v[0][1].startswith("L")


def test_a1_a_miss_on_page_one_is_not_reported_twice(tmp_path):
    text = _front(MIXED_MISS)
    assert dv.state_split_body(text, _write(tmp_path, text, [MIXED_ROW])) == []


def test_a1_the_body_warn_rides_the_registry_as_warn_class(tmp_path):
    text = _front(MIXED_FULL) + "\nThe chapter repeats about $27.2 million.\n"
    results = {r.name: r for r in dl.lint(text, base_dir=tmp_path, md_path=_write(tmp_path, text, [MIXED_ROW]))}
    assert "derived_state_split_body" in dl.WARN_LINTS and "derived_state_split_body" in dl.WARN_LINT_KINDS
    assert [k for k, _ in results["derived_state_split_body"].violations] == ["derived_state_split_body"]
    assert results["derived_figures"].violations == []


# Canaries that pass before and after: the state word changes nothing for a row that has none.
def test_a_row_with_no_state_word_reads_as_it_always_did(tmp_path):
    parts = MIXED_PARTS.replace(" estimated", "")
    text = _front(MIXED_MISS)
    assert dv.check(text, _write(tmp_path, text, [["F1", "$27.2 million", "about", MIXED_SUM, parts, "S1;S2"]])) == []


def test_a_state_word_outside_the_two_is_a_bad_row(tmp_path):
    parts = MIXED_PARTS.replace("[S2] estimated", "[S2] modeled")
    text = _front(MIXED_FULL)
    assert _kinds(dv.check(text, _write(tmp_path, text, [["F1", "$27.2 million", "about", MIXED_SUM, parts, "S1"]]))) == [
        "derived_bad_row"]


# a figure counted or summed from rows is recounted on one row per unit. The red
# cases: a sum repeated by a join (auto-ontology's query-eval-009 printed a per-run 7,738.2 MWh as 147,025.8 after a
# join to 19 job rows), and a source diff's "52 eFile document rows", counted by scanning every column of
# documents_v2.csv where the field of record gave 43.
FIX_ROWS = "tests/fixtures/derived_rows/"


@pytest.fixture(autouse=True)
def _rows_tracked_outside_a_checkout(monkeypatch):
    root = Path(dv.__file__).resolve().parents[2]
    if not (root / ".git").exists():
        monkeypatch.setattr(dv, "_git_tracked", lambda rel: (root / rel).is_file())


INCOME = "income=rows(path=%slda_issues.csv, sum=income, key=filing_uuid, where=filing_year:2025) [S90101]" % FIX_ROWS
EFILE = ("n=rows(path=%sdocuments.csv, count=doc_id, key=doc_id, where=sourceUrl~efile.fara.gov, where=kind:filing) [S1]"
         % FIX_ROWS)
FILINGS = "n=rows(path=%slda_issues.csv, count=filing_uuid, key=filing_uuid, where=filing_year:2025) [S90101]" % FIX_ROWS


def _row_check(tmp_path, published, expression, components, text=None):
    text = text or "# B\n\nThe record shows %s in all.\n" % published
    return dv.check(text, _write(tmp_path, text, [["F1", published, "exact", expression, components, "S1"]]))


def test_a2_a_sum_repeated_by_a_join_fails_as_a_fanout(tmp_path):
    v = _row_check(tmp_path, "$1,110,000", "income", INCOME)
    assert _kinds(v) == ["derived_fanout"]
    assert "390000" in v[0][1] and "1110000" in v[0][1] and "filing_uuid" in v[0][1]


def test_a2_the_per_filing_sum_passes(tmp_path):
    assert _row_check(tmp_path, "$390,000", "income", INCOME) == []


def test_a2_a_count_from_the_wrong_field_fails_with_the_recount(tmp_path):
    v = _row_check(tmp_path, "6", "n", EFILE, "# B\n\nThe package holds 6 eFile document rows.\n")
    assert _kinds(v) == ["derived_mismatch"]
    assert "4.00" in v[0][1] and "doc_id" in v[0][1]


def test_a2_the_count_from_the_field_of_record_passes(tmp_path):
    assert _row_check(tmp_path, "4", "n", EFILE, "# B\n\nThe package holds 4 eFile filings.\n") == []


def test_a2_a_count_counts_distinct_keys(tmp_path):
    assert _row_check(tmp_path, "3", "n", FILINGS, "# B\n\nThe client made 3 filings.\n") == []
    v = _row_check(tmp_path, "9", "n", FILINGS, "# B\n\nThe client made 9 filings.\n")
    assert _kinds(v) == ["derived_fanout"] and "3.00" in v[0][1] and "9.00" in v[0][1]


def test_a2_a_figure_that_matches_neither_recount_is_a_mismatch_on_the_per_key_number(tmp_path):
    v = _row_check(tmp_path, "$500,000", "income", INCOME)
    assert _kinds(v) == ["derived_mismatch"] and "390000" in v[0][1] and "filing_uuid" in v[0][1]


def test_a2_rows_sharing_a_key_must_agree_on_the_sum(tmp_path):
    comp = "income=rows(path=%slda_conflict.csv, sum=income, key=filing_uuid) [S1]" % FIX_ROWS
    v = _row_check(tmp_path, "$350,000", "income", comp)
    assert _kinds(v) == ["derived_rows_conflict"] and "A-1" in v[0][1]


def test_a2_a_rows_component_still_owes_its_source(tmp_path):
    assert _kinds(_row_check(tmp_path, "$390,000", "income", INCOME.replace(" [S90101]", ""))) == ["derived_unsourced"]


def test_a2_a_rows_component_takes_a_state_word(tmp_path):
    comps = INCOME + " estimated; paid=$100,000 [S1]"
    text = "# B\n\n## What matters\n\nFees were $490,000, of which $100,000 is observed and $390,000 is estimated.\n"
    assert _row_check(tmp_path, "$490,000", "income + paid", comps, text) == []


def test_a2_the_path_resolves_against_the_repository_not_the_working_directory(tmp_path, monkeypatch):
    md = _write(tmp_path, "# B\n\nThe record shows $390,000 in all.\n",
                [["F1", "$390,000", "exact", "income", INCOME, "S1"]])
    monkeypatch.chdir(tmp_path)
    assert dv.check(md.read_text(encoding="utf-8"), md) == []


@pytest.mark.parametrize("spec,says", [
    ("rows(path=work/job/rows.csv, sum=income, key=filing_uuid)", "work/"),
    ("rows(path=tests/fixtures/derived_rows/never_committed.csv, sum=income, key=filing_uuid)", "git does not track"),
    ("rows(path=../outside.csv, sum=income, key=filing_uuid)", "repo-relative"),
    ("rows(path=C:" "/outside.csv, sum=income, key=filing_uuid)", "repo-relative"),
    ("rows(path=/outside.csv, sum=income, key=filing_uuid)", "repo-relative"),
    ("rows(path=tests/fixtures/derived_rows/lda_issues.csv, sum=nope, key=filing_uuid)", "nope"),
    ("rows(path=tests/fixtures/derived_rows/lda_issues.csv, sum=income, key=nope)", "nope"),
    ("rows(path=tests/fixtures/derived_rows/lda_issues.csv, sum=income, key=filing_uuid, where=nope:1)", "nope"),
    ("rows(path=tests/fixtures/derived_rows/lda_issues.csv, sum=income)", "key"),
    ("rows(path=tests/fixtures/derived_rows/lda_issues.csv, key=filing_uuid)", "count or a sum"),
    ("rows(path=tests/fixtures/derived_rows/lda_issues.csv, sum=income, count=income, key=filing_uuid)", "count or a sum"),
    ("rows(path=tests/fixtures/derived_rows/lda_issues.csv, sum=income, key=filing_uuid, sort=income)", "sort"),
    ("rows(path=tests/fixtures/derived_rows/lda_issues.csv, sum=income, key=filing_uuid, where=filing_year)", "where"),
    ("rows(path=tests/fixtures/derived_rows/lda_issues.csv, sum=issue_code, key=filing_uuid)", "issue_code"),
    ("rows(path=tests/fixtures/derived_rows/blank_key.csv, sum=income, key=filing_uuid)", "blank"),
])
def test_a2_a_row_a_reader_cannot_recount_is_a_bad_row(tmp_path, spec, says):
    v = _row_check(tmp_path, "$390,000", "income", "income=%s [S1]" % spec)
    assert _kinds(v) == ["derived_bad_row"]
    assert "not a figure" not in v[0][1] and says in v[0][1]         # the checker read the rows() form and refused it


def test_a2_a_path_git_does_not_track_is_refused_even_when_the_file_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(dv, "_git_tracked", lambda rel: False)
    v = _row_check(tmp_path, "$390,000", "income", INCOME)
    assert _kinds(v) == ["derived_bad_row"] and "git does not track" in v[0][1]
