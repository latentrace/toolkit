"""Known-answer canaries for tools/skill_growth_scan.py.

The fixture pair under tests/fixtures/skill_growth/ adds four prose lines and a code fence to a base skill and
removes one line. Every count below was written before the module existed and read against the fixture by hand,
so a regex that drifts (a capital inside a command counted, a date inside a path counted, a fence line read as
prose) turns a number here. Loaded by path (tools/ is not a package)."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

_MOD = Path(__file__).resolve().parents[1] / "tools" / "skill_growth_scan.py"
_spec = importlib.util.spec_from_file_location("skill_growth_scan", _MOD)
sgs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sgs)

FIX = Path(__file__).resolve().parent / "fixtures" / "skill_growth"
BASE = (FIX / "base.md").read_text(encoding="utf-8")
HEAD = (FIX / "head.md").read_text(encoding="utf-8")


def test_the_fixture_growth_is_the_evals_word_delta():
    summary, _ = sgs.scan_skill(BASE, HEAD)
    assert summary["words_base"] == len(BASE.split())
    assert summary["words_head"] == len(HEAD.split())
    assert summary["delta"] == len(HEAD.split()) - len(BASE.split())
    # the em dash is a word to str.split and none to wc -w, which is the 3% the eval's loose end names
    assert summary["wc_head"] == summary["words_head"] - 2


def test_added_prose_lines_exclude_the_fence_and_the_removed_line_is_counted_removed():
    summary, ranked = sgs.scan_skill(BASE, HEAD)
    assert summary["prose_lines_added"] == 4
    assert summary["lines_removed"] == 1
    assert summary["lines_added"] == 4 + 4   # the fence: the blank before it, opener, one line, closer
    assert all("code fence" not in r["text"] for r in ranked)


def test_register_signals_are_the_hand_counts():
    summary, _ = sgs.scan_skill(BASE, HEAD)
    assert summary["pressure"] == 1       # MANDATORY
    assert summary["capitals"] == 1       # NEVER (the one inside the fence is not prose)
    assert summary["dash"] == 1
    assert summary["never"] == 1          # the lowercase one; NEVER is a capital
    assert summary["prohibition"] == 2    # "NEVER skip", "No merges"
    assert summary["dated"] == 1
    assert summary["incident"] == 2       # SAMPLE-EVAL and "once"
    assert summary["colon"] == 1          # "held: a count"
    assert summary["imperative"] == 1     # "Run the suite"
    assert summary["register_lines"] == 4  # every added line but none; "Run ..." counts through imperative


def test_fact_signals_count_code_numbers_and_references_and_not_the_date():
    summary, _ = sgs.scan_skill(BASE, HEAD)
    assert summary["code"] == 1           # `pytest -q`; `tools/x.py` is in the base
    assert summary["refs"] == 2           # ADR-029, row 40
    assert summary["numbers"] == 1        # "about 50 rows"; 2026-10-09 is dated, 029 and 40 are refs


def test_show_ranks_the_loudest_line_first():
    _, ranked = sgs.scan_skill(BASE, HEAD)
    assert ranked[0]["text"].startswith("- NEVER skip the probe")
    assert ranked[0]["register"] == 2 + 1 + 1 + 1 + 1   # pressure x2, capital, dash, dated, prohibition
    assert ranked[-1]["text"].startswith("- Run the suite")


def test_a_capital_inside_code_and_a_date_inside_a_path_are_facts_not_register():
    sig = sgs.line_signals("Run `NEVER_FLAG=1 tools/x.py` on `docs/claude-code/JOB_2026-10-09.md` first.")
    assert sig["capitals"] == 0 and sig["dated"] == 0 and sig["code"] == 2 and sig["imperative"] == 1


def test_a_skill_absent_at_base_counts_every_line_as_added():
    summary, _ = sgs.scan_skill(None, HEAD)
    assert summary["words_base"] is None and summary["delta"] is None
    assert summary["prose_lines_added"] == len(sgs.prose_lines(HEAD.splitlines()))


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.org")
    _git(tmp_path, "config", "user.name", "t")
    d = tmp_path / "skills" / "demo"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(BASE, encoding="utf-8")
    _git(tmp_path, "add", "skills")
    _git(tmp_path, "commit", "-q", "-m", "base")
    (d / "SKILL.md").write_text(HEAD, encoding="utf-8")
    _git(tmp_path, "add", "skills")
    _git(tmp_path, "commit", "-q", "-m", "head")
    return tmp_path


def test_the_git_path_reads_base_from_history_and_head_from_the_tree_or_a_commit(repo):
    by_tree = sgs.scan(repo, "HEAD~1")
    by_commit = sgs.scan(repo, "HEAD~1", head="HEAD")
    assert by_tree["demo"][0] == by_commit["demo"][0] == sgs.scan_skill(BASE, HEAD)[0]
    (repo / "skills" / "demo" / "SKILL.md").write_text(HEAD + "\nAn uncommitted ALWAYS line.\n", encoding="utf-8")
    assert sgs.scan(repo, "HEAD~1")["demo"][0]["capitals"] == 2
    assert sgs.scan(repo, "HEAD~1", head="HEAD")["demo"][0]["capitals"] == 1


def test_cli_json_and_show(repo, capsys):
    assert sgs.main(["--base", "HEAD~1", "--root", str(repo), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["demo"]["summary"]["prose_lines_added"] == 4
    assert sgs.main(["--base", "HEAD~1", "--root", str(repo), "--show", "demo", "--top", "2"]) == 0
    out = capsys.readouterr().out
    assert "NEVER skip the probe" in out and "Run the suite" not in out
    assert sgs.main(["--base", "HEAD~1", "--root", str(repo), "--show", "nope"]) == 2
