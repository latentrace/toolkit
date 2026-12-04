"""lt run --keys: a keyed command gets the secrets it names and no other.

A machine token can read many secrets, and a job usually needs one provider key. `--keys A,B` keeps the environment bws started with and the named keys, and drops every
other name bws added. A named key the vault did not supply fails closed, naming the key and never a value.
Synthetic values only; no test reaches bws or the vault.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import lt_vault  # noqa

WANTED = "plantedWANTED0123456789abcdef"   # stand-ins; never real keys
OTHER = "plantedOTHER0123456789abcdefgh"


class R:
    returncode = 0


def _recorder(calls):
    def runner(cmd, env=None, cwd=None, **k):
        calls.append((cmd, env, cwd))
        return R()
    return runner


@pytest.fixture(autouse=True)
def _restore_environ():
    """cmd_exec_keyed replaces os.environ before it starts the command, as the process bws starts must."""
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


def _err(capsys):
    return json.loads(capsys.readouterr().err.strip().splitlines()[-1])


# ---------------------------------------------------------------- the names

def test_parse_keys_upper_cases_dedupes_and_keeps_order():
    assert lt_vault.parse_keys("fec_api_key, ALEPH_API_KEY,FEC_API_KEY") == ["FEC_API_KEY", "ALEPH_API_KEY"]


@pytest.mark.parametrize("text, needle", [
    ("", "named no key"),
    (",,", "named no key"),
    ("FEC_API_KEY,%s" % WANTED.replace("planted", "a-b "), "entry 2"),
    ("BWS_ACCESS_TOKEN", "cannot be asked for"),
    ("PYTHONPATH", "cannot be asked for"),
    ("LT_RUN_BASE", "cannot be asked for"),
])
def test_parse_keys_refuses_and_never_echoes_a_malformed_entry(text, needle):
    with pytest.raises(ValueError) as e:
        lt_vault.parse_keys(text)
    assert needle in str(e.value)
    assert "a-b" not in str(e.value)          # an entry that is not a name may be a pasted value: never echoed


# ---------------------------------------------------------------- the runner's half (before bws)

def test_run_with_keys_hands_bws_the_names_and_the_base_and_no_key_shaped_variable(monkeypatch):
    calls = []
    monkeypatch.setattr(lt_vault, "allowed_command", lambda argv, root: (True, ""))
    monkeypatch.setenv("CLAUDE_CODE_MESSAGING_TOKEN", OTHER)    # a session's own secret-shaped variable
    monkeypatch.setenv("LT_RUN_KEYS", "SMUGGLED_KEY")            # an inherited marker is replaced, never trusted
    monkeypatch.delenv("FEC_API_KEY", raising=False)
    rc = lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], ROOT, which=lambda n: "/usr/bin/bws",
                          token_reader=lambda: WANTED, runner=_recorder(calls), windows=True,
                          keys=["FEC_API_KEY"])
    assert rc == 0
    cmd, env, _ = calls[0]
    assert env["LT_RUN_KEYS"] == "FEC_API_KEY"
    base = env["LT_RUN_BASE"].split(",")
    assert "PATH" in base and "BWS_ACCESS_TOKEN" not in base and "CLAUDE_CODE_MESSAGING_TOKEN" not in base
    assert "CLAUDE_CODE_MESSAGING_TOKEN" not in env and env["BWS_ACCESS_TOKEN"] == WANTED
    assert WANTED not in " ".join(cmd) and "FEC_API_KEY" not in " ".join(cmd)


def test_run_without_keys_drops_inherited_markers_and_keeps_todays_behaviour(monkeypatch):
    calls = []
    monkeypatch.setattr(lt_vault, "allowed_command", lambda argv, root: (True, ""))
    monkeypatch.setenv("LT_RUN_KEYS", "SMUGGLED_KEY")
    monkeypatch.setenv("LT_RUN_BASE", "PATH")
    monkeypatch.setenv("CLAUDE_CODE_MESSAGING_TOKEN", OTHER)
    lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], ROOT, which=lambda n: "/usr/bin/bws",
                     token_reader=lambda: WANTED, runner=_recorder(calls), windows=True)
    env = calls[0][1]
    assert "LT_RUN_KEYS" not in env and "LT_RUN_BASE" not in env
    assert env["CLAUDE_CODE_MESSAGING_TOKEN"] == OTHER      # unchanged without --keys


def test_run_refuses_a_key_already_in_the_environment_naming_it_only(monkeypatch, capsys):
    monkeypatch.setattr(lt_vault, "allowed_command", lambda argv, root: (True, ""))
    monkeypatch.setenv("FEC_API_KEY", OTHER)
    boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("bws or the token touched"))  # noqa
    rc = lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], ROOT, which=boom, token_reader=boom, runner=boom,
                          keys=["FEC_API_KEY"])
    err = _err(capsys)
    assert rc == lt_vault.EXIT_REFUSED and "FEC_API_KEY" in err["error"]["message"]
    assert OTHER not in json.dumps(err)


def test_check_mode_names_the_keys_and_touches_nothing(monkeypatch, capsys):
    monkeypatch.setattr(lt_vault, "allowed_command", lambda argv, root: (True, ""))
    monkeypatch.delenv("FEC_API_KEY", raising=False)
    boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("touched"))  # noqa
    assert lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], ROOT, which=boom, token_reader=boom, runner=boom,
                            check_only=True, keys=["FEC_API_KEY"]) == 0
    assert "keys FEC_API_KEY" in capsys.readouterr().out


@pytest.mark.parametrize("argv, keys, check", [
    (["run", "--keys", "fec_api_key", "--", "py", "-3.13", "tools/x.py"], ["FEC_API_KEY"], False),
    (["run", "--keys=A_KEY,B_KEY", "--check", "--", "py", "-3.13", "tools/x.py"], ["A_KEY", "B_KEY"], True),
    (["run", "--check", "--keys", "A_KEY", "--", "py", "-3.13", "tools/x.py"], ["A_KEY"], True),
    (["run", "--", "py", "-3.13", "tools/x.py"], None, False),
])
def test_main_parses_keys_and_check_in_either_order(monkeypatch, argv, keys, check):
    seen = {}

    def fake(rest, check_only=False, keys=None):
        seen.update(rest=rest, check=check_only, keys=keys)
        return 0

    monkeypatch.setattr(lt_vault, "cmd_run", fake)
    assert lt_vault.main(argv) == 0
    assert seen == {"rest": ["py", "-3.13", "tools/x.py"], "check": check, "keys": keys}


@pytest.mark.parametrize("argv", [
    ["run", "--keys", "--", "py", "-3.13", "tools/x.py"],
    ["run", "--keys", "A_KEY", "--keys", "B_KEY", "--", "py", "-3.13", "tools/x.py"],
    ["run", "--keys", "not a name", "--", "py", "-3.13", "tools/x.py"],
])
def test_main_refuses_a_bad_keys_flag_as_usage(monkeypatch, argv, capsys):
    monkeypatch.setattr(lt_vault, "cmd_run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ran")))
    assert lt_vault.main(argv) == lt_vault.EXIT_USAGE
    assert "not a name" not in capsys.readouterr().err


# ---------------------------------------------------------------- exec-scrubbed's half (after bws)

def _after_bws(keys, base, injected):
    env = {n: "base-" + n for n in base}
    env.update(injected)
    env.update(LT_RUN_KEYS=",".join(keys), LT_RUN_BASE=",".join(base), BWS_ACCESS_TOKEN="tok")
    return env


def test_narrow_env_keeps_the_base_and_the_named_keys_and_drops_the_vaults_others():
    env = _after_bws(["FEC_API_KEY"], ["PATH", "SYSTEMROOT", "BWS_ACCESS_TOKEN"],
                     {"FEC_API_KEY": WANTED, "CLOUDFLARE_API_TOKEN": OTHER, "NEO4J_URI": "bolt://x"})
    out, missing = lt_vault.narrow_env(env)
    assert missing == [] and out["FEC_API_KEY"] == WANTED and out["PATH"] == "base-PATH"
    assert "CLOUDFLARE_API_TOKEN" not in out and "NEO4J_URI" not in out
    assert "LT_RUN_KEYS" not in out and "LT_RUN_BASE" not in out


def test_narrow_env_names_a_key_the_vault_did_not_supply():
    env = _after_bws(["FEC_API_KEY", "ALEPH_API_KEY"], ["PATH"], {"FEC_API_KEY": WANTED, "ALEPH_API_KEY": ""})
    out, missing = lt_vault.narrow_env(env)
    assert missing == ["ALEPH_API_KEY"]


def test_narrow_env_without_keys_passes_everything_but_the_markers():
    env = {"PATH": "p", "FEC_API_KEY": WANTED, "LT_RUN_BASE": "PATH"}
    out, missing = lt_vault.narrow_env(env)
    assert out == {"PATH": "p", "FEC_API_KEY": WANTED} and missing == []


def test_exec_keyed_fails_closed_naming_the_missing_key_and_runs_nothing(monkeypatch, capsys):
    monkeypatch.setattr(lt_vault, "cmd_exec_scrubbed", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ran")))
    env = _after_bws(["FEC_API_KEY", "ALEPH_API_KEY"], ["PATH"], {"FEC_API_KEY": WANTED})
    rc = lt_vault.cmd_exec_keyed(["py", "-3.13", "tools/x.py"], ROOT, environ=env)
    err = _err(capsys)
    assert rc == lt_vault.EXIT_PREREQ and err["error"]["kind"] == "missing-key"
    assert "ALEPH_API_KEY" in err["error"]["message"] and WANTED not in json.dumps(err)


def test_exec_keyed_hands_the_command_the_narrowed_environment(monkeypatch):
    seen = {}

    def fake(argv, root=None, interpreter=None, runner=None):
        seen["env"] = dict(os.environ)
        return 0

    monkeypatch.setattr(lt_vault, "cmd_exec_scrubbed", fake)
    environ = dict(os.environ)
    environ.update(FEC_API_KEY=WANTED, CLOUDFLARE_API_TOKEN=OTHER, LT_RUN_KEYS="FEC_API_KEY",
                   LT_RUN_BASE=",".join(sorted(k.upper() for k in os.environ)))
    assert lt_vault.cmd_exec_keyed(["py", "-3.13", "tools/x.py"], ROOT, environ=environ) == 0
    assert seen["env"]["FEC_API_KEY"] == WANTED and "CLOUDFLARE_API_TOKEN" not in seen["env"]


def test_end_to_end_a_committed_probe_sees_its_key_and_not_the_others(tmp_path, monkeypatch):
    """A real child under exec-scrubbed: exit 0 only if the named key arrived and the other did not."""
    if os.name != "nt" or not shutil.which("py"):
        pytest.skip("needs the Windows py launcher")
    r = tmp_path / "r"
    (r / "tools").mkdir(parents=True)
    (r / "tools" / "probe.py").write_text(
        "import os, sys\n"
        "sys.exit(0 if os.environ.get('LT_TEST_WANTED_KEY') and not os.environ.get('LT_TEST_OTHER_KEY') else 9)\n",
        encoding="utf-8")
    for args in (["init", "-q"], ["config", "user.email", "t@example.org"], ["config", "user.name", "t"],
                 ["add", "-f", "."], ["commit", "-q", "-m", "probe"]):
        subprocess.run(["git", "-C", str(r), *args], check=True, capture_output=True)
    environ = dict(os.environ)
    environ.update(LT_TEST_WANTED_KEY=WANTED, LT_TEST_OTHER_KEY=OTHER, LT_RUN_KEYS="LT_TEST_WANTED_KEY",
                   LT_RUN_BASE=",".join(sorted(k.upper() for k in os.environ)))
    environ.pop("BWS_ACCESS_TOKEN", None)
    assert lt_vault.cmd_exec_keyed(["py", "-3.13", "tools/probe.py"], r, environ=environ) == 0
    environ["LT_TEST_OTHER_KEY"] = OTHER
    environ["LT_RUN_KEYS"] = "LT_TEST_WANTED_KEY,LT_TEST_OTHER_KEY"     # asked for both: the probe sees both
    assert lt_vault.cmd_exec_keyed(["py", "-3.13", "tools/probe.py"], r, environ=environ) == 9
