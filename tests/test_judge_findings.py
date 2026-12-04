"""Canaries for the judge's finding ledger (`<stem>.findings.csv`).

The failure they encode: the receipt records that a pass ran and its tally, never what happened to
each finding. The overruled-hold column the work added to the verdict ledger has no
judge rows to sit on, and only one package (Ixworth Briefing 3) kept its raw rounds, so whether a
finding was applied, overruled or left alone was lost with the round file. The SCMP proofreader
study (C+J '26) found its most useful signal there: suggestions pushed one way and then back.

Synthetic reply text only; no deliverable or canon is read."""
import csv
import subprocess
import sys
from pathlib import Path

import pytest

from wt.checkers import judge as jd

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "judge_receipt.py"

DOC = ("# A briefing\n\n"
       "The company paid $4.1 million to the firm [Primary].\n\n"
       "Same weeks, no shared camp. The timing is the lead inside the finding.\n\n"
       "The map is kept as a single graph.\n\n"
       "He said \"yes\" twice, it appears.\n")


def reply(digest_hex, tally="TALLY: verdicts=5 publish=1 revise=3 hold=1", rule="label-discipline"):
    return (
        "DIGESTS (computed here, sha256):\n"
        f"- doc.md  {digest_hex}  (9 lines)\n\n"
        "## FINDINGS, most severe first\n\n"
        "#### H1. Briefing L3 | VERDICT: hold | severity: critical\n"
        f"RULE: {rule}\n"
        "OBJECTION: a chip stronger than its source.\n"
        "OFFENDING: \"The company paid $4.1 million to the firm [Primary].\"\n"
        "Replacement: \"Reuters reported the company paid $4.1 million to the firm [Secondary].\"\n\n"
        "#### R1. Briefing L5 (dek) | VERDICT: revise | severity: high\n"
        "OFFENDING: \"no shared camp\"  EDIT: \"nothing joins them\"\n"
        "OFFENDING: \"The timing is the lead inside the finding.\"  EDIT: cut.\n"
        "Also in L7 (revise, same row): \"kept as a single graph\" becomes \"kept as a single map\".\n\n"
        "#### R2. Briefing L9 | VERDICT: revise | severity: low\n"
        "RULE: Writing rules (atomic but unified), item 3\n"
        "OFFENDING: \"He said \"yes\" twice, it appears.\"\n"
        "EDIT (until the record is read): \"He said \"yes\" twice.\"\n"
        "EDIT (if the record is read): \"He said \"yes\" twice on March 2.\"\n\n"
        "#### A1. Annex L20 to L24 (add one bullet) | VERDICT: revise | severity: medium\n"
        "EDIT (append):\n"
        "\"- The video's attribution rests on the channel's self-description.\"\n\n"
        "### PUBLISH (briefing)\n\n"
        "- Briefing L1 | VERDICT: publish | title.\n\n"
        f"{tally}\n")


def _doc(tmp_path, text=DOC):
    md = tmp_path / "doc.md"
    md.write_text(text, encoding="utf-8")
    return md


def _rows(md):
    with open(jd.findings_path(md), encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


# ---------- the parser reads the shapes the judge actually writes ----------

def test_every_edit_shape_in_a_round_parses_to_a_span_pair():
    fs = jd.parse_findings(reply("0" * 64))
    got = [(f["finding"], f["pair"], f["edit_kind"]) for f in fs]
    assert got == [("H1", 1, "replace"), ("R1", 1, "replace"), ("R1", 2, "cut"), ("R1", 3, "replace"),
                   ("R2", 1, "replace"), ("A1", 1, "append")]
    h1, r1a, r1b, r1c, r2, a1 = fs
    assert h1["verdict"] == "hold" and h1["severity"] == "critical" and h1["line"] == 3
    assert h1["offending"].startswith("The company paid") and h1["edit"].startswith("Reuters reported")
    assert (r1a["offending"], r1a["edit"]) == ("no shared camp", "nothing joins them")
    assert r1b["edit"] == "" and r1b["offending"] == "The timing is the lead inside the finding."
    assert (r1c["offending"], r1c["edit"]) == ("kept as a single graph", "kept as a single map")
    # inner quotation marks survive, and the first replacement wins over a conditional alternative
    assert r2["offending"] == 'He said "yes" twice, it appears.' and r2["edit"] == 'He said "yes" twice.'
    assert r2["rule"] == "writing-rules"            # a heading, normalized to its slug
    assert a1["offending"] == "" and "self-description" in a1["edit"] and a1["where"].startswith("Annex")
    assert all(f["verdict"] in ("revise", "hold") for f in fs)   # publish rows are not findings


def test_an_edit_that_is_an_instruction_keeps_its_text_and_stays_for_a_person():
    """Ixworth Briefing 3's rounds carry eight of these ("give the day in B3-17's Date column")."""
    fs = jd.parse_findings("#### A9. Annex L87 | VERDICT: revise | severity: low\n"
                           "OBJECTION: two dates for one event.\n"
                           "EDIT: give the day in the Date column, or write \"December 2021\" here.\n")
    assert [(f["edit_kind"], f["offending"]) for f in fs] == [("instruction", "")]
    assert fs[0]["edit"].startswith("give the day")


def test_a_rule_that_names_no_section_of_the_skill_is_refused():
    with pytest.raises(ValueError, match="not a section of the judge skill"):
        jd.parse_findings(reply("0" * 64, rule="vibes"))
    assert jd.parse_findings(reply("0" * 64, rule="lint:prose_tells"))[0]["rule"] == "lint:prose_tells"


# ---------- recording refuses what the receipt would refuse ----------

def test_findings_that_do_not_match_the_tally_are_refused(tmp_path):
    md = _doc(tmp_path)
    bad = reply(jd.digest(DOC), tally="TALLY: verdicts=6 publish=1 revise=4 hold=1")
    with pytest.raises(ValueError, match="tally"):
        jd.record_findings(md, DOC, bad)
    assert not jd.findings_path(md).exists()


def test_findings_about_other_bytes_are_refused(tmp_path):
    md = _doc(tmp_path)
    with pytest.raises(ValueError, match="judged"):
        jd.record_findings(md, DOC, reply("ab" * 32))
    assert not jd.findings_path(md).exists()


def test_a_round_is_recorded_once_against_the_bytes_it_judged(tmp_path):
    md = _doc(tmp_path)
    path, n, rnd = jd.record_findings(md, DOC, reply(jd.digest(DOC)[:12]), label="Briefing")
    assert path.name == "doc" + jd.FINDINGS_SUFFIX and rnd == 1 and n == 5   # the annex row filtered out
    rows = _rows(md)
    assert [r["finding"] for r in rows] == ["H1", "R1", "R1", "R1", "R2"]
    assert {r["digest"] for r in rows} == {jd.digest(DOC)} and {r["round"] for r in rows} == {"1"}
    assert {r["outcome"] for r in rows} == {""}
    with pytest.raises(ValueError, match="already recorded"):
        jd.record_findings(md, DOC, reply(jd.digest(DOC)))
    v2 = DOC + "\nA new paragraph.\n"
    md.write_text(v2, encoding="utf-8")
    _, _, rnd2 = jd.record_findings(md, v2, reply(jd.digest(v2)))
    assert rnd2 == 2


def test_a_historical_round_records_against_the_bytes_its_digests_line_names(tmp_path):
    """A round kept from before the ledger (Ixworth Briefing 3's two) judged bytes that no longer
    exist; it records against the digest its own DIGESTS line states, and only with one."""
    md = _doc(tmp_path)
    old = "ab" * 32
    with pytest.raises(ValueError, match="DIGESTS"):
        jd.record_findings(md, DOC, reply(old).replace("- doc.md", "- other.md"), historical=True)
    _, n, rnd = jd.record_findings(md, DOC, "Reviewed: 2026-09-18.\n" + reply(old), historical=True)
    rows = _rows(md)
    assert (n, rnd) == (6, 1) and {r["digest"] for r in rows} == {old}
    assert {r["historical"] for r in rows} == {"yes"} and {r["reviewed"] for r in rows} == {"2026-09-18"}
    # the document shipped long ago; its old rounds are for mining, not a warn nobody can act on
    assert jd.findings_check(md, DOC) == []
    with pytest.raises(ValueError, match="already recorded"):
        jd.record_findings(md, DOC, reply(old), historical=True)


# ---------- outcomes: applied is read off the text, overruled is a person's call ----------

def test_reconcile_marks_applied_only_where_the_text_shows_the_fix(tmp_path):
    md = _doc(tmp_path)
    jd.record_findings(md, DOC, reply(jd.digest(DOC)), label="Briefing")
    v2 = (DOC.replace("The company paid $4.1 million to the firm [Primary].",
                      "Reuters reported the company paid $4.1 million to the firm [Secondary].")
             .replace(" The timing is the lead inside the finding.", "")
             .replace("kept as a single graph", "kept as one map"))   # a fix, not the judge's wording
    md.write_text(v2, encoding="utf-8")
    counts = jd.reconcile(md, v2)
    assert counts == {"applied": 2, "open": 3}
    by = {(r["finding"], r["pair"]): r for r in _rows(md)}
    assert by[("H1", "1")]["outcome"] == "applied" and by[("H1", "1")]["outcome_by"] == "auto"
    assert by[("R1", "2")]["outcome"] == "applied"                  # the cut landed
    assert by[("R1", "1")]["outcome"] == ""                         # offending text still there
    assert by[("R1", "3")]["outcome"] == ""                         # changed, but not as proposed
    assert jd.reconcile(md, v2) == {"applied": 0, "open": 3}        # idempotent


def test_an_overrule_needs_a_name_and_a_reason_and_a_known_finding(tmp_path):
    md = _doc(tmp_path)
    jd.record_findings(md, DOC, reply(jd.digest(DOC)), label="Briefing")
    with pytest.raises(ValueError, match="reason"):
        jd.set_outcome(md, "R2", "overruled", by="the maintainer", why="")
    with pytest.raises(ValueError, match="who"):
        jd.set_outcome(md, "R2", "not-acted", by="", why="")
    with pytest.raises(ValueError, match="outcome"):
        jd.set_outcome(md, "R2", "dismissed", by="the maintainer")
    with pytest.raises(ValueError, match="no finding"):
        jd.set_outcome(md, "Z9", "not-acted", by="the maintainer")
    assert jd.set_outcome(md, "R1.1", "overruled", by="the maintainer", why="the records put them in one week") == 1
    assert jd.set_outcome(md, "R2", "not-acted", by="author") == 1
    by = {(r["finding"], r["pair"]): r for r in _rows(md)}
    assert by[("R1", "1")]["outcome"] == "overruled" and by[("R1", "1")]["outcome_why"].startswith("the records")
    assert by[("R1", "2")]["outcome"] == ""                          # one pair, not the whole row


def test_open_findings_from_an_earlier_round_warn_at_the_ship_gate(tmp_path):
    md = _doc(tmp_path)
    assert jd.findings_check(md, DOC) == []                          # no ledger, nothing owed
    jd.record_findings(md, DOC, reply(jd.digest(DOC)), label="Briefing")
    assert jd.findings_check(md, DOC) == []                          # the round is about these bytes
    v2 = DOC + "\nEdited after the round.\n"
    hits = jd.findings_check(md, v2)
    assert [k for k, _ in hits] == ["judge_findings_open"] and "5 finding" in hits[0][1]
    for ref in ("H1", "R1", "R2"):
        jd.set_outcome(md, ref, "not-acted", by="author")
    assert jd.findings_check(md, v2) == []


# ---------- the CLI ----------

def _run(*args):
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)],
                          capture_output=True, text=True, timeout=60)


def test_the_cli_records_reconciles_and_marks(tmp_path):
    md = _doc(tmp_path)
    rp = tmp_path / "round1.md"
    rp.write_text(reply(jd.digest(DOC)), encoding="utf-8")
    r = _run(md, "--findings", rp, "--label", "Briefing")
    assert r.returncode == 0 and "round 1" in r.stdout and "5 finding" in r.stdout, r.stdout + r.stderr
    again = _run(md, "--findings", rp)
    assert again.returncode == 2 and "already recorded" in again.stdout
    v2 = DOC.replace("kept as a single graph", "kept as a single map")
    md.write_text(v2, encoding="utf-8")
    rec = _run(md, "--reconcile")
    assert rec.returncode == 0 and "applied 1" in rec.stdout, rec.stdout
    no_why = _run(md, "--outcome", "R2=overruled", "--by", "the maintainer")
    assert no_why.returncode == 2 and "reason" in no_why.stdout
    ok = _run(md, "--outcome", "R2=overruled", "--by", "the maintainer", "--why", "the source says it")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    chk = _run(md, "--check")
    assert "WARN judge findings" in chk.stdout and "3 finding" in chk.stdout, chk.stdout


# ---------- the skill's verdict block and the parser stay one contract ----------

def test_the_skill_verdict_block_is_a_shape_the_ledger_parses():
    """The parser reads what the judge writes, and the judge writes what its skill's drop-in block
    shows. Filled in the way a round fills it, the block must record as one finding that adds up.
    Since an earlier job the block is the numbered one-line form with a stage."""
    import re
    skill = jd.JUDGE_SKILL.read_text(encoding="utf-8")
    block = skill.split("## The verdict block (drop-in)", 1)[1].split("```")[1]
    filled = re.sub(r"(?m)^(\s*)n\. ", r"\g<1>1. ", block)
    filled = filled.replace("verdicts=N publish=N revise=N hold=N", "verdicts=1 publish=0 revise=1 hold=0")
    for k, v in (("<document>", "doc.md"), ("<line>", "12"), ("<high | medium | low>", "Medium"), ("<stage>", "citation")):
        filled = filled.replace(k, v, 1)
    filled = re.sub(r"<[^<>\n]*>", "x", filled)
    fs = jd.parse_findings(filled)
    assert [(f["finding"], f["line"], f["severity"], f["stage"], f["offending"], f["edit"], f["edit_kind"])
            for f in fs] == [("1", 12, "medium", "citation", "x", "x", "replace")]
    assert jd.findings_tally_mismatch(fs, jd.parse_tally(filled)) == ""


NUMBERED = """VERDICT per document: revise
FINDINGS, most severe first:
  1. doc.md L7. Blocking. completeness. "The board approved the lease". The minutes record the vote. Replacement: "The board approved the lease on a vote of four to one"
  2. doc.md L9. Minor. citation. "page 4 of the minutes". The vote is on page 3. Replacement: "page 3 of the minutes"
  3. doc.md L11. Minor. reasoning. "the sale closed in May". The deed is dated June 2. Replacement: "the sale closed on June 2 [Primary]"
  4. doc.md L3. Medium. identity. "the board". Replacement: none issued. The author takes the name from the annex.
TWIN TABLE: none
TALLY: verdicts=4 publish=0 revise=4 hold=0
"""


def test_a_numbered_reply_records_with_its_stage_and_a_finding_that_issues_none():
    """The numbered form names no verdict per finding, so its findings count against the TALLY's
    revise and hold together; "Replacement: none issued" is a finding with no replacement."""
    fs = jd.parse_findings(NUMBERED)
    assert [(f["finding"], f["stage"], f["edit_kind"]) for f in fs] == [
        ("1", "completeness", "replace"), ("2", "citation", "replace"), ("3", "reasoning", "replace"),
        ("4", "identity", "none")]
    assert fs[0]["where"] == "doc.md L7" and fs[2]["edit"] == "the sale closed on June 2 [Primary]"
    assert jd.findings_tally_mismatch(fs, jd.parse_tally(NUMBERED)) == ""
    assert jd.findings_tally_mismatch(fs[:3], jd.parse_tally(NUMBERED)) != ""


def test_a_stage_written_with_its_label_is_read():
    """A numbered item may write `Stage: <stage>.`; read bare-only, its stage column
    would be empty."""
    labelled = ('FINDINGS, most severe first:\n'
                '  1. sentence L1. High. Stage: provenance. "[Primary]". S12 is a news article. '
                'Replacement: "Reuters reported on March 2, 2026 that the company paid $4.1 million [Secondary]."\n'
                '  2. sentence L1. Medium. stage: retrieval. "the filing". Read it. Replacement: none\n'
                'TALLY: verdicts=2 publish=0 revise=2 hold=0\n')
    fs = jd.parse_findings(labelled)
    assert [(f["stage"], f["offending"], f["edit_kind"]) for f in fs] == [
        ("provenance", "[Primary]", "replace"), ("retrieval", "the filing", "none")]
    assert jd.findings_tally_mismatch(fs, jd.parse_tally(labelled)) == ""


def test_a_parenthetical_after_the_line_is_read_and_a_verdict_as_severity_warns(tmp_path):
    """A reply may write `quoted L1 (Chapter 01 status line).`, and the place is read without the
    parenthetical; a verdict word written as the severity is kept and warned on."""
    reply = ('FINDINGS, most severe first:\n'
             '  1. quoted L1 (Chapter 01 status line). revise. reasoning. "Not established". The staff page '
             'names him. Replacement: "Roland Wexler, the church\'s lead pastor since 2009 [Primary]"\n'
             '  2. quoted L2 (What not to conclude). high. reasoning. "is not an identification". '
             'Replacement: cut.\n'
             'TALLY: verdicts=2 publish=0 revise=2 hold=0\n')
    fs = jd.parse_findings(reply)
    assert [(f["finding"], f["where"], f["severity"], f["stage"]) for f in fs] == [
        ("1", "quoted L1", "revise", "reasoning"), ("2", "quoted L2", "high", "reasoning")]
    assert jd.findings_tally_mismatch(fs, jd.parse_tally(reply)) == ""
    warns = jd.round_warnings(_doc(tmp_path), DOC, fs)
    assert len(warns) == 1 and warns[0].startswith("1: severity 'revise' is a verdict word")


def test_a_numbered_item_that_wraps_cuts_or_instructs_keeps_its_parts(tmp_path):
    wrapped = ('FINDINGS, most severe first:\n'
               '  1. doc.md L4. Major. extraction. "the lease ran to 2031". The lease\n'
               '     runs to 2029. Replacement: "the lease ran to 2029"\n'
               '  2. doc.md L6. Minor. scope. "as every outlet reported". Replacement: cut.\n'
               '  3. doc.md L8. Minor. guesswork. "the board". Replacement: give the vote count.\n'
               'LANDMINES: 1. doc.md L4. If the lease was extended, the year moves.\n'
               'TALLY: verdicts=3 publish=0 revise=2 hold=1\n')
    fs = jd.parse_findings(wrapped)
    assert [(f["finding"], f["offending"], f["edit"], f["edit_kind"]) for f in fs] == [
        ("1", "the lease ran to 2031", "the lease ran to 2029", "replace"),
        ("2", "as every outlet reported", "", "cut"),
        ("3", "the board", "give the vote count.", "instruction")]
    assert jd.findings_tally_mismatch(fs, jd.parse_tally(wrapped)) == ""
    md = _doc(tmp_path)
    warns = jd.round_warnings(md, DOC, fs)
    assert len(warns) == 1 and warns[0].startswith("3: stage 'guesswork'")


def test_the_stage_list_is_the_skills():
    skill = jd.JUDGE_SKILL.read_text(encoding="utf-8")
    para = skill.split("The stage says where the fault entered", 1)[1].split("\n\n", 1)[0]
    named = [w for w in jd.STAGES if w in para]
    assert named == list(jd.STAGES)


# ---------- the edit log folded in ----------
# An earlier job logged the same rounds a second time, per replacement, in `<stem>.edits.jsonl`, to see
# which were applied and to stop an edit that undoes an earlier round's ("A to B in one pass and B to A
# in another"). Its guarantees now live in this ledger; these canaries are its tests, carried over.

def test_the_per_claim_form_records_its_edit_and_an_edit_of_none_is_no_replacement():
    fs = jd.parse_findings("VERDICT: revise\nOBJECTION: the date is wrong\nEDIT: The deed is dated June 2, 2026.\n"
                           "\nVERDICT: publish\nOBJECTION: none\nEDIT: none\n"
                           "\nVERDICT: hold\nOBJECTION: the name is unsourced\nEDIT: None issued; names are not copy.\n"
                           '\nVERDICT: revise\nOBJECTION: overlap\nEDIT: "Four of the fourteen held a seat on both sides '
                           '[Primary]." The roster dates come from the figure 1 table.\n'
                           "TALLY: verdicts=4 publish=1 revise=2 hold=1\n")
    assert [(f["finding"], f["verdict"], f["edit"], f["edit_kind"]) for f in fs] == [
        ("C1", "revise", "The deed is dated June 2, 2026.", "replace"),
        ("C2", "hold", "", "none"),
        ("C3", "revise", "Four of the fourteen held a seat on both sides [Primary].", "replace")]
    assert jd.findings_tally_mismatch(fs, {"publish": 1, "revise": 2, "hold": 1}) == ""
    # the numbered drop-in's document verdict is not a claim of its own
    assert [f["finding"] for f in jd.parse_findings("VERDICT: revise\n" + NUMBERED)] == ["1", "2", "3", "4"]


EDIT_V1 = ("# A briefing\n\nThe board approved the lease, per page 4 of the minutes.\n\n"
           "The lease was signed for the company on June 2.\n")
EDIT_R1 = ('FINDINGS, most severe first:\n'
           '  1. doc.md L3. Minor. citation. "page 4 of the minutes". The vote is on page 3. '
           'Replacement: "page 3 of the minutes"\n'
           '  2. doc.md L5. Major. identity. "signed for the company". Name it. '
           'Replacement: "signed for [the company as the deed names it]"\n'
           '  3. doc.md L5. Minor. identity. "the company". Replacement: "[the company as the deed names it]"\n'
           'TALLY: verdicts=3 publish=0 revise=3 hold=0\n')
EDIT_V2 = ("# A briefing\n\nThe board approved the lease, per page 3 of the minutes.\n\n"
           "The lease was signed for Ridgeline Holdings LLC on June 2.\n")
EDIT_R2 = ('  1. doc.md L3. Minor. citation. "page 3 of the minutes". Replacement: "page 4 of the minutes"\n'
           'TALLY: verdicts=1 publish=0 revise=1 hold=0\n')


def test_reconcile_reads_a_bracketed_placeholder_and_leaves_one_with_nothing_literal_open(tmp_path):
    md = _doc(tmp_path, EDIT_V1)
    jd.record_findings(md, EDIT_V1, EDIT_R1)
    md.write_text(EDIT_V2, encoding="utf-8")
    assert jd.reconcile(md, EDIT_V2, day="2026-10-04") == {"applied": 2, "open": 1}
    assert [r["outcome"] for r in _rows(md)] == ["applied", "applied", ""]


def test_a_round_that_would_undo_an_earlier_round_s_applied_edit_is_a_reversal(tmp_path):
    md = _doc(tmp_path, EDIT_V1)
    jd.record_findings(md, EDIT_V1, EDIT_R1)
    md.write_text(EDIT_V2, encoding="utf-8")
    jd.record_findings(md, EDIT_V2, EDIT_R2)        # recording round 2 reconciles round 1 against its bytes
    assert [r["outcome"] for r in _rows(md) if r["round"] == "1"] == ["applied", "applied", ""]
    rev = jd.reversals(md, 2)
    assert len(rev) == 1 and "round 1" in rev[0] and "page 3 of the minutes" in rev[0] and "the maintainer" in rev[0]
    assert jd.reversals(md, 1) == []


def test_the_receipt_carries_the_ledger_s_counts(tmp_path):
    md = _doc(tmp_path, EDIT_V1)
    jd.record_findings(md, EDIT_V1, EDIT_R1)
    md.write_text(EDIT_V2, encoding="utf-8")
    jd.reconcile(md, EDIT_V2)
    jd.set_outcome(md, "3", "overruled", by="the maintainer", why="the deed names no company")
    data = __import__("json").loads(jd.write(md, EDIT_V2, reviewer="canary", verdicts={"revise": 3})
                                    .read_text(encoding="utf-8"))
    assert data["schema"] == jd.SCHEMA == 5 and "edits" not in data
    assert data["findings"] == {"pairs": 3, "applied": 2, "overruled": 1, "not-acted": 0, "open": 0}
    assert jd.check(md, EDIT_V2) == []


def test_the_cli_exits_1_on_a_reversal_and_points_the_retired_flag_at_the_ledger(tmp_path):
    md = _doc(tmp_path, EDIT_V1)
    r1, r2 = tmp_path / "r1.md", tmp_path / "r2.md"
    r1.write_text(EDIT_R1, encoding="utf-8")
    r2.write_text(EDIT_R2, encoding="utf-8")
    run = lambda *a: subprocess.run([sys.executable, str(TOOL), str(md), *a], capture_output=True, text=True)
    assert run("--findings", str(r1)).returncode == 0
    md.write_text(EDIT_V2, encoding="utf-8")
    p = run("--findings", str(r2))
    assert p.returncode == 1 and "REVERSAL" in p.stdout and "round 1" in p.stdout
    old = run("--edits-from", str(r2))
    assert old.returncode == 2 and "--findings" in old.stdout
    assert not (tmp_path / "doc.edits.jsonl").exists()


def test_the_eval_runner_holds_a_reply_to_the_ledger_shape():
    import importlib.util
    spec = importlib.util.spec_from_file_location("skill_evals", ROOT / "tools" / "skill_evals.py")
    se = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(se)
    assert "findings" in se.ASSERTION_KINDS
    scen = {"assertions": [{"kind": "findings", "value": {"min": 1}}]}
    assert se.check_reply(scen, reply("0" * 64)) == []
    loose = "R1. Briefing L3. hold. \"The company paid [Primary].\"\nTALLY: verdicts=1 publish=0 revise=0 hold=1\n"
    fails = se.check_reply(scen, loose)
    assert fails and fails[0].startswith("findings")
    # a verdict word in the severity slot fails the shape; the ledger would record it as the severity
    numbered = ('  1. quoted L1. %s. provenance. "[Primary]". S12 is a news article. Replacement: "[Secondary]"\n'
                'TALLY: verdicts=1 publish=0 revise=1 hold=0\n')
    assert se.check_reply(scen, numbered % "high") == []
    fails = se.check_reply(scen, numbered % "revise")
    assert fails == ["findings: finding(s) 1 give a verdict word as the severity"]


# ---------- the false-hold rate finally has rows to count ----------

def test_an_outcome_carries_the_day_it_was_decided(tmp_path):
    md = _doc(tmp_path)
    jd.record_findings(md, DOC, reply(jd.digest(DOC)), label="Briefing")
    jd.set_outcome(md, "R2", "overruled", by="the maintainer", why="the source says it", day="2026-10-03")
    v2 = DOC.replace("kept as a single graph", "kept as a single map")
    md.write_text(v2, encoding="utf-8")
    jd.reconcile(md, v2, day="2026-10-04")
    by = {(r["finding"], r["pair"]): r for r in _rows(md)}
    assert by[("R2", "1")]["outcome_on"] == "2026-10-03" and by[("R1", "3")]["outcome_on"] == "2026-10-04"
    assert by[("H1", "1")]["outcome_on"] == ""                      # still open, so undated


def test_the_cycle_report_counts_overruled_findings_against_the_decided_ones(capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("cycle_report", ROOT / "tools" / "loops" / "cycle_report.py")
    cr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cr)
    rows = [{"outcome": "overruled", "outcome_on": "2026-10-03", "outcome_by": "the maintainer"},
            {"outcome": "applied", "outcome_on": "2026-10-03", "outcome_by": "auto"},
            {"outcome": "applied", "outcome_on": "2026-10-05", "outcome_by": "author"},
            {"outcome": "not-acted", "outcome_on": "2026-10-05", "outcome_by": "author"},
            {"outcome": "", "outcome_on": ""}, {"outcome": "applied", "outcome_on": "2026-11-01", "outcome_by": "auto"}]
    assert cr.finding_counts(rows) == {"2026-10": {"overruled": 1, "decided": 3, "by_text": 1},
                                       "2026-11": {"overruled": 0, "decided": 1, "by_text": 1}}
    cr.print_judge_block({}, cr.finding_counts(rows))
    out = capsys.readouterr().out
    assert "2026-10: findings overruled 1 of 3 decided" in out and "1 applied by the text alone" in out


def test_the_stall_classes_the_log_already_records_are_vocabulary():
    """Three stall classes (tool-timeout-polling, git-index-lock, hook-cwd-drift) are in the
    vocabulary, so cycle_report's fail-closed guard reads a log that names them; an unknown
    class still refuses."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("cycle_report", ROOT / "tools" / "loops" / "cycle_report.py")
    cr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cr)
    base = {"run_id": "R900", "outcome": "succeeded", "success_signal": "NONE", "failure_signal": "NONE"}
    for cls in ("tool-timeout-polling", "git-index-lock", "hook-cwd-drift"):
        assert cr.validate_rows([dict(base, stall_reason=cls)]) == [], cls
    assert cr.validate_rows([dict(base, stall_reason="made-up")]) == [("R900", "stall_reason", "made-up")]


# ---------- the round's own replacements, checked before anyone applies them ----------

def test_a_replacement_that_brings_back_a_killed_claim_or_edits_the_owners_block_is_named(tmp_path):
    """SCMP's consolidation layer rejects suggestions that alter protected terminology before an
    editor sees them (Cao et al., C+J '26). The judge's own replacements can leak the same way: a
    replacement may write a phrase the kill list holds. Recording a round names a
    replacement that carries a killed phrase, and a finding that would edit the owner's block."""
    text = ("# A briefing\n\n<!-- verbatim -->\nHe said \"yes\" twice, it appears.\n<!-- /verbatim -->\n\n"
            "The company paid $4.1 million to the firm [Primary].\n")
    md = _doc(tmp_path, text)
    jd.add_kills(md, ["Reuters reported the company paid"], why="round 0: the wire did not report the payment")
    warns = jd.round_warnings(md, text, jd.parse_findings(reply("0" * 64)))
    assert any(w.startswith("H1") and "killed" in w for w in warns), warns
    assert any(w.startswith("R2") and "verbatim" in w for w in warns), warns
    assert len(warns) == 2
