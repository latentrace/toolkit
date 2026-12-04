"""Canaries for tools/loops/findings_mine.py (2026-10-03): the judge's finding ledgers mined for the
corrections that flip one way and back, the fixes a later round flags again, and the size of the
edits. SCMP's proofreader logs held 458 suggestions made in both directions (AI to artificial
intelligence and back), visible only in the logs (Cao et al., C+J '26). Synthetic ledgers only."""
import csv
import importlib.util
from pathlib import Path

from wt.checkers import judge as jd

ROOT = Path(__file__).resolve().parents[1]


def _fm():
    spec = importlib.util.spec_from_file_location("findings_mine", ROOT / "tools" / "loops" / "findings_mine.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ledger(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=jd.FINDINGS_HEADER, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in jd.FINDINGS_HEADER})


def _row(rnd, fid, off, edit, outcome="", kind="replace"):
    return {"round": rnd, "digest": "d%s" % rnd, "finding": fid, "pair": 1, "where": "Briefing L1",
            "verdict": "revise", "severity": "low", "offending": off, "edit": edit, "edit_kind": kind,
            "outcome": outcome}


def _corpus(tmp_path):
    _ledger(tmp_path / "docs" / "a" / "A.findings.csv", [
        _row(1, "R1", "The site appears to be his.", "The site is his.", "applied"),
        _row(1, "R2", "The camp was used in July [Primary].", "The camp was used in July [Secondary].", "overruled"),
        _row(1, "R3", "the camp in July", "the camp in the summer", "applied"),
        _row(1, "R4", "hold the performance dates", "would hold the performance dates"),
        _row(2, "R1", "the camp in the summer", "the camp"),
        _row(2, "R2", "hold the performance dates", "would hold the performance dates"),
    ])
    _ledger(tmp_path / "work" / "b" / "B.findings.csv", [
        _row(1, "R1", "The office is his.", "The office appears to be his.", "applied"),
        _row(1, "R2", "The lease was filed [Secondary].", "The lease was filed [Primary].", "applied"),
        _row(1, "A1", "", "Give the day in the Date column.", kind="instruction"),
    ])
    return tmp_path


def test_a_correction_made_in_both_directions_is_a_reversal(tmp_path):
    fm = _fm()
    rows = fm.load_rows(_corpus(tmp_path))
    assert {r["doc"] for r in rows} == {"A", "B"} and len(rows) == 9
    revs = {(r["a"], r["b"]): r for r in fm.reversals(fm.micro_pairs(rows))}
    assert ("appears to be", "is") in revs or ("is", "appears to be") in revs
    assert ("[primary]", "[secondary]") in revs or ("[secondary]", "[primary]") in revs
    chip = revs.get(("[primary]", "[secondary]")) or revs[("[secondary]", "[primary]")]
    assert chip["forward"] == 1 and chip["backward"] == 1 and set(chip["docs"]) == {"A", "B"}
    # "would" inserted twice in one direction only is not a reversal
    assert not any("would" in (a, b) for a, b in revs)


def test_function_words_and_one_off_insertions_are_not_reversals(tmp_path):
    """Sentence splits and joins add "and" in some findings and drop it in others, and trade "a"
    against "the": that is not a rule held two ways.
    An edit whose both sides are function words is not counted, and a word inserted in one place and
    deleted in another counts as a reversal only when each direction is seen at least twice."""
    fm = _fm()
    _ledger(tmp_path / "docs" / "c" / "C.findings.csv", [
        _row(1, "R1", "He paid it and left.", "He paid it, left."),
        _row(1, "R1b", "They met and spoke.", "They met, spoke."),
        _row(1, "R2", "She signed, filed.", "She signed and filed."),
        _row(1, "R2b", "We read, noted.", "We read and noted."),
        _row(1, "R3", "a record of the sale", "the record of the sale"),
        _row(1, "R3b", "the copy of the deed", "a copy of the deed"),
        _row(1, "R4", "the boxing record", "the boxing family record"),
        _row(1, "R5", "the family file", "the file"),
        _row(1, "R6", "the records reviewed show", "the records show"),
        _row(1, "R7", "the deeds reviewed show", "the deeds show"),
        _row(1, "R8", "the minutes show", "the minutes reviewed show"),
        _row(1, "R9", "the ledgers show", "the ledgers reviewed show"),
    ])
    revs = {(r["a"], r["b"]) for r in fm.reversals(fm.micro_pairs(fm.load_rows(tmp_path)))}
    assert revs == {("", "reviewed")} or revs == {("reviewed", "")}


def test_a_later_round_that_flags_a_fix_or_meets_the_same_claim_again_is_named(tmp_path):
    fm = _fm()
    recs = fm.recurrences(fm.load_rows(_corpus(tmp_path)))
    kinds = {(r["doc"], r["round"], r["finding"], r["kind"]) for r in recs}
    assert ("A", 2, "R1", "fix-flagged") in kinds           # round 2 flags round 1's replacement
    assert ("A", 2, "R2", "returned") in kinds              # round 2 meets round 1's claim again
    assert len(recs) == 2


def test_edit_size_and_the_applied_share_by_size(tmp_path):
    fm = _fm()
    st = fm.edit_stats(fm.load_rows(_corpus(tmp_path)))
    assert st["rows"] == 8                                   # the instruction row has no span to measure
    assert 0 < st["median_distance"] < 1 and 0 <= st["rewrite_share"] <= 1
    # decision-based, as the study counts it: applied / (applied + overruled); not-acted and open excluded
    assert st["applied_share"]["all"] == (4, 5)


def test_the_proposal_lines_lead_with_the_reversals_and_the_cli_writes_its_report(tmp_path, capsys):
    fm = _fm()
    root = _corpus(tmp_path)
    lines = fm.proposal_lines(root)
    text = "\n".join(lines)
    assert "Reversal" in text and "appears to be" in text and "fix flagged again" in text.lower()
    out = tmp_path / "report.md"
    assert fm.main(["--root", str(root), "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("# Judge findings mined")
    assert fm.proposal_lines(tmp_path / "empty") == []        # no ledger, nothing proposed
