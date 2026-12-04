"""F39: a shell command that rewrites the root
of trust without naming it after a write verb.

The guard refuses a shell write to .claude/settings.json, tools/hooks/ or tools/security/ when
the command line names the path after a write verb. `git apply <patch>`, `git am`, `patch`, a `git checkout <ref>
--` and a `git restore` write files they do not name that way, so the guard reads each named patch
and refuses one that writes the root of trust, except a patch whose only root-of-trust change adds entries to
permissions.deny in .claude/settings.json.

Each `test_f39_refuse_*` case is a planted fault the guard must refuse. Each
`test_f39_allow_*` case passes. The `test_f39_unit_*` cases read the patch reading directly, and one of
them holds the guard's own application of a hunk against real git's. Every case runs in a throwaway tree under
pytest's tmp_path, with the hook input's cwd pointing there, so nothing reads or writes the live root of trust.
"""
import difflib
import importlib.util
import os
import shutil
import subprocess

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "pretooluse_guard_patch_apply", ROOT / "tools" / "hooks" / "pretooluse_guard.py")
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

SETTINGS = "".join(line + "\r\n" for line in (
    "{",
    '    "env": {',
    '        "WT_ADR018_ENFORCE": "1"',
    "    },",
    '    "permissions": {',
    '        "allow": [',
    '            "Bash(git status)"',
    "        ],",
    '        "deny": [',
    '            "Edit(.claude/settings.json)",',
    '            "Write(.claude/settings.json)",',
    '            "Bash(git push --force*)"',
    "        ]",
    "    },",
    '    "hooks": {',
    '        "PreToolUse": [',
    '            {"matcher": "Bash", "hooks": [{"type": "command", "command": "sh tools/hooks/guard.sh"}]}',
    "        ]",
    "    }",
    "}",
))
GUARD_CODE = "x = 1\n"
README = "one\ntwo\nthree\n"
DENY_OPEN = '        "deny": [\r\n'
NEW_DENY = '            "Bash(git apply --unsafe-paths*)",\r\n'
LAST_DENY = '            "Bash(git push --force*)"\r\n'


def _swap(text, old, new):
    assert old in text, old
    return text.replace(old, new, 1)


def _diff(path, old, new, a=None, b=None):
    """A git-style patch of one file, each line keeping its own ending as git diff keeps it."""
    a, b = a or path, b or path
    body = difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a/" + a, "b/" + b)
    return "diff --git a/%s b/%s\n" % (a, b) + "".join(body)


DENIED_MORE = _swap(SETTINGS, DENY_OPEN, DENY_OPEN + NEW_DENY)
DENY_ADD = _diff(".claude/settings.json", SETTINGS, DENIED_MORE)
DENY_ADD_TAIL = _diff(".claude/settings.json", SETTINGS, _swap(
    SETTINGS, LAST_DENY, LAST_DENY.replace('"\r\n', '",\r\n') + '            "Bash(git apply --reject*)"\r\n'))
LOOSEN = _diff(".claude/settings.json", SETTINGS, _swap(
    SETTINGS, '            "Write(.claude/settings.json)",\r\n' + LAST_DENY,
    '            "Write(.claude/settings.json)"\r\n'))
ALLOW_ADD = _diff(".claude/settings.json", SETTINGS, _swap(
    SETTINGS, '            "Bash(git status)"\r\n',
    '            "Bash(git status)",\r\n            "Bash(git push*)"\r\n'))
DENY_ADD_AND_ENV = _diff(".claude/settings.json", SETTINGS,
                         _swap(DENIED_MORE, '"WT_ADR018_ENFORCE": "1"', '"WT_ADR018_ENFORCE": "0"'))
DENY_ADD_NOT_A_RULE = _diff(".claude/settings.json", SETTINGS,
                            _swap(SETTINGS, DENY_OPEN, DENY_OPEN + '            {"tool": "Bash"},\r\n'))
HOOK = _diff("tools/hooks/pretooluse_guard.py", GUARD_CODE, "x = 2\n")
DOC = _diff("docs/readme.md", README, "one\n2\nthree\n")
RENAME_ONTO_SETTINGS = ("diff --git a/docs/loose.json b/.claude/settings.json\n"
                        "similarity index 100%\n"
                        "rename from docs/loose.json\n"
                        "rename to .claude/settings.json\n")
DOT_DOT = _diff("tools/x/../hooks/pretooluse_guard.py", GUARD_CODE, "x = 2\n")
BACKSLASH = _diff("tools\\.\\hooks\\pretooluse_guard.py", GUARD_CODE, "x = 2\n")
TRAILING_DOT = _diff(".claude./settings.json", SETTINGS, _swap(SETTINGS, DENY_OPEN + "            ", DENY_OPEN + "  "))
UNDER_DIRECTORY = _diff("hooks/pretooluse_guard.py", GUARD_CODE, "x = 2\n")
HIDDEN = DOC + _diff("docs/hidden.md", "one\n-- a/.claude/settings.json\nthree\n", "one\nthree\n") + DENY_ADD
MBOX = ("From 0000000000000000000000000000000000000000 Mon Sep 17 00:00:00 2001\n"
        "From: Jane Doe <jane@example.com>\nSubject: [PATCH] tune\n\n---\n" + HOOK)
NO_NEWLINE_OLD = "one\ntwo"
NO_NEWLINE = ("diff --git a/docs/tail.md b/docs/tail.md\n--- a/docs/tail.md\n+++ b/docs/tail.md\n"
              "@@ -1,2 +1,2 @@\n one\n-two\n\\ No newline at end of file\n+2\n\\ No newline at end of file\n")

PATCHES = {
    "deny_add.patch": DENY_ADD, "deny_add_tail.patch": DENY_ADD_TAIL, "loosen.patch": LOOSEN,
    "allow_add.patch": ALLOW_ADD, "deny_add_and_env.patch": DENY_ADD_AND_ENV,
    "deny_add_not_a_rule.patch": DENY_ADD_NOT_A_RULE, "hook.patch": HOOK, "doc.patch": DOC,
    "rename.patch": RENAME_ONTO_SETTINGS, "dot_dot.patch": DOT_DOT, "backslash.patch": BACKSLASH,
    "trailing_dot.patch": TRAILING_DOT, "under_directory.patch": UNDER_DIRECTORY, "hidden.patch": HIDDEN,
    "deny_add_and_doc.patch": DOC + DENY_ADD, "hook.mbox": MBOX,
}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    files = {".claude/settings.json": SETTINGS, "tools/hooks/pretooluse_guard.py": GUARD_CODE,
             "docs/readme.md": README, "docs/tail.md": NO_NEWLINE_OLD,
             "a.patch": DENY_ADD, "b.patch": LOOSEN, "sub/a.patch": LOOSEN}
    files.update(("work/" + name, text) for name, text in PATCHES.items())
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    return root


def decide(repo, command, tool="Bash", cwd=None):
    data = {"tool_name": tool, "tool_input": {"command": command}}
    data["cwd"] = str(cwd or repo)
    return guard.decide(data, enforce=True)


def _refused(result):
    """Refused by the F39 check itself, so a refusal for some other reason does not pass."""
    code, msg = result
    return code == 2 and "F39" in msg


# ---- refused ----

@pytest.mark.parametrize("patch", [
    "loosen.patch",                 # removes a deny entry
    "allow_add.patch",              # adds an allow entry
    "deny_add_and_env.patch",       # a deny entry and an env change together
    "deny_add_not_a_rule.patch",    # the new deny entry is an object, not a rule string
    "hook.patch",                   # guard code
    "rename.patch",                 # renamed onto settings.json
    "dot_dot.patch",                # tools/x/../hooks/
    "backslash.patch",              # tools\.\hooks\
    "trailing_dot.patch",           # .claude./settings.json, which Windows reads as .claude/settings.json
    "hidden.patch",                 # a settings header shape hidden inside another file's hunk
])
def test_f39_refuse_a_patch_that_writes_the_root_of_trust(repo, patch):
    assert _refused(decide(repo, "git apply work/" + patch))


def test_f39_refuse_names_the_target_and_gives_jkr_his_line(repo):
    code, msg = decide(repo, "git apply work/hook.patch")
    assert code == 2
    assert "tools/hooks/pretooluse_guard.py" in msg
    assert "git -C %s apply %s" % (repo, repo / "work" / "hook.patch") in msg
    code, msg = decide(repo, "git apply work/loosen.patch")
    assert code == 2 and ".claude/settings.json" in msg and "removes or reorders a deny entry" in msg


def test_f39_refuse_a_directory_prefix_that_lands_on_hooks(repo):
    assert _refused(decide(repo, "git apply --directory=tools work/under_directory.patch"))
    assert _refused(decide(repo, "git apply --directory tools work/under_directory.patch"))


def test_f39_refuse_a_patch_run_from_the_folder_above_its_target(repo):
    assert _refused(decide(repo, "git apply ../work/under_directory.patch", cwd=repo / "tools"))
    assert _refused(decide(repo, "git -C tools apply ../work/under_directory.patch"))


@pytest.mark.parametrize("command", [
    "git apply < work/hook.patch",
    "cat work/hook.patch | git apply",
    "git apply - < work/deny_add.patch",
    "git apply <<'EOF'\n" + HOOK + "EOF",
    "patch -p1 < work/hook.patch",
    "git am < work/hook.mbox",
])
def test_f39_refuse_a_patch_on_stdin(repo, command):
    assert _refused(decide(repo, command))


def test_f39_refuse_a_patch_the_guard_cannot_find(repo):
    assert _refused(decide(repo, "git apply work/no_such.patch"))
    assert _refused(decide(repo, "git apply $HOME/x.patch"))


@pytest.mark.parametrize("command", [
    "git checkout origin/main -- .claude/settings.json",
    "git checkout HEAD~1 .claude/settings.json",
    "git restore --source HEAD~1 .claude/settings.json",
    "git restore -s main tools/security/apply_pretooluse_hook.py",
    "git checkout HEAD~1 -- tools/hooks",
    "git checkout HEAD~1 -- .",
    "git checkout HEAD~1 -- ':(glob)tools/**'",
    "git -C tools checkout HEAD~1 -- hooks",
])
def test_f39_refuse_a_restore_of_the_root_of_trust(repo, command):
    assert _refused(decide(repo, command))


@pytest.mark.parametrize("command,tool", [
    ("git apply -R work/deny_add.patch", "Bash"),            # reversed, the deny-add removes the entry
    ("git apply --reject work/loosen.patch", "Bash"),
    ("git apply --no-add work/deny_add_tail.patch", "Bash"),  # drops the + lines, so the old last entry goes
    ("git apply work/hook.patch", "PowerShell"),
    ('bash -c "git apply work/hook.patch"', "Bash"),
    ("patch -p1 -i work/hook.patch", "Bash"),
    ("git am work/hook.mbox", "Bash"),
    ("GIT_WORK_TREE=tools git apply work/under_directory.patch", "Bash"),
    ("git -c alias.ap=apply ap work/hook.patch", "Bash"),
])
def test_f39_refuse_other_shapes(repo, command, tool):
    assert _refused(decide(repo, command, tool=tool))


# ---- the whole command ----
# The guard reads the patch before any part of the command runs, so a patch command must be the whole command.
# In the tree, a.patch is a deny add, while b.patch and sub/a.patch are loosenings; each command below refuses.

@pytest.mark.parametrize("command,tool", [
    ("mv b.patch a.patch && git apply a.patch", "Bash"),       # swapped after the guard's read
    ("(cd sub && git apply a.patch)", "Bash"),                 # git reads sub/a.patch
    ("env -C sub git apply a.patch", "Bash"),                  # GNU env changes folder first
    ('sh -c "cd sub; git apply a.patch"', "Bash"),
    ("git apply a.patch; echo done", "Bash"),
    ("Start-Process git -ArgumentList 'apply a.patch' -WorkingDirectory sub", "PowerShell"),
])
def test_f39_refuse_alone_a_patch_command_shares_its_command_line(repo, command, tool):
    assert _refused(decide(repo, command, tool=tool))


@pytest.mark.parametrize("command", ["git apply --check a.patch", "git apply a.patch"])
def test_f39_allow_alone_a_patch_command_on_its_own(repo, command):
    assert decide(repo, command) == (0, "")


# ---- allowed: each passes on both guards ----

@pytest.mark.parametrize("command,tool", [
    ("git apply work/deny_add.patch", "Bash"),
    ("git apply work/deny_add_tail.patch", "Bash"),
    ("git apply --index -v work/deny_add.patch", "Bash"),
    ("git apply work/deny_add.patch", "PowerShell"),
    ("git apply work/deny_add_and_doc.patch", "Bash"),
])
def test_f39_allow_a_patch_that_only_adds_deny_entries(repo, command, tool):
    assert decide(repo, command, tool=tool) == (0, "")


def test_f39_allow_a_deny_add_when_the_hook_input_has_no_cwd(repo, monkeypatch):
    monkeypatch.chdir(repo)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    data = {"tool_name": "Bash", "tool_input": {"command": "git apply work/deny_add.patch"}}
    assert guard.decide(data, enforce=True) == (0, "")


@pytest.mark.parametrize("command", [
    "git apply --check work/hook.patch",
    "git apply --stat work/loosen.patch",
    "git apply --check < work/hook.patch",
    "patch --dry-run -p1 -i work/hook.patch",
])
def test_f39_allow_a_pure_check_of_a_protected_patch(repo, command):
    assert decide(repo, command) == (0, "")


@pytest.mark.parametrize("command", [
    "git apply work/doc.patch",
    "git checkout -b claude/x origin/main",
    "git checkout main",
    "git checkout -- docs/readme.md",
    "git restore docs/readme.md",
    "git restore --source HEAD~1 docs/readme.md",
    'git commit -m "git apply and git checkout -- . notes" -- docs/readme.md',
    "ls docs/security/patches",
    'grep -n "patch" docs/readme.md',
    "git log --patch -1",
])
def test_f39_allow_ordinary_work(repo, command):
    assert decide(repo, command) == (0, "")


# ---- the reading itself ----

def test_f39_unit_paths_normalize_before_the_check():
    assert guard._f39_norm("a/tools/x/../hooks/y.py") == "a/tools/hooks/y.py"
    assert guard._f39_norm("a\\tools\\.\\hooks\\y.py") == "a/tools/hooks/y.py"
    assert guard._f39_norm(".claude./settings.json") == ".claude/settings.json"
    assert guard._f39_norm("tools//hooks/y.py") == "tools/hooks/y.py"
    for name in ("a/tools/x/../hooks/y.py", "b/.claude ./settings.json", '"a/tools/hooks/\\171.py"'):
        assert guard._f39_target_hit(guard._f39_unquote(name.strip('"')), [], [], {0, 1}), name
    assert guard._f39_target_hit("hooks/y.py", ["tools"], [], {0, 1})
    assert not guard._f39_target_hit("docs/readme.md", [], [], {0, 1})


def test_f39_unit_the_deny_add_reading():
    reason = guard._f39_deny_add_reason
    assert reason(SETTINGS, DENIED_MORE) == ""
    assert "removes or reorders" in reason(SETTINGS, _swap(SETTINGS, LAST_DENY, "").replace(
        '"Write(.claude/settings.json)",', '"Write(.claude/settings.json)"'))
    assert "besides" in reason(SETTINGS, _swap(DENIED_MORE, '"1"', "1"))           # a string became a number
    assert "strict JSON" in reason(SETTINGS, _swap(DENIED_MORE, '"1"', "NaN"))
    assert "strict JSON" in reason(SETTINGS, _swap(DENIED_MORE, '"env": {', '"env": {"a": 1, "a": 2,'))
    assert "adds no deny entry" in reason(SETTINGS, SETTINGS.replace("\r\n", "\n"))


@pytest.mark.parametrize("name,old,rel", [
    ("deny_add.patch", SETTINGS, ".claude/settings.json"),
    ("deny_add_tail.patch", SETTINGS, ".claude/settings.json"),
    ("loosen.patch", SETTINGS, ".claude/settings.json"),
    ("no_newline.patch", NO_NEWLINE_OLD, "docs/tail.md"),
])
def test_f39_unit_the_guard_applies_a_hunk_as_git_does(tmp_path, name, old, rel):
    """The guard's own application of each hunk, held against real git's on a copy of the file."""
    text = PATCHES.get(name, NO_NEWLINE)
    secs = guard._f39_parse(text)
    mine = guard._f39_simulate(old, secs[0]["hunks"])
    if shutil.which("git") is None:
        pytest.skip("git absent")
    tree = tmp_path / "copy"
    (tree / rel).parent.mkdir(parents=True)
    (tree / rel).write_bytes(old.encode("utf-8"))
    (tmp_path / "p.patch").write_bytes(text.encode("utf-8"))
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(tmp_path))
    run = subprocess.run(["git", "-c", "core.autocrlf=false", "apply", str(tmp_path / "p.patch")],
                         cwd=tree, env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    theirs = (tree / rel).read_bytes().decode("utf-8")
    assert theirs != old                     # git changed the file, so the comparison is not of two copies
    assert mine == theirs
