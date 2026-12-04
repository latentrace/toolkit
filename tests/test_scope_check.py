"""The scope-subset check (docs/tasks.md card of 2026-08-21; parse contract B.2 of an earlier job): a
remote-lane PR's changed paths must sit inside the brief's guardrails block. Built 2026-10-03 on the maintainer's "anything else left open we could build". The check reads only the
fenced block, never the brief's prose. Tiny git repos under tmp_path; no live data."""
import importlib.util
import subprocess
from pathlib import Path
from tests.repo_copy import copy_of

ROOT = Path(__file__).resolve().parents[1]


def _sc():
    spec = importlib.util.spec_from_file_location("scope_check", ROOT / "tools" / "loops" / "scope_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BLOCK = {"write_surfaces": ["wt/sources/sam/", "tests/test_sam.py",
                            "docs/kickoffs/Kickoff_JOB_<date>.md", "docs/tasks.md"],
         "canon_rows": 0,
         "closeout_paths": ["docs/session-handoffs/stanzas/<date>/JOB.md", "inputs/deltas/JOB.csv"],
         "max_new_deps": 0}
BRIEF = "docs/claude-code/JOB_2026-10-03.md"


def test_paths_inside_the_block_pass():
    sc = _sc()
    changed = ["wt/sources/sam/client.py", "tests/test_sam.py", "docs/kickoffs/Kickoff_JOB_2026-10-03.md",
               "docs/session-handoffs/stanzas/2026-10-03/JOB.md", "inputs/deltas/JOB.csv", BRIEF,
               "inputs/cycle_log.csv", "docs/context/Context_Brief_current.md",
               "docs/session-handoffs/Session_Handoff_2026-10-03.md"]
    assert sc.scope_violations(changed, BLOCK, BRIEF) == []


def test_a_path_outside_the_block_is_named():
    sc = _sc()
    v = sc.scope_violations(["wt/sources/sam/client.py", "wt/dossier/render.py", "tests/test_samx.py"],
                            BLOCK, BRIEF)
    assert v == ["wt/dossier/render.py: outside the brief's write surfaces",
                 "tests/test_samx.py: outside the brief's write surfaces"]


def test_canon_under_canon_rows_zero_is_a_violation_even_when_listed():
    sc = _sc()
    block = dict(BLOCK, write_surfaces=BLOCK["write_surfaces"] + ["data/nodes_v2.csv"])
    v = sc.scope_violations(["data/nodes_v2.csv"], block, BRIEF)
    assert v == ["data/nodes_v2.csv: canon changed under canon_rows: 0"]
    block["canon_rows"] = 12
    assert sc.scope_violations(["data/nodes_v2.csv"], block, BRIEF) == []


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def _repo(tmp_path):
    return copy_of("repo", _build_repo, tmp_path / "repo")


def _build_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "canary@example.org")
    _git(repo, "config", "user.name", "canary")
    brief = repo / BRIEF
    brief.parent.mkdir(parents=True)
    brief.write_text("# JOB\n\n```guardrails\nwrite_surfaces:\n  - wt/sources/sam/\ncanon_rows: 0\n"
                     "closeout_paths:\n  - inputs/deltas/JOB.csv\nmax_new_deps: 0\n```\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "claude/job")
    return repo


def test_the_cli_reads_the_branch_diff_against_its_merge_base(tmp_path, capsys):
    sc = _sc()
    repo = _repo(tmp_path)
    (repo / "wt/sources/sam").mkdir(parents=True)
    (repo / "wt/sources/sam/client.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "in scope")
    assert sc.main(["--repo", str(repo), "--brief", BRIEF, "--base", "main"]) == 0
    assert "SCOPE: GREEN" in capsys.readouterr().out
    (repo / "ops_check.py").write_text("y = 2\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "out of scope")
    assert sc.main(["--repo", str(repo), "--brief", BRIEF, "--base", "main"]) == 1
    out = capsys.readouterr().out
    assert "SCOPE: RED" in out and "ops_check.py: outside the brief's write surfaces" in out


def test_a_brief_without_a_block_is_refused(tmp_path, capsys):
    sc = _sc()
    repo = _repo(tmp_path)
    (repo / "plain.md").write_text("# a brief with prose scope only\n", encoding="utf-8")
    assert sc.main(["--repo", str(repo), "--brief", "plain.md", "--base", "main"]) == 2
    assert "no guardrails block" in capsys.readouterr().out


# --- the branch's brief, found without being told -------------------
# CI runs on a push and cannot be told which brief a branch belongs to (a hard rule's exposure line).

NEW_BRIEF = "docs/claude-code/NEW_2026-10-16.md"
OLD_BRIEF = "docs/claude-code/OLD_2026-10-01.md"
FENCE = "```"


def _brief_text(surfaces, canon_rows=0):
    lines = "".join("  - %s\n" % s for s in surfaces)
    return "# B\n\n%sguardrails\nwrite_surfaces:\n%scanon_rows: %d\nmax_new_deps: 0\n%s\n" % (
        FENCE, lines, canon_rows, FENCE)


def _reader(texts):
    return lambda p: texts.get(p)


def test_an_added_brief_outranks_an_edited_one():
    sc = _sc()
    texts = {NEW_BRIEF: _brief_text(["wt/new/"]), OLD_BRIEF: _brief_text(["wt/old/"])}
    briefs, basis = sc.branch_briefs([("M", OLD_BRIEF), ("A", NEW_BRIEF), ("M", "wt/new/a.py")], _reader(texts))
    assert [p for p, _ in briefs] == [NEW_BRIEF] and basis == "added"
    briefs, basis = sc.branch_briefs([("M", OLD_BRIEF), ("M", "wt/old/a.py")], _reader(texts))
    assert [p for p, _ in briefs] == [OLD_BRIEF] and basis == "edited"


def test_a_brief_without_a_block_a_deleted_brief_and_a_subfolder_file_are_not_briefs():
    sc = _sc()
    texts = {NEW_BRIEF: "# prose scope only\n", OLD_BRIEF: _brief_text(["wt/old/"]),
             "docs/claude-code/attachments/X.md": _brief_text(["wt/x/"])}
    ns = [("A", NEW_BRIEF), ("D", OLD_BRIEF), ("A", "docs/claude-code/attachments/X.md")]
    assert sc.branch_briefs(ns, _reader(texts)) == ([], None)


def test_the_branch_name_maps_to_a_brief_when_the_branch_touches_none():
    sc = _sc()
    path = "docs/claude-code/SAMPLE-WIRING_2026-10-16.md"
    texts = {path: _brief_text(["tools/closeout.py"])}
    briefs, basis = sc.branch_briefs([("M", "tools/closeout.py")], _reader(texts),
                                     branch="claude/sample-wiring-2026-10-16")
    assert [p for p, _ in briefs] == [path] and basis == "branch name"
    # a session-named branch maps to nothing
    assert sc.branch_briefs([("M", "tools/closeout.py")], _reader(texts),
                            branch="claude/focused-bohr-89752f") == ([], None)


def test_several_briefs_check_as_a_union():
    # a landing branch stacks several jobs: a path passes when any one block covers it
    sc = _sc()
    a = ("docs/claude-code/A_2026-10-16.md", {"write_surfaces": ["wt/a/"], "canon_rows": 0})
    b = ("docs/claude-code/B_2026-10-16.md", {"write_surfaces": ["wt/b/", "data/nodes_v2.csv"], "canon_rows": 3})
    assert sc.scope_violations_any(["wt/a/x.py", "wt/b/y.py", a[0], b[0], "data/nodes_v2.csv"], [a, b]) == []
    assert sc.scope_violations_any(["wt/c/z.py"], [a, b]) == ["wt/c/z.py: outside the brief's write surfaces"]
    assert sc.scope_violations_any(["data/nodes_v2.csv"], [a]) == [
        "data/nodes_v2.csv: canon changed under canon_rows: 0"]


def test_auto_finds_the_added_brief_and_writes_the_summary(tmp_path, capsys):
    sc = _sc()
    repo = _repo(tmp_path)
    (repo / NEW_BRIEF).write_text(_brief_text(["wt/new/"]), encoding="utf-8")
    (repo / "wt/new").mkdir(parents=True)
    (repo / "wt/new/a.py").write_text("a = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "brief and in-scope code")
    summary = tmp_path / "summary.md"
    args = ["--repo", str(repo), "--auto", "--base", "main", "--branch", "claude/job"]
    assert sc.main(args + ["--summary", str(summary)]) == 0
    out = capsys.readouterr().out
    assert "SCOPE: GREEN" in out and NEW_BRIEF in out and "added" in out
    assert "SCOPE: GREEN" in summary.read_text(encoding="utf-8")
    (repo / "ops_check.py").write_text("y = 2\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "out of scope")
    assert sc.main(args) == 1
    assert "ops_check.py: outside the brief's write surfaces" in capsys.readouterr().out


def test_auto_skips_a_branch_with_no_brief_and_maps_a_job_named_branch(tmp_path, capsys):
    sc = _sc()
    repo = _repo(tmp_path)                       # BRIEF sits on main, untouched by the branch
    (repo / "notes.md").write_text("n\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "no brief")
    assert sc.main(["--repo", str(repo), "--auto", "--base", "main", "--branch", "claude/job"]) == 0
    assert "SCOPE: SKIP" in capsys.readouterr().out
    assert sc.main(["--repo", str(repo), "--auto", "--base", "main", "--branch", "claude/job-2026-10-03"]) == 1
    out = capsys.readouterr().out
    assert "SCOPE: RED" in out and BRIEF in out and "notes.md" in out


def test_a_rename_out_of_an_unlisted_path_is_checked_on_both_sides(tmp_path, capsys):
    # git reports `R100 old new`; both sides are checked, so moving a file from outside the surfaces
    # into them is not GREEN and the deletion shows
    sc = _sc()
    repo = _repo(tmp_path)
    _git(repo, "checkout", "-q", "main")
    (repo / "ops_check.py").write_text("y = 2\n" * 20, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "an out-of-scope file on main")
    _git(repo, "checkout", "-q", "claude/job")
    _git(repo, "merge", "-q", "main")
    (repo / "wt/sources/sam").mkdir(parents=True)
    _git(repo, "mv", "ops_check.py", "wt/sources/sam/ops_check.py")
    _git(repo, "commit", "-q", "-m", "move it into scope")
    assert sc.main(["--repo", str(repo), "--brief", BRIEF, "--base", "main"]) == 1
    assert "ops_check.py: outside the brief's write surfaces" in capsys.readouterr().out
    assert sc.main(["--repo", str(repo), "--auto", "--base", "main", "--branch", "claude/job-2026-10-03"]) == 1
    assert "ops_check.py: outside the brief's write surfaces" in capsys.readouterr().out
