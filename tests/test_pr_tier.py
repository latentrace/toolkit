"""Pins for tools/pr_tier.py, the review tier a change carries (SAMPLE-TIER 2026-10-17).

The table, the highest-row rule, each detector, the author raise, the summary, the CLI on a throwaway
repository, and the eval over past pull requests frozen in tests/fixtures/pr_tier_eval/cases.csv. Pure
logic and a scratch repository only; the live repository is never read."""
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("pr_tier_under_test", _ROOT / "tools" / "pr_tier.py")
pt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pt)

FIXTURE = _ROOT / "tests" / "fixtures" / "pr_tier_eval" / "cases.csv"


# --- the table ------------------------------------------------------------------------------------

@pytest.mark.parametrize("path,tier,tag", [
    (".claude/settings.json", 3, "root-of-trust"),
    ("tools/hooks/pretooluse_guard.py", 3, "root-of-trust"),   # the root of trust outranks code
    ("tools/security/apply_deny_rules.py", 3, "root-of-trust"),
    ("wt/security/approval.py", 3, "root-of-trust"),
    ("tools/lt.ps1", 3, "root-of-trust"),
    ("tools/lt_vault.py", 3, "root-of-trust"),             # the vault's run half, as CODEOWNERS names it
    ("tools/gate_firings.py", 3, "root-of-trust"),         # runs inside both blocking hooks
    ("tools/remote_setup/setup_env.sh", 3, "root-of-trust"),  # every container start, outside the guard (H3)
    ("tools/remote_setup/user_settings.py", 3, "root-of-trust"),
    ("tests/test_guard_closure.py", 3, "root-of-trust"),   # the oracle for what the pinned set holds
    ("tools/hooks/guard_sync.py", 3, "root-of-trust"),
    ("docs/security/patches/2026-10-17-bws-deny.patch", 3, "root-of-trust"),
    (".github/workflows/suite.yml", 3, "root-of-trust"),
    (".gitignore", 3, "root-of-trust"),
    (".gitattributes", 3, "root-of-trust"),
    (".gitleaks.toml", 3, "root-of-trust"),               # an allowlist edit can blind the secret scanner
    (".gitleaksignore", 3, "root-of-trust"),
    ("docs/security/hooks/pre-commit-gitleaks", 3, "root-of-trust"),
    ("CLAUDE.md", 3, "governance"),
    ("AGENTS.md", 3, "governance"),
    ("docs/PROJECT_INSTRUCTIONS.md", 3, "governance"),
    ("docs/adr/Architecture_Decisions.md", 3, "governance"),
    ("docs/Rule_Map.md", 3, "governance"),
    ("data/nodes_v2.csv", 2, "canon"),
    ("archive/backups/nodes_v2.csv.bak", 2, "canon-backup"),   # CODEOWNERS puts canon's backups with the maintainer
    ("docs/outreach/ixworth_sources/LatentTrace_Ixworth_Briefing_6_2026-10-14.md", 2, "partner"),
    ("work/ixworth/deliverable/LatentTrace_Ixworth_Briefing_2_2026-09-16.pdf", 2, "partner"),
    ("requirements-render.txt", 2, "dependency"),
    ("package.json", 2, "dependency"),
    ("skills/lt-editorial-judge/SKILL.md", 1, "instructions"),
    ("skills/lt-registry-kit/references/site-cards.md", 1, "instructions"),
    ("wt/sources/fec/fec_client.py", 1, "code"),
    ("work/ixworth_desk_reads/hold.py", 1, "code"),
    ("tests/test_landing.py", 1, "code"),
    ("ops_check.py", 1, "code"),
    ("pytest.ini", 1, "code"),
    ("env.tpl", 1, "code"),
    ("docs/claude-code/SAMPLE-TIER_2026-10-17.md", 0, "record"),
    ("docs/session-handoffs/stanzas/2026-10-17/SAMPLE-TIER.md", 0, "record"),
    ("inputs/cycle_log.csv", 0, "record"),
    ("work/ixworth/notes.md", 0, "record"),
])
def test_each_path_takes_its_highest_row(path, tier, tag):
    assert pt.file_tier(path) == (tier, tag)


def test_a_change_takes_its_highest_file_and_lists_every_file():
    r = pt.classify(["docs/x.md", "wt/a.py", "data/nodes_v2.csv"])
    assert r["tier"] == 2 and r["tag"] == "canon"
    assert [f[0] for f in r["files"]] == ["data/nodes_v2.csv", "wt/a.py", "docs/x.md"]   # highest first


def test_an_empty_change_is_tier_zero():
    r = pt.classify([])
    assert r["tier"] == 0 and r["files"] == [] and r["stops"] == []


def test_every_tier_names_who_reviews():
    assert "author" in pt.REVIEWERS[0]
    assert "other than" in pt.REVIEWERS[1]
    assert "the maintainer" in pt.REVIEWERS[2]
    assert "both" in pt.REVIEWERS[3]


# --- detectors ------------------------------------------------------------------------------------

def _diff(path, added=(), removed=()):
    body = "".join("-%s\n" % ln for ln in removed) + "".join("+%s\n" % ln for ln in added)
    return "diff --git a/%s b/%s\n--- a/%s\n+++ b/%s\n@@ -1,1 +1,1 @@\n%s" % (path, path, path, path, body)


def test_a_key_shaped_literal_is_a_stop_and_tier_three():
    key = "sk-ant-" + "Q7v" * 10
    r = pt.classify(["wt/x.py"], diff_text=_diff("wt/x.py", added=['KEY = "%s"' % key]))
    assert r["tier"] == 3 and any("key-shaped" in s for s in r["stops"])
    assert key not in "\n".join(pt.summary_lines(r))                     # never echoed


def test_a_key_shaped_literal_under_tests_is_still_a_stop():
    """A real key committed under tests/ is still a key. Fixtures build fakes at runtime."""
    key = "sk-ant-" + "Q7v" * 10
    r = pt.classify(["tests/test_x.py"], diff_text=_diff("tests/test_x.py", added=['KEY = "%s"' % key]))
    assert r["tier"] == 3 and any("key-shaped" in s for s in r["stops"])


def test_a_fake_built_at_runtime_is_not_a_literal():
    r = pt.classify(["tests/test_x.py"], diff_text=_diff("tests/test_x.py", added=['KEY = "sk-ant-" + "Q7v" * 10']))
    assert r["stops"] == [] and r["tier"] == 1


def test_a_hyphenated_sk_key_is_a_stop():
    """Project-scoped keys carry hyphens and underscores after sk-, as the guard accepts."""
    key = "sk-proj-" + "Ab3_" * 10
    r = pt.classify(["wt/x.py"], diff_text=_diff("wt/x.py", added=['KEY = "%s"' % key]))
    assert any("key-shaped" in s for s in r["stops"])


def test_a_risk_slug_is_not_a_key():
    line = "see /news/risk-assessment-of-the-northern-sea-route-shipping-lanes-2026"
    r = pt.classify(["docs/x.md"], diff_text=_diff("docs/x.md", added=[line]))
    assert r["stops"] == [] and r["tier"] == 0


def test_a_conflict_marker_is_a_stop():
    r = pt.classify(["work/RUNNING.md"], diff_text=_diff("work/RUNNING.md", added=["<<<<<<< HEAD", "a", "=======",
                                                                                    "b", ">>>>>>> theirs"]))
    assert any("conflict marker" in s for s in r["stops"])


def test_a_quoted_path_still_feeds_the_detectors():
    """git C-quotes a path holding a quote, a backslash or (core.quotepath on) a non-ASCII
    byte, and the header regex read no path from the quoted form, so every line under it went unscanned."""
    key = "sk-ant-" + "Q7v" * 10
    for shown, path in (('"wt/caf\\303\\251.py"', "wt/caf\u00e9.py"), ('"docs/q\\"x.md"', 'docs/q"x.md')):
        a, b = shown.replace('"wt/', '"a/wt/').replace('"docs/', '"a/docs/'), \
               shown.replace('"wt/', '"b/wt/').replace('"docs/', '"b/docs/')
        diff = "diff --git %s %s\n--- /dev/null\n+++ %s\n@@ -0,0 +1 @@\n+KEY = \"%s\"\n" % (a, b, b, key)
        assert list(pt.diff_lines(diff)) == [path]
        assert any("key-shaped" in s for s in pt.classify([path], diff_text=diff)["stops"])


def test_a_path_with_a_space_keeps_its_own_name():
    """The header regex split `a/tests/a b/test_x.py b/tests/a b/test_x.py` at the first ' b/', so the
    path read as `test_x.py b/tests/...`, outside tests/, and a removed test went unseen. git ends an
    unquoted +++ path that holds a space with a tab."""
    path = "tests/a b/test_x.py"
    diff = ("diff --git a/%s b/%s\n--- a/%s\t\n+++ b/%s\t\n@@ -1 +0,0 @@\n-def test_the_guard_holds():\n"
            % (path, path, path, path))
    assert list(pt.diff_lines(diff)) == [path]
    r = pt.classify([path], diff_text=diff)
    assert any(t == "check-weakened" and path in why for _, t, why in r["raises"])


def test_a_hunk_under_a_header_that_cannot_be_read_is_a_stop():
    """Fail closed: content git printed under a header this parser cannot read is a STOP, never skipped."""
    diff = "diff --git weird header\n--- \"a/unterminated\n+++ \"b/unterminated\n@@ -0,0 +1 @@\n+x = 1\n"
    assert any("header" in s for s in pt.classify(["wt/x.py"], diff_text=diff)["stops"])


def test_a_separator_left_alone_is_a_stop_and_a_heading_underline_is_not():
    """Partial cleanup can leave only the bare seven-'=' separator."""
    r = pt.classify(["wt/x.py"], diff_text=_diff("wt/x.py", added=["a = 1", "=======", "b = 2"]))
    assert any("conflict marker" in s for s in r["stops"])
    heading = _diff("docs/x.md", added=["A longer title", "=============="])
    assert pt.classify(["docs/x.md"], diff_text=heading)["stops"] == []


@pytest.mark.parametrize("path,added,removed", [
    ("tests/test_x.py", ["@pytest.mark.skip(reason='later')"], []),
    ("tests/test_x.py", ["@pytest.mark.xfail"], []),
    ("tests/test_x.py", ["    pytest.skip('flaky')"], []),
    ("pytest.ini", ["addopts = --deselect tests/test_x.py::test_y"], []),
    ("tests/test_x.py", [], ["def test_the_guard_refuses_a_chain():"]),
])
def test_a_weakened_check_raises_to_two(path, added, removed):
    r = pt.classify([path], diff_text=_diff(path, added=added, removed=removed))
    assert r["tier"] == 2 and any(t == "check-weakened" for _, t, _ in r["raises"])


def test_a_deselect_counts_only_in_runner_config():
    line = ["    run: pytest --deselect tests/test_x.py::test_y"]
    assert pt.classify([".github/workflows/suite.yml"],
                       diff_text=_diff(".github/workflows/suite.yml", added=line))["raises"]
    assert pt.classify(["tests/test_x.py"], diff_text=_diff("tests/test_x.py", added=line))["raises"] == []


def test_a_mention_of_a_skip_is_not_a_weakened_check():
    """The first self-run (on this job's own branch) raised check-weakened on the brief, this module's
    regex and the test data: a mention is not a skip."""
    doc = _diff("docs/claude-code/X.md", added=["an added `pytest.mark.skip` or `continue-on-error: true`"])
    assert pt.classify(["docs/claude-code/X.md"], diff_text=doc)["raises"] == []
    code = _diff("tools/x.py", added=['PATTERN = r"pytest\\.mark\\.skip"'])
    assert pt.classify(["tools/x.py"], diff_text=code)["raises"] == []
    data = _diff("tests/test_x.py", added=["    ([\"@pytest.mark.skip(reason='later')\"], []),"])
    assert pt.classify(["tests/test_x.py"], diff_text=data)["raises"] == []


def test_continue_on_error_is_a_weakened_check_even_where_the_path_is_already_three():
    r = pt.classify([".github/workflows/suite.yml"],
                    diff_text=_diff(".github/workflows/suite.yml", added=["        continue-on-error: true"]))
    assert r["tier"] == 3 and any(t == "check-weakened" for _, t, _ in r["raises"])


def test_a_new_host_in_code_raises_to_two_and_an_edited_one_does_not():
    new = _diff("wt/sources/x/client.py", added=['API = "https://api.newhost.example/v1"'])
    assert pt.classify(["wt/sources/x/client.py"], diff_text=new)["tier"] == 2
    edited = _diff("wt/sources/x/client.py", added=['API = "https://api.newhost.example/v2"'],
                   removed=['API = "https://api.newhost.example/v1"'])
    assert pt.classify(["wt/sources/x/client.py"], diff_text=edited)["tier"] == 1
    in_test = _diff("tests/test_client.py", added=['URL = "https://api.newhost.example/v1"'])
    assert pt.classify(["tests/test_client.py"], diff_text=in_test)["tier"] == 1


@pytest.mark.parametrize("path,line", [
    ("tools/fetch.sh", "curl -s https://new.example/v1/items"),
    ("tools/fetch.ps1", "Invoke-RestMethod https://new.example/v1/items"),
    ("tools/fetch.cmd", "curl https://new.example/v1/items"),
])
def test_an_unquoted_host_in_a_shell_script_raises_to_two(path, line):
    """Shell scripts write URLs bare; a comment line is not an endpoint."""
    assert pt.classify([path], diff_text=_diff(path, added=[line]))["tier"] == 2
    assert pt.classify([path], diff_text=_diff(path, added=["# see https://new.example/docs"]))["tier"] == 1


def test_a_duplicated_cycle_log_run_id_is_a_stop():
    log = "run_id,job\nR096,SAMPLE-ONE\nR097,SAMPLE-TWO\nR097,SAMPLE-TIER\n"
    r = pt.classify(["inputs/cycle_log.csv"], cycle_log_text=log)
    assert any("R097" in s for s in r["stops"])
    clean = "run_id,job\nR096,SAMPLE-ONE\nR097,SAMPLE-TWO\nR098,SAMPLE-TIER\n"
    assert pt.classify(["inputs/cycle_log.csv"], cycle_log_text=clean)["stops"] == []


def test_a_detector_never_lowers_a_tier():
    r = pt.classify(["data/nodes_v2.csv"], diff_text=_diff("data/nodes_v2.csv", added=["P1,x"]))
    assert r["tier"] == 2


# --- the author --------------------------------------------------------------------------------------

def test_an_untrusted_author_raises_tier_zero_to_one():
    assert pt.classify(["docs/x.md"], author="second-investigator")["tier"] == 1
    assert pt.classify(["docs/x.md"], author="latentrace")["tier"] == 0
    assert pt.classify(["docs/x.md"])["tier"] == 0                   # no author given: no raise
    assert pt.classify(["wt/a.py"], author="second-investigator")["tier"] == 1   # nothing above zero moves


# --- the summary ------------------------------------------------------------------------------------

def test_the_summary_starts_with_the_tier_and_the_count():
    r = pt.classify(["data/nodes_v2.csv", "docs/x.md"])
    lines = pt.summary_lines(r)
    assert lines[0].startswith("Review tier 2 (canon): 2 file(s)")
    assert any(pt.REVIEWERS[2] in ln for ln in lines)
    assert any("data/nodes_v2.csv" in ln and "canon" in ln for ln in lines)


def test_the_summary_says_plainly_when_nothing_stops_it():
    assert any(ln.startswith("No STOP") for ln in pt.summary_lines(pt.classify(["docs/x.md"])))


# --- the CLI on a throwaway repository ----------------------------------------------------------------

def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_the_cli_reads_a_branch_against_its_base(tmp_path, capsys):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "probe@example.org")
    _git(repo, "config", "user.name", "probe")
    (repo / "docs").mkdir()
    (repo / "docs" / "a.md").write_text("a\n", encoding="utf-8")
    _git(repo, "add", "docs/a.md")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "claude/x")
    (repo / "data").mkdir()
    (repo / "data" / "nodes_v2.csv").write_text("id\nP1\n", encoding="utf-8")
    _git(repo, "add", "data/nodes_v2.csv")
    _git(repo, "commit", "-q", "-m", "canon")
    summary = tmp_path / "summary.md"
    assert pt.main(["--base", "main", "--head", "HEAD", "--repo", str(repo), "--summary", str(summary)]) == 0
    out = capsys.readouterr().out
    assert "Review tier 2 (canon)" in out and "Review tier 2" in summary.read_text(encoding="utf-8")
    (repo / "docs" / "a.md").write_text("<<<<<<< HEAD\na\n=======\nb\n>>>>>>> x\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "marker")
    assert pt.main(["--base", "main", "--head", "HEAD", "--repo", str(repo)]) == 1     # a STOP reds the step


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_the_cli_reads_a_non_ascii_or_spaced_path_as_git_stores_it(tmp_path, capsys):
    """with core.quotepath on (git's default), `--name-only` printed a non-ASCII path
    C-quoted, so a root-of-trust file took no row (tier 0), and its diff lines were never scanned."""
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "probe@example.org")
    _git(repo, "config", "user.name", "probe")
    _git(repo, "config", "core.quotepath", "true")
    (repo / "a.md").write_text("a\n", encoding="utf-8")
    _git(repo, "add", "a.md")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "claude/x")
    hook = repo / "tools" / "hooks" / "caf\u00e9.py"
    spaced = repo / "docs" / "a b" / "note.md"
    for p in (hook, spaced):
        p.parent.mkdir(parents=True)
    hook.write_text('KEY = "%s"\n' % ("sk-ant-" + "Q7v" * 10), encoding="utf-8")
    spaced.write_text("<<<<<<< HEAD\n", encoding="utf-8")
    _git(repo, "add", "tools", "docs")
    _git(repo, "commit", "-q", "-m", "add")
    r = pt.branch_result(repo, "main", "HEAD")
    assert {f[0] for f in r["files"]} == {"tools/hooks/caf\u00e9.py", "docs/a b/note.md"}
    assert r["tier"] == 3 and r["tag"] in ("root-of-trust", "secret")
    assert any("key-shaped" in s for s in r["stops"]) and any("conflict marker" in s for s in r["stops"])
    assert pt.main(["--base", "main", "--head", "HEAD", "--repo", str(repo)]) == 1
    assert "Review tier 3" in capsys.readouterr().out


def test_the_cli_with_paths_needs_no_git(capsys):
    assert pt.main(["--paths", "docs/x.md", "tools/hooks/pretooluse_guard.py"]) == 0
    assert "Review tier 3 (root-of-trust)" in capsys.readouterr().out


# --- the eval over past pull requests ---------------------------------------------------------------

def test_the_auto_merge_holds_canon_root_of_trust_and_dependencies_and_lands_the_rest():
    # .github/workflows/auto_merge.yml merges a green claude/** pull request unless one of its paths is held here.
    paths = ["docs/x.md", "data/nodes_v2.csv", "archive/backups/nodes.csv", ".github/workflows/suite.yml",
             "tools/hooks/pretooluse_guard.py", ".claude/settings.json", "docs/security/patches/a.patch",
             "requirements-dev.txt", "CLAUDE.md", "AGENTS.md", "docs/adr/Architecture_Decisions.md",
             "tools/pr_tier.py", "tests/test_suite_workflow_tripwire.py",
             "wt/graph/x.py", "skills/a/SKILL.md", "docs/outreach/memo.md", "tools/landing.py"]
    # SAMPLE-NARROW (2026-12-03): a staged patch and the ADR are records that cannot run, so they land; a
    # .github/* path with no diff to read holds
    assert pt.held_for_jkr(paths) == paths[1:6] + paths[7:10] + paths[11:13]
    assert pt.held_for_jkr(["docs/x.md", "tests/test_x.py"]) == []
    # the governance adapters, and the module the workflow imports, wait for the maintainer
    assert pt.auto_merge_holds(["tools/pr_tier.py"], "") == ["held path tools/pr_tier.py (merge-rule)"]


def test_the_auto_merge_waits_on_a_stop_or_a_raise_and_lands_a_plain_diff():
    # the hold reads the diff as well as the paths, so a detector over the diff holds a pull request too
    key = "sk-ant-" + "Q7v" * 10
    assert pt.auto_merge_holds(["docs/x.md"], _diff("docs/x.md", added=["a line"])) == []
    held = pt.auto_merge_holds(["wt/x.py"], _diff("wt/x.py", added=['KEY = "%s"' % key]))
    assert any(r.startswith("STOP: key-shaped") for r in held) and key not in "\n".join(held)
    weak = pt.auto_merge_holds(["tests/test_x.py"], _diff("tests/test_x.py", added=["@pytest.mark.skip"]))
    assert any(r.startswith("check-weakened") for r in weak)
    assert pt.auto_merge_holds(["data/nodes_v2.csv"], "") == ["held path data/nodes_v2.csv (canon)"]


def _hunk(path, lines, start=1):
    """A one-hunk diff from (kind, text) pairs, kind one of ' ', '+', '-', so context lines are kept."""
    body = "".join("%s%s\n" % (k, ln) for k, ln in lines)
    return "diff --git a/%s b/%s\n--- a/%s\n+++ b/%s\n@@ -%d,9 +%d,9 @@\n%s" % (path, path, path, path, start, start, body)


def test_the_auto_merge_lands_pr_1061_a_comment_fix_a_staged_patch_and_map_text():
    # a pull request that
    # changes two workflow comments, stages a guard patch and adds the hard rules text lands by machine.
    paths = [".github/workflows/auto_merge.yml", ".github/workflows/pr_body.yml", "docs/Rule_Map.md",
             "docs/claude-code/SAMPLE-RULE_2026-12-03.md", "docs/oss/hold_register.csv",
             "docs/security/patches/2026-12-03-claude-mcp-plugin-writes.patch",
             "docs/session-handoffs/stanzas/2026-12-03/SAMPLE-RULE.md"]
    diff = (_hunk(paths[0], [(" ", "#"), ("-", "# main requires pytest and suite"),
                             ("+", "# main requires pytest and receipts"), ("+", ""), (" ", "name: auto-merge")])
            + _hunk(paths[1], [("+", "    # pr-body is not a required check on main"), (" ", "on:")])
            + _diff(paths[2], added=["| 8 | Actions runs again |"])
            + _diff(paths[5], added=["+        if 'mcp add' in cmd:"]))
    # Since the column-0 rule, pr_body.yml's comment, indented four spaces, holds: the diff cannot
    # show whether an indented '#' line sits in a run block. The column-0 fix in auto_merge.yml still lands.
    assert pt.held_for_jkr(paths, diff) == [paths[1]]
    assert pt.auto_merge_holds(paths, diff) == ["held path %s (root-of-trust)" % paths[1]]
    landed = [p for p in paths if p != paths[1]]
    assert pt.held_for_jkr(landed, diff) == []


def test_a_workflow_edit_that_changes_a_line_that_runs_holds():
    path = ".github/workflows/auto_merge.yml"
    run = _hunk(path, [(" ", "        run: |"), ("-", '          gh api -X PUT "repos/$GH_REPO/pulls/$pr/merge"'),
                       ("+", '          gh api -X PUT "repos/$GH_REPO/pulls/$pr/merge" -f merge_method=merge')])
    assert pt.auto_merge_holds([path], run) == ["held path %s (root-of-trust)" % path]
    mixed = _hunk(path, [("+", "# a comment"), ("+", "permissions: write-all")])
    assert pt.held_for_jkr([path], mixed) == [path]
    # a path the diff does not show (a mode change, a binary, a rename's old name) has no lines to read, so it holds
    assert pt.held_for_jkr([".github/CODEOWNERS"], _diff("docs/x.md", added=["# a"])) == [".github/CODEOWNERS"]
    # a shebang is not a comment
    assert pt.held_for_jkr([path], _hunk(path, [("+", "#!/bin/sh")])) == [path]


@pytest.mark.parametrize("line", [
    "          # ${{ github.event.pull_request.title }}",
    "          #${{github.event.pull_request.body}}",
    "  # note: ${{ secrets.GITHUB_TOKEN }}",
    "          # closes an expression }}",
])
def test_a_comment_line_that_carries_an_actions_expression_holds(line):
    """Inside a `run: |` block a '#' line is script text, and Actions fills in an
    expression before the shell reads it, so a comment-shaped line with one changes what runs. It holds in a
    workflow and in a composite action alike, added or removed."""
    for path in (".github/workflows/auto_merge.yml", ".github/actions/setup/action.yml"):
        added = _hunk(path, [(" ", "        run: |"), ("+", line), (" ", "          echo done")])
        assert pt.held_for_jkr([path], added) == [path]
        assert pt.auto_merge_holds([path], added) == ["held path %s (root-of-trust)" % path]
        removed = _hunk(path, [(" ", "        run: |"), ("-", line), (" ", "          echo done")])
        assert pt.held_for_jkr([path], removed) == [path]


@pytest.mark.parametrize("line", [
    '          # $(date)',
    '          # `date`',
    "          # a plain note",
    "    # pr-body is not a required check on main",
    "\t# a tab-indented note",
])
def test_an_indented_comment_in_a_workflow_holds(line):
    """Inside a `run: |` block an indented '#' line can sit in an open
    double-quoted string, where the shell runs `$(...)` and backquotes before any inner shell reads a comment, and
    the diff's three context lines cannot show the quoting. So an indented '#' line holds, harmless or not (column 0
    is the rule)."""
    for path in (".github/workflows/auto_merge.yml", ".github/actions/setup/action.yml", ".github/dependabot.yml"):
        added = _hunk(path, [(" ", '          echo "start'), ("+", line), (" ", '          end"')])
        assert pt.held_for_jkr([path], added) == [path]


@pytest.mark.parametrize("path", [".github/scripts/merge.sh", ".github/Dockerfile", ".github/CODEOWNERS",
                                  ".github/workflows/notes.txt", ".github/actions/setup/run.sh"])
def test_a_column_0_comment_in_a_non_yaml_github_file_holds(path):
    """The column-0 rule rests on YAML's grammar. In a script a column-0 '#' line
    can sit in a heredoc, and in a Dockerfile `# syntax=` is a directive, so only YAML files earn the release."""
    assert pt.held_for_jkr([path], _hunk(path, [("+", "# syntax=docker/dockerfile:1")])) == [path]
    assert pt.held_for_jkr([path], _hunk(path, [("+", "# a note")])) == [path]


def test_a_column_0_comment_or_blank_still_lands():
    """SAMPLE-NARROW's release survives at column 0, where YAML reads a '#' line as a comment: a run block is
    always nested, so a column-0 line ends it rather than joining it."""
    path = ".github/workflows/auto_merge.yml"
    assert pt.held_for_jkr([path], _hunk(path, [("+", "# a note about $GITHUB_REF in braces {x}"), ("+", "")])) == []
    assert pt.held_for_jkr([path], _hunk(path, [("-", "# an old header line"), (" ", "name: auto-merge")])) == []
    for yml in (".github/dependabot.yml", ".github/actions/setup/action.yml", ".github/workflows/x.yaml"):
        assert pt.held_for_jkr([yml], _hunk(yml, [("+", "# a header note")])) == []


def test_a_comment_or_blank_after_a_line_continuation_is_not_comment_only():
    # A comment or blank line placed after a trailing backslash ends the shell command early, so the arguments
    # after it stop applying: it changes what runs although every changed line looks like a comment.
    path = ".github/workflows/auto_merge.yml"
    added = _hunk(path, [(" ", '          gh api -X PUT "repos/$GH_REPO/pulls/$pr/merge" \\'),
                         ("+", "          # merge it"), (" ", '            -f sha="$sha"')])
    assert pt.held_for_jkr([path], added) == [path]
    blank = _hunk(path, [(" ", "          echo a \\"), ("+", ""), (" ", "            b")])
    assert pt.held_for_jkr([path], blank) == [path]
    # removing such a line joins the command back up, which changes what runs as well
    removed = _hunk(path, [(" ", "          echo a \\"), ("-", "          # x"), (" ", "            b")])
    assert pt.held_for_jkr([path], removed) == [path]
    # a column-0 comment after an ordinary line is still a comment
    plain = _hunk(path, [(" ", "jobs:"), ("+", "# x"), (" ", "  a:")])
    assert pt.held_for_jkr([path], plain) == []


def test_staged_patches_and_governance_records_land_and_what_steers_or_runs_holds():
    released = ["docs/security/patches/x.patch", "docs/adr/Architecture_Decisions.md", "docs/Rule_Map.md"]
    assert pt.held_for_jkr(released) == []
    assert pt.auto_merge_holds(released, "") == []
    held = ["CLAUDE.md", "AGENTS.md", "COWORK_INSTRUCTIONS.md", "docs/PROJECT_INSTRUCTIONS.md",
            "tools/hooks/x.py", ".claude/settings.json", "tools/security/x.py", "wt/security/x.py",
            "tools/lt.ps1", "tools/lt_vault.py", "docs/security/hooks/x.py", ".gitignore", ".gitattributes",
            ".gitleaks.toml", ".gitleaksignore"]
    assert pt.held_for_jkr(held) == held
    assert pt.auto_merge_holds(["CLAUDE.md"], "") == ["held path CLAUDE.md (governance)"]
    # comments in a hook still hold: only .github/* earns the comment-only release
    hook = "tools/hooks/x.py"
    assert pt.held_for_jkr([hook], _diff(hook, added=["# a comment"])) == [hook]
    # the review tiers tools/landing.py reads are unchanged: a staged patch still reads root-of-trust there
    assert pt.file_tier("docs/security/patches/x.patch") == (3, "root-of-trust")
    assert pt.file_tier("docs/adr/Architecture_Decisions.md") == (3, "governance")


def test_the_toolkit_scaffold_holds_its_dependency_manifest_and_ci_as_the_root_does():
    """The export copies docs/oss/scaffold/ into the public toolkit, where its
    pyproject.toml says what an install pulls in and its .github/ builds, signs and attests the release. Rows that name
    those files at the root only would not hold a scaffold pyproject.toml edit, so the scaffold has rows of its own;
    its requirements files hold through the */requirements*.txt row."""
    scaffold = "docs/oss/scaffold/"
    held = [scaffold + p for p in ("pyproject.toml", ".github/workflows/release.yml", ".github/release/release.py",
                                   ".github/requirements/build.in", ".github/requirements/build.txt",
                                   ".github/PULL_REQUEST_TEMPLATE.md")]
    assert pt.held_for_jkr(held) == held
    assert pt.file_tier(held[0]) == (2, "dependency")
    assert pt.file_tier(held[1]) == (3, "root-of-trust")
    assert pt.auto_merge_holds([held[0]], "") == ["held path %s (dependency)" % held[0]]
    # what the scaffold says to readers, its tests and its plugin manifest still land
    landed = [scaffold + p for p in ("README.md", "docs/plugin.md", "tests/test_plugin.py",
                                     ".claude-plugin/plugin.json")]
    assert pt.held_for_jkr(landed) == []
    # the root's column-0 comment release reaches the scaffold's YAML; a line that runs, or a script, still holds
    for yml in (scaffold + ".github/workflows/suite.yml", scaffold + ".github/dependabot.yml"):
        assert pt.held_for_jkr([yml], _hunk(yml, [("+", "# a header note")])) == []
    assert pt.held_for_jkr([held[1]], _hunk(held[1], [(" ", "    steps:"), ("+", "      - run: echo x")])) == [held[1]]
    assert pt.held_for_jkr([held[2]], _hunk(held[2], [("+", "# a note")])) == [held[2]]
