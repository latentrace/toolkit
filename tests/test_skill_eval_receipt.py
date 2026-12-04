"""tools/skill_eval_receipt.py (the hard rules and the CI-GATE class): a
branch that changes a SKILL.md whose skill has evals carries a ledger row, added on the branch, that measured the
text it carries. CI holds no model key, so the gate checks for the recorded run, never a live one.

The ledger rows are frozen (tests/fixtures/skill_eval_receipt/, six real rows of inputs/skill_impact.csv as of
2026-10-16); the git reads run on throwaway repositories under tmp_path, never on this one."""
import csv
import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from tests.repo_copy import copy_of

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "skill_eval_receipt"


def _ser():
    spec = importlib.util.spec_from_file_location("skill_eval_receipt", ROOT / "tools" / "skill_eval_receipt.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _base_rows():
    with open(FIX / "skill_impact_base.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _row(skill, sha, decision="accepted", baseline_sha="cdab8a40ad7f", verdict="ACCEPT", date="2026-10-16"):
    keys = list(_base_rows()[0].keys())
    row = dict.fromkeys(keys, "")
    row.update(date=date, skill=skill, skill_sha=sha, baseline_sha=baseline_sha, verdict=verdict, decision=decision)
    return row


JUDGE = "lt-editorial-judge"
NEW = "ae41a92648ce"


def test_a_changed_skill_with_a_new_accepted_row_on_its_text_is_green():
    ser = _ser()
    base = _base_rows()
    assert ser.receipt_findings([(JUDGE, NEW)], base + [_row(JUDGE, NEW)], base) == []


def test_a_new_baseline_row_on_the_text_is_a_receipt_too():
    ser = _ser()
    base = _base_rows()
    head = base + [_row(JUDGE, NEW, decision="baseline", baseline_sha="", verdict="BASELINE")]
    assert ser.receipt_findings([(JUDGE, NEW)], head, base) == []


def test_nothing_changed_is_green():
    ser = _ser()
    assert ser.receipt_findings([], _base_rows(), _base_rows()) == []


def test_a_changed_skill_with_no_new_row_is_red():
    ser = _ser()
    base = _base_rows()
    out = ser.receipt_findings([(JUDGE, NEW)], base, base)
    assert len(out) == 1 and out[0].startswith(JUDGE + ": ") and "gained no row" in out[0] and NEW in out[0]


def test_a_tweak_after_the_run_is_red():
    # the branch recorded a run on one text, then edited the skill again: the row measured other words
    ser = _ser()
    base = _base_rows()
    out = ser.receipt_findings([(JUDGE, NEW)], base + [_row(JUDGE, "111111111111")], base)
    assert len(out) == 1 and "111111111111" in out[0] and NEW in out[0]


def test_a_rejected_candidate_is_not_a_receipt():
    # the gate rejected the text the branch still carries; a rejected candidate never became the skill
    ser = _ser()
    base = _base_rows()
    head = base + [_row(JUDGE, NEW, decision="rejected", verdict="REJECT")]
    out = ser.receipt_findings([(JUDGE, NEW)], head, base)
    assert len(out) == 1 and "rejected" in out[0]


def test_a_matching_row_already_on_the_base_is_not_this_branchs_receipt():
    # cdab8a40ad7f is an accepted row on the base; a branch that changes the skill back to it recorded nothing
    ser = _ser()
    base = _base_rows()
    out = ser.receipt_findings([(JUDGE, "cdab8a40ad7f")], base, base)
    assert len(out) == 1 and "gained no row" in out[0]


def test_another_skills_row_is_not_a_receipt():
    ser = _ser()
    base = _base_rows()
    out = ser.receipt_findings([(JUDGE, NEW)], base + [_row("lt-terminal-jobs", NEW)], base)
    assert len(out) == 1 and "gained no row" in out[0]


# --- through a throwaway repository ----------------------------------------------------------------


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def _repo(tmp_path):
    return copy_of("repo", _build_repo, tmp_path / "repo")


def _build_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "skills" / JUDGE / "evals").mkdir(parents=True)
    (repo / "skills" / "plain-skill").mkdir(parents=True)
    (repo / "inputs").mkdir()
    _git(repo, "init", "-q", "-b", "main")
    for k, v in (("user.email", "t@example.org"), ("user.name", "t"), ("commit.gpgsign", "false")):
        _git(repo, "config", k, v)
    (repo / "skills" / JUDGE / "SKILL.md").write_text("# judge\n\nv1\n", encoding="utf-8")
    (repo / "skills" / JUDGE / "evals" / "evals.json").write_text("{}\n", encoding="utf-8")
    (repo / "skills" / "plain-skill" / "SKILL.md").write_text("# plain\n", encoding="utf-8")
    shutil.copy(FIX / "skill_impact_base.csv", repo / "inputs" / "skill_impact.csv")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "claude/skill-edit")
    return repo


def _commit(repo, msg):
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_the_cli_reds_an_unmeasured_edit_and_greens_once_the_row_lands(tmp_path, capsys):
    ser = _ser()
    repo = _repo(tmp_path)
    args = ["--repo", str(repo), "--base", "main"]

    # a skill without evals changes: nothing to check
    (repo / "skills" / "plain-skill" / "SKILL.md").write_text("# plain\n\nedited\n", encoding="utf-8")
    _commit(repo, "plain edit")
    assert ser.main(args) == 0
    assert "RECEIPT: GREEN" in capsys.readouterr().out

    # the judge skill changes with no ledger row: red
    text = "# judge\n\nv2, an edit\n"
    (repo / "skills" / JUDGE / "SKILL.md").write_text(text, encoding="utf-8")
    _commit(repo, "judge edit")
    assert ser.main(args) == 1
    out = capsys.readouterr().out
    assert "RECEIPT: RED" in out and JUDGE in out

    # the run is recorded on the text the branch carries: green, and the summary file says so
    sha = ser.skill_sha(text)
    with open(repo / "inputs" / "skill_impact.csv", "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(_base_rows()[0].keys()), lineterminator="\n")
        w.writerow(_row(JUDGE, sha))
    _commit(repo, "eval run recorded")
    summary = tmp_path / "summary.md"
    assert ser.main(args + ["--summary", str(summary)]) == 0
    assert "RECEIPT: GREEN" in capsys.readouterr().out
    assert "RECEIPT: GREEN" in summary.read_text(encoding="utf-8")

    # one more word after the run: red again
    (repo / "skills" / JUDGE / "SKILL.md").write_text(text + "one more line\n", encoding="utf-8")
    _commit(repo, "tweak after the run")
    assert ser.main(args) == 1
    assert sha in capsys.readouterr().out


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_an_unreadable_base_exits_2(tmp_path, capsys):
    ser = _ser()
    repo = _repo(tmp_path)
    assert ser.main(["--repo", str(repo), "--base", "no-such-ref"]) == 2
    assert "RECEIPT: ERROR" in capsys.readouterr().out


# --- the workflow keeps the gate wired (settings-file-canary pattern; no YAML parser in the pinned set) ----------


def _receipts_job():
    text = (ROOT / ".github" / "workflows" / "suite.yml").read_text(encoding="utf-8")
    job = text.split("\n  receipts:\n", 1)[1]
    return job.split("\n  # Main-push provenance tripwire.", 1)[0]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_a_changed_reference_file_owes_a_row_like_the_skill_it_belongs_to(tmp_path, capsys):
    """The judge's rules sit in `references/` since 2026-11-10, so an edit there is an edit to the skill."""
    ser = _ser()
    repo = _repo(tmp_path)
    args = ["--repo", str(repo), "--base", "main"]
    (repo / "skills" / "plain-skill" / "references").mkdir()
    (repo / "skills" / "plain-skill" / "references" / "a.md").write_text("# a\n", encoding="utf-8")
    _commit(repo, "a reference file of a skill without evals")
    assert ser.main(args) == 0
    capsys.readouterr()

    (repo / "skills" / JUDGE / "references").mkdir()
    (repo / "skills" / JUDGE / "references" / "numbers.md").write_text("# Numbers\n\na rule\n", encoding="utf-8")
    _commit(repo, "a reference edit, SKILL.md untouched")
    assert ser.main(args) == 1
    out = capsys.readouterr().out
    assert "RECEIPT: RED" in out and JUDGE in out and "gained no row" in out

    # The text sha: a row keyed by SKILL.md alone measures none of the reference text, so it does not
    # clear this gate. It is red.
    legacy = ser.skill_sha("# judge\n\nv1\n")
    with open(repo / "inputs" / "skill_impact.csv", "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(_base_rows()[0].keys()), lineterminator="\n")
        w.writerow(_row(JUDGE, legacy))
    _commit(repo, "eval run recorded on the SKILL.md alone")
    assert ser.main(args) == 1
    out = capsys.readouterr().out
    assert "RECEIPT: RED" in out and "not the text it carries" in out

    sha = ser.text_sha("# judge\n\nv1\n", {"numbers.md": "# Numbers\n\na rule\n"})
    assert sha != legacy and sha.startswith(legacy + "+")
    with open(repo / "inputs" / "skill_impact.csv", "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(_base_rows()[0].keys()), lineterminator="\n")
        w.writerow(_row(JUDGE, sha))
    _commit(repo, "eval run recorded on the skill's text, its reference file with it")
    assert ser.main(args) == 0
    assert "RECEIPT: GREEN" in capsys.readouterr().out

    # one more word in the reference file after the run: red again
    (repo / "skills" / JUDGE / "references" / "numbers.md").write_text("# Numbers\n\na rule, edited\n",
                                                                     encoding="utf-8")
    _commit(repo, "reference tweak after the run")
    assert ser.main(args) == 1
    assert sha in capsys.readouterr().out
