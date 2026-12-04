"""Canaries for the adversarial-pass receipt.

The failure they encode: one report was drafted with the editorial-judge
skill loaded and self-applied, no subagent dispatched, and the skill's own section 15 had said since
it was written that the enforcement IS the subagent. The document then needed two rounds of
correction for exactly what the pass exists to catch. A rule that lives only as an instruction gets
skipped under load, so the pass is recorded against the document's own bytes.
"""
import json

from wt.checkers import judge as jd

META = ("<!-- meta: label=REPORT; series=T; number=1; published=2026-09-16; asof=2026-09-16; "
        "version=1.0; ground=paper; tagline=Follow the record. -->\n")
DOC = "# LATENT TRACE\n\n## T: a title\n\n" + META + "\nBody text.\n"


def _kinds(hits):
    return {k for k, _ in hits}


def test_a_standard_deliverable_owes_a_receipt(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    assert "judge_receipt_missing" in _kinds(jd.check(md, DOC))

    jd.write(md, DOC, reviewer="editorial-judge subagent", verdicts={"publish": 3, "revise": 1, "hold": 0})
    assert jd.check(md, DOC) == []


def test_editing_after_the_pass_invalidates_the_receipt(tmp_path):
    """The case that matters: verdicts about text that no longer exists look like coverage."""
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    jd.write(md, DOC, reviewer="editorial-judge subagent", verdicts={"publish": 1})
    assert jd.check(md, DOC) == []

    edited = DOC + "\nA sentence added after the reviewer signed off.\n"
    md.write_text(edited, encoding="utf-8")
    assert "judge_receipt_stale" in _kinds(jd.check(md, edited))


def test_a_legacy_memo_owes_nothing(tmp_path):
    md = tmp_path / "memo.md"
    plain = "# A memo\n\nNo meta stamp, so no architecture and no receipt owed.\n"
    md.write_text(plain, encoding="utf-8")
    assert jd.check(md, plain, standard=False) == []


def test_the_receipt_is_readable_and_names_its_document(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    p = jd.write(md, DOC, reviewer="editorial-judge subagent",
                 verdicts={"publish": 2, "revise": 2, "hold": 1}, notes="two edits taken")
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["document"] == "doc.md"
    assert data["digest"] == jd.digest(DOC)
    assert data["verdicts"] == {"publish": 2, "revise": 2, "hold": 1}
    assert data["reviewer"] and data["reviewed"] and data["notes"] == "two edits taken"
    assert p.name == "doc" + jd.RECEIPT_SUFFIX


def test_a_corrupt_receipt_reads_as_missing(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    jd.receipt_path(md).write_text("{not json", encoding="utf-8")
    assert "judge_receipt_missing" in _kinds(jd.check(md, DOC))


def test_the_digest_survives_a_line_ending_change(tmp_path):
    """A Windows checkout must not invalidate a pass recorded in the container."""
    assert jd.digest(DOC) == jd.digest(DOC.replace("\n", "\r\n"))


def test_a_killed_claim_that_comes_back_fails_the_ship_gate(tmp_path):
    """One report's rounds killed a claim four times and it came back as a
    twin, a paraphrase and, last, in the cover email. The kill list makes the twin grep a check."""
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    assert jd.killed(md, DOC) == []          # no kill list, nothing owed
    jd.kill_path(md).write_text("# killed in round 1\nno act of the Legislature\nre:will (say|answer)\n",
                                encoding="utf-8")
    assert jd.killed(md, DOC) == []
    back = DOC + "\nThere was No Act of the Legislature behind it.\n"
    kinds = _kinds(jd.killed(md, back))
    assert kinds == {"judge_killed_claim"}
    msgs = [m for _, m in jd.killed(md, back)]
    line = back.rstrip("\n").count("\n") + 1          # the returning claim is the last line
    assert len(msgs) == 1 and f"doc.md L{line}" in msgs[0] and "no act of the Legislature" in msgs[0]
    # the regular-expression form
    assert len(jd.killed(md, DOC + "\nThe board will answer that it is fine.\n")) == 1


def test_a_killed_claim_in_the_companion_note_fails_too(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    jd.kill_path(md).write_text("allocates nothing\n", encoding="utf-8")
    hits = jd.killed(md, DOC, companions=[("Email_x.md", "The deed allocates nothing, the statute does.")])
    assert [k for k, _ in hits] == ["judge_killed_claim"]
    assert "Email_x.md L1" in hits[0][1]


def test_the_kill_list_survives_a_new_version(tmp_path):
    """The receipt is keyed to a digest and dies with an edit; the kill list is not and must not."""
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    jd.kill_path(md).write_text("floor rather than a total\n", encoding="utf-8")
    jd.write(md, DOC, reviewer="canary", verdicts={"publish": 1})
    v2 = DOC.replace("Body text.", "Body text, revised.") + "\n204,517 is a floor rather than a total.\n"
    md.write_text(v2, encoding="utf-8")
    assert "judge_receipt_stale" in _kinds(jd.check(md, v2))
    assert "judge_killed_claim" in _kinds(jd.killed(md, v2))


# ---------- the TALLY line writes the receipt (2026-09-17) ----------

def test_the_tally_line_parses_and_a_drifted_one_is_refused():
    """Nineteen rounds on one briefing had the counts retyped by hand into the receipt; the judge's
    tally and the receipt's drifted once (113 against 116). The last TALLY line in a reply is the
    one that counts; one that does not add up, or is absent, raises."""
    import pytest
    reply = ("VERDICT publish ...\nTALLY: verdicts=3 publish=3 revise=0 hold=0  (round 1, quoted)\n"
             "... the sweep ...\nTALLY: verdicts=12 publish=10 revise=2 hold=0\n")
    assert jd.parse_tally(reply) == {"publish": 10, "revise": 2, "hold": 0}
    with pytest.raises(ValueError, match="does not add up"):
        jd.parse_tally("TALLY: verdicts=116 publish=110 revise=3 hold=0")
    with pytest.raises(ValueError, match="no 'TALLY"):
        jd.parse_tally("VERDICT publish\nno tally here")


def test_the_receipt_cli_takes_the_tally_line_and_refuses_a_bad_one(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    tool = Path(__file__).resolve().parents[1] / "tools" / "judge_receipt.py"
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    bad = subprocess.run([sys.executable, str(tool), str(md), "--reviewer", "judge",
                          "--from-tally", "TALLY: verdicts=5 publish=3 revise=1 hold=0"],
                         capture_output=True, text=True, timeout=60)
    assert bad.returncode == 2 and "does not add up" in bad.stdout, bad.stdout + bad.stderr
    assert jd.load(md) is None
    tally = tmp_path / "round.txt"
    tally.write_text("VERDICT publish x\nTALLY: verdicts=5 publish=4 revise=1 hold=0\n", encoding="utf-8")
    good = subprocess.run([sys.executable, str(tool), str(md), "--reviewer", "judge",
                          "--from-tally", str(tally), "--notes", "round 1"],
                         capture_output=True, text=True, timeout=60)
    assert good.returncode == 0, good.stdout + good.stderr
    assert jd.load(md)["verdicts"] == {"publish": 4, "revise": 1, "hold": 0}
    assert jd.check(md, DOC) == []
    both = subprocess.run([sys.executable, str(tool), str(md), "--reviewer", "judge", "--publish", "4",
                           "--from-tally", "TALLY: verdicts=4 publish=4 revise=0 hold=0"],
                          capture_output=True, text=True, timeout=60)
    assert both.returncode != 0 and "one source for the counts" in both.stderr



# ---------- the lock list ----------
# The kill list says what may not come back. Nothing said what may not change: a settled spelling,
# a transliteration, an amount, a wording the maintainer approved. The ChatGPT-lane playbook calls these fact
# locks ("downstream work may not silently modify a locked fact"); a lock sits beside the kill list
# and, like it, survives every version.

LOCKED_DOC = DOC + "\nMarisol Okafor signed for $10 million on May 2, 2024.\n"


def test_a_locked_form_that_is_contradicted_or_dropped_fails(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(LOCKED_DOC, encoding="utf-8")
    assert jd.locks(md, LOCKED_DOC) == []          # no lock list, nothing owed
    jd.lock_path(md).write_text("# settled in round 2 against the gazette, page 412\n"
                                "Marisol Okafor | Marisol Okafur; Keegan Okafor\n"
                                "$10 million | $10m; ten million dollars\n", encoding="utf-8")
    assert jd.locks(md, LOCKED_DOC) == []
    v2 = LOCKED_DOC + "\nMarisol  okafur was not reached.\n"
    hits = jd.locks(md, v2)
    assert _kinds(hits) == {"judge_lock_contradicted"}
    line = v2.rstrip("\n").count("\n") + 1
    assert f"doc.md L{line}" in hits[0][1] and "Marisol Okafur" in hits[0][1]
    v3 = LOCKED_DOC.replace("$10 million", "about ten million")
    hits = jd.locks(md, v3)
    assert _kinds(hits) == {"judge_lock_dropped"} and "$10 million" in hits[0][1]


def test_a_variant_inside_the_locked_form_is_not_a_contradiction(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(LOCKED_DOC, encoding="utf-8")
    jd.lock_path(md).write_text("Marisol Okafor | Okafor\n", encoding="utf-8")
    assert jd.locks(md, LOCKED_DOC) == []
    assert _kinds(jd.locks(md, LOCKED_DOC + "\nOkafor declined.\n")) == {"judge_lock_contradicted"}


def test_a_respelling_by_case_alone_contradicts_the_lock(tmp_path):
    """With case folded, "Wade Lapointe" would read as the
    locked "Wade LaPointe" and pass. The locked form is exact; only its first letter may change, so
    a wording lock still reads at the head of a sentence."""
    md = tmp_path / "doc.md"
    doc = DOC + "\nWade LaPointe spoke. Counsel for the board replied.\n"
    md.write_text(doc, encoding="utf-8")
    jd.lock_path(md).write_text("Wade LaPointe\ncounsel for the board\n", encoding="utf-8")
    assert jd.locks(md, doc) == []
    hits = jd.locks(md, doc + "\nWade Lapointe left.\n")
    assert _kinds(hits) == {"judge_lock_contradicted"} and "case" in hits[0][1]


def test_a_lock_binds_the_cover_note_but_does_not_require_it(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(LOCKED_DOC, encoding="utf-8")
    jd.lock_path(md).write_text("Marisol Okafor | Marisol Okafur\n", encoding="utf-8")
    assert jd.locks(md, LOCKED_DOC, companions=[("Email_x.md", "The briefing is attached.")]) == []
    hits = jd.locks(md, LOCKED_DOC, companions=[("Email_x.md", "It names Marisol Okafur.")])
    assert _kinds(hits) == {"judge_lock_contradicted"} and "Email_x.md L1" in hits[0][1]


# ---------- the edit log was folded into the finding ledger ----------
# on 2026-10-04: its parse, applied-status, reversal and receipt canaries live in
# tests/test_judge_findings.py ("the edit log folded in"), run on <stem>.findings.csv.


def test_the_receipt_cli_records_locks(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "judge_receipt", Path(__file__).resolve().parents[1] / "tools" / "judge_receipt.py")
    jr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(jr)
    md = tmp_path / "doc.md"
    md.write_text(DOC + "\nThe board approved the lease, per page 3 of the minutes.\n", encoding="utf-8")
    assert jr.main([str(md), "--lock", "page 3 of the minutes | page 4 of the minutes"]) == 0
    assert jd.load_locks(md)[0]["form"] == "page 3 of the minutes"


def test_a_rule_resolves_to_its_section_wherever_the_skill_keeps_it():
    """The judge's sections sit in SKILL.md and in `references/`; a finding's RULE names either."""
    slugs = set(jd.rule_slugs())
    assert {"label-discipline", "hard-nos", "quantitative-discipline", "recency-discipline", "reader-pass"} <= slugs
    assert jd.normalize_rule("Quantitative discipline") == "quantitative-discipline"
    assert jd.normalize_rule("Hard nos") == "hard-nos"
