"""tools/remote_setup/user_settings.py.

A Projects cloud thread and a cloud session over several repositories read none of the repository's
`.claude/settings.json`. The renderer turns that file into a user-level `~/.claude/settings.json` the
environment's setup script can write before Claude starts: the deny list with every path rule made
absolute under the clone (a bare `data/*.csv` in user settings resolves from the current directory,
and `/data/*.csv` from `~/.claude`), the hooks with absolute commands that set CLAUDE_PROJECT_DIR (a
hook script path that does not resolve makes `python3` exit 2, which a PreToolUse hook reads as a
refusal of every tool call), and the env block. Allow rules are left out: the file only restricts.
"""
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "user_settings", ROOT / "tools" / "remote_setup" / "user_settings.py")
us = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(us)

PROJECT = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
CLONE = Path("/r/wt")
# The two tests that render from this checkout need it at a POSIX path; a drive-letter repository is refused.
POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="the render is for a POSIX clone")
PROBE = json.dumps({"tool_name": "Bash", "hook_event_name": "PreToolUse", "cwd": "/",
                    "tool_input": {"command": "head -c0 /nonexistent-wt-probe/.ssh/none"}})


@pytest.mark.parametrize("rule, want", [
    ("Edit(data/*.csv)", "Edit(//r/wt/data/*.csv)"),
    ("Edit(./data/*.csv)", "Edit(//r/wt/data/*.csv)"),
    ("Read(.env)", "Read(//r/wt/.env)"),
    ("Write(.git/**)", "Write(//r/wt/.git/**)"),
    ("Edit(/docs/**)", "Edit(//r/wt/docs/**)"),
    ("Read(**/.env)", "Read(**/.env)"),
    ("Read(~/.lt/**)", "Read(~/.lt/**)"),
    ("Read(//etc/hosts)", "Read(//etc/hosts)"),
    ("Bash(curl *)", "Bash(curl *)"),
    ("PowerShell(Invoke-WebRequest *)", "PowerShell(Invoke-WebRequest *)"),
])
def test_rules_anchor_under_the_clone(rule, want):
    assert us.anchor_rule(rule, CLONE) == want


def test_a_posix_clone_anchors_the_same_on_every_host_and_a_drive_path_is_refused():
    # on Windows Path("/r/wt") is not absolute, so 16 tests here failed.
    assert us.anchor_rule("Read(.env)", "/r/wt") == us.anchor_rule("Read(.env)", CLONE) == "Read(//r/wt/.env)"
    with pytest.raises(ValueError):
        us.anchor_rule("Read(.env)", "C:" "\\Users\\wt")


def test_every_project_deny_rule_has_a_rendered_counterpart():
    deny = us.render(PROJECT, CLONE)["permissions"]["deny"]
    missing = [r for r in PROJECT["permissions"]["deny"] if us.anchor_rule(r, CLONE) not in deny]
    assert missing == []


def test_the_rendered_deny_list_has_no_duplicates():
    deny = us.render(PROJECT, CLONE)["permissions"]["deny"]
    assert len(deny) == len(set(deny))


def test_allow_rules_are_left_out():
    rendered = us.render(PROJECT, CLONE)
    assert "allow" not in rendered["permissions"]


def test_the_env_block_is_copied():
    assert us.render(PROJECT, CLONE)["env"] == PROJECT["env"]


def test_each_hook_keeps_its_event_and_matcher_and_is_anchored_on_the_clone():
    hooks = us.render(PROJECT, CLONE)["hooks"]
    assert set(hooks) == set(PROJECT["hooks"])
    for event, entries in PROJECT["hooks"].items():
        assert [e.get("matcher") for e in hooks[event]] == [e.get("matcher") for e in entries]
        for entry in hooks[event]:
            for hook in entry["hooks"]:
                cmd = hook["command"]
                assert cmd.startswith("CLAUDE_PROJECT_DIR=/r/wt sh /r/wt/tools/hooks/"), cmd
                assert "${" not in cmd, cmd


def test_a_hook_command_naming_no_hook_script_is_refused():
    bad = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo hi"}]}]}}
    with pytest.raises(ValueError):
        us.render(bad, CLONE)


def test_a_relative_clone_path_is_refused():
    with pytest.raises(ValueError):
        us.render(PROJECT, Path("wt"))


@POSIX_ONLY
@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX sh")
def test_the_rendered_pretooluse_hook_refuses_the_ssh_probe():
    """The known answer: the rendered command, run as the harness would, refuses with exit 2."""
    entry = us.render(PROJECT, ROOT)["hooks"]["PreToolUse"][0]
    cmd = entry["hooks"][0]["command"]
    # shell=True on purpose: the harness runs a hook command through a shell, and this command is
    # rendered from the repository's own settings file, not from any outside input.
    r = subprocess.run(cmd, shell=True, input=PROBE, capture_output=True, text=True, cwd="/")
    assert r.returncode == 2, (r.returncode, r.stderr)
    assert "secret-file read" in r.stderr


def test_write_creates_the_file_and_its_sidecar(tmp_path):
    rendered = us.render(PROJECT, CLONE)
    assert us.write(rendered, tmp_path) == "written"
    target = tmp_path / ".claude" / "settings.json"
    assert json.loads(target.read_text(encoding="utf-8")) == rendered
    assert (tmp_path / ".claude" / us.SIDECAR).is_file()


def test_write_is_idempotent(tmp_path):
    rendered = us.render(PROJECT, CLONE)
    us.write(rendered, tmp_path)
    assert us.write(rendered, tmp_path) == "unchanged"


def test_write_replaces_its_own_earlier_file(tmp_path):
    us.write(us.render(PROJECT, CLONE), tmp_path)
    assert us.write(us.render(PROJECT, Path("/r/other")), tmp_path) == "written"


def test_write_refuses_a_file_it_did_not_write(tmp_path):
    target = tmp_path / ".claude" / "settings.json"
    target.parent.mkdir()
    target.write_text('{"model": "mine"}\n', encoding="utf-8")
    with pytest.raises(us.Refused):
        us.write(us.render(PROJECT, CLONE), tmp_path)
    assert target.read_text(encoding="utf-8") == '{"model": "mine"}\n'


@POSIX_ONLY
def test_the_cli_prints_the_render_from_the_repository():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "remote_setup" / "user_settings.py"),
                        "--repo", str(ROOT), "--print"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert len(out["permissions"]["deny"]) >= 80
    assert len(out["hooks"]) == len(PROJECT["hooks"])


