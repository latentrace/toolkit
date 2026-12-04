"""A tool that runs a shell command where no hook sees it is denied.

The PreToolUse guard's matcher names Read, Edit, Write, Bash and PowerShell, and the shell deny rules name Bash and
PowerShell, so a tool that runs a command under any other name meets neither: the refusals of `bws`, `gh` and a
change of directory do not apply to it. The desktop app's terminal tool is one (register F36). The deny list in
.claude/settings.json refuses it, or the guard's matcher names it.
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHELL_TOOLS_NO_HOOK_SEES = ("mcp__terminal__run_in_terminal", "mcp__terminal__open_terminal_tab")


def test_a_shell_tool_no_hook_sees_is_denied():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    matcher = set(settings["hooks"]["PreToolUse"][0]["matcher"].split("|"))
    deny = set(settings["permissions"]["deny"])
    for tool in SHELL_TOOLS_NO_HOOK_SEES:
        assert tool in matcher or tool in deny, tool
