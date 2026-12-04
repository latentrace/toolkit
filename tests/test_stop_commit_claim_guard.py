"""Tests for the Stop hook decision logic (tools/hooks/stop_commit_claim_guard.py).

Standalone hook script (not a package module) -> load by path. Synthetic transcript
records only; no live transcript, no canonical."""
import importlib.util
import pathlib

_HOOK = (pathlib.Path(__file__).resolve().parents[1]
         / "tools" / "hooks" / "stop_commit_claim_guard.py")
_spec = importlib.util.spec_from_file_location("stop_commit_claim_guard", _HOOK)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


# --- record builders (mirror the real transcript JSONL shape) ---
def user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def asst(text):
    return {"type": "assistant",
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def tool(name, command, sidechain=False):
    r = {"type": "assistant", "message": {"role": "assistant",
         "content": [{"type": "tool_use", "name": name, "input": {"command": command}}]}}
    if sidechain:
        r["isSidechain"] = True
    return r


def result(content):
    return {"type": "user", "message": {"role": "user",
            "content": [{"type": "tool_result", "content": content}]}}


def toolresult_str(content):
    # a tool result whose message.content is a bare STRING, marked by toolUseResult
    return {"type": "user", "toolUseResult": {"k": "v"},
            "message": {"role": "user", "content": content}}


def skill_output(text):
    return {"type": "user", "sourceToolUseID": "toolu_x",
            "message": {"role": "user", "content": [{"type": "text", "text": text}]}}


def sidechain(text):
    r = asst(text)
    r["isSidechain"] = True
    return r


def code(records, active=False):
    return hook.decide(records, active)[0]


# ===================== POSITIVE: must BLOCK (no git check this turn) =====================

def test_blocks_only_open_item():
    assert code([user("yes do that"),
                 asst("the bookkeeping commit is the only open item -- everything else is committed.")]) == 2


def test_blocks_in_your_hands():
    assert code([user("go"), asst("One thing still in your hands: the bookkeeping commit.")]) == 2


def test_blocks_uncommitted():
    assert code([user("go"), asst("those skill edits are still uncommitted on your tree.")]) == 2


def test_blocks_you_need_to_commit():
    assert code([user("go"), asst("you still need to commit the spec and tasks entry.")]) == 2


def test_blocks_pending_your_commit():
    assert code([user("go"), asst("the change is staged, pending your commit.")]) == 2


def test_blocks_hasnt_been_committed():
    assert code([user("go"), asst("The staged diff hasn't been committed yet.")]) == 2


def test_blocks_left_the_commit_to_you():
    assert code([user("go"), asst("Everything is staged; I left the commit to you.")]) == 2


def test_blocks_not_in_git_yet():
    assert code([user("go"), asst("The changes are staged but not in git yet.")]) == 2


def test_blocks_for_you_to_commit():
    assert code([user("go"), asst("I staged everything for you to commit.")]) == 2


def test_blocks_nothing_has_been_committed():
    assert code([user("go"), asst("Nothing has been committed yet -- the stage is clean but the commit has not run.")]) == 2


def test_blocks_outstanding_changes():
    assert code([user("go"), asst("There are outstanding changes in your working tree.")]) == 2


def test_blocks_tree_still_carries():
    assert code([user("go"), asst("Your working tree still carries the staged diff.")]) == 2


def test_blocks_needs_to_be_committed():
    assert code([user("go"), asst("This still needs to be pushed and committed.")]) == 2


def test_blocks_commit_is_on_you():
    assert code([user("go"), asst("The commit is on you now.")]) == 2


def test_blocks_commit_is_yours():
    assert code([user("go"), asst("The commit is yours to make.")]) == 2


# ===================== NEGATIVE: must ALLOW =====================

def test_allows_git_status_this_turn():
    assert code([user("status?"), tool("Bash", "git status --short"), result("M f"),
                 asst("the skill edits are uncommitted; here is the commit command.")]) == 0


def test_allows_git_check_in_python_subprocess():
    assert code([user("status?"),
                 tool("Bash", "py -3.13 - <<PY\nimport subprocess; subprocess.run(['git','status'])\nPY"),
                 result("clean"), asst("the staged diff is uncommitted.")]) == 0


def test_allows_past_tense_committed():
    assert code([user("go"), asst("I committed the change as 8223128; everything landed cleanly.")]) == 0


def test_allows_commit_command_handoff():
    assert code([user("go"),
                 asst("Here is the scoped commit for you to run: git add x; git commit -m 'msg'. "
                      "Nothing else is left to commit beyond that.")]) == 0


def test_allows_handing_you_the_commit_command():
    assert code([user("go"),
                 asst("I'm handing you the commit command now; you run it since commits are yours.")]) == 0


def test_allows_awaiting_commit_approval():
    assert code([user("go"), asst("The run is awaiting your commit approval.")]) == 0


def test_allows_generic_phrase_far_from_commit():
    assert code([user("go"),
                 asst("The only remaining step is your sign-off on the licence. "
                      "I already committed the docs in cfecae3.")]) == 0


def test_allows_in_your_hands_nonvcs():
    assert code([user("go"),
                 asst("This is now in your hands for the adjudication call. "
                      "Separately, the docs are committed.")]) == 0


def test_allows_not_committed_dedication_sense():
    assert code([user("go"), asst("I'm not committed to that approach yet.")]) == 0


def test_allows_brief_committed_first_precondition():
    assert code([user("go"), asst("The brief must be committed first before the job reads it.")]) == 0


def test_allows_generic_pending_without_commit_context():
    assert code([user("go"), asst("The licence-lane decision is in your hands; nothing else open.")]) == 0


# ===================== loop guard + turn boundary + robustness =====================

def test_stop_hook_active_never_blocks():
    assert code([user("go"), asst("still uncommitted, in your hands, pending your commit")], active=True) == 0


def test_prior_turn_git_check_does_not_count():
    assert code([user("a"), tool("Bash", "git status"), result("clean"), asst("ok"),
                 user("b"), asst("the staged diff is still uncommitted")]) == 2


def test_toolresult_as_string_not_a_boundary():
    assert code([user("go"), asst("the staged diff is uncommitted"),
                 toolresult_str("git output: clean"), asst("ok done")]) == 2


def test_skill_output_not_a_boundary():
    assert code([user("go"), skill_output("Base directory for this skill: ..."),
                 asst("the staged diff is uncommitted")]) == 2


def test_empty_user_content_not_a_boundary():
    assert code([user("go"), asst("the staged diff is uncommitted"), user(""), asst("ok")]) == 2


def test_sidechain_git_check_is_credited():
    assert code([user("go"), tool("Bash", "git status", sidechain=True),
                 asst("the staged diff is uncommitted")]) == 0


def test_sidechain_claim_text_ignored():
    assert code([user("go"), sidechain("this is uncommitted staged work"),
                 asst("all set; committed and clean.")]) == 0


def test_sidechain_string_true_excluded():
    r = asst("the staged diff is uncommitted")
    r["isSidechain"] = "true"
    assert code([user("go"), r, asst("all committed and clean.")]) == 0


def test_empty_records_allow():
    assert code([]) == 0


def test_extract_final_turn_boundary():
    recs = [user("a"), asst("t1"), tool("Bash", "git diff"), result("x"),
            user("b"), asst("final claim uncommitted"), tool("Bash", "ls")]
    text, cmds = hook.extract_final_turn(recs)
    assert "final claim uncommitted" in text and "t1" not in text
    assert any("ls" in c for c in cmds) and not any("git diff" in c for c in cmds)


# ===================== a git command that is only printed =====================

CLAIM = "those skill edits are still uncommitted on your tree."


def test_blocks_when_git_status_is_only_echoed():
    for printed in ("echo git status", "echo 'run git log next'", 'printf "git diff\\n"', "Write-Host git show",
                    "Write-Output 'git status'"):
        assert code([user("go"), tool("Bash", printed), result("x"), asst(CLAIM)]) == 2, printed


def test_allows_a_git_check_beside_an_echo():
    for ran in ("echo checking && git status --short", "git log -1; echo done", "(echo a) && git diff --stat"):
        assert code([user("go"), tool("Bash", ran), result("x"), asst(CLAIM)]) == 0, ran


def test_ran_git_check_reads_a_print_inside_a_chain():
    assert hook.ran_git_check("ls; echo git status") is False
    assert hook.ran_git_check("ls; git status") is True
