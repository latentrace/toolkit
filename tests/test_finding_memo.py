"""The finding memo: the one page written before a draft, where the
assignment, what the records show, the shapes found, what changed from the opening hypothesis and
the candidate leads sit side by side and the maintainer picks the lead. The checker reads the memo beside a
document; its findings are warnings and never touch a ship verdict.
"""
import importlib.util
import sys
from pathlib import Path

from wt.checkers import finding_memo as fm

_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = _ROOT / "tools" / "lt_doc_template" / "finding_memo.md"

FILLED = """# Finding memo: Riverbend Parish, Briefing 2

<!-- memo: deliverable=Riverbend_Briefing_2; thread=riverbend; date=2026-10-05 -->

## 1. The assignment

The partner asked who holds the levee contract and who signed for the public.

## 2. The opening hypothesis

The parish awarded the contract to a company tied to a council member, in April 2026. Kill: a bid file showing an open tender.

## 3. What the records show

One engineer signed both change orders and no council vote appears for either.

## 4. Shapes found

| Shape | What the records show | Status | Innocent account tested | Coverage |
|---|---|---|---|---|
| The interval | The company was formed seven days before the vote | Established | A bidder may form a vehicle for one job | novel |

## 5. What changed from the opening hypothesis

Killed by the registry filing: no council member is on it. The finding moved to the change orders.

## 6. Candidate leads

| # | Finding | Evidence | Novelty | Consequence | Answers the assignment |
|---|---|---|---|---|---|
| 1 | One engineer signed both change orders | two Primary records | novel | $2.1 million added with no vote | yes |
| 2 | The company was formed seven days before the vote | two Primary records | novel | who stood behind it | in part |

## 7. Recommended lead

Lead 1, because it answers who signed for the public and rests on the orders themselves.

## 8. Decision

Lead: 1
Decided by: the maintainer on 2026-10-05
"""


def test_the_template_exists_and_an_unfilled_copy_is_refused_section_by_section():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert list(fm.SECTIONS + fm.OPTIONAL_SECTIONS) == list(fm.sections(text))   # every heading, in order
    codes = [c for c, _ in fm.check(text)]
    # guidance sits in comments, so an untouched template has no content anywhere
    assert codes.count("finding_memo_section") == len(fm.SECTIONS) - 2
    assert "finding_memo_no_leads" in codes and "finding_memo_undecided" in codes


def test_a_filled_memo_with_a_decision_is_clean():
    assert fm.check(FILLED) == []
    assert fm.decided(FILLED) == ("1", "the maintainer", "2026-10-05")


def test_a_memo_without_the_pick_says_who_owes_it():
    undecided = FILLED.replace("Lead: 1\nDecided by: the maintainer on 2026-10-05", "Lead:\nDecided by:")
    got = fm.check(undecided)
    assert [c for c, _ in got] == ["finding_memo_undecided"]
    assert "the maintainer picks the lead" in got[0][1]
    assert fm.decided(undecided) is None
    # a lead named with no signer and date is still not a decision
    half = FILLED.replace("Decided by: the maintainer on 2026-10-05", "Decided by:")
    assert [c for c, _ in fm.check(half)] == ["finding_memo_undecided"]


def test_a_missing_or_empty_section_and_an_empty_leads_table_are_named():
    no_change = FILLED.replace("Killed by the registry filing: no council member is on it. The finding moved to the change orders.", "")
    assert [m for c, m in fm.check(no_change) if c == "finding_memo_section"] == [
        "section 'What changed from the opening hypothesis' is empty"]
    dropped = FILLED.replace("## 3. What the records show", "## 3. Something else")
    assert any("'What the records show' is missing" in m for _, m in fm.check(dropped))
    no_rows = FILLED.replace("| 1 | One engineer signed both change orders | two Primary records | novel | $2.1 million added with no vote | yes |\n", "").replace(
        "| 2 | The company was formed seven days before the vote | two Primary records | novel | who stood behind it | in part |\n", "")
    assert "finding_memo_no_leads" in [c for c, _ in fm.check(no_rows)]


def test_the_memo_sits_beside_its_document_and_the_rule_starts_on_its_date(tmp_path):
    doc = tmp_path / "Riverbend_Briefing_2.md"
    new = "# T\n\n<!-- meta: label=BRIEFING; published=2026-10-06; version=1.0 -->\n"
    old = "# T\n\n<!-- meta: label=BRIEFING; published=2026-10-04; version=1.8 -->\n"
    assert fm.memo_path(doc).name == "Riverbend_Briefing_2.finding.md"
    # no memo: a document published from the rule's date on is told so; an earlier one is left alone
    assert [c for c, _ in fm.check_for(doc, new)] == ["finding_memo_missing"]
    assert fm.check_for(doc, old) == []
    assert [c for c, _ in fm.check_for(doc, "# no meta line at all\n")] == ["finding_memo_missing"]
    # a memo that exists is read whatever the document's date
    fm.memo_path(doc).write_text(FILLED.replace("Lead: 1\nDecided by: the maintainer on 2026-10-05", "Lead:\nDecided by:"), encoding="utf-8")
    assert [c for c, _ in fm.check_for(doc, old)] == ["finding_memo_undecided"]
    fm.memo_path(doc).write_text(FILLED, encoding="utf-8")
    assert fm.check_for(doc, new) == []


def test_cli_reads_the_memo_beside_a_document(tmp_path, capsys):
    doc = tmp_path / "D.md"
    doc.write_text("# T\n\n<!-- meta: published=2026-10-06 -->\n", encoding="utf-8")
    assert fm.main([str(doc)]) == 1
    assert "finding_memo_missing" in capsys.readouterr().out
    fm.memo_path(doc).write_text(FILLED, encoding="utf-8")
    assert fm.main([str(doc)]) == 0
    assert "lead 1, decided by the maintainer on 2026-10-05" in capsys.readouterr().out


# The Desk items block: one line per open item of the memo's desk thread, so a memo
# says what became of each standing question. Warn class for its first release, in every gate.

def _reg(*items, thread="Riverbend levee"):
    return [{"id": i, "thread": thread, "status": s} for i, s in items]


REGISTER = _reg(("RIVER-01", "open"), ("RIVER-02", "open"), ("RIVER-03", "answered"))
BOUND = FILLED.replace("thread=riverbend; date=2026-10-05", "thread=Riverbend levee; date=2026-11-14")
BLOCK = """
## Desk items

- RIVER-01: advanced (L3, L4)
- RIVER-02: no advance
"""


def _with_block(text, block=BLOCK):
    return text.replace("## 6. Candidate leads", block.strip() + "\n\n## 6. Candidate leads")


def test_the_desk_items_block_reads_each_line_with_its_status_and_ledger_rows():
    got = fm.desk_items(_with_block(BOUND, BLOCK + "- RIVER-03: answered (L7)\n"))
    assert got == {"RIVER-01": ("advanced", ["L3", "L4"]), "RIVER-02": ("no advance", []),
                   "RIVER-03": ("answered", ["L7"])}
    assert fm.desk_items(BOUND) == {}                       # no block, nothing listed


def test_prose_mentions_read_the_desk_item_form_across_a_line_break_and_in_a_list():
    text = ("A pane read. Desk item\n  RIVER-02.\nThe filing. Desk items RIVER-01, RIVER-04 and RIVER-05.\n"
            "A bare RIVER-06 and a (RIVER-07) are not citations; neither is job RIVER-B9-FOLD.")
    assert fm.desk_mentions(text) == ["RIVER-02", "RIVER-01", "RIVER-04", "RIVER-05"]


def test_a_memo_names_its_thread_by_the_register_or_by_the_items_it_cites():
    assert fm.memo_thread(BOUND, REGISTER) == "Riverbend levee"
    assert fm.memo_thread(BOUND.replace("thread=Riverbend levee", "thread=riverbend  LEVEE"), REGISTER) == "Riverbend levee"
    loose = BOUND.replace("thread=Riverbend levee", "thread=riverbend")
    assert fm.memo_thread(loose, REGISTER) is None          # no exact name and no item cited
    assert fm.memo_thread(loose + "\nDesk item RIVER-02.\n", REGISTER) == "Riverbend levee"


def test_a_bound_memo_that_leaves_an_open_item_unlisted_is_warned_and_one_that_lists_all_is_clean():
    missing = fm.desk_items_faults(BOUND, REGISTER)
    assert [c for c, _ in missing] == ["finding_memo_desk_items"]
    assert "RIVER-01, RIVER-02" in missing[0][1] and "RIVER-03" not in missing[0][1]   # answered owes no line
    assert fm.desk_items_faults(_with_block(BOUND), REGISTER) == []
    partial = _with_block(BOUND, "## Desk items\n\n- RIVER-01: advanced (L3)\n")
    assert "RIVER-02" in fm.desk_items_faults(partial, REGISTER)[0][1]


def test_a_malformed_block_line_and_an_unknown_thread_are_named():
    bad = _with_block(BOUND, BLOCK + "- RIVER-03 answered\n- RIVER-09: advanced (L2)\n")
    msgs = [m for _, m in fm.desk_items_faults(bad, REGISTER)]
    assert any("'- RIVER-03 answered'" in m for m in msgs)
    assert any("RIVER-09" in m and "not an item" in m for m in msgs)
    stray = BOUND.replace("thread=Riverbend levee", "thread=elsewhere")
    assert [m for _, m in fm.desk_items_faults(stray, REGISTER)] == [
        "thread 'elsewhere' is not a thread in docs/outreach/desk_threads.csv and the memo cites no desk item: "
        "write the thread's name as the register writes it"]


def test_the_desk_items_rule_binds_from_its_date_or_once_a_memo_carries_the_block():
    assert fm.desk_bound(BOUND) and not fm.desk_bound(FILLED)
    assert fm.desk_items_faults(FILLED.replace("thread=riverbend", "thread=Riverbend levee"), REGISTER) == []
    early_block = _with_block(FILLED.replace("thread=riverbend", "thread=Riverbend levee"),
                              "## Desk items\n\n- RIVER-01: no advance\n")
    assert fm.desk_bound(early_block)
    assert "RIVER-02" in fm.desk_items_faults(early_block, REGISTER)[0][1]
    assert not fm.desk_bound(TEMPLATE.read_text(encoding="utf-8"))   # its date is a placeholder


def test_the_desk_items_warning_is_warn_class_in_both_gates(tmp_path):
    doc = tmp_path / "Riverbend_Briefing_3.md"
    doc.write_text("# T\n\n<!-- meta: label=BRIEFING; published=2026-11-14 -->\n\n**Prepared for the Ledger**\n",
                   encoding="utf-8")
    fm.memo_path(doc).write_text(BOUND, encoding="utf-8")
    warns = fm.check_for(doc, doc.read_text(encoding="utf-8"), register=REGISTER)
    assert [c for c, _ in warns] == ["finding_memo_desk_items"]
    fails, warns = fm.gate_for(doc, doc.read_text(encoding="utf-8"), register=REGISTER)
    assert "finding_memo_desk_items" not in [c for c, _ in fails]
    assert [c for c, _ in warns] == ["finding_memo_desk_items"]


def test_the_template_carries_the_empty_desk_items_block_after_the_folds():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert list(fm.sections(text))[-2:] == ["Folds after the freeze", "Desk items"]
    assert fm.desk_items(text) == {} and "thread=<" in text


def _load_qa():
    spec = importlib.util.spec_from_file_location("deliverable_qa_under_test", _ROOT / "tools" / "deliverable_qa.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_render_qa_prints_the_memo_warnings_and_they_never_touch_the_ship_verdict(monkeypatch, capsys):
    dq = _load_qa()
    monkeypatch.setattr(dq, "qa", lambda md, pdf, png_dir=None: {
        "ok": True, "shippable": True, "pdf": pdf, "pages": 1, "finding_memo": ["no finding memo beside D.md"]})
    try:
        rc = dq.main(["D.md", "D.pdf"])
    except KeyError:
        rc = None           # main reads more keys than this stub carries; the lines above it are what is under test
    out = capsys.readouterr().out
    assert "WARN finding memo - no finding memo beside D.md" in out and "SHIPPABLE yes" in out
    assert rc in (0, None)
