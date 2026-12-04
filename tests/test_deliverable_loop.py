"""The partner-briefing rules, as gates. Each test here is red on a rejected front (the first two drafts) and green on the
front the editor accepted (the third). The copies under tests/fixtures/deliverable_loop/ are an invented procurement story in the demo
case's region, and keep only the shape each gate reads. A gate that would need the accepted words changed is a wrong gate.
"""
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from wt.checkers import deliverable as dl
from wt.checkers import finding_memo as fm
from wt.checkers import judge as jd
from tests.lt_render import build_pdf

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures" / "deliverable_loop"
TOOL = ROOT / "tools" / "judge_receipt.py"
TEMPLATE = ROOT / "tools" / "lt_doc_template" / "briefing.md"
def _memo():
    """The fixture memo, read when a test runs (the canary proof imports this file at the base,
    where the fixtures do not exist yet)."""
    return (FX / "d2.finding.md").read_text(encoding="utf-8")


def _load_qa():
    spec = importlib.util.spec_from_file_location("deliverable_qa_loop", ROOT / "tools" / "deliverable_qa.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _place(tmp_path, version, memo="", text=None):
    """A fixture copied into tmp_path with the memo beside it under its stem."""
    md = tmp_path / ("d2_v%s.md" % version)
    if text is None:
        shutil.copyfile(FX / ("d2_v%s.md" % version), md)
    else:
        md.write_text(text, encoding="utf-8")
    if memo == "":
        memo = _memo()
    if memo is not None:
        fm.memo_path(md).write_text(memo, encoding="utf-8")
    return md


def _lint(md, name):
    res = {r.name: r for r in dl.lint(md.read_text(encoding="utf-8"), base_dir=md.parent, md_path=md)}
    return res[name].violations


def _codes(violations):
    return [c for c, _ in violations]


# --- 4.2 the memo with the assignment and the maintainer's Decision --------------------------------------------

def test_a_partner_briefing_under_its_date_owes_a_memo_and_a_shipped_one_keeps_its_warning(tmp_path):
    md = _place(tmp_path, "20", memo=None)
    assert fm.partner(md.read_text(encoding="utf-8")) == "the Northmarch Ledger"
    fails, warns = fm.gate_for(md, md.read_text(encoding="utf-8"))
    assert _codes(fails) == ["finding_memo_missing"] and warns == []
    # a briefing published before the rule is never failed retroactively
    shipped = md.read_text(encoding="utf-8").replace("published=2026-11-03", "published=2026-10-07")
    assert not fm.gated(shipped)
    fails, warns = fm.gate_for(tmp_path / "shipped.md", shipped)
    assert fails == [] and _codes(warns) == ["finding_memo_missing"]


def test_the_assignment_is_a_table_of_the_partner_s_questions_with_tiers(tmp_path):
    md = _place(tmp_path, "20")
    assert fm.gate_for(md, md.read_text(encoding="utf-8")) == ([], [])
    assert [(r["id"], r["tier"]) for r in fm.assignment(_memo())] == [
        ("Q1", 1), ("Q2", 1), ("Q3", 1), ("Q4", 2), ("Q5", 3), ("Q6", 3)]
    head, rest = _memo().split("## 2. The opening hypothesis")
    prose = head.split("## 1. The assignment")[0] + ("## 1. The assignment\n\nThe partner asked six questions about "
                                                    "the estimate, the soundings, TIDEBOOK, the surety, Gull Bank and the commissioners.\n\n")
    fm.memo_path(md).write_text(prose + "## 2. The opening hypothesis" + rest, encoding="utf-8")
    fails, _ = fm.gate_for(md, md.read_text(encoding="utf-8"))
    assert _codes(fails) == ["finding_memo_assignment"]
    no_tier = _memo().replace("| Q4 | Is the surety behind Thornbury Dredging's bond licensed in Northmarch? | 2 |",
                           "| Q4 | Is the surety behind Thornbury Dredging's bond licensed in Northmarch? |  |")
    assert [m for _, m in fm.check(no_tier, partner_briefing=True)] == ["Q4 has no tier (1 = what the partner's own text puts first; emphasis inside one item ranks nothing across items)"]


def test_an_undecided_memo_fails_a_partner_briefing(tmp_path):
    md = _place(tmp_path, "20", memo=_memo().replace("Lead: 1\nDecided by: the maintainer on 2026-10-30", "Lead:\nDecided by:"))
    fails, _ = fm.gate_for(md, md.read_text(encoding="utf-8"))
    assert _codes(fails) == ["finding_memo_undecided"]


# --- 4.3 the frame gate and the needle table ---------------------------------------------------------

@pytest.mark.parametrize("version", ["11", "12"])
def test_the_v11_and_v12_fronts_drop_three_questions(tmp_path, version):
    got = _lint(_place(tmp_path, version), "front_frame")
    assert _codes(got) == ["front_question_absent"] * 3
    assert [m.split(":")[1].split()[0] for _, m in got] == ["Q3", "Q5", "Q6"]


def test_jkr_s_v20_front_passes_the_frame_gate_and_the_three_item_cap_lifts(tmp_path):
    md = _place(tmp_path, "20")
    assert _lint(md, "front_frame") == []
    assert _lint(md, "decision_layer") == []
    # without the memo the cap still binds, and it now counts the sections the maintainer wrote, not zero
    alone = tmp_path / "alone" / "d2_v20.md"
    alone.parent.mkdir()
    shutil.copyfile(md, alone)
    assert [m for _, m in _lint(alone, "decision_layer")] == [
        "L11: 8 finding(s); at most 3, ordered by evidentiary significance"]


def test_an_untagged_section_an_unknown_id_and_a_low_tier_opening_each_fail(tmp_path):
    gold = (FX / "d2_v20.md").read_text(encoding="utf-8")
    untagged = _place(tmp_path, "20", text=gold.replace("<!-- q: Q4 -->\n", "", 1))
    assert set(_codes(_lint(untagged, "front_frame"))) == {"front_untagged", "front_question_absent"}
    sub = tmp_path / "unknown"
    sub.mkdir()
    unknown = _place(sub, "20", text=gold.replace("<!-- q: Q6 -->", "<!-- q: Q6, Q9 -->", 1))
    assert _codes(_lint(unknown, "front_frame")) == ["front_unknown_question"]
    sub = tmp_path / "low"
    sub.mkdir()
    low = gold.replace("<!-- q: Q3, Q1 -->", "<!-- q: Q4 -->", 1).replace("<!-- q: Q4 -->\n\nBefore 2024", "<!-- q: Q4, Q3 -->\n\nBefore 2024", 1)
    assert _codes(_lint(_place(sub, "20", text=low), "front_frame")) == ["front_first_not_top_tier"]


def test_a_no_advance_line_carries_a_question_onto_the_front(tmp_path):
    v12 = (FX / "d2_v12.md").read_text(encoding="utf-8")
    at = v12.index("<!-- band: dark -->\n> The two notices")
    lines = "".join("No advance on %s since Briefing 1.\n\n" % q for q in ("Q3", "Q5", "Q6"))
    md = _place(tmp_path, "12", text=v12[:at] + lines + v12[at:])
    assert _lint(md, "front_frame") == []


def test_the_needle_table_reads_the_front_and_the_chapter_marks(tmp_path):
    dq = _load_qa()
    rows = {r["id"]: r for r in dq.needle_rows(dl.parse((FX / "d2_v20.md").read_text(encoding="utf-8")),
                                                fm.assignment(_memo()))}
    assert rows["Q5"]["front"].startswith("A Gull Bank dumping licence") and rows["Q5"]["chapters"] == ["04"]
    assert "Aldwick Pilot Office" in rows["Q5"]["next"]
    assert rows["Q3"]["front"] == "The TIDEBOOK entries read deeper than the soundings at three stations" and rows["Q3"]["chapters"] == ["02"]
    absent = {r["id"]: r for r in dq.needle_rows(dl.parse((FX / "d2_v12.md").read_text(encoding="utf-8")),
                                                  fm.assignment(_memo()))}
    assert [q for q, r in absent.items() if r["front"] == "ABSENT"] == ["Q3", "Q5", "Q6"]


def test_the_renderer_drops_the_q_mark_and_the_page_text_is_unchanged(tmp_path):
    pytest.importorskip("reportlab")
    pymupdf = pytest.importorskip("pymupdf")
    tagged = TEMPLATE.read_text(encoding="utf-8")          # the template tags each answers-page section
    plain = "".join(ln for ln in tagged.splitlines(keepends=True) if not dl.QUESTION_MARK.match(ln))
    assert [tagged.count("<!-- q: Q%d -->" % n) for n in (1, 2, 3)] == [1, 1, 1] and "<!-- q:" not in plain
    texts = {}
    for name, body in (("plain", plain), ("tagged", tagged)):
        src = tmp_path / ("%s.md" % name)
        src.write_text(body, encoding="utf-8")
        for f in TEMPLATE.parent.iterdir():
            if f.suffix in (".png", ".csv"):
                shutil.copyfile(f, tmp_path / f.name)
        r = build_pdf(str(src), str(tmp_path / ("%s.pdf" % name)))
        assert r.returncode == 0, r.stderr[-400:]
        with pymupdf.open(str(tmp_path / ("%s.pdf" % name))) as d:
            texts[name] = [p.get_text() for p in d]
    assert texts["tagged"] == texts["plain"]
    assert not any("q: Q1" in t for t in texts["tagged"])


# --- 4.4 the reader's record -------------------------------------------------------------------------

READER = """READER'S PASS: d2_v20.md
| Q | Grade | New since Briefing 1 | Strongest record on the front |
|---|---|---|---|
| Q1 | answered | the added volume, by basin | yes |
| Q2 | partial | one signature on five sheets | yes |
| Q3 | answered | the tide ledger, station by station | yes |
| Q4 | answered | the insurance register | yes |
| Q5 | partial | the barge log | yes |
| Q6 | answered | the register of interests | yes |
VERDICT: publish
"""


def test_render_qa_refuses_a_partner_briefing_with_no_reader_record_and_a_changed_front_stales_it(tmp_path):
    md = _place(tmp_path, "20")
    rows = fm.assignment(_memo())
    text = md.read_text(encoding="utf-8")
    assert _codes(jd.reader_check(md, text, rows)) == ["reader_missing"]
    jd.write_reader(md, text, READER, reviewer="judge subagent", day="2026-11-03")
    assert jd.reader_check(md, text, rows) == []
    body = text.replace("Ashby's own sheets describe calm water", "Ashby's sheets describe calm water", 1)
    assert body != text and jd.reader_check(md, body, rows) == []          # a body edit leaves the front alone
    front = text.replace("Corwin Ashby has run Ashby Hydrographic alone since 2019.",
                         "Corwin Ashby has run Ashby Hydrographic since 2019.", 1)
    assert front != text and _codes(jd.reader_check(md, front, rows)) == ["reader_stale"]


def test_a_tier1_question_graded_weak_holds_until_jkr_overrides_and_a_skipped_one_is_named(tmp_path):
    md = _place(tmp_path, "20")
    rows, text = fm.assignment(_memo()), md.read_text(encoding="utf-8")
    weak = READER.replace("| Q3 | answered |", "| Q3 | weak |").replace("| Q6 | answered | the register of interests | yes |\n", "")
    jd.write_reader(md, text, weak, reviewer="judge subagent", day="2026-11-03")
    got = jd.reader_check(md, text, rows)
    assert _codes(got) == ["reader_incomplete", "reader_tier1_weak"] and "Q6" in got[0][1] and "Q3" in got[1][1]
    p = jd.reader_path(md)
    p.write_text(p.read_text(encoding="utf-8") + "Override: the maintainer on 2026-11-03: TIDEBOOK is answered in chapter 02\n",
                 encoding="utf-8")
    assert _codes(jd.reader_check(md, text, rows)) == ["reader_incomplete"]


def test_the_cli_records_the_reader_s_pass_and_refuses_one_that_grades_nothing(tmp_path):
    md = _place(tmp_path, "20")
    reply = tmp_path / "reader.md"
    reply.write_text(READER, encoding="utf-8")
    r = subprocess.run([sys.executable, str(TOOL), str(md), "--reader", str(reply), "--reviewer", "judge"],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "6 question(s) graded, verdict publish" in r.stdout, r.stdout + r.stderr
    assert jd.load_reader(md)["front_sha256"] == jd.front_digest(md.read_text(encoding="utf-8"))
    reply.write_text("VERDICT: publish\n", encoding="utf-8")
    r = subprocess.run([sys.executable, str(TOOL), str(md), "--reader", str(reply), "--reviewer", "judge"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "grades no question" in r.stdout


# --- 4.5 the freeze and the round budget -------------------------------------------------------------

GATED = ("# LATENT TRACE\n\n## The Aldwick dredging contract\n\n**Prepared for the Northmarch Ledger · Briefing 3 · November 3, 2026**\n\n"
         "<!-- meta: label=BRIEFING; series=Aldwick; number=4; published=2026-11-03; asof=2026-11-03; version=1.0 -->\n\n"
         "## What matters\n\n### A finding\n<!-- q: Q1 -->\n\nText %d.\n")
ROUND = ("#### R1. Briefing L12 | VERDICT: revise | severity: low\n"
         "OFFENDING: \"Text %d.\"\nEDIT: \"Text %d, said plainly.\"\n\nTALLY: verdicts=1 publish=0 revise=1 hold=0\n")


def _round(md, n, *extra):
    md.write_text(GATED % n, encoding="utf-8")
    reply = md.parent / ("round%d.md" % n)
    reply.write_text(ROUND % (n, n), encoding="utf-8")
    return subprocess.run([sys.executable, str(TOOL), str(md), "--findings", str(reply), *extra],
                          capture_output=True, text=True)


def test_round_one_waits_for_jkr_s_decision(tmp_path):
    md = tmp_path / "Briefing_3.md"
    fm.memo_path(md).write_text(_memo().replace("Lead: 1\nDecided by: the maintainer on 2026-10-30", "Lead:\nDecided by:"),
                                encoding="utf-8")
    r = _round(md, 1)
    assert r.returncode == 2 and "round 1 waits for it" in r.stdout
    fm.memo_path(md).write_text(_memo().replace("on 2026-10-30", "on 2026-10-01"), encoding="utf-8")
    assert _round(md, 1).returncode == 0


def test_a_fourth_round_in_one_installment_is_refused_and_jkr_can_allow_it(tmp_path):
    """the partner-briefing rule: the judge is saved for one comprehensive pass of three rounds."""
    md = tmp_path / "Briefing_3.md"
    fm.memo_path(md).write_text(_memo().replace("on 2026-10-30", "on 2026-10-01"), encoding="utf-8")
    for n in range(1, 4):
        assert _round(md, n).returncode == 0
    r = _round(md, 4)
    assert r.returncode == 2 and "this would be round 4 of the installment" in r.stdout and "rounds 1, 2, 3" in r.stdout
    assert "--post-pass" in r.stdout and "fold new research" not in r.stdout
    assert _round(md, 4, "--over-budget", "the annex changed").returncode == 2        # not in the maintainer's name
    assert _round(md, 4, "--over-budget", "the maintainer: the annex changed after the fold").returncode == 0
    assert {r["over_budget"] for r in jd.load_findings(md) if r["round"] == "4"} == {"the maintainer: the annex changed after the fold"}
    assert _round(md, 5).returncode == 2                                                  # five rounds: refused again


def test_a_fold_opens_no_budget_and_a_send_opens_the_next_installment(tmp_path):
    """each fold opened four more rounds, and one briefing drew about 25 passes."""
    md = tmp_path / "Briefing_3.md"
    memo = _memo().replace("on 2026-10-30", "on 2026-10-01")
    for n in range(1, 4):
        md.write_text(GATED % n, encoding="utf-8")
        jd.record_findings(md, GATED % n, ROUND % (n, n), reviewed="2026-10-02")
    assert "round 4 of the installment the Decision (the maintainer) opened on 2026-10-01" in jd.round_budget_refusal(md, memo)
    folded = memo + "\n## 9. Folds after the freeze\n\nFold: the barge log; decided by the maintainer on 2026-10-05 (\"go\")\n"
    assert fm.folds(folded)[-1][2] == "2026-10-05"                       # a trailing quote does not drop it
    assert jd.round_budget_refusal(md, folded)                            # and the fold opens no rounds
    sent = folded + "\nSent: v1.0 to the Northmarch Ledger on 2026-10-03\n"
    assert fm.sent(sent) == [("v1.0 to the Northmarch Ledger", "2026-10-03")]
    assert fm.epochs(sent)[-1][0] == "2026-10-04"
    assert jd.round_budget_refusal(md, sent) == ""
    typo = folded + "\nSent: v1.0 to the Northmarch Ledger on 2026-02-30\n"           # an impossible date: no traceback
    assert fm.sent(typo) == [] and fm.sent_faults(typo) == ["Sent: v1.0 to the Northmarch Ledger on 2026-02-30"]
    assert "carries no calendar date" in jd.round_budget_refusal(md, typo)


def test_a_ready_line_closes_the_installment_and_no_send_is_owed(tmp_path):
    """Sends are not reported to a session, so the line that closes an installment is the
    one the session writes when the version is ready to send."""
    md = tmp_path / "Briefing_3.md"
    memo = _memo().replace("on 2026-10-30", "on 2026-10-01")
    for n in range(1, 4):
        md.write_text(GATED % n, encoding="utf-8")
        jd.record_findings(md, GATED % n, ROUND % (n, n), reviewed="2026-10-02")
    assert jd.round_budget_refusal(md, memo)                              # three rounds spent, no line yet
    ready = memo + "\nReady: v1.0 for the desk on 2026-10-03\n"
    assert fm.ready(ready) == [("v1.0 for the desk", "2026-10-03")] and fm.sent(ready) == []
    assert fm.epochs(ready)[-1] == ("2026-10-04", "after v1.0 for the desk was ready on 2026-10-03")
    assert jd.round_budget_refusal(md, ready) == ""
    both = ready + "Sent: v1.0 to the desk on 2026-10-06\n"            # a kept send line opens no second one
    assert [k for k, _, _ in fm.closed(both)] == ["ready"] and len(fm.epochs(both)) == 2
    later = both + "Ready: the second cut for the desk on 2026-10-20\n"
    assert len(fm.epochs(later)) == 3 and fm.epochs(later)[-1][0] == "2026-10-21"
    typo = memo + "\nReady: v1.0 for the desk on 2026-02-30\n"
    assert fm.ready(typo) == [] and fm.sent_faults(typo) == ["Ready: v1.0 for the desk on 2026-02-30"]
    assert "carries no calendar date" in jd.round_budget_refusal(md, typo)


def test_an_edit_after_the_pass_is_recorded_not_judged_again(tmp_path):
    """the partner-briefing rule: the receipt keeps the digest the pass judged and lists the later edits, and render QA
    and the reader's record accept the listed text, so an edit does not send the author back to
    the judge."""
    md = _place(tmp_path, "20")
    rows, text = fm.assignment(_memo()), md.read_text(encoding="utf-8")
    jd.write(md, text, reviewer="judge subagent", verdicts={"publish": 1, "revise": 0, "hold": 0})
    jd.write_reader(md, text, READER, reviewer="judge subagent", day="2026-11-03")
    edited = text.replace("Corwin Ashby has run Ashby Hydrographic alone since 2019.",
                          "Corwin Ashby has run Ashby Hydrographic since 2019.", 1)
    assert edited != text
    assert _codes(jd.check(md, edited)) == ["judge_receipt_stale"]
    assert "--post-pass" in jd.check(md, edited)[0][1] and "re-run the judge" not in jd.check(md, edited)[0][1]
    assert _codes(jd.reader_check(md, edited, rows)) == ["reader_stale"]
    with pytest.raises(ValueError):
        jd.record_post_pass(md, edited, "", by="the maintainer")                    # what changed, and who
    with pytest.raises(ValueError):
        jd.record_post_pass(md, text, "nothing", by="the maintainer")               # the pass already covers it
    jd.record_post_pass(md, edited, "the maintainer's wording on Q3", by="the maintainer", day="2026-11-05")
    assert jd.check(md, edited) == [] and jd.reader_check(md, edited, rows) == []
    assert jd.load(md)["digest"] == jd.digest(text)                      # the judged bytes stay on record
    assert [e["note"] for e in jd.post_pass_edits(md, edited)] == ["the maintainer's wording on Q3"]
    assert jd.post_pass_edits(md, text) == []
    again = edited.replace("Ashby Hydrographic", "Ashby Hydro", 1)
    r = subprocess.run([sys.executable, str(TOOL), str(md), "--post-pass", "a trim"], capture_output=True, text=True)
    assert r.returncode == 2 and "who made it" in r.stdout                # --by is owed
    md.write_text(again, encoding="utf-8")
    r = subprocess.run([sys.executable, str(TOOL), str(md), "--post-pass", "a trim", "--by", "desk"],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "edit 2 after the pass" in r.stdout, r.stdout
    assert jd.check(md, again) == []


def test_a_reader_s_record_stale_at_the_pass_stays_stale_after_a_post_pass_edit(tmp_path):
    """The reader read one front, the pass judged another, and an edit recorded after
    the pass must not make a front nobody read pass the reader's check."""
    md = _place(tmp_path, "20")
    rows, text = fm.assignment(_memo()), md.read_text(encoding="utf-8")
    jd.write_reader(md, text, READER, reviewer="judge subagent", day="2026-11-03")
    judged = text.replace("Corwin Ashby has run Ashby Hydrographic alone since 2019.",
                          "Corwin Ashby has run Ashby Hydrographic since 2019.", 1)
    jd.write(md, judged, reviewer="judge subagent", verdicts={"publish": 1, "revise": 0, "hold": 0})
    assert jd.load(md)["front_sha256"] == jd.front_digest(judged) != jd.front_digest(text)
    assert _codes(jd.reader_check(md, judged, rows)) == ["reader_stale"]
    later = judged.replace("Ashby Hydrographic", "Ashby Hydro", 1)
    jd.record_post_pass(md, later, "a trim", by="desk", day="2026-11-05")
    assert jd.check(md, later) == []                                     # the receipt covers the edit
    assert _codes(jd.reader_check(md, later, rows)) == ["reader_stale"]  # the reader never read either front


# --- 4.6 the page budget -----------------------------------------------------------------------------

def test_a_partner_briefing_declares_its_page_budget_and_the_memo_s_agreed_one_binds():
    dq = _load_qa()
    agreed = _memo().replace("Decided by: the maintainer on 2026-10-30", "Decided by: the maintainer on 2026-10-30\nPages: 9-11\nFront: 4")
    # the Decision sets each briefing's budget and the document matches it
    assert dq.budget_declaration({}, _memo(), True) and "no page budget declared" in dq.budget_declaration({}, _memo(), True)[0]
    assert dq.budget_declaration({}, agreed, True) == []                        # the memo's line alone declares it
    assert dq.budget_declaration({"pages": "9-11"}, agreed, True) == []
    assert "not the budget the memo" in dq.budget_declaration({"pages": "44-46"}, agreed, True)[0]
    assert dq.budget_declaration({"pages": "9-11"}, _memo(), True) == []        # or the meta line alone
    assert dq.budget_declaration({}, _memo(), False) == []                     # any other document: no declaration owed
    big = _memo().replace("Decided by: the maintainer on 2026-10-30", "Decided by: the maintainer on 2026-10-30\nPages: 46")
    assert dq.budget_declaration({}, big, True) == [] and dq.page_budget(dq.declared_meta({}, big), 46)[2] is True
    assert dq.declared_meta({}, agreed)["pages"] == "9-11" and dq.declared_meta({"pages": "12"}, agreed)["pages"] == "12"
    assert dq.front_budget({}, _memo()) == 4 and dq.front_budget({"front": "3"}, agreed) == 3
    assert fm.budget(agreed) == {"pages": "9-11", "front": "4"}


def test_the_front_page_count_reads_where_what_matters_ends():
    dq = _load_qa()
    doc = dl.parse((FX / "d2_v20.md").read_text(encoding="utf-8"))
    pages = ["LATENT TRACE\nWHAT MATTERS\nTidebook", "Basin", "Surety", "Correction to Briefing 1",
             "REPORTING VALUE\nWho holds it", "CONTENTS"]
    assert dq.front_pages(pages, doc) == 4                    # the accepted front's render: pages 1 to 4, Reporting value opens page 5
    pages[4] = "the last front lines\nREPORTING VALUE\nWho holds it"
    assert dq.front_pages(pages, doc) == 5                    # the next heading lands mid-page: that page is front too
    assert dq.front_pages(["no headings here"], doc) is None


# --- 4.7 front_hedge on the openings, and the gold's warnings ----------------------------------------

@pytest.mark.parametrize("version,form", [("11", "still outstanding"), ("12", "still undocumented")])
def test_front_open_hedge_fails_the_shortfall_openings_of_v11_and_v12(tmp_path, version, form):
    md = _place(tmp_path, version)
    got = [m for _, m in _lint(md, "front_open_hedge")]
    assert any("'%s'" % form in m for m in got) and sum("record read" in m for m in got) >= 3
    assert not any("still " in m or "record read" in m for _, m in _lint(md, "front_hedge"))
    assert "front_open_hedge" not in dl.WARN_LINTS
    # a document under no partner gate reads the same forms as warnings
    early = (FX / ("d2_v%s.md" % version)).read_text(encoding="utf-8").replace("published=2026-11-03", "published=2026-10-07")
    sub = tmp_path / "early"
    sub.mkdir()
    assert any("'%s'" % form in m for _, m in _lint(_place(sub, version, text=early), "front_hedge"))


def test_front_open_hedge_is_clean_on_the_gold(tmp_path):
    assert _lint(_place(tmp_path, "20"), "front_open_hedge") == []

def test_the_checks_wrong_against_the_gold_s_front_are_fixed_and_still_catch_what_they_were_for(tmp_path):
    md = _place(tmp_path, "20")
    acr = [m for _, m in _lint(md, "acronyms")]
    assert not any(m.startswith(("TIDEBOOK ", "TRW ")) for m in acr)                  # the partner's term; D4-TRW
    assert any(m.startswith("HDB ") for m in acr)                                 # a real one stays
    assert not any("America / American" in m for _, m in _lint(md, "name_variants"))
    assert _lint(md, "handoff_language") == []                                    # 'the Quayside Gazette published it'
    head = ("<!-- meta: label=REPORT; series=T; number=1; published=2026-09-11; asof=2026-09-10; version=1.0 -->\n\n"
            "## What matters\n\n1. **One.** The record [Primary]. Chapter 01.\n\n## Reporting value\n\n")
    advice = dl.handoff_language(dl.parse(head + "The finding can be published now.\n\n## 01 What?\n\n### It is\n\nx\n"))
    assert [c for c, _ in advice] == ["handoff_publish_word"]


def test_a_spelling_met_only_inside_a_quotation_is_the_source_s_and_the_desk_s_own_still_counts(tmp_path):
    # F8 item 7: the gold writes Zurich and quotes the German "in Zürich"; the rule allows the
    # dotted form inside a quotation, so the gold's warning was the check's.
    md = _place(tmp_path, "20")
    assert not any("Zurich" in m for _, m in _lint(md, "name_variants"))
    head = "<!-- meta: label=REPORT; series=T; number=1; published=2026-09-11; asof=2026-09-10; version=1.0 -->\n\n"
    quoted = dl.parse(head + "The event was in Zurich [Secondary]. The notice gives the fair "
                      "(\"auf der Messe in Zürich im Juni\") [Secondary].\n")
    assert dl.name_variants(quoted) == []
    voiced = dl.parse(head + "The event was in Zurich [Secondary]. The firm is based in Zürich [Primary].\n")
    assert [c for c, _ in dl.name_variants(voiced)] == ["name_variant"]
    slip = dl.parse(head + "The register names Harbold [Primary]. The filing quotes \"the director Harbald\" [Primary].\n")
    assert [c for c, _ in dl.name_variants(slip)] == ["name_near_variant"]
