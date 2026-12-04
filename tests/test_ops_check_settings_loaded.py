"""ops_check's settings-loaded check.

A Projects cloud thread and a cloud session over several repositories read none of
`.claude/settings.json`: no deny rules, no hooks, no `env`. The check keys on the settings file's
own `env` sentinel (WT_ADR018_ENFORCE), which the harness sets from that same file, so its absence
under Claude Code says the deny rules and hooks are absent too. Pure core only: no test here reads
the live session's environment (the check itself reports not applicable under pytest).
"""
import importlib.util
import json
import os
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("ops_check", _ROOT / "ops_check.py")
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)

SETTINGS = {"env": {"WT_ADR018_ENFORCE": "1"}}
SESSION = {"CLAUDECODE": "1", "WT_ADR018_ENFORCE": "1"}


def _levels(findings):
    return [level for level, _msg in findings]


def _text(findings):
    return " ".join(msg for _level, msg in findings)


def test_outside_claude_code_is_not_applicable():
    """the maintainer's own terminal and CI run orient without the harness; nothing there loads the file."""
    assert _levels(oc.settings_loaded_findings({}, SETTINGS)) == ["na"]


def test_under_pytest_is_not_applicable():
    env = dict(SESSION, PYTEST_CURRENT_TEST="tests/x.py::t (call)")
    assert _levels(oc.settings_loaded_findings(env, SETTINGS)) == ["na"]


def test_sentinel_at_its_settings_value_passes():
    assert _levels(oc.settings_loaded_findings(SESSION, SETTINGS)) == ["ok"]


def test_sentinel_absent_fails_and_says_read_only():
    found = oc.settings_loaded_findings({"CLAUDECODE": "1"}, SETTINGS)
    assert _levels(found) == ["fail"]
    text = _text(found)
    assert "WT_ADR018_ENFORCE" in text
    assert "read-only" in text
    assert "no canonical write" in text


def test_sentinel_at_another_value_fails():
    env = dict(SESSION, WT_ADR018_ENFORCE="0")
    assert _levels(oc.settings_loaded_findings(env, SETTINGS)) == ["fail"]


def test_settings_without_env_block_fails_closed():
    found = oc.settings_loaded_findings(SESSION, {"permissions": {}})
    assert _levels(found) == ["fail"]
    assert "env" in _text(found)


def test_staged_heartbeat_is_named_in_the_ok_line():
    """Until leg C's patch lands, a pass proves the settings loaded, not that the hooks ran."""
    found = oc.settings_loaded_findings(SESSION, SETTINGS, heartbeat_age=None, heartbeat_staged=True)
    assert _levels(found) == ["ok"]
    assert "staged" in _text(found)


def test_fresh_heartbeat_passes_once_the_patch_lands():
    found = oc.settings_loaded_findings(SESSION, SETTINGS, heartbeat_age=5, heartbeat_staged=False)
    assert "fail" not in _levels(found)


def test_stale_heartbeat_fails_once_the_patch_lands():
    age = oc.HEARTBEAT_MAX_AGE_S + 1
    found = oc.settings_loaded_findings(SESSION, SETTINGS, heartbeat_age=age, heartbeat_staged=False)
    assert "fail" in _levels(found)
    assert "PreToolUse" in _text(found)


def test_missing_heartbeat_fails_once_the_patch_lands():
    found = oc.settings_loaded_findings(SESSION, SETTINGS, heartbeat_age=None, heartbeat_staged=False)
    assert "fail" in _levels(found)


def _checkout(path, patched, beat_age=None, now=1_000_000.0):
    guard = path / "tools" / "hooks" / "pretooluse_guard.py"
    guard.parent.mkdir(parents=True)
    guard.write_text("def _touch_heartbeat():  # guard_heartbeat\n" if patched else "def main():\n",
                     encoding="utf-8")
    if beat_age is not None:
        beat = path / oc.HEARTBEAT
        beat.parent.mkdir(parents=True, exist_ok=True)
        beat.write_text("", encoding="utf-8")
        os.utime(beat, (now - beat_age, now - beat_age))
    return path


def test_a_linked_worktree_finds_its_main_checkout(tmp_path):
    main, wt = tmp_path / "main", tmp_path / "wt"
    gitdir = main / ".git" / "worktrees" / "wt"
    gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..\n", encoding="utf-8")
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    assert oc.main_checkout(wt) == main.resolve()
    assert oc.main_checkout(main) is None


def test_a_worktree_reads_the_heartbeat_the_main_checkouts_guard_wrote(tmp_path):
    """a session's hook runs the guard of the checkout it was started
    in, which touches that checkout's work/, so ops_check in a linked worktree found no heartbeat (rc 1)."""
    now = 1_000_000.0
    wt = _checkout(tmp_path / "wt", patched=True)
    main = _checkout(tmp_path / "main", patched=True, beat_age=5, now=now)
    old = _checkout(tmp_path / "old", patched=False, beat_age=5, now=now)
    assert oc.heartbeat_reading([wt, main], now) == (5, False)
    assert oc.heartbeat_reading([old, main], now) == (5, False)
    assert oc.heartbeat_reading([wt, old], now) == (None, False)
    assert oc.heartbeat_reading([old], now) == (None, True)


def test_the_sentinel_is_the_one_the_settings_file_sets():
    """A rename of the env key in the settings file would leave the check keyed on a dead name."""
    settings = json.loads((_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert oc.SETTINGS_SENTINEL in settings["env"]


def test_the_check_is_registered():
    assert ("settings_loaded", oc.check_settings_loaded) in oc.CHECKS
