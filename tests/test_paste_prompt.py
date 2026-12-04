"""Canaries for the remote-lane PR body template in tools/loops/paste_prompt.py.

The house PR body (terminal-jobs skill, remote-lane close-out step 2) renders from
this script -- single source, same pattern as the close-out block.
The load-bearing section is Pointers: an index (paths + shas) to the brief, the
receipt, and the suite run, so a remote-lane PR is audit-reconstructable
GitHub-side without duplicating repo content (pointers, never a
second copy). Loaded by path (tools/loops is not a package)."""
import importlib.util
import re
from pathlib import Path

_PP = Path(__file__).resolve().parents[1] / "tools" / "loops" / "paste_prompt.py"
_spec = importlib.util.spec_from_file_location("paste_prompt", _PP)
pp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pp)

HOUSE_SECTIONS = ("## What landed", "## Why", "## Verification", "## Decisions and limits",
                  "## Canon", "## Pointers", "## Merge")


def test_pr_body_carries_every_house_section_in_order():
    body = pp.PR_BODY
    positions = [body.index(h) for h in HOUSE_SECTIONS]
    assert positions == sorted(positions)


def test_the_why_and_decisions_slots_ask_for_the_records_and_forbid_invention():
    """a reviewer should not have to open the brief to learn why the work was
    done and what the job decided against. The slots name where each comes from, and an empty part says so."""
    why = pp.PR_BODY.split("## Why", 1)[1].split("## Verification", 1)[0]
    assert "brief's own" in why and "no brief says so" in why
    dec = pp.PR_BODY.split("## Decisions and limits", 1)[1].split("## Canon", 1)[0]
    for token in ("Decisions bullets", "rejected", "open items", "none recorded in the stanza", "never an invented"):
        assert token in dec, token


def test_pr_body_pointers_are_an_index_not_content():
    pointers = pp.PR_BODY.split("## Pointers", 1)[1].split("## Merge", 1)[0]
    for token in ("brief", "receipt", "suite run", "sha"):
        assert token.lower() in pointers.lower()
    # the section states the single-source rule so nobody inlines content
    assert "the single source" in pointers


def test_verification_demands_red_first_proof_and_truth_table():
    """the delivery contract on a fix
    is the reproduced failure plus the passing re-run, and on a logic change a
    truth table -- evidence the reviewer can check, not a claim to trust."""
    ver = pp.PR_BODY.split("## Verification", 1)[1].split("## Canon", 1)[0]
    assert "red-first" in ver
    assert "truth table" in ver
    assert "BEFORE" in ver


def test_pr_body_states_no_canon_explicitly():
    canon = pp.PR_BODY.split("## Canon", 1)[1].split("## Pointers", 1)[0]
    assert "data/*.csv" in canon


def test_cli_pr_body_mode_prints_the_template(capsys):
    pp.main(["--pr-body"])
    out = capsys.readouterr().out
    for heading in HOUSE_SECTIONS:
        assert heading in out


def test_what_landed_is_multi_topic():
    """A branch gathers topics after the PR opens (one branch per session), so the
    section must ask for every one, never only the first."""
    landed = pp.PR_BODY.split("## What landed", 1)[1].split("## Verification", 1)[0]
    assert "never only the first" in landed


def test_update_note_demands_a_body_refresh_on_every_push():
    note = pp.PR_BODY_UPDATE_NOTE
    assert "EVERY push" in note
    assert "TITLE" in note          # a stale title becomes the squash subject


def test_update_note_goes_to_stderr_so_redirected_body_stays_clean(capsys):
    pp.main(["--pr-body"])
    cap = capsys.readouterr()
    assert "NOTE:" in cap.err
    assert "NOTE:" not in cap.out


def test_cli_job_mode_still_requires_job_and_brief():
    import pytest
    with pytest.raises(SystemExit):
        pp.main([])


# ---------------------------------------------------------------------------
# the sweep contract and the guardrails block
# ---------------------------------------------------------------------------

SWEEP_OK = {"baseline_reads": "docs/sources/edgar_README.md; the kickoff",
            "definition": "an entity is in scope when its registered name token-set matches",
            "near_miss": "Acme Holdings LP vs Acme Holdings Inc (different filers)",
            "out_of_scope_value": "NOT_A_PERSON: <how you know>",
            "costlier_error": "a miss (a false zero ends inquiry)",
            "negatives_sample": "20 rows"}


def test_sweep_contract_names_six_lines_in_order():
    assert [k for k, _ in pp.SWEEP_LINES] == list(SWEEP_OK)


def test_render_sweep_carries_every_line_and_the_probe_rule():
    block = pp.render_sweep(SWEEP_OK)
    for key, label in pp.SWEEP_LINES:
        assert label in block and SWEEP_OK[key] in block
    assert "known-answer probe" in block and "every zero is void" in block


def test_render_sweep_refuses_a_missing_line_by_name():
    import pytest
    bad = dict(SWEEP_OK)
    del bad["near_miss"]
    with pytest.raises(ValueError) as e:
        pp.render_sweep(bad)
    assert "near_miss" in str(e.value)
    bad["near_miss"] = "   "
    with pytest.raises(ValueError):
        pp.render_sweep(bad)


def test_render_sweep_names_the_search_record_and_the_two_property_rule():
    block = pp.render_sweep(SWEEP_OK)
    assert "search_record.md" in block
    assert "coverage limit" in block and "run failure" in block


def test_render_sweep_names_the_leg_report_contract_and_its_check():
    # a leg's items come back with a speaker each and no paraphrase
    block = pp.render_sweep(SWEEP_OK)
    assert "leg_report.py contract" in block and "leg_report.py check" in block
    # the amendment of 2026-11-04: the hypothesis out of the brief, the sweep on a confirming leg
    assert "leaves the leading hypothesis out" in " ".join(block.replace(">", " ").split())
    assert "check --terms" in block
    assert "no paraphrase" in block


def test_cli_renders_a_sweep_brief_and_refuses_an_incomplete_one(capsys):
    args = ["--job", "J", "--brief", "docs/claude-code/J.md"]
    for k, v in SWEEP_OK.items():
        args += ["--sweep", "%s=%s" % (k, v)]
    pp.main(args)
    out = capsys.readouterr().out
    assert "Sweep contract" in out and SWEEP_OK["near_miss"] in out
    import pytest
    with pytest.raises(SystemExit):
        pp.main(["--job", "J", "--brief", "b.md", "--sweep", "definition=only one"])


def test_guardrails_block_is_fenced_yaml_with_the_four_keys():
    block = pp.render_guardrails(["wt/sources/_base/", "tests/test_search_log.py"],
                                 ["docs/session-handoffs/stanzas/2026-09-26/J.md", "inputs/deltas/J.csv"])
    assert block.startswith("```guardrails\n") and block.rstrip().endswith("```")
    for key in ("write_surfaces:", "canon_rows: 0", "closeout_paths:", "max_new_deps: 0"):
        assert key in block


def test_guardrails_parse_round_trips_from_a_brief():
    block = pp.render_guardrails(["wt/a.py", "docs/b.md"], ["inputs/deltas/J.csv"], canon_rows=0)
    brief = "# J\n\n## 3. Scope\n\nprose here\n\n" + block + "\n\n## 4. Live gate\n"
    g = pp.parse_guardrails(brief)
    assert g == {"write_surfaces": ["wt/a.py", "docs/b.md"], "canon_rows": 0,
                 "closeout_paths": ["inputs/deltas/J.csv"], "max_new_deps": 0}
    assert pp.parse_guardrails("no block here") is None


def test_guardrails_canon_rows_needs_a_kickoff():
    import pytest
    with pytest.raises(ValueError):
        pp.render_guardrails(["data/nodes_v2.csv"], ["x"], canon_rows=12)
    block = pp.render_guardrails(["data/nodes_v2.csv"], ["x"], canon_rows=12,
                                 kickoff="docs/kickoffs/Kickoff_X.md")
    assert "kickoff: docs/kickoffs/Kickoff_X.md" in block


def test_cli_renders_guardrails_from_repeated_flags(capsys):
    pp.main(["--job", "J", "--brief", "b.md", "--write-surface", "wt/a.py",
             "--write-surface", "docs/b.md", "--closeout-path", "inputs/deltas/J.csv"])
    out = capsys.readouterr().out
    assert "```guardrails" in out and "- wt/a.py" in out


# ---------------------------------------------------------------------------
# no pull on an unverified branch
#
# A hand-written paste prompt told the executor to `git checkout main` and
# `git pull origin main`; the human ran the pull while the shared tree sat on a
# feature branch and it left MERGE_HEAD plus an unresolved file. render() never
# pulled, but it never checked the branch, the tree or a merge in progress either,
# and nothing linted hand-written prompts.
# ---------------------------------------------------------------------------

# A real paste prompt (SAMPLE-JOB paste prompt), verbatim. It mentions
# `git status --short` AFTER the pull and never `branch --show-current`.
INCIDENT_PROMPT = (
    "> Job SAMPLE-JOB. Run in the Claude desktop app's Code tab on the local repo, with the built-in\n"
    "> Browser pane open (Ctrl+Shift+B). Precondition: run `git checkout main` and `git pull origin main`;\n"
    "> if `git status --short` shows any change you did not make, STOP and report.\n"
)

BRANCH_CHECK = "branch --show-current"
TREE_CHECK = "status --short"
MERGE_CHECK = "MERGE_HEAD"


def _fresh_render():
    return pp.render("JOB-X", "docs/claude-code/JOB-X_2026-10-01.md")


def test_incident_text_trips_the_pull_without_branch_check_lint():
    """Canary a: the real prompt is the lint's positive control."""
    findings = pp.pull_without_branch_check(INCIDENT_PROMPT)
    assert len(findings) == 1
    # the branch check was never named, and the status check came only after the pull,
    # so neither counts: both are reported missing
    assert BRANCH_CHECK in findings[0]
    assert TREE_CHECK in findings[0]
    assert "line 1" in findings[0]


def test_render_carries_the_branch_tree_and_merge_checks():
    """Canary b/c: a fresh render names all three checks."""
    out = _fresh_render()
    assert "git -C <repo> branch --show-current" in out
    assert "git -C <repo> status --short" in out
    assert MERGE_CHECK in out


def test_render_puts_the_checks_before_every_other_precondition_step():
    out = _fresh_render()
    pre = out.index("Precondition")
    for check in (BRANCH_CHECK, TREE_CHECK, MERGE_CHECK):
        assert pre < out.index(check)
    last_check = max(out.index(c) for c in (BRANCH_CHECK, TREE_CHECK, MERGE_CHECK))
    # the existing brief-reachability check stays, and comes after the new one
    fetch = out.index("git fetch origin main")
    catfile = out.index("git cat-file -e origin/main:docs/claude-code/JOB-X_2026-10-01.md")
    assert last_check < fetch < catfile


def test_render_stops_on_any_failed_check_and_names_which():
    out = _fresh_render()
    head = out.split("git fetch origin main", 1)[0]
    assert "STOP" in head
    assert "which" in head
    for failure in ("not main", "not empty", "MERGE_HEAD"):
        assert failure in head


def test_render_remedy_is_a_linked_worktree_off_origin_main_needing_jkrs_yes():
    out = _fresh_render()
    assert ("git -C <repo> worktree add -b claude/<job>-<date> "
            ".claude/worktrees/<job> origin/main") in out
    assert "the maintainer's yes" in out


def test_render_never_tells_the_executor_to_pull_or_check_out_main():
    out = _fresh_render()
    assert not re.search(r"git\s+(-C\s+\S+\s+)?pull", out)
    assert not re.search(r"git\s+(-C\s+\S+\s+)?(checkout|switch)\s+main", out)


def test_fresh_render_passes_the_lint():
    """Canary c: the fresh render, in every shape it can take, returns []."""
    assert pp.pull_without_branch_check(_fresh_render()) == []
    swept = pp.render("J", "b.md", sweep=SWEEP_OK,
                      guardrails=pp.render_guardrails(["wt/a.py"], ["inputs/deltas/J.csv"]))
    assert pp.pull_without_branch_check(swept) == []


def test_cli_job_mode_renders_the_checks(capsys):
    pp.main(["--job", "J", "--brief", "docs/claude-code/J.md"])
    out = capsys.readouterr().out
    for check in (BRANCH_CHECK, TREE_CHECK, MERGE_CHECK):
        assert check in out


def test_lint_returns_empty_for_a_prompt_with_no_pull_and_no_checkout():
    """Canary d."""
    quiet = ("> Job J. Read docs/claude-code/J.md.\n"
             "> Run `git fetch origin main` then `git cat-file -e origin/main:docs/claude-code/J.md`.\n")
    assert pp.pull_without_branch_check(quiet) == []
    assert pp.pull_without_branch_check("") == []
    assert pp.pull_without_branch_check("no blockquote at all") == []


def test_lint_passes_a_pull_that_names_both_checks():
    ok = ("> Job J. Precondition: `git -C <repo> branch --show-current` reads main and\n"
          "> `git -C <repo> status --short` is empty; only then `git pull origin main`.\n")
    assert pp.pull_without_branch_check(ok) == []


def test_lint_counts_checks_only_when_they_come_before_the_pull():
    # The SAMPLE-JOB shape: the pull ran first and the status check came after it.
    late = ("> Job J. Precondition: `git pull origin main`; then confirm\n"
            "> `git branch --show-current` reads main and `git status --short` is empty.\n")
    findings = pp.pull_without_branch_check(late)
    assert len(findings) == 1
    assert BRANCH_CHECK in findings[0] and TREE_CHECK in findings[0]


def test_lint_flags_a_missing_clean_tree_check_and_names_it():
    bad = ("> Job J. Precondition: `git branch --show-current` reads main, then\n"
           "> `git pull origin main`.\n")
    findings = pp.pull_without_branch_check(bad)
    assert len(findings) == 1
    assert TREE_CHECK in findings[0] and BRANCH_CHECK not in findings[0]


def test_lint_flags_a_checkout_main_with_neither_check():
    bad = "> Job J. Precondition: `git checkout main`, then orient.\n"
    findings = pp.pull_without_branch_check(bad)
    assert len(findings) == 1
    assert BRANCH_CHECK in findings[0] and TREE_CHECK in findings[0]


def test_lint_sees_the_pull_through_a_dash_c_and_a_line_wrap():
    assert len(pp.pull_without_branch_check("> run `git -C . pull origin main`\n")) == 1
    assert len(pp.pull_without_branch_check("> run `git\n> pull origin main`\n")) == 1


def test_lint_leaves_fetch_and_lookalike_branch_names_alone():
    for text in ("> run `git fetch origin main`\n",
                 "> run `git checkout main-hotfix`\n",
                 "> run `git checkout origin/main`\n",
                 "> open a git pull-request\n"):
        assert pp.pull_without_branch_check(text) == []


def test_lint_is_scoped_to_blockquote_prompts():
    prose = "Operators sometimes write git pull origin main in notes.\n    git checkout main\n"
    assert pp.pull_without_branch_check(prose) == []


def test_lint_treats_each_contiguous_blockquote_run_as_one_prompt():
    clean = ("> Job A. `git -C <repo> branch --show-current` then `git -C <repo> status --short`.\n"
             "> Then `git pull origin main`.\n")
    dirty = "> Job B. Run `git pull origin main`.\n"
    text = "# Brief\n\n" + clean + "\nprose between\n\n" + dirty
    findings = pp.pull_without_branch_check(text)
    # run A is clean; its checks do not excuse run B
    assert len(findings) == 1
    assert "line 8" in findings[0]
    # a bare ">" line stays inside one run
    joined = "> Job C. Run `git pull origin main`.\n>\n> Second paragraph of the same prompt.\n"
    assert len(pp.pull_without_branch_check(joined)) == 1


def test_lint_is_pure_and_returns_a_list_of_strings():
    findings = pp.pull_without_branch_check(INCIDENT_PROMPT)
    assert isinstance(findings, list) and all(isinstance(f, str) for f in findings)
    assert pp.pull_without_branch_check(INCIDENT_PROMPT) == findings


# the three run-economics lines on every sweep prompt

def test_run_economics_lines_render_with_defaults_and_honor_a_brief_override():
    block = pp.render_sweep(SWEEP_OK)
    assert "Run economics" in block
    for key, label in pp.ECONOMICS_LINES:
        assert label in block and pp.ECONOMICS_DEFAULTS[key] in block
    assert [k for k, _ in pp.ECONOMICS_LINES] == ["pilot", "probe_budget", "output_ceiling"]
    assert "> 7. Pilot" in block and "> 8. Probe budget" in block and "> 9. Output ceiling" in block
    tuned = dict(SWEEP_OK, probe_budget="at most 4 queries per filer; the fifth is a refusal")
    block = pp.render_sweep(tuned)
    assert "at most 4 queries per filer" in block and pp.ECONOMICS_DEFAULTS["probe_budget"] not in block
    assert pp.ECONOMICS_DEFAULTS["pilot"] in block            # the other two keep the default
    # the six required lines are unchanged: silence on economics never refuses
    assert [k for k, _ in pp.SWEEP_LINES] == list(SWEEP_OK)


# the connections pass on every rendered prompt

def test_every_prompt_carries_the_connections_pass_before_the_closeout():
    """Hypotheses stay in the mix during a job, most of all when it determines connections and
    drafts deliverables: use all the data and seek links, trends and anomalies. The brief
    standard has no line for it, so the renderer carries it."""
    for text in (pp.render("J", "b.md"), pp.render("J", "b.md", sweep=SWEEP_OK)):
        assert text.index("Connections pass") < text.index("Before closing out")
        for token in ("kill", "wt.screens.run", "lead ledger", "Desk_Threads.md", "Data_Catalogue.md",
                      "links", "trends", "anomalies", "hypotheses table"):
            assert token in pp.CONNECTIONS_PASS, token
    assert pp.pull_without_branch_check(pp.render("J", "b.md")) == []


def test_the_connections_pass_prints_on_a_cp1252_console():
    pp.CONNECTIONS_PASS.encode("ascii")


# the close-out block points where the two-lane rule put things

def test_no_rendered_prompt_points_at_the_archived_task_list_or_the_retired_lane():
    swept = pp.render("J", "b.md", sweep=SWEEP_OK,
                      guardrails=pp.render_guardrails(["wt/a.py"], ["inputs/deltas/J.csv"]))
    for text in (pp.render("J", "b.md"), swept, pp.PR_BODY, pp.PR_BODY_UPDATE_NOTE):
        for gone in ("tasks.md", "Director_Todo", "Cowork"):
            assert gone not in text, gone


# the pattern library asked during the run, the finding memo before the draft


# ---------------------------------------------------------------------------
# the question, never the answer
# ---------------------------------------------------------------------------
# Role Drift (arXiv 2607.21627): the planner wrote answers into its sub-questions (insertion rose
# from 0.14 to 0.60). A sweep brief that names the probe's expected answer lets the leg pass the
# probe by reading the prompt. --probe-answer takes the answer, renders it nowhere, and refuses a
# prompt that carries it.

def _sweep_args(**over):
    lines = dict(SWEEP_OK, **over)
    args = ["--job", "J", "--brief", "docs/claude-code/J.md"]
    for k, v in lines.items():
        args += ["--sweep", "%s=%s" % (k, v)]
    return args


def test_the_probe_answer_renders_nowhere(capsys):
    pp.main(_sweep_args() + ["--probe-answer", "Harbor Holdings S.A."])
    captured = capsys.readouterr()
    assert "Sweep contract" in captured.out
    assert "Harbor Holdings" not in captured.out and "Harbor Holdings" not in captured.err


def test_a_prompt_that_carries_the_probe_answer_is_refused(capsys):
    import pytest
    leak = _sweep_args(definition="a filer is in scope when, like HARBOR   holdings s.a., it names "
                                  "the fund as its parent")
    with pytest.raises(SystemExit) as e:
        pp.main(leak + ["--probe-answer", "Harbor Holdings S.A."])
    assert e.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "probe" in captured.err and "Harbor" not in captured.err


def test_the_answer_is_found_across_a_blockquote_line_break():
    rendered = "> 1. Definition: the parent is Harbor\n> Holdings S.A. in every filing"
    assert pp.probe_answer_leaks(rendered, "harbor holdings s.a.")
    assert not pp.probe_answer_leaks(rendered, "Northgate Trading")


def test_a_blank_probe_answer_is_refused():
    import pytest
    with pytest.raises(SystemExit) as e:
        pp.main(_sweep_args() + ["--probe-answer", "   "])
    assert e.value.code == 2


def test_the_sweep_tail_says_the_brief_never_states_the_answer():
    block = pp.render_sweep(SWEEP_OK)
    assert "never the expected answer" in block and "--probe-answer" in block


# ---------------------------------------------------------------------------
# check 1's remote-lane reading.
# In the remote lane the harness checks out the session's claude/ outcome branch
# before the session starts, so "must read main" failed on a tree identical to
# origin/main. Check 1 now also accepts a claude/
# branch whose content matches a freshly fetched origin/main (brief D2): a fetch
# first, then a content comparison, never the branch name alone.
# ---------------------------------------------------------------------------

import os
import subprocess

REMOTE_FETCH = "git -C <repo> fetch origin main"
REMOTE_DIFF = "git -C <repo> diff --quiet origin/main HEAD"


def _unquote(text):
    """The prompt as one line: blockquote markers dropped, whitespace collapsed."""
    return re.sub(r"\s+", " ", " ".join(l.lstrip(">").strip() for l in text.splitlines()))


def _check_one(out):
    flat = _unquote(out)
    start = flat.index("1. `git -C <repo> branch --show-current`")
    return flat[start:flat.index("2. `git -C <repo> status --short`", start)]


def _stop_sentence(out):
    flat = _unquote(out)
    start = flat.index("STOP", flat.index("3. `<repo>/.git/MERGE_HEAD`"))
    end = flat.index("which of the three failed.", start) + len("which of the three failed.")
    return flat[flat.rindex(". ", 0, start) + 2:end]


def test_check_one_names_the_remote_reading_fetch_then_content_comparison():
    one = _check_one(_fresh_render())
    assert "must read main" in one
    assert "remote lane" in one
    assert "`claude/" in one
    # a fresh fetch of main comes before the content comparison (the stale-ref trap)
    assert REMOTE_FETCH in one and REMOTE_DIFF in one
    assert one.index(REMOTE_FETCH) < one.index(REMOTE_DIFF)
    assert "exits 0" in one
    # the name is necessary, never sufficient
    assert "name alone proves nothing" in one


def test_remote_fetch_is_spelled_so_the_reachability_fetch_stays_first():
    """The ordering test keys on the literal `git fetch origin main`; check 1's own fetch
    must not carry it, so its first occurrence stays at the brief-reachability step."""
    out = _fresh_render()
    assert "git fetch origin main" not in _check_one(out)
    assert out.index(REMOTE_DIFF) < out.index("git fetch origin main")


def test_stop_covers_a_branch_that_is_neither_main_nor_a_matching_claude_branch():
    stop = _stop_sentence(_fresh_render())
    assert "not main" in stop
    assert "claude/" in stop
    assert "origin/main" in stop
    assert "STOP" in stop and "which of the three failed" in stop


def test_remote_lane_has_no_remedy_and_never_switches_resets_or_merges():
    flat = _unquote(_fresh_render())
    head = flat[:flat.index("git fetch origin main")]
    # the worktree remedy is the keyboard's (D3)
    assert "On a local machine the remedy is a linked worktree" in head
    assert "In the remote lane a failed check stops and reports" in head
    assert "does not switch, reset or merge" in head


def test_remote_reading_render_still_passes_the_lint_and_keeps_one_branch_check():
    out = _fresh_render()
    assert pp.pull_without_branch_check(out) == []
    # check 1 still opens on the lint's branch-check key
    assert _check_one(out).startswith("1. `git -C <repo> branch --show-current`")


def _git(repo, *args, check=True):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True,
                          text=True, check=check)


def _run_rendered(cmd, repo):
    """Run one rendered `git -C <repo> ...` command against ``repo``; return its exit code."""
    argv = cmd.replace("<repo>", str(repo)).split()
    assert argv[:3] == ["git", "-C", str(repo)]
    return _git(repo, *argv[3:], check=False).returncode


def _remote_reading(repo):
    """Apply check 1's remote reading exactly as the render spells it."""
    one = _check_one(_fresh_render())
    assert REMOTE_FETCH in one and REMOTE_DIFF in one
    branch = _git(repo, "branch", "--show-current").stdout.strip()
    if not branch.startswith("claude/"):
        return False
    if _run_rendered(REMOTE_FETCH, repo) != 0:
        return False
    return _run_rendered(REMOTE_DIFF, repo) == 0


def _repo_pair(tmp_path):
    """A bare local origin with one commit on main, and a clone of it. No real remote."""
    origin = tmp_path / "origin.git"
    seed = tmp_path / "seed"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "init", "-q", "-b", "main", str(seed))
    (seed / "a.txt").write_text("one\n", encoding="utf-8")
    _git(seed, "add", "a.txt")
    _git(seed, "commit", "-q", "-m", "one")
    _git(seed, "remote", "add", "origin", str(origin))
    _git(seed, "push", "-q", "origin", "main")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(origin), str(clone))
    return seed, clone


def test_remote_reading_passes_a_fresh_claude_branch_at_main(tmp_path):
    _, clone = _repo_pair(tmp_path)
    _git(clone, "switch", "-q", "-c", "claude/job-2026-11-30")
    assert _remote_reading(clone)


def test_remote_reading_stops_a_claude_branch_with_unlanded_work(tmp_path):
    _, clone = _repo_pair(tmp_path)
    _git(clone, "switch", "-q", "-c", "claude/job-2026-11-30")
    (clone / "b.txt").write_text("unlanded\n", encoding="utf-8")
    _git(clone, "add", "b.txt")
    _git(clone, "commit", "-q", "-m", "unlanded")
    assert not _remote_reading(clone)


def test_remote_reading_passes_a_merge_synced_branch_with_no_content_difference(tmp_path):
    """D2: the branch landed via squash, then was merge-synced onto main. Its sha differs
    from origin/main; its content does not."""
    seed, clone = _repo_pair(tmp_path)
    _git(clone, "switch", "-q", "-c", "claude/job-2026-11-30")
    (clone / "b.txt").write_text("landed\n", encoding="utf-8")
    _git(clone, "add", "b.txt")
    _git(clone, "commit", "-q", "-m", "work")
    (seed / "b.txt").write_text("landed\n", encoding="utf-8")
    _git(seed, "add", "b.txt")
    _git(seed, "commit", "-q", "-m", "squash of work")
    _git(seed, "push", "-q", "origin", "main")
    _git(clone, "fetch", "-q", "origin", "main")
    _git(clone, "merge", "-q", "--no-edit", "origin/main")
    assert _git(clone, "rev-parse", "HEAD").stdout != _git(clone, "rev-parse", "origin/main").stdout
    assert _remote_reading(clone)


def test_remote_reading_fetches_so_a_stale_origin_main_does_not_pass(tmp_path):
    """The stale-ref trap: main moved after the clone's last fetch. Without the fetch the
    branch would compare equal to the stale origin/main."""
    seed, clone = _repo_pair(tmp_path)
    _git(clone, "switch", "-q", "-c", "claude/job-2026-11-30")
    (seed / "c.txt").write_text("main moved\n", encoding="utf-8")
    _git(seed, "add", "c.txt")
    _git(seed, "commit", "-q", "-m", "main moved")
    _git(seed, "push", "-q", "origin", "main")
    assert _git(clone, "diff", "--quiet", "origin/main", "HEAD", check=False).returncode == 0
    assert not _remote_reading(clone)


def test_remote_reading_never_passes_a_non_claude_branch(tmp_path):
    _, clone = _repo_pair(tmp_path)
    _git(clone, "switch", "-q", "-c", "feature/x")
    assert not _remote_reading(clone)


def test_the_close_out_names_the_auto_merge_workflow_and_no_session_merge_call():
    """the workflow lands a green claude/** pull request, so the close-out tells the
    session to open it and call no merge tool, and no longer tells it to turn auto-merge on itself."""
    flat = _unquote(_fresh_render())
    assert ".github/workflows/auto_merge.yml lands it once suite and pr-body are green" in flat
    assert "call no merge or auto-merge tool" in flat
    assert "tools/pr_tier.py::auto_merge_holds" in flat
    assert "gets auto-merge right after it opens" not in flat
