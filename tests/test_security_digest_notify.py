"""WT_DIGEST_NOTIFY_CMD runs as one program with its arguments, never through a
shell, so shell syntax in the value starts no second command. Runs only this interpreter; zero network."""
import sys

from wt.security import post_commit_digest as pcd


def test_unset_or_blank_is_no_channel():
    assert pcd.notify_argv(None) is None
    assert pcd.notify_argv("   ") is None
    assert pcd.notify("digest", env={"WT_DIGEST_NOTIFY_CMD": "  "}) is False


def test_posix_value_splits_into_words_and_keeps_shell_syntax_as_arguments():
    argv = pcd.notify_argv("notifier --to 'my phone' ; touch /tmp/pwned && id", windows=False)
    assert argv == ["notifier", "--to", "my phone", ";", "touch", "/tmp/pwned", "&&", "id"]


def test_windows_value_goes_to_createprocess_whole():
    cmd = '"C:' + r'\Program Files\notify.exe" --to phone'
    assert pcd.notify_argv(cmd, windows=True) == cmd


def test_a_chained_command_does_not_run(tmp_path):
    marker = tmp_path / "second_command_ran"
    script = tmp_path / "read_stdin.py"
    script.write_text("import sys; sys.stdin.read()\n", encoding="utf-8")
    cmd = "%s %s ; %s -c 'open(%r, \"w\").close()'" % (sys.executable, script, sys.executable, str(marker))
    if sys.platform == "win32":
        cmd = '"%s" "%s" & echo x > "%s"' % (sys.executable, script, marker)
    pcd.notify("digest text", env={"WT_DIGEST_NOTIFY_CMD": cmd})
    assert not marker.exists()


def test_the_configured_program_receives_the_digest_on_stdin(tmp_path):
    out = tmp_path / "got.txt"
    script = tmp_path / "echo_stdin.py"
    script.write_text("import sys\nopen(sys.argv[1], 'w', encoding='utf-8').write(sys.stdin.read())\n",
                      encoding="utf-8")
    if sys.platform == "win32":
        cmd = '"%s" "%s" "%s"' % (sys.executable, script, out)
    else:
        cmd = "'%s' '%s' '%s'" % (sys.executable, script, out)
    assert pcd.notify("digest text", env={"WT_DIGEST_NOTIFY_CMD": cmd}) is True
    assert out.read_text(encoding="utf-8") == "digest text"
