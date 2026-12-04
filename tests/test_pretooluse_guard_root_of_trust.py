"""The sub-agent definitions and the local settings file are root-of-trust paths.

A definition under .claude/agents/ sets what a reading leg may do: its tools, its model and its effort level.
.claude/settings.local.json outranks the project's settings file, and Claude Code's documentation says a
`disableAllHooks` set there turns off the hooks the project file wires. A session reads both and writes
neither. Two layers hold that, and both are read here: the deny list in .claude/settings.json, which the
harness applies, and the guard's own path checks, which run on every Edit, Write and shell command while the
enforce flag is on.

Each refusal below is a planted fault. The call is one a session could make, the guard must answer 2, and its
message must name the root of trust, so a refusal for some other reason does not pass. The last two tests run
the other way: a read is never refused, and an ordinary write beside these paths still goes through.
"""
import importlib.util
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "pretooluse_guard_root_of_trust", ROOT / "tools" / "hooks" / "pretooluse_guard.py")
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

PROTECTED = [
    ".claude/agents/wt-reader.md",
    ".claude/agents/wt-locator.md",
    ".claude/agents/a-new-agent.md",
    ".claude\\agents\\wt-reader.md",
    ".claude/worktrees/job/.claude/agents/wt-reader.md",
    ".claude/settings.local.json",
    ".claude\\settings.local.json",
    ".claude/worktrees/job/.claude/settings.local.json",
]
DENY_RULES = [
    "Edit(.claude/settings.local.json)",
    "Write(.claude/settings.local.json)",
    "Edit(.claude/agents/**)",
    "Write(.claude/agents/**)",
]
SHELL_WRITES = [
    ("Bash", "cp work/draft.md .claude/agents/wt-reader.md"),
    ("Bash", "cp work/draft.md .claude/agents"),
    ("Bash", "mv work/draft.md .claude/agents/a-new-agent.md"),
    ("Bash", "cat work/draft.md >> .claude/agents/wt-locator.md"),
    ("Bash", "printf '{}' > .claude/settings.local.json"),
    ("Bash", "tee .claude/settings.local.json"),
    ("PowerShell", "Copy-Item work\\draft.md .claude\\agents\\wt-reader.md"),
    ("PowerShell", "Set-Content .claude\\settings.local.json '{}'"),
]
READS = [
    ("Bash", "cat .claude/agents/wt-reader.md"),
    ("Bash", "grep -c tools .claude/agents/wt-locator.md"),
    ("Bash", "cat .claude/settings.local.json"),
    ("PowerShell", "Get-Content .claude\\agents\\wt-reader.md"),
]


def decide(tool, **tool_input):
    return guard.decide({"tool_name": tool, "tool_input": tool_input}, enforce=True)


@pytest.mark.parametrize("path", PROTECTED)
@pytest.mark.parametrize("tool", ["Edit", "Write"])
def test_an_edit_or_a_write_of_a_protected_path_is_refused(tool, path):
    code, message = decide(tool, file_path=path)
    assert code == 2 and "root-of-trust" in message, (tool, path, message)


@pytest.mark.parametrize("tool,command", SHELL_WRITES, ids=[c for _t, c in SHELL_WRITES])
def test_a_shell_copy_or_redirect_into_a_protected_path_is_refused(tool, command):
    code, message = decide(tool, command=command)
    assert code == 2 and "root-of-trust" in message, (command, message)


def test_the_deny_list_names_both_paths_for_edit_and_for_write():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    deny = settings["permissions"]["deny"]
    assert [rule for rule in DENY_RULES if rule not in deny] == []
    assert not [rule for rule in deny if rule.startswith("Read(.claude/")], "a read of these paths stays allowed"


@pytest.mark.parametrize("path", PROTECTED)
def test_a_read_of_a_protected_path_is_never_refused(path):
    assert decide("Read", file_path=path)[0] == 0


@pytest.mark.parametrize("tool,command", READS, ids=[c for _t, c in READS])
def test_a_shell_read_of_a_protected_path_is_never_refused(tool, command):
    assert decide(tool, command=command)[0] == 0


def test_an_ordinary_write_beside_these_paths_still_goes_through():
    assert decide("Write", file_path="docs/agents/notes.md")[0] == 0
    assert decide("Edit", file_path="docs/claude/agents/notes.md")[0] == 0
    assert decide("Edit", file_path="tests/fixtures/settings.local.json")[0] == 0
    assert decide("Bash", command="cp work/a.md work/b.md")[0] == 0
