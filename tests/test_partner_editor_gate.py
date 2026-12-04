"""The partner editor's question (2026-11-07). the maintainer puts every draft briefing to an outside editor with one prompt:
what matters most that the partner might not know already, most significant first, against the partner's standing
interest, and what is already reported, by US or overseas newsrooms, against what is new. One briefing cleared three
judge rounds and that one read then reordered it. The memo now answers the prompt before a draft exists, and the
front carries the answer beside each finding. Frozen fixtures only; shipped packages are never failed retroactively.
"""
from pathlib import Path

from wt.checkers import deliverable as dl
from wt.checkers import finding_memo as fm

_ROOT = Path(__file__).resolve().parents[1]
MEMO_TEMPLATE = _ROOT / "tools" / "lt_doc_template" / "finding_memo.md"
SKILL = _ROOT / "skills" / "lt-partner-briefing" / "SKILL.md"

MEMO = """# Finding memo: Riverbend Parish, Briefing 3

<!-- memo: deliverable=Riverbend_Briefing_3; thread=riverbend; date=2026-11-08 -->

## 1. The assignment

| Q | Question | Tier | Source | Lines |
|---|---|---|---|---|
| Q1 | Who signed the change orders? | 1 | Email of 2026-11-01 | 3 |

## The partner's standing interest

Who at the parish steered money to the levee contractor, and anything improper connected to it.

## 2. The opening hypothesis

The engineer signed alone. Kill: a recorded council vote.

## 3. What the records show

One engineer signed both orders.

## 4. Shapes found

| Shape | What the records show | Status | Innocent account tested | Coverage |
|---|---|---|---|---|
| The interval | Formed seven days before the vote | Established | A vehicle for one job | under-reported |

## 5. What changed from the opening hypothesis

Nothing moved.

## Already reported

| Region or language | Outlets or route | Searches | What it found |
|---|---|---|---|
| US, English | The Gazette; web search | Two | The award, on April 15 |
| Spanish-language press | Eastvale Courier | One | Nothing on the contract |

## 6. Candidate leads

| # | Finding | Evidence | Published | Earlier in this series | New here | Consequence | Answers the assignment |
|---|---|---|---|---|---|---|---|
| 1 | One engineer signed both orders | Primary | The award only (The Gazette) | The contract (Briefing 2) | Both signatures | Ask the engineer | yes |

## 7. Recommended lead

Lead 1, because it answers who signed.

## 8. Decision

Lead: 1
Decided by: the maintainer on 2026-11-08
"""

DOC = """# LATENT TRACE

## Riverbend: the change orders

**Prepared for the Northmarch Ledger · Briefing 3 · November 8, 2026**

*One engineer signed both change orders.*

<!-- meta: label=BRIEFING; series=Riverbend; number=3; published=2026-11-08; asof=2026-11-08; version=1.0 -->

## What matters

### The engineer signed both change orders
<!-- q: Q1 -->

**One engineer signed both orders [Primary, the orders].** No council vote appears.

**Reporting history.** Published: the award (The Gazette). Earlier in this series: the contract (Briefing 2). New here: both signatures.

## 01 Who signed?

### One engineer signed

Text.

## Previously reported

| Finding | Reported by | Date | URL | Coverage | What this package adds |
| --- | --- | --- | --- | --- | --- |
| The signatures | none located: two searches | | | none located | The orders |
"""


def _codes(items):
    return [c for c, _ in items]


def test_a_memo_answering_the_editor_s_question_is_clean():
    assert fm.check(MEMO, partner_briefing=True, editor=True) == []
    assert fm.editor_faults(MEMO) == []


def test_a_memo_without_the_partner_s_standing_interest_fails():
    gone = MEMO.replace("Who at the parish steered money to the levee contractor, and anything improper connected to it.\n", "")
    assert _codes(fm.editor_faults(gone)) == ["finding_memo_interest"]


def test_a_comment_alone_is_not_a_standing_interest():
    gone = MEMO.replace("Who at the parish steered money to the levee contractor, and anything improper connected to it.",
                        "<!-- in the maintainer's words -->")
    assert _codes(fm.editor_faults(gone)) == ["finding_memo_interest"]


def test_candidate_leads_must_separate_published_earlier_and_new():
    old_shape = MEMO.replace("| Published | Earlier in this series | New here |", "| Novelty | Coverage | Notes |")
    assert _codes(fm.editor_faults(old_shape)) == ["finding_memo_history"]
    blank = MEMO.replace("| The contract (Briefing 2) | Both signatures |", "| The contract (Briefing 2) |  |")
    assert _codes(fm.editor_faults(blank)) == ["finding_memo_history"]


def test_the_coverage_search_must_reach_past_us_english_press():
    us_only = MEMO.replace("| Spanish-language press | Eastvale Courier | One | Nothing on the contract |\n",
                           "| United States | Harbor Times | One | Nothing |\n")
    assert _codes(fm.editor_faults(us_only)) == ["finding_memo_reported"]
    gone = MEMO.replace("## Already reported", "## Not this heading")
    assert _codes(fm.editor_faults(gone)) == ["finding_memo_reported"]


def test_the_gate_binds_from_its_date_and_leaves_shipped_briefings_alone(tmp_path):
    md = tmp_path / "Riverbend_Briefing_3.md"
    md.write_text(DOC, encoding="utf-8")
    bare = MEMO.replace("## The partner's standing interest", "## Not this heading")
    fm.memo_path(md).write_text(bare, encoding="utf-8")
    fails, _ = fm.gate_for(md, DOC)
    assert "finding_memo_interest" in _codes(fails)
    shipped = DOC.replace("published=2026-11-08", "published=2026-11-06")
    assert not fm.editor_bound(shipped)
    fails, _ = fm.gate_for(md, shipped)
    assert "finding_memo_interest" not in _codes(fails)


def test_a_non_partner_document_owes_none_of_this():
    assert not fm.editor_bound(DOC.replace("label=BRIEFING", "label=REPORT"))


def test_the_front_credits_each_fact_beside_it_and_owes_no_history_line():
    # the maintainer, 2026-11-11: the recurring history sentences are cut and attribution stays beside each fact
    assert dl.front_history(dl.parse(DOC)) == []
    bare = DOC.replace("**Reporting history.** Published: the award (The Gazette). Earlier in this series: the contract (Briefing 2). New here: both signatures.\n", "")
    assert bare != DOC and dl.front_history(dl.parse(bare)) == []
    half = DOC.replace(" New here: both signatures.", "")                 # a labelled line with parts filled is a credit
    assert dl.front_history(dl.parse(half)) == []
    no_earlier = DOC.replace(" Earlier in this series: the contract (Briefing 2).", "")
    assert dl.front_history(dl.parse(no_earlier)) == []
    split = DOC.replace(" New here: both signatures.", "\n\nNew here: both signatures.")   # the claim's paragraph names no one
    assert _codes(dl.front_history(dl.parse(split))) == ["front_coverage_unsupported"]
    assert "front_history" not in dl.WARN_LINTS


def test_a_numbered_front_finding_is_read_on_its_own_lines():
    numbered = DOC.replace("### The engineer signed both change orders\n<!-- q: Q1 -->\n\n"
                           "**One engineer signed both orders [Primary, the orders].** No council vote appears.\n\n"
                           "**Reporting history.** Published: the award (The Gazette). Earlier in this series: the "
                           "contract (Briefing 2). New here: both signatures.\n",
                           "1. **One engineer signed both orders [Primary, the orders].** No council vote appears.\n")
    assert numbered != DOC
    assert dl.front_history(dl.parse(numbered)) == []
    claimed = numbered.replace("No council vote appears.\n", "No council vote appears.\nBoth signatures are new here.\n")
    assert _codes(dl.front_history(dl.parse(claimed))) == ["front_coverage_unsupported"]


def test_the_front_history_lint_binds_only_under_the_gate(tmp_path):
    md = tmp_path / "Riverbend_Briefing_3.md"
    claimed = DOC.replace(LINE, "Both signatures are new here.")
    md.write_text(claimed, encoding="utf-8")
    fm.memo_path(md).write_text(MEMO, encoding="utf-8")
    bound = next(r for r in dl.lint(claimed, md_path=md) if r.name == "front_history")
    assert _codes(bound.violations) == ["front_coverage_unsupported"]
    shipped = claimed.replace("published=2026-11-08", "published=2026-11-06")
    assert next(r for r in dl.lint(shipped, md_path=md) if r.name == "front_history").violations == []


def test_coverage_says_none_located_and_novel_is_flagged_from_the_date():
    assert dl.prior_coverage(dl.parse(DOC)) == []
    novel = DOC.replace("| none located | The orders |", "| novel | The orders |")
    assert _codes(dl.prior_coverage(dl.parse(novel))) == ["prior_coverage_novel"]
    assert "prior_coverage_novel" in dl.WARN_LINT_KINDS
    assert dl.prior_coverage(dl.parse(novel.replace("published=2026-11-08", "published=2026-10-22"))) == []


# ---- an outside editor's second read of one briefing ----------------------------------------------------------
# The labelled line, repeated across six front sections, read as a template. One plain sentence that keeps the three
# apart does the same work: "The Gazette published the award and Briefing 2 gave the contract; both signatures are
# new here." The gate accepts it, and still refuses a template left empty.

LINE = "**Reporting history.** Published: the award (The Gazette). Earlier in this series: the contract (Briefing 2). New here: both signatures."
BRIEFING_TEMPLATE = _ROOT / "tools" / "lt_doc_template" / "briefing.md"


def _history(line):
    return dl.front_history(dl.parse(DOC.replace(LINE, line)))


def test_one_plain_sentence_still_passes_where_it_is_used():
    assert LINE in DOC
    for line in ("The Gazette published the award and Briefing 2 gave the contract; both signatures are new here.",
                 "New here: both signatures. Briefing 2 gave the contract, and The Gazette published the award.",
                 "No matching coverage located in three searches on November 7; Briefing 2 gave the contract; both "
                 "signatures are new here.",
                 "**Reporting history.** Published: no matching coverage located in the same searches. Earlier in this "
                 "series: nothing. New here: the parish file read in full."):
        assert _history(line) == [], line


def test_an_empty_template_or_a_run_together_line_fails():
    for line in ("**Reporting history.** Published: ... Earlier in this series: ... New here: ...",
                 "**Reporting history.** Published: . Earlier in this series: . New here: .",
                 "**Reporting history.** Published: TBD. Earlier in this series: TBD. New here: TBD.",
                 "**Reporting history.** Published: nothing. Earlier in this series: nothing. New here: nothing.",
                 "**Reporting history.** Published: … Earlier in this series: … New here: …",
                 "**Reporting history.**"):
        assert _codes(_history(line)) == ["front_history_empty"], line
    # a template run together or filled with placeholders claims "new here" with no outlet behind it
    for line in ("Published, earlier in this series and new here: both signatures.",
                 "**Reporting history.** [Outlet] published [what]; Briefing [N] gave [what]; [what] is new here.",
                 "**Reporting history.** <outlet> published <what>. Briefing 2 gave <what>. <what> is new here."):
        assert _codes(_history(line)) == ["front_coverage_unsupported"], line


def test_the_briefing_template_shows_the_second_read():
    text = BRIEFING_TEMPLATE.read_text(encoding="utf-8")
    doc = dl.parse(text)
    assert dl.front_history(doc) == [] and dl.front_history_repeats(doc) == []
    front = text.split("## What matters", 1)[1].split("\n## ", 1)[0]
    assert "Earlier in this series:" not in front and "Next:" not in front
    assert "new here" not in front.lower()                                      # the comparison is the annex's
    assert "The Riverbend Gazette reported the award" in front                  # the credit sits beside the fact
    assert not [ln for ln in front.splitlines() if ln.startswith(">")]          # no box restating the front
    assert "come first" not in text and "in that order" not in text
    assert doc.dek and "change order" in doc.dek.lower().split(".")[0]          # the installment's own records lead
    prior = text.split("## Previously reported", 1)[1].split("## Source ledger", 1)[0]
    assert "| Standing of the addition |" in prior and "| Coverage |" not in prior and "| URL |" not in prior
    assert dl.prior_coverage(doc) == []


NARROW = """| Finding | Reported (publisher, date, link) | What this package adds | Standing of the addition |
| --- | --- | --- | --- |
| The award | The Gazette, February 14, 2026, [example.org/gazette](https://example.org/gazette) | The formation date | Addition from the record; under-reported |
| The signatures | none located: two searches, November 7, 2026 | The orders | No matching coverage located |
"""
WIDE = """| Finding | Reported by | Date | URL | Coverage | What this package adds |
| --- | --- | --- | --- | --- | --- |
| The signatures | none located: two searches | | | none located | The orders |
"""


def test_previously_reported_folds_publisher_date_and_link_into_one_cell():
    assert WIDE in DOC
    narrow = DOC.replace(WIDE, NARROW)
    assert dl.prior_coverage(dl.parse(narrow)) == []
    no_verdict = narrow.replace("Addition from the record; under-reported", "Addition from the record")
    assert _codes(dl.prior_coverage(dl.parse(no_verdict))) == ["prior_coverage_shape"]
    novel = narrow.replace("Addition from the record; under-reported", "Addition from the record; novel")
    assert _codes(dl.prior_coverage(dl.parse(novel))) == ["prior_coverage_novel"]
    no_link = narrow.replace(", [example.org/gazette](https://example.org/gazette)", "")
    assert _codes(dl.prior_coverage(dl.parse(no_link))) == ["prior_coverage_shape"]


def test_a_partner_briefing_owes_no_closing_box():
    assert not [r for r in dl.lint(DOC) if r.name == "bottom_line" and r.violations]
    report = DOC.replace("label=BRIEFING", "label=REPORT")
    assert "bottom_line_missing" in _codes(next(r for r in dl.lint(report) if r.name == "bottom_line").violations)


# ---- the maintainer, 2026-11-11, on an outside editor's read of a briefing's page one -----------------------------------------
# What other outlets reported is worth stating once, as a secondary point and never as the focus. The front credits each fact where it states it, with a chip or a named
# publisher; the comparison is made once, in the annex's "Previously reported" table. The three-part sentence is
# optional and warns when it recurs. A claim that something is new or unreported still owes a named search or outlet.

SECOND = """### The award went to a company formed seven days before the vote
<!-- q: Q1 -->

The council voted 5 to 0 on February 15 to award the contract to a company formed on February 8 [Primary, the minutes and the registry filing]. The Gazette reported the award on February 14 [Secondary, the Gazette]. The parish bid file would show when the work was advertised.

"""
TWO = DOC.replace("## 01 Who signed?", SECOND + "## 01 Who signed?")
ATTRIBUTED = TWO.replace(LINE + "\n\n", "")


def test_a_front_with_credits_beside_each_fact_and_no_history_sentence_passes(tmp_path):
    assert ATTRIBUTED != TWO and LINE not in ATTRIBUTED
    doc = dl.parse(ATTRIBUTED)
    assert len(dl.front_sections(doc)) == 2
    assert dl.front_history(doc) == [] and dl.front_history_repeats(doc) == []
    md = tmp_path / "Riverbend_Briefing_3.md"
    md.write_text(ATTRIBUTED, encoding="utf-8")
    fm.memo_path(md).write_text(MEMO, encoding="utf-8")
    results = {r.name: r.violations for r in dl.lint(ATTRIBUTED, md_path=md)}
    assert results["front_history"] == [] and results["front_history_repeats"] == []


def _second(text):
    return dl.front_history(dl.parse(ATTRIBUTED.replace("The parish bid file would show when the work was advertised.", text)))


def test_a_coverage_claim_with_no_named_search_or_outlet_fails():
    for claim in ("The formation date is new here.",
                  "The formation date is unreported.",
                  "The formation date has not been reported.",
                  "This briefing is the first to identify the formation date.",
                  "The formation date is shown here for the first time."):
        found = [f for f in dl.front_history(dl.parse(ATTRIBUTED.replace(
            "The council voted 5 to 0 on February 15 to award the contract to a company formed on February 8 [Primary, the "
            "minutes and the registry filing]. The Gazette reported the award on February 14 [Secondary, the Gazette].",
            "The council voted 5 to 0 on February 15 to award the contract to a company formed on February 8 [Primary, the "
            "minutes and the registry filing]. " + claim)))]
        assert _codes(found) == ["front_coverage_unsupported"], claim
    # the same claim passes beside an outlet, a search or the annex's table, in its own paragraph
    for backed in ("The formation date is new here.",                                     # The Gazette is named above
                   "No matching coverage located in three searches on November 7; the formation date is new here."):
        assert _second(backed) == [], backed
    assert dl.coverage_fault("The engineer's role is unreported.") == "unreported"
    assert dl.coverage_fault("The engineer's role is unreported (annex, 'Previously reported').") is None
    # a series pointer is not an outlet
    lone = DOC.replace(LINE, "Briefing 2 gave the contract; both signatures are new here.")
    assert _codes(dl.front_history(dl.parse(lone))) == ["front_coverage_unsupported"]
    assert dl.coverage_fault("The engineer met the contractor for the first time in 2019.") is None


def test_a_published_fact_credited_to_no_one_fails():
    for vague in ("It was reported in June that the company had no other contract.",
                  "Media reported that the company had no other contract.",
                  "The company reportedly had no other contract.",
                  "Local media reported that the company had no other contract."):
        assert _codes(_second(vague)) == ["front_credit_unnamed"], vague
    for named in ("The Gazette reported in June that the company had no other contract.",
                  "It was reported by The Gazette in June that the company had no other contract.",
                  "The company reportedly had no other contract [Secondary, the Gazette].",
                  "It was reported in the Gazette that the company had no other contract."):
        assert _second(named) == [], named
    assert dl.credit_fault("the published terms leave the reported destination unnamed.") is None


def test_a_front_section_that_credits_no_source_fails():
    bare = ATTRIBUTED.replace(" [Primary, the minutes and the registry filing]. The Gazette reported the award on "
                              "February 14 [Secondary, the Gazette].", ".")
    assert bare != ATTRIBUTED
    found = dl.front_history(dl.parse(bare))
    assert _codes(found) == ["front_credit_missing"] and "award went to a company" in found[0][1]


def test_the_history_sentence_repeated_across_sections_warns(tmp_path):
    repeated = TWO.replace("The parish bid file would show when the work was advertised.",
                           "The parish bid file would show when the work was advertised.\n\nThe Gazette published the "
                           "award and Briefing 2 gave the contract; the formation date is new here.")
    assert repeated != TWO
    doc = dl.parse(repeated)
    assert dl.front_history(doc) == []                                          # each sentence is backed
    found = dl.front_history_repeats(doc)
    assert _codes(found) == ["front_history_repeated"] and "2 front sections" in found[0][1]
    assert dl.front_history_repeats(dl.parse(DOC)) == []                         # once on the front is no fault
    assert "front_history_repeats" in dl.WARN_LINTS and "front_history_repeated" in dl.WARN_LINT_KINDS
    md = tmp_path / "Riverbend_Briefing_3.md"
    md.write_text(repeated, encoding="utf-8")
    fm.memo_path(md).write_text(MEMO, encoding="utf-8")
    results = {r.name: r.violations for r in dl.lint(repeated, md_path=md)}
    assert results["front_history"] == [] and _codes(results["front_history_repeats"]) == ["front_history_repeated"]
    unbound = next(r for r in dl.lint(repeated) if r.name == "front_history_repeats")          # no path, no gate
    assert unbound.violations == []
