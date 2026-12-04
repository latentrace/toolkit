"""The vault half on macOS (B7, 2026-11-04): the machine token in the login keychain, and `python3` as the
command's interpreter word where there is no py launcher.

What it must hold: on macOS `token set` lets /usr/bin/security ask for the token itself, so the token is on no
command line; `run` reads it back through security by absolute path and prints nothing of it; Windows keeps
DPAPI and `py -3.13` only; `python3` is a shape, never started, so the keyed command still runs under the
Python 3.13 lt runs under; and the two halves name the same keychain item.

These run on every platform: security is a recorder here. The last test runs the real security
on a Mac, against a throwaway item of its own, only when LT_KEYCHAIN_LIVE_TEST=1 is set: it is the check no
container can make (the plan's B7, "the vault tests run on both platforms").
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import lt, lt_vault  # noqa

PLANTED = "0.sekrit-machine-token.9d2f7c1e4b:abc+/="


class _Done:
    def __init__(self, returncode=0, stdout=""):
        self.returncode, self.stdout = returncode, stdout


def _recorder(returncode=0, stdout=""):
    seen = []

    def run(cmd, **kw):
        seen.append((list(cmd), kw))
        return _Done(returncode, stdout)

    return run, seen


def _err(capsys):
    return json.loads(capsys.readouterr().err.strip().splitlines()[-1])["error"]


# --- where the token lives -----------------------------------------------------------------------

def test_the_backend_follows_the_platform():
    assert lt_vault.token_backend("win32") == "dpapi"
    assert lt_vault.token_backend("darwin") == "keychain"
    assert lt_vault.token_backend("linux") is None


def test_both_halves_name_the_same_keychain_item():
    assert (lt.SECURITY, lt.KEYCHAIN_SERVICE, lt.KEYCHAIN_ACCOUNT) == \
        (lt_vault.SECURITY, lt_vault.KEYCHAIN_SERVICE, lt_vault.KEYCHAIN_ACCOUNT)
    assert lt_vault.SECURITY == "/usr/bin/security"


# --- token set on macOS ---------------------------------------------------------------------------

def test_token_set_lets_security_prompt_so_the_token_is_on_no_command_line(capsys):
    run, seen = _recorder()
    assert lt_vault.cmd_token_set(False, backend="keychain", runner=run, interactive=True) == 0
    (cmd, kw), = seen
    assert cmd[0] == "/usr/bin/security" and cmd[1] == "add-generic-password"
    assert cmd[-1] == "-w", "-w last, with no value, makes security ask for the token"
    assert ["-a", "lt"] == cmd[cmd.index("-a"):cmd.index("-a") + 2]
    assert ["-s", "latent-trace.bws-token"] == cmd[cmd.index("-s"):cmd.index("-s") + 2]
    assert "-U" in cmd and "input" not in kw and "capture_output" not in kw
    assert "stored in the login keychain" in capsys.readouterr().out


def test_token_set_on_macos_takes_no_stdin_and_needs_a_terminal(capsys):
    run, seen = _recorder()
    assert lt_vault.cmd_token_set(True, backend="keychain", runner=run, interactive=True) == lt_vault.EXIT_USAGE
    assert "--stdin" in _err(capsys)["message"]
    assert lt_vault.cmd_token_set(False, backend="keychain", runner=run, interactive=False) == lt_vault.EXIT_USAGE
    assert "terminal" in _err(capsys)["message"] and seen == []


def test_a_refused_store_is_a_prerequisite_error(capsys):
    run, _ = _recorder(returncode=45)
    assert lt_vault.cmd_token_set(False, backend="keychain", runner=run, interactive=True) == lt_vault.EXIT_PREREQ
    assert "exit 45" in _err(capsys)["message"]


def test_another_os_says_where_tokens_can_live(monkeypatch, capsys):
    """backend=None means "this machine's", so the platform is pinned to one with no store (Linux); passing
    None alone would take the DPAPI path on a Windows host."""
    monkeypatch.setattr(lt_vault, "token_backend", lambda platform=None: None)
    run, seen = _recorder()
    assert lt_vault.cmd_token_set(False, runner=run, interactive=True) == lt_vault.EXIT_PREREQ
    assert "keychain" in _err(capsys)["message"] and seen == []


# --- reading it back --------------------------------------------------------------------------

def test_the_token_is_read_through_security_by_absolute_path_and_captured():
    run, seen = _recorder(stdout=PLANTED + "\n")
    assert lt_vault.read_token(backend="keychain", runner=run) == PLANTED
    (cmd, kw), = seen
    assert cmd == ["/usr/bin/security", "find-generic-password", "-a", "lt", "-s", "latent-trace.bws-token", "-w"]
    assert kw.get("capture_output") is True


@pytest.mark.parametrize("returncode,stdout", [(44, ""), (0, ""), (0, "  \n"), (1, PLANTED)])
def test_no_item_or_an_empty_answer_reads_as_no_token(returncode, stdout):
    run, _ = _recorder(returncode=returncode, stdout=stdout)
    assert lt_vault.read_token(backend="keychain", runner=run) is None


def test_security_that_will_not_start_reads_as_no_token():
    def run(cmd, **kw):
        raise OSError("no such file")

    assert lt_vault.read_token(backend="keychain", runner=run) is None


def test_run_names_the_keychain_when_no_token_is_stored(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(lt_vault, "token_backend", lambda platform=None: "keychain")
    monkeypatch.setattr(lt_vault, "allowed_command", lambda argv, root=None: (True, "ok"))
    rc = lt_vault.cmd_run(["python3", "tools/x.py"], tmp_path, which=lambda name: "/usr/local/bin/bws",
                          token_reader=lambda: None, windows=False)
    err = _err(capsys)
    assert rc == lt_vault.EXIT_PREREQ and "login keychain" in err["message"]
    assert PLANTED not in json.dumps(err)


def test_run_on_macos_gives_bws_the_token_in_its_environment_only(tmp_path, monkeypatch):
    monkeypatch.setattr(lt_vault, "allowed_command", lambda argv, root=None: (True, "ok"))
    run, seen = _recorder()
    rc = lt_vault.cmd_run(["python3", "-m", "wt.sources.fec.run_fec"], tmp_path,
                          which=lambda name: "/usr/local/bin/bws", token_reader=lambda: PLANTED, runner=run,
                          windows=False)
    (cmd, kw), = seen
    assert rc == 0 and cmd[:2] == ["/usr/local/bin/bws", "run"] and "--shell" not in cmd
    assert kw["env"][lt_vault.TOKEN_ENV] == PLANTED
    assert not any(PLANTED in part for part in cmd)
    inner = cmd[-1]
    assert lt_vault.decode_argv(inner.split()[-1]) == ["python3", "-m", "wt.sources.fec.run_fec"]


# --- python3 as the interpreter word -----------------------------------------------------------

def _shape(argv, windows):
    return lt_vault.allowed_command(argv, ROOT, is_clean=lambda root, path: True, windows=windows)


@pytest.mark.parametrize("argv", [
    ["python3", "-m", "wt.sources.fec.run_fec", "--probe"],
    ["python3", "ops_check.py"],
    ["py", "-3.13", "-m", "wt.sources.fec.run_fec"],
])
def test_off_windows_python3_and_the_launcher_are_both_shapes(argv):
    ok, why = _shape(argv, windows=False)
    assert ok, why


@pytest.mark.parametrize("argv,needle", [
    (["python3", "-c", "import os"], "interpreter flags"),
    (["python3"], "followed by -m wt."),
    (["python3", "-m", "os"], "a module must be wt."),
    (["python3", "tools/lt.py", "doctor"], "lt itself"),
    (["python3", "../outside.py"], "parent-directory"),
    (["python3", "-m", "wt.sources.fec.run_fec", "$FEC_API_KEY"], "metacharacter"),
    (["python3.12", "tools/x.py"], "only 'py -3.13 ...' or 'python3 ...'"),
    (["python", "tools/x.py"], "only 'py -3.13 ...' or 'python3 ...'"),
    (["/usr/bin/python3", "tools/x.py"], "only 'py -3.13 ...' or 'python3 ...'"),
])
def test_python3_shapes_off_windows_keep_every_refusal(argv, needle):
    ok, why = _shape(argv, windows=False)
    assert not ok and needle in why, why


def test_windows_keeps_the_launcher_only():
    assert _shape(["py", "-3.13", "ops_check.py"], windows=True)[0]
    ok, why = _shape(["python3", "ops_check.py"], windows=True)
    assert not ok and why == "only 'py -3.13 ...' runs under lt run"


def test_the_interpreter_word_is_never_started(monkeypatch):
    """python3 is a shape: the child starts the trusted interpreter by absolute path, as for py -3.13. The
    platform is pinned off Windows, where python3 is a shape at all; on Windows the child refuses it, as
    allowed_command does, so the test does not rely on the host."""
    real = lt_vault.interpreter_lead
    monkeypatch.setattr(lt_vault, "interpreter_lead", lambda argv, windows=None: real(argv, windows=False))
    for argv in (["python3", "tools/x.py", "--limit", "3"], ["py", "-3.13", "tools/x.py", "--limit", "3"]):
        cmd, _env = lt_vault.child_command(argv, "/opt/py310/bin/python3.13", {})
        assert cmd[0] == "/opt/py310/bin/python3.13" and cmd[-3:] == ["tools/x.py", "--limit", "3"]
        assert "python3" not in cmd and "py" not in cmd and "-3.13" not in cmd


def test_on_windows_the_child_refuses_python3_and_keeps_the_launcher(monkeypatch):
    real = lt_vault.interpreter_lead
    monkeypatch.setattr(lt_vault, "interpreter_lead", lambda argv, windows=None: real(argv, windows=True))
    with pytest.raises(ValueError):
        lt_vault.child_command(["python3", "tools/x.py"], "C:" "/Py310/python.exe", {})
    cmd, _env = lt_vault.child_command(["py", "-3.13", "tools/x.py"], "C:" "/Py310/python.exe", {})
    assert cmd[0] == "C:" "/Py310/python.exe" and cmd[-1] == "tools/x.py"


def test_the_child_refuses_a_shape_it_cannot_read():
    with pytest.raises(ValueError):
        lt_vault.child_command(["printenv"], "/opt/py310/bin/python3.13", {})


def test_the_version_pin_is_unchanged(tmp_path):
    """B7 changed where the token lives and the word a Mac types, not the interpreter; the pin is 3.13 since
    an earlier job, by absolute path, and the old pin 3.10 is refused like any other."""
    exe = tmp_path / "python3.13"
    exe.write_bytes(b"")
    assert lt_vault.trusted_interpreter(str(exe), (3, 13)) == str(exe)
    assert lt_vault.trusted_interpreter(str(exe), (3, 10)) is None
    assert lt_vault.trusted_interpreter(str(exe), (3, 12)) is None
    assert lt_vault.trusted_interpreter(str(exe), (3, 9)) is None


# --- the real keychain, on a Mac, by opt-in ------------------------------------------------------

@pytest.mark.skipif(sys.platform != "darwin" or os.environ.get("LT_KEYCHAIN_LIVE_TEST") != "1",
                    reason="the real keychain: macOS with LT_KEYCHAIN_LIVE_TEST=1 only")
def test_the_real_keychain_round_trips_a_throwaway_item():
    """security behaves as keychain_read assumes: -w prints the password alone, and a missing item reads as
    none. The item is this test's own and is deleted after; the machine token is never touched."""
    service = "latent-trace.b7-live-test"
    value = "b7-live-test-value-not-a-secret"
    sec = lt_vault.SECURITY
    subprocess.run([sec, "delete-generic-password", "-a", lt_vault.KEYCHAIN_ACCOUNT, "-s", service],
                   capture_output=True)
    try:
        assert lt_vault.keychain_read(service=service) is None
        subprocess.run([sec, "add-generic-password", "-U", "-a", lt_vault.KEYCHAIN_ACCOUNT, "-s", service,
                        "-w", value], check=True, capture_output=True)
        assert lt_vault.keychain_read(service=service) == value
    finally:
        subprocess.run([sec, "delete-generic-password", "-a", lt_vault.KEYCHAIN_ACCOUNT, "-s", service],
                       capture_output=True)
    assert lt_vault.keychain_read(service=service) is None
