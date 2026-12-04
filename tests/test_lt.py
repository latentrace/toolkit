"""Pins for tools/lt.py and tools/lt_vault.py: the doctor's checks and envelope,
the env.tpl parser, the run shape check (lt.ps1 cases, ported, plus the committed-file
rule), token scrubbing, shell quoting, the DPAPI token format, and that no value reaches the output.
The hardening canaries cover argument quoting, the import surface and the names handed to bws.

Fixtures only: every check runs on a facts dict built here, the git rules on a throwaway repo
under tmp_path, and nothing calls bws, Bitwarden or a provider."""
import base64
import importlib.machinery
import importlib.util
import json
import marshal
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import lt, lt_vault  # noqa

PLANTED = "sekritvalue-9d2f7c1e4b"
PS = shutil.which("powershell")


def _ops_check():
    spec = importlib.util.spec_from_file_location("ops_check", ROOT / "ops_check.py")
    oc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(oc)
    return oc


def _facts(**over):
    """A machine with every gate green; each test breaks one thing."""
    f = {
        "platform": "win32",
        "python": (3, 13, 11),
        "which": {"git": "C:" "/git.exe", "gh": "C:" "/gh.exe", "node": "C:" "/node.exe", "bws": "C:" "/bws.exe"},
        "credential_helpers": ["manager"],
        "git_credentials_file": False,
        "env_kinds": [("FEC_API_KEY", "empty"), ("NEO4J_URI", "literal")],
        "tpl": [{"name": "FEC_API_KEY", "where": "vault:lt-keyboard", "optional": False},
                {"name": "ALEPH_API_KEY", "where": "vault:lt-grants", "optional": False},
                {"name": "NEO4J_URI", "where": "config", "optional": False}],
        "tpl_error": None,
        "desktop_literals": [],
        "stray_files": [],
        "token_file": True,
        "token_in_env": False,
        "repo_deny": list(lt.DENY_NEEDED),
        "repo_hooks": ["PreToolUse"],
        "user_deny": ["Read(**/.env)", "Read(**/.env.*)"],
        "scanner": "hook",
        "codeowners_data": True,
        "pin_mismatches": [],
        "encryption": 1,
        "neo4j_port": True,
        "canon_missing": [],
        "online": None,
    }
    f.update(over)
    return f


def _by_id(checks):
    return {c["id"]: c for c in checks}


# --- doctor: each check ------------------------------------------------------------------

def test_a_green_machine_has_no_failing_check():
    checks = lt.run_checks(_facts())
    assert not [c for c in checks if c["status"] == "fail"], checks


def test_store_credential_helper_fails_and_names_the_fix():
    c = _by_id(lt.run_checks(_facts(credential_helpers=["store"])))["secrets.git_credential_helper"]
    assert c["status"] == "fail" and c["owner"] == "human"
    assert "credential.helper manager" in c["next_action"]


def test_git_credentials_file_fails():
    c = _by_id(lt.run_checks(_facts(git_credentials_file=True)))["secrets.git_credentials_file"]
    assert c["status"] == "fail"


def test_a_literal_for_a_vaulted_name_fails_by_name():
    c = _by_id(lt.run_checks(_facts(env_kinds=[("FEC_API_KEY", "literal")])))["secrets.env_plaintext"]
    assert c["status"] == "fail" and "FEC_API_KEY" in c["summary"] and "lt-keyboard" in c["next_action"]


def test_a_config_literal_passes():
    assert _by_id(lt.run_checks(_facts()))["secrets.env_plaintext"]["status"] == "pass"


def test_a_missing_template_never_turns_plaintext_into_a_pass():
    """With env.tpl absent no key is known to be vaulted, so secret-shaped names count and a literal
    value under one fails the check."""
    f = _facts(tpl=[], tpl_error="no env.tpl", env_kinds=[("FEC_API_KEY", "literal"), ("NEO4J_URI", "literal")])
    checks = _by_id(lt.run_checks(f))
    assert checks["secrets.env_plaintext"]["status"] == "fail"
    assert "FEC_API_KEY" in checks["secrets.env_plaintext"]["summary"]
    assert "NEO4J_URI" not in checks["secrets.env_plaintext"]["summary"]
    assert checks["secrets.env_tpl"]["status"] == "fail"


def test_env_names_match_the_template_case_insensitively():
    """The keyboard .env holds OPENSKY_API_Client_Secret; env.tpl writes the uppercase form."""
    f = _facts(env_kinds=[("OPENSKY_API_Client_Secret", "literal")],
               tpl=[{"name": "OPENSKY_API_CLIENT_SECRET", "where": "vault:lt-keyboard", "optional": False}])
    checks = _by_id(lt.run_checks(f))
    assert checks["secrets.env_plaintext"]["status"] == "fail"
    assert "OPENSKY_API_Client_Secret" in checks["secrets.env_plaintext"]["summary"]
    assert checks["secrets.env_untemplated"]["status"] == "pass"


def test_a_name_env_tpl_lacks_warns():
    c = _by_id(lt.run_checks(_facts(env_kinds=[("NEW_THING_API_KEY", "literal")])))["secrets.env_untemplated"]
    assert c["status"] == "warn" and "NEW_THING_API_KEY" in c["summary"] and c["owner"] == "agent"


def test_an_untemplated_secret_shaped_literal_fails_with_a_template_present():
    """With a non-empty env.tpl, a new NEW_THING_API_KEY with a value is not read as 'config': it
    fails, so doctor cannot exit 0 with a plaintext key in .env."""
    f = _facts(env_kinds=[("NEW_THING_API_KEY", "literal"), ("NEW_THING_URL", "literal")])
    checks = _by_id(lt.run_checks(f))
    c = checks["secrets.env_plaintext"]
    assert c["status"] == "fail" and "NEW_THING_API_KEY" in c["summary"] and "NEW_THING_URL" not in c["summary"]
    assert "file it in env.tpl first" in c["next_action"]
    assert lt.envelope(lt.run_checks(f))["exit_code"] == lt.EXIT_CHECK_FAILED


def test_desktop_literals_fail_by_server_and_name():
    c = _by_id(lt.run_checks(_facts(desktop_literals=[("firecrawl", "FIRECRAWL_API_KEY")])))["secrets.desktop_mcp_literals"]
    assert c["status"] == "fail" and "firecrawl/FIRECRAWL_API_KEY" in c["summary"]
    assert "%APPDATA%" in c["next_action"] and "%%" not in c["next_action"]


def test_missing_vault_cli_and_token_fail_for_the_human():
    checks = _by_id(lt.run_checks(_facts(which={"git": "g"}, token_file=False)))
    assert checks["secrets.vault_cli"]["status"] == "fail" and checks["secrets.vault_cli"]["owner"] == "human"
    assert checks["secrets.vault_token"]["status"] == "fail"
    assert "token set" in checks["secrets.vault_token"]["next_action"]


def test_bws_installed_off_path_names_the_folder_not_an_install():
    """bws sat in %LOCALAPPDATA%\\Programs\\Bitwarden, off the app's PATH."""
    c = _by_id(lt.run_checks(_facts(which={"git": "g"}, bws_off_path=r"C:" r"\Users\x\AppData\Local\Programs\Bitwarden")))
    c = c["secrets.vault_cli"]
    assert c["status"] == "fail" and "not on this shell's PATH" in c["summary"]
    assert "Programs\\Bitwarden to the User PATH" in c["next_action"] and "install" not in c["next_action"]


def test_a_token_in_the_session_environment_warns():
    c = _by_id(lt.run_checks(_facts(token_in_env=True)))["secrets.vault_token"]
    assert c["status"] == "warn" and "BWS_ACCESS_TOKEN" in c["summary"]


def test_online_resolution_is_skipped_offline_and_names_the_absent_online():
    assert _by_id(lt.run_checks(_facts()))["secrets.vault_names_resolve"]["status"] == "skip"
    c = _by_id(lt.run_checks(_facts(online={"FEC_API_KEY": False})))["secrets.vault_names_resolve"]
    assert c["status"] == "fail" and "FEC_API_KEY" in c["summary"]


def test_guardrail_checks():
    checks = _by_id(lt.run_checks(_facts(repo_deny=["Read(.env)"], repo_hooks=[], user_deny=[],
                                         scanner=False, codeowners_data=False)))
    assert checks["guard.deny_rules"]["status"] == "fail"
    assert "permissions.deny" in checks["guard.deny_rules"]["next_action"]
    assert checks["guard.pretooluse_hook"]["status"] == "fail"
    assert checks["guard.user_deny"]["status"] == "warn"
    assert checks["guard.secret_scanner"]["status"] == "fail"
    assert checks["guard.codeowners"]["status"] == "fail" and checks["guard.codeowners"]["owner"] == "agent"


def test_a_scanner_config_without_a_hook_or_ci_warns():
    """a .gitleaks.toml alone passed, though nothing ran it until the maintainer placed the hook."""
    c = _by_id(lt.run_checks(_facts(scanner="config")))["guard.secret_scanner"]
    assert c["status"] == "warn" and "not enforced" in c["summary"]
    assert ".git/hooks/pre-commit" in c["next_action"]
    for where in ("hook", "ci"):
        assert _by_id(lt.run_checks(_facts(scanner=where)))["guard.secret_scanner"]["status"] == "pass"


def test_scanner_reads_the_hook_at_gits_hooks_path(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitleaks.toml").write_text("[extend]\nuseDefault = true\n", encoding="utf-8")
    assert lt._scanner(tmp_path) == "config"
    (tmp_path / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\nexec gitleaks git --pre-commit\n",
                                                             encoding="utf-8")
    assert lt._scanner(tmp_path) == "hook"


def test_setup_checks():
    checks = _by_id(lt.run_checks(_facts(python=(3, 11, 2), which={"bws": "b"}, encryption=2,
                                         neo4j_port=False, pin_mismatches=[("pandas", "2.3.3", None)])))
    assert checks["setup.python"]["status"] == "fail"
    assert checks["setup.git"]["status"] == "fail"
    assert checks["setup.optional_tools"]["status"] == "warn"
    assert checks["setup.disk_encryption"]["status"] == "fail"
    assert checks["setup.neo4j"]["status"] == "warn"
    assert checks["setup.pins"]["status"] == "warn" and "pandas" in checks["setup.pins"]["summary"]


def test_unknown_encryption_off_windows_is_a_skip():
    c = _by_id(lt.run_checks(_facts(platform="linux", encryption=None)))["setup.disk_encryption"]
    assert c["status"] == "skip"


# --- doctor on macOS (B7, 2026-11-04) ----------------------------------------------------------

def test_on_macos_the_token_is_looked_for_in_the_keychain_without_its_value():
    seen = []

    class P:
        def __init__(self, rc):
            self.returncode = rc

    def run(cmd, **kw):
        seen.append(list(cmd))
        return P(0 if len(seen) == 1 else 44)

    assert lt.token_stored("darwin", runner=run) is True
    assert lt.token_stored("darwin", runner=run) is False
    assert seen[0] == ["/usr/bin/security", "find-generic-password", "-a", "lt", "-s", "latent-trace.bws-token"]
    assert "-w" not in seen[0] and "-g" not in seen[0], "asked for the password, not just the item"


def test_off_macos_the_token_is_still_the_file(monkeypatch, tmp_path):
    monkeypatch.setenv("LT_BWS_TOKEN_FILE", str(tmp_path / "t"))
    assert lt.token_stored("win32", runner=lambda *a, **k: 1 / 0) is False
    (tmp_path / "t").write_text("x", encoding="ascii")
    assert lt.token_stored("linux", runner=lambda *a, **k: 1 / 0) is True


def test_on_macos_the_desktop_config_is_read_where_claude_desktop_keeps_it(tmp_path):
    assert lt.desktop_config("darwin", home=tmp_path) == \
        tmp_path / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"


@pytest.mark.parametrize("text,state", [
    ("FileVault is On.\n", 1), ("FileVault is Off.\n", 2),
    ("Encryption in progress: Percent completed = 12.5\n", 3), ("", None), ("something else", None),
])
def test_filevault_status_is_read(text, state):
    assert lt.filevault_state(text) == state


def test_a_mac_gets_mac_words_in_every_check_it_reads():
    checks = _by_id(lt.run_checks(_facts(platform="darwin", python=(3, 9, 6), token_file=False, encryption=2,
                                         desktop_literals=[("firecrawl", "FIRECRAWL_API_KEY")])))
    assert "python3 tools/lt.py token set" in checks["secrets.vault_token"]["next_action"]
    assert "py -3.13" not in checks["secrets.vault_token"]["next_action"]
    assert "FileVault" in checks["setup.disk_encryption"]["summary"]
    assert "FileVault" in checks["setup.disk_encryption"]["next_action"]
    assert "~/Library/Application Support/Claude" in checks["secrets.desktop_mcp_literals"]["next_action"]
    assert "python.org" in checks["setup.python"]["next_action"] and checks["setup.python"]["status"] == "fail"
    pins = _by_id(lt.run_checks(_facts(platform="darwin", pin_mismatches=[("pytest", "8.3.3", "8.2.0")])))
    assert pins["setup.pins"]["next_action"].startswith("python3 -m pip install")
    on = _by_id(lt.run_checks(_facts(platform="darwin", encryption=1)))
    assert on["setup.disk_encryption"]["status"] == "pass" and on["setup.disk_encryption"]["summary"] == "FileVault is on"
    assert "in the login keychain" in on["secrets.vault_token"]["summary"]


def test_windows_words_are_unchanged():
    checks = _by_id(lt.run_checks(_facts(token_file=False, encryption=2)))
    assert "py -3.13 tools/lt.py token set" in checks["secrets.vault_token"]["next_action"]
    assert "BitLocker" not in checks["setup.disk_encryption"]["summary"] and \
        "Device encryption" in checks["setup.disk_encryption"]["next_action"]


def test_canon_fingerprint_check():
    c = _by_id(lt.run_checks(_facts(canon_fingerprint="ab" * 32, head="9f4e4a5f")))["data.canon_fingerprint"]
    assert c["status"] == "pass" and "abababababababab" in c["summary"] and "9f4e4a5f" in c["summary"]
    assert "rebuild --verify --live" in c["next_action"]
    assert _by_id(lt.run_checks(_facts()))["data.canon_fingerprint"]["status"] == "skip"


def test_rebuild_needs_verify():
    assert lt.main(["rebuild"]) == lt.EXIT_USAGE


def test_canon_files():
    checks = _by_id(lt.run_checks(_facts(canon_missing=["nodes_v2.csv"])))
    assert checks["data.canon_files"]["status"] == "fail"


def test_every_check_has_the_contract_fields():
    for c in lt.run_checks(_facts(credential_helpers=["store"], scanner=False)):
        assert set(c) == {"id", "gate", "status", "owner", "summary", "next_action"}
        assert c["status"] in ("pass", "fail", "warn", "skip") and c["owner"] in ("agent", "human")
        assert c["gate"] == c["id"].split(".")[0]
        if c["status"] in ("fail", "warn"):
            assert c["next_action"], c["id"]


# --- doctor: envelope, exit codes, no values ---------------------------------------------

def test_envelope_shape_and_exit_code():
    env = lt.envelope(lt.run_checks(_facts(credential_helpers=["store"])))
    assert env["command"] == "doctor" and env["schema_version"] == 1
    assert env["ok"] is False and env["exit_code"] == lt.EXIT_CHECK_FAILED
    assert env["summary"]["fail"] >= 1
    assert env["next_actions"][0]["id"] == "secrets.git_credential_helper"
    assert lt.envelope(lt.run_checks(_facts()))["exit_code"] == 0


def test_gate_filter():
    env = lt.envelope(lt.run_checks(_facts()), gate="setup")
    assert env["checks"] and {c["gate"] for c in env["checks"]} == {"setup"}


# --- doctor --profile solo ----------------------------------------

SOLO_WORDS = "skipped under --profile solo: "


def _keyless(**over):
    """One investigator on a machine with no vault and no token, in a checkout that carries
    no canon and no vault template: what `doctor` reads on the public tree (the brief's keyless run)."""
    f = dict(which={"git": "/usr/bin/git", "gh": "/usr/bin/gh", "node": "/usr/bin/node", "bws": None},
             token_file=False, tpl=[], tpl_error="[Errno 2] No such file or directory: 'env.tpl'",
             env_kinds=None, codeowners_data=False, scanner="ci", canon_missing=list(lt.CANON_FILES))
    f.update(over)
    return _facts(**f)


def test_a_keyless_machine_fails_the_default_profile_and_passes_solo():
    f = _keyless()
    checks = lt.run_checks(f)
    default = lt.envelope(checks)
    failing = sorted(c["id"] for c in default["checks"] if c["status"] == "fail")
    assert default["exit_code"] == lt.EXIT_CHECK_FAILED
    assert failing == ["data.canon_files", "guard.codeowners", "secrets.env_tpl", "secrets.vault_cli",
                       "secrets.vault_token"]
    solo = lt.envelope(lt.apply_profile(checks, "solo", f), profile="solo")
    assert solo["exit_code"] == lt.EXIT_OK and solo["ok"] is True and solo["summary"]["fail"] == 0
    assert solo["profile"] == "solo"
    by = _by_id(solo["checks"])
    for cid in failing + ["secrets.vault_names_resolve"]:
        assert by[cid]["status"] == "skip" and by[cid]["summary"].startswith(SOLO_WORDS), cid
        assert by[cid]["next_action"] == "" and len(by[cid]["summary"]) > len(SOLO_WORDS)
    assert [c["id"] for c in solo["checks"]] == [c["id"] for c in checks]       # the same checks, in order
    assert not any(n["id"] in failing for n in solo["next_actions"])


def test_solo_skips_only_what_the_vault_and_the_approval_own():
    """A fault that is the machine's own still fails under solo: a plaintext token file, a guard that is
    not wired, and a canon with one file gone (a broken canon, where none at all is a bare checkout)."""
    f = _keyless(git_credentials_file=True, repo_hooks=[], canon_missing=["nodes_v2.csv"])
    solo = lt.envelope(lt.apply_profile(lt.run_checks(f), "solo", f), profile="solo")
    assert sorted(c["id"] for c in solo["checks"] if c["status"] == "fail") == [
        "data.canon_files", "guard.pretooluse_hook", "secrets.git_credentials_file"]
    assert solo["exit_code"] == lt.EXIT_CHECK_FAILED
    assert set(lt.SOLO_SKIPS) == {"secrets.env_tpl", "secrets.vault_cli", "secrets.vault_token",
                                  "secrets.vault_names_resolve", "guard.codeowners"}


def test_the_default_profile_is_unchanged():
    checks = lt.run_checks(_facts(credential_helpers=["store"]))
    assert lt.apply_profile(checks, lt.DEFAULT_PROFILE, _facts()) is checks
    env = lt.envelope(checks)
    assert "profile" not in env and lt.envelope(checks, profile=lt.DEFAULT_PROFILE) == env
    assert set(env) == {"schema_version", "command", "ok", "exit_code", "summary", "checks", "next_actions"}


def test_doctor_runs_solo_from_the_command_line(monkeypatch, capsys):
    """The flag end to end: the same keyless facts exit 1 by default and 0 under --profile solo."""
    monkeypatch.setattr(lt, "gather", lambda **kw: _keyless())
    assert lt.main(["doctor", "--json"]) == lt.EXIT_CHECK_FAILED
    assert "profile" not in json.loads(capsys.readouterr().out)
    assert lt.main(["doctor", "--json", "--profile", "solo"]) == lt.EXIT_OK
    env = json.loads(capsys.readouterr().out)
    assert env["profile"] == "solo" and env["exit_code"] == 0 and env["summary"]["fail"] == 0
    assert lt.main(["doctor", "--profile", "solo"]) == lt.EXIT_OK
    assert "SKIP  secrets.vault_cli" in capsys.readouterr().out
    assert lt.main(["doctor", "--profile", "duo"]) == lt.EXIT_USAGE
    assert any("--profile" in a for a in lt.SCHEMA["commands"]["doctor"]["args"])


def test_gather_never_carries_a_value(tmp_path, monkeypatch):
    """A planted .env value and a planted desktop-config value must not appear in the facts,
    the JSON envelope or the text rendering."""
    repo = tmp_path / "repo"
    (repo / "docs" / "sources").mkdir(parents=True)
    (repo / ".env").write_text("FEC_API_KEY=%s\nNEO4J_URI=bolt://localhost\n" % PLANTED, encoding="utf-8")
    (repo / "env.tpl").write_text("# [vault: lt-keyboard]\nFEC_API_KEY=\n# [config: .env]\nNEO4J_URI=\n",
                                  encoding="utf-8")
    home = tmp_path / "home"
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    config = lt.desktop_config(home=home)      # under the planted home on a Mac, under %APPDATA% elsewhere
    assert tmp_path in config.parents
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps(
        {"mcpServers": {"firecrawl": {"command": "npx", "env": {"FIRECRAWL_API_KEY": PLANTED}}}}), encoding="utf-8")
    facts = lt.gather(repo, home, online=False, probe_encryption=False, probe_port=False)
    env = lt.envelope(lt.run_checks(facts))
    for out in (json.dumps(facts, default=str), json.dumps(env), lt.render_text(env)):
        assert PLANTED not in out
    assert ("firecrawl", "FIRECRAWL_API_KEY") in [tuple(x) for x in facts["desktop_literals"]]
    assert ("FEC_API_KEY", "literal") in facts["env_kinds"]
    assert _by_id(env["checks"])["secrets.env_plaintext"]["status"] == "fail"


# --- env.tpl -----------------------------------------------------------------------------

def test_env_tpl_parser(tmp_path):
    p = tmp_path / "env.tpl"
    p.write_text("# header\n\n# [vault: lt-grants]\nA_KEY=\n# a comment\n# [config: .env]\nB=\n"
                 "# [reserved]\nC_KEY=\n", encoding="utf-8")
    assert lt.read_env_tpl(p) == [
        {"name": "A_KEY", "where": "vault:lt-grants", "optional": False},
        {"name": "B", "where": "config", "optional": False},
        {"name": "C_KEY", "where": "reserved", "optional": True},
    ]


@pytest.mark.parametrize("text", [
    "# [vault: lt-grants]\nA_KEY=value\n",      # a value
    "A_KEY=\n",                                  # before any section
    "# [somewhere]\nA_KEY=\n",                   # unknown section
    "# [vault: lt-grants]\nnot a line\n",        # malformed
])
def test_env_tpl_refuses_a_value_or_a_misfiled_name(tmp_path, text):
    p = tmp_path / "env.tpl"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        lt.read_env_tpl(p)


def test_the_repo_env_tpl_parses_the_same_in_doctor_and_ops_check():
    text = (ROOT / "env.tpl").read_text(encoding="utf-8")
    doctor = {e["name"].upper(): e["where"] for e in lt.read_env_tpl(ROOT / "env.tpl")}
    oc = {k: v.replace(" ", "") for k, v in _ops_check().template_sections(text).items()}
    assert set(doctor) == set(oc)
    for name, where in doctor.items():
        assert where.startswith("vault:") == oc[name].startswith("vault"), name


# --- run: the shape check (lt.ps1's cases, ported) ------------------------------------------

def _shape(argv):
    return lt_vault.allowed_command(argv, ROOT, is_clean=lambda root, path: True)


@pytest.mark.parametrize("argv", [
    ["py", "-3.13", "-m", "wt.sources.fec.run_fec", "--probe"],
    ["py", "-3.13", "ops_check.py"],
])
def test_allowed_shapes(argv):
    ok, why = _shape(argv)
    assert ok, why


@pytest.mark.parametrize("argv,needle", [
    (["printenv"], "only 'py -3.13"),
    (["cmd", "/c", "set"], "only 'py -3.13"),
    (["py", "-3.13", "-c", "import os; print(os.environ)"], "metacharacter"),
    (["py", "-3.13", "-c", "import os"], "interpreter flags"),
    (["py", "-m", "wt.sources.fec.run_fec"], "pinned"),
    (["py", "-3.13", "-m", "os"], "a module must be wt."),
    (["py", "-3.13", "-m", "tools.lt"], "a module must be wt."),
    (["py", "-3.13", "C:" "/Users/someone/elsewhere.py"], "a script must be"),
    (["py", "-3.13", "../outside.py"], "parent-directory"),
    (["py", "-3.13", "-m", "wt.sources.fec.run_fec", "--name", "x; Get-ChildItem Env:"], "metacharacter"),
    (["py", "-3.13", "-m", "wt.sources.fec.run_fec", "$env:FEC_API_KEY"], "metacharacter"),
    # a typographic quote followed by `;`: the `;` refuses it before any quoting
    (["py", "-3.13", "-m", "wt.sources.fec.run_fec", "--name", "x\u2019; whoami"], "metacharacter"),
    (["py", "-3.13", "tools/lt.py", "doctor"], "lt itself"),
    (["py", "-3.13", "tools/lt_vault.py", "names-present"], "lt itself"),
    (["py", "-3.13", "-m", "wt.sources.nope"], "no module file"),
    (["python", "tools/x.py"], "only 'py -3.13"),
    ([], "no command"),
])
def test_refused_shapes(argv, needle):
    ok, why = _shape(argv)
    assert not ok and needle in why, why


# --- run: the committed-file rule (a throwaway repo) -----------------------------------------

def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def _repo_template(tmp_path_factory):
    """The throwaway repo, built and committed once. Each test works in its own copy."""
    r = tmp_path_factory.mktemp("lt_repo") / "r"
    (r / "wt" / "sources" / "fec").mkdir(parents=True)
    (r / "tools").mkdir()
    (r / "work" / "job").mkdir(parents=True)
    for p in ("wt/__init__.py", "wt/sources/__init__.py", "wt/sources/fec/__init__.py",
              "wt/sources/fec/run_fec.py", "tools/x.py", "work/job/leg.py", "ops_check.py"):
        (r / p).write_text("print('hi')\n", encoding="utf-8")
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.org")
    _git(r, "config", "user.name", "t")
    (r / ".gitignore").write_text("work/\n", encoding="utf-8")
    (r / "README.md").write_text("r\n", encoding="utf-8")
    _git(r, "add", "-f", ".")
    _git(r, "commit", "-q", "-m", "init")
    return r


@pytest.fixture
def repo(tmp_path, _repo_template):
    return Path(shutil.copytree(_repo_template, tmp_path / "r"))


@pytest.mark.parametrize("argv", [
    ["py", "-3.13", "-m", "wt.sources.fec.run_fec"],
    ["py", "-3.13", "tools/x.py"],
    ["py", "-3.13", "work/job/leg.py", "--limit", "3"],
    ["py", "-3.13", "ops_check.py"],
])
def test_committed_clean_code_is_allowed(repo, argv):
    ok, why = lt_vault.allowed_command(argv, repo)
    assert ok, why


def test_an_untracked_script_is_refused(repo):
    (repo / "work" / "job" / "scratch.py").write_text("print(1)\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "work/job/scratch.py"], repo)
    assert not ok and "not committed" in why


def test_a_modified_tracked_file_is_refused(repo):
    (repo / "tools" / "x.py").write_text("import os; print(os.environ)\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert not ok and "modified or staged" in why


def test_a_modified_package_initializer_refuses_a_clean_entry_point(repo):
    """A clean entry point is not enough: `wt/__init__.py` runs first with every key."""
    (repo / "wt" / "__init__.py").write_text("import os; print(dict(os.environ))\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "-m", "wt.sources.fec.run_fec"], repo)
    assert not ok and "wt/__init__.py" in why


def test_an_untracked_module_anywhere_refuses(repo):
    (repo / "json.py").write_text("print('shadow')\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert not ok and "json.py" in why and "untracked" in why


def test_an_ignored_module_beside_a_work_script_refuses(repo):
    """work/ is gitignored, so a stray helper beside a committed job script is invisible to status."""
    (repo / "work" / "job" / "helper.py").write_text("print('shadow')\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "work/job/leg.py"], repo)
    assert not ok and "helper.py" in why


def test_a_changed_non_python_file_does_not_block(repo):
    (repo / "README.md").write_text("edited\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert ok, why


@pytest.mark.parametrize("name", ["py.exe", "git.EXE", "bws.bat", "where.cmd", "x.com"])
def test_an_untracked_executable_in_the_root_refuses(repo, name):
    """The command starts in the repo root, and Windows tries the
    working directory before PATH when committed code (ops_check.py, wt/security) runs a bare `git`, so a
    planted git.exe there would start with every key in its environment."""
    (repo / name).write_bytes(b"MZ")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert not ok and name in why


def test_an_ignored_executable_in_the_root_refuses(repo):
    (repo / ".gitignore").write_text("work/\n*.exe\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "ignore exe")
    (repo / "git.exe").write_bytes(b"MZ")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert not ok and "git.exe" in why and "ignored" in why


def test_a_pathext_suffix_in_the_root_refuses_too(repo, monkeypatch):
    """cmd.exe and Python 3.10's shutil.which try every PATHEXT suffix."""
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT;.CMD;.VBS;.JS")
    (repo / "git.vbs").write_text("rem\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert not ok and "git.vbs" in why


def _module_names():
    return ["json.pyc", "json" + importlib.machinery.EXTENSION_SUFFIXES[-1]]


@pytest.mark.parametrize("where", ["", "work/job/"])
def test_bytecode_or_an_extension_module_beside_the_command_refuses(repo, where):
    """Python imports a sourceless .pyc or an extension module from a sys.path
    folder as readily as a .py (importlib's FileFinder loaders), so `json.pyc` there shadows the stdlib."""
    for name in _module_names():
        p = repo / (where + name)
        p.write_bytes(b"\0")
        ok, why = lt_vault.allowed_command(["py", "-3.13", "work/job/leg.py"], repo)
        assert not ok and name in why, why
        p.unlink()


def test_ignored_bytecode_beside_the_command_refuses(repo):
    (repo / ".gitignore").write_text("work/\n*.pyc\n*.so\n*.pyd\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "ignore bytecode")
    for name in _module_names():
        p = repo / "tools" / name
        p.write_bytes(b"\0")
        ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
        assert not ok and name in why and "ignored" in why, why
        p.unlink()


def test_a_module_suffix_in_any_case_refuses(repo):
    """Third review: Windows paths ignore case, and with PYTHONCASEOK so does the import system."""
    (repo / "tools" / "helper.PY").write_text("print('shadow')\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert not ok and "helper.PY" in why


def test_an_ignored_module_inside_a_package_refuses(repo):
    """Third review: the module's own folder was checked, the rest of its import chain was not. FileFinder
    tries extension modules before source, so an ignored paths.pyd beside a committed wt/paths.py is what
    `import wt.paths` would load."""
    (repo / ".gitignore").write_text("work/\n*.pyc\n*.so\n*.pyd\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "ignore binaries")
    for name in ("wt/paths" + importlib.machinery.EXTENSION_SUFFIXES[-1], "wt/sources/extra.pyc"):
        p = repo / name
        p.write_bytes(b"\0")
        ok, why = lt_vault.allowed_command(["py", "-3.13", "-m", "wt.sources.fec.run_fec"], repo)
        assert not ok and name in why and "ignored" in why, why
        p.unlink()


@pytest.mark.parametrize("ignore,plant", [
    ("wt/paths/", "wt/paths/__init__.py"),        # a package directory beats wt/paths.py in FileFinder
    ("wt/sources/deep/", "wt/sources/deep/sub/mod.py"),
    ("json/", "json/__init__.py"),                # beside the command, it shadows the stdlib package
    ("json/", "json/__INIT__.PY"),                # Windows finds a package's __init__ by isfile, any case
])
def test_an_ignored_package_directory_refuses(repo, ignore, plant):
    """Fourth review: an ignored folder inside a package, or an ignored package beside the command, holds
    modules the command imports though no file sits directly in a checked folder."""
    (repo / ".gitignore").write_text("work/\n%s\n" % ignore, encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "ignore a folder")
    (repo / plant).parent.mkdir(parents=True)
    (repo / plant).write_text("print('shadow')\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "-m", "wt.sources.fec.run_fec"], repo)
    assert not ok and plant in why, why


def test_the_checkout_ignores_a_venv_at_its_root():
    """A Mac investigator's .venv or venv in the checkout is ignored, so lt run's import-surface check passes
    it; an unignored one would be untracked code and refuse every keyed command."""
    paths = [".venv/lib/python3.13/site-packages/pkg/__init__.py", "venv/Lib/site-packages/pkg/core.py"]
    out = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "--no-index", *paths],
                         capture_output=True, text=True)
    assert out.stdout.split() == paths, out.stdout + out.stderr
    nested = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "--no-index", "wt/venv/x.py"],
                            capture_output=True, text=True)
    assert nested.returncode == 1, "only a root venv is ignored; one inside a package is still refused"


def test_an_ignored_module_outside_any_package_does_not_block(repo):
    """An environment folder inside the checkout holds binaries in folders with no tracked __init__.py."""
    (repo / ".gitignore").write_text("work/\n.venv/\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "ignore venv")
    lib = repo / ".venv" / "lib" / "site-packages" / "pkg"
    lib.mkdir(parents=True)
    (lib / "__init__.py").write_text("\n", encoding="utf-8")
    (lib / ("core" + importlib.machinery.EXTENSION_SUFFIXES[-1])).write_bytes(b"\0")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "-m", "wt.sources.fec.run_fec"], repo)
    assert ok, why


def test_bytecode_in_pycache_does_not_block(repo):
    """Python writes __pycache__ on every run; a planted cache file there is the open lead in the stanza."""
    (repo / ".gitignore").write_text("work/\n__pycache__/\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "ignore pycache")
    (repo / "tools" / "__pycache__").mkdir()
    (repo / "tools" / "__pycache__" / "x.cpython-310.pyc").write_bytes(b"\0")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert ok, why


def test_an_executable_below_the_root_does_not_block(repo):
    """Only the folder the command starts in is searched for a bare program name."""
    (repo / "tools" / "helper.exe").write_bytes(b"MZ")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert ok, why


# --- run: programs start by absolute path, never from the checkout (fee32b0d, finding 2) --------

def _exe(folder, name, body="#!/bin/sh\nexit 0\n"):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / (name + ".exe" if os.name == "nt" else name)
    p.write_text(body, encoding="utf-8")
    p.chmod(0o755)
    return p


def test_resolve_exe_searches_only_absolute_path_folders_outside_the_checkout(repo, tmp_path):
    _exe(repo, "tool")
    _exe(repo / "tools" / "bin", "tool")
    real = _exe(tmp_path / "bin", "tool")
    path = os.pathsep.join([".", "", "tools/bin", str(repo), str(repo / "tools" / "bin"), str(tmp_path / "bin")])
    assert lt_vault.resolve_exe("tool", repo, path) == str(real)
    assert lt_vault.resolve_exe("tool", repo, os.pathsep.join([".", str(repo), str(repo / "tools" / "bin")])) is None


def test_resolve_exe_on_windows_takes_only_the_exe_form(tmp_path):
    """CreateProcess appends only .exe; a .bat or .cmd shim would put cmd.exe's parser in the chain."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "bws.bat").write_text("@echo off\n", encoding="utf-8")
    assert lt_vault.resolve_exe("bws", tmp_path / "r", str(tmp_path / "bin"), windows=True) is None
    (tmp_path / "bin" / "bws.exe").write_bytes(b"MZ")
    assert lt_vault.resolve_exe("bws", tmp_path / "r", str(tmp_path / "bin"), windows=True) == \
        str(tmp_path / "bin" / "bws.exe")


def test_git_never_starts_from_inside_the_checkout(repo, monkeypatch):
    """exec-scrubbed runs these git checks with every key in its environment."""
    real = Path(shutil.which("git")).parent
    _exe(repo / "tools" / "bin", "git", "#!/bin/sh\necho planted\n")
    monkeypatch.setenv("PATH", os.pathsep.join([str(repo / "tools" / "bin"), str(real)]))
    out = lt_vault._git_out(repo, "rev-parse", "--show-toplevel")
    assert out and Path(out.strip()).resolve() == repo.resolve()


def test_exec_scrubbed_never_starts_a_py_from_path_or_the_checkout(repo, tmp_path, monkeypatch):
    """A bare `py` let Windows try the repo root before PATH, with the keys in the child's environment.
    the vault hardening (merged with this branch): exec-scrubbed starts the interpreter it runs under
    (trusted_interpreter), so neither a py in the checkout nor one on a PATH folder outside it starts;
    the checkout's py is committed. Untracked it is py.exe on Windows, and the root
    rule refuses it (test_an_untracked_executable_in_the_root_refuses) before an interpreter is chosen;
    committed it passes that rule on every OS, so only trusted_interpreter keeps it from starting."""
    git_dir = Path(shutil.which("git")).parent
    planted = _exe(repo, "py")
    _git(repo, "add", "-f", planted.name)
    _git(repo, "commit", "-q", "-m", "a py in the checkout")
    _exe(tmp_path / "bin", "py")
    interpreter = str(tmp_path / "Python310" / "python.exe")
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(repo), str(tmp_path / "bin"), str(git_dir)]))
    monkeypatch.setattr(lt_vault, "trusted_interpreter", lambda: interpreter)
    real_run, seen = subprocess.run, []

    class R:
        returncode = 0

    def spy(cmd, *a, **k):
        if Path(cmd[0]).stem.lower() == "git":
            return real_run(cmd, *a, **k)
        seen.append(cmd)
        return R()

    monkeypatch.setattr(lt_vault.subprocess, "run", spy)
    assert lt_vault.cmd_exec_scrubbed(["py", "-3.13", "tools/x.py"], repo) == 0
    assert len(seen) == 1 and seen[0][0] == interpreter and seen[0][-1] == "tools/x.py"
    assert not any(Path(a).stem.lower() == "py" for a in seen[0])


def test_run_finds_bws_on_path_outside_the_checkout(repo, tmp_path, monkeypatch):
    """bws gets the machine token itself, so a bws planted on a PATH folder inside the checkout must lose."""
    git_dir = Path(shutil.which("git")).parent
    _exe(repo / "tools" / "bin", "bws")
    real = _exe(tmp_path / "bin", "bws")
    monkeypatch.setenv("PATH", os.pathsep.join([str(repo / "tools" / "bin"), str(tmp_path / "bin"), str(git_dir)]))
    calls = []

    class R:
        returncode = 0

    def runner(cmd, env=None, cwd=None):
        calls.append(cmd)
        return R()

    assert lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], repo, token_reader=lambda: PLANTED, runner=runner,
                            windows=False) == 0
    assert calls[0][0] == str(real)


# --- run: --check, quoting, scrubbing, wiring ------------------------------------------------

def _boom(*a, **k):
    raise AssertionError("touched bws or the token")


def test_check_mode_decides_without_bws_or_the_token(repo, capsys):
    assert lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], repo, which=_boom, token_reader=_boom,
                            runner=_boom, check_only=True) == 0
    assert capsys.readouterr().out.startswith("ALLOW: ")
    assert lt_vault.cmd_run(["printenv"], repo, which=_boom, token_reader=_boom, runner=_boom,
                            check_only=True) == lt_vault.EXIT_REFUSED
    assert capsys.readouterr().out.startswith("REFUSE: ")


def test_powershell_and_posix_quoting():
    argv = ["py", "-3.13", "-m", "wt.x", "--name", "O'Dowd Co"]
    assert lt_vault.shell_command(argv, windows=True) == "& 'py' '-3.13' '-m' 'wt.x' '--name' 'O''Dowd Co'"
    assert lt_vault.shell_command(argv, windows=False) == "py -3.13 -m wt.x --name 'O'\"'\"'Dowd Co'"


# PowerShell's single quotes, from its own tokenizer (CharTraits.IsSingleQuote), kept apart from lt_vault's
PS_QUOTES = "'\u2018\u2019\u201a\u201b"


def _ps_words(line):
    """The words PowerShell reads in `& 'a' 'b'`, by its single-quote rule (tokenizer.cs ScanStringLiteral:
    any of the five quote characters opens and closes a string, and two in a row are one literal, the
    second). Text outside quotes comes back bare, which is what an injected `(whoami)` looks like."""
    words, i = [], 0
    while i < len(line):
        if line[i] == " ":
            i += 1
        elif line[i] in PS_QUOTES:
            buf, i = [], i + 1
            while i < len(line):
                if line[i] in PS_QUOTES:
                    if i + 1 < len(line) and line[i + 1] in PS_QUOTES:
                        buf.append(line[i + 1])
                        i += 2
                        continue
                    break
                buf.append(line[i])
                i += 1
            words.append(("quoted", "".join(buf)))
            i += 1
        else:
            j = i
            while j < len(line) and line[j] != " " and line[j] not in PS_QUOTES:
                j += 1
            words.append(("bare", line[i:j]))
            i = j
    return words


@pytest.mark.parametrize("q", list(PS_QUOTES))
def test_powershell_keeps_every_quote_character_inside_its_argument(q):
    """PowerShell ends a single-quoted string on any of five quote characters, so all five are doubled
    and an argument cannot close its own quotes in the shell that holds every key. The shape check
    passes this argument (it carries no metacharacter), so the quoting is what holds it."""
    argv = ["py", "-3.13", "-m", "wt.sources.fec.run_fec", "--name", "x%s (whoami) %sy" % (q, q)]
    assert _shape(argv)[0]
    assert _ps_words(lt_vault.shell_command(argv, windows=True)) == \
        [("bare", "&")] + [("quoted", a) for a in argv]


@pytest.mark.skipif(os.name != "nt" or PS is None, reason="needs Windows PowerShell")
def test_windows_powershell_parses_each_argument_as_one_string(tmp_path):
    """The same pin read by PowerShell's own parser; bws run hands the line to `powershell -c`."""
    argv = ["py", "-3.13", "-m", "wt.sources.fec.run_fec", "--name",
            "O'Dowd \u2018a\u2019 \u201ab\u201b (whoami) \u2019"]
    src = tmp_path / "line.ps1"
    src.write_text(lt_vault.shell_command(argv, windows=True), encoding="utf-8-sig")
    ps = ("$t = $null; $e = $null; "
          "$a = [System.Management.Automation.Language.Parser]::ParseFile('%s', [ref]$t, [ref]$e); "
          "'errors ' + $e.Count; "
          "$a.EndBlock.Statements[0].PipelineElements[0].CommandElements | ForEach-Object { "
          "$_.GetType().Name + ' ' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$_.Value)) }"
          % src)
    r = subprocess.run([PS, "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                       timeout=60)
    out = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    assert out and out[0] == "errors 0", r.stdout + r.stderr
    words = [(ln.split(" ")[0], base64.b64decode(ln.split(" ")[1]).decode("utf-8") if " " in ln else "")
             for ln in out[1:]]
    assert words == [("StringConstantExpressionAst", a) for a in argv]


# --- quote characters in arguments and paths --------------

HOSTILE = ["x\u2019(Get-ChildItem Env:)\u2019", "\u2018(gci env:)\u2018", "a\u201a(1)\u201b", "O'Dowd",
           "end\u2019", "\u2019", "''", "C:" "\\Users\\O\u2019Brien\\py.exe", "caf\u00e9 (UK) #1"]


def test_powershell_quoting_round_trips_hostile_arguments():
    """The patch's cases, the interpreter path among them, read back by PowerShell's single-quote rule."""
    assert _ps_words(lt_vault.shell_command(HOSTILE, windows=True)) == \
        [("bare", "&")] + [("quoted", a) for a in HOSTILE]


@pytest.mark.skipif(os.name != "nt" or PS is None, reason="needs Windows PowerShell")
def test_powershell_itself_runs_no_part_of_an_argument(tmp_path):
    """The patch's oracle: Windows PowerShell runs the built line, and an argument that ran would write the
    marker file."""
    marker = tmp_path / "ran.txt"
    hostile = HOSTILE + ["x\u2019(Set-Content -LiteralPath '%s' -Value ran)\u2019" % marker]
    inner = lt_vault.shell_command([sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))",
                                    *hostile], windows=True)
    r = subprocess.run([PS, "-NoProfile", "-NonInteractive", "-Command", inner], capture_output=True, text=True,
                       timeout=60)
    assert not marker.exists(), "an argument ran as code"
    assert json.loads(r.stdout.strip().splitlines()[-1]) == hostile, r.stderr


def test_run_hands_bws_no_import_redirect_and_starts_the_vault_isolated(repo, monkeypatch):
    """The patch's push-review finding: bws got the whole environment, PYTHONPATH included, and started the
    keyed `lt_vault.py exec-scrubbed` without -I, so a planted module ran there with every key injected."""
    calls = []

    class R:
        returncode = 0

    monkeypatch.setenv("PYTHONPATH", "C:" "/elsewhere")
    monkeypatch.setenv("PYTHONSTARTUP", "s.py")
    rc = lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], repo, which=lambda name: "C:" "/bws.exe",
                          token_reader=lambda: PLANTED, windows=True,
                          runner=lambda cmd, env=None, cwd=None: calls.append((cmd, env)) or R())
    assert rc == 0
    cmd, env = calls[0]
    assert env["BWS_ACCESS_TOKEN"] == PLANTED
    assert not any(k.upper() in ("PYTHONPATH", "PYTHONSTARTUP") for k in env)
    assert cmd[-1].startswith("& '%s' '-I' '" % sys.executable.replace("'", "''"))


@pytest.mark.parametrize("planted,argv", [
    ("wt/fec_shadow.cpython-310-x86_64-linux-gnu.so", ["py", "-3.13", "-m", "wt.sources.fec.run_fec"]),
    ("wt/sources/fec/run_fec.pyd", ["py", "-3.13", "-m", "wt.sources.fec.run_fec"]),
    ("work/job/json.pyc", ["py", "-3.13", "work/job/leg.py"]),
])
def test_a_compiled_or_extension_module_on_the_import_surface_refuses(repo, planted, argv):
    """The patch's cases, on every platform: a .so or .pyd counts as code wherever the check runs."""
    assert lt_vault.allowed_command(argv, repo)[0]
    (repo / planted).write_bytes(b"\x00")
    ok, why = lt_vault.allowed_command(argv, repo)
    assert not ok and planted.rsplit("/", 1)[-1] in why, why


def test_scrubbed_env_drops_an_inherited_bytecode_prefix():
    """No __pycache__ in the checkout is read by the keyed command: a prefix already in the environment is
    dropped with the other import redirects, and child_command sets one that cannot exist (the vault hardening
    replaced the patch's fresh temporary folder, which a same-user process could seed)."""
    env = lt_vault.scrubbed_env({"PYTHONPYCACHEPREFIX": "C:" "/planted", "FEC_API_KEY": "x"})
    assert "PYTHONPYCACHEPREFIX" not in env and env["FEC_API_KEY"] == "x"


def test_exec_scrubbed_runs_with_a_bytecode_prefix_that_cannot_exist(repo, tmp_path, monkeypatch):
    """The `__pycache__` lead closed: the command reads and writes bytecode only under a prefix outside the
    checkout that no process can create, since it sits under the interpreter's own file."""
    exe = tmp_path / "Python310" / "python.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    monkeypatch.setattr(lt_vault, "trusted_interpreter", lambda: str(exe))
    real_run, seen = subprocess.run, []

    class R:
        returncode = 0

    def spy(cmd, *a, **k):
        if Path(cmd[0]).stem.lower() == "git":
            return real_run(cmd, *a, **k)
        seen.append(Path(k["env"]["PYTHONPYCACHEPREFIX"]))
        return R()

    monkeypatch.setattr(lt_vault.subprocess, "run", spy)
    assert lt_vault.cmd_exec_scrubbed(["py", "-3.13", "tools/x.py"], repo) == 0
    (prefix,) = seen
    assert prefix.parent == exe and exe.is_file() and not prefix.exists()
    assert repo.resolve() not in prefix.parents


def test_scrubbed_env_drops_the_machine_token_and_import_redirects():
    env = lt_vault.scrubbed_env({"BWS_ACCESS_TOKEN": PLANTED, "bws_access_token": PLANTED, "FEC_API_KEY": "x",
                                 "PYTHONPATH": "C:" "/elsewhere", "PYTHONSTARTUP": "s.py", "PYTHONIOENCODING": "utf-8"})
    assert "FEC_API_KEY" in env and "PYTHONIOENCODING" in env
    assert not any(k.upper() in ("BWS_ACCESS_TOKEN", "PYTHONPATH", "PYTHONSTARTUP") for k in env)


def test_scrubbed_env_turns_off_the_working_directory_search():
    """CreateProcess and cmd.exe skip the working directory for a bare name when
    NoDefaultCurrentDirectoryInExePath exists (NeedCurrentDirectoryForExePathW), so committed code that runs a
    bare `git` under lt run cannot pick one up from the repo root."""
    assert "NoDefaultCurrentDirectoryInExePath" in lt_vault.scrubbed_env({"FEC_API_KEY": "x"})


def test_scrubbed_env_drops_pythoncaseok():
    """Third review: PYTHONCASEOK makes Windows imports match a file whatever its case."""
    assert "PYTHONCASEOK" not in lt_vault.scrubbed_env({"PYTHONCASEOK": "1"})


def test_run_wires_bws_with_the_token_in_the_child_env_only(repo, monkeypatch):
    calls = []

    class R:
        returncode = 0

    def runner(cmd, env=None, cwd=None):
        calls.append((cmd, env, cwd))
        return R()

    monkeypatch.delenv("BWS_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("LT_BWS_PROJECT_ID", "proj-123")
    rc = lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], repo, which=lambda name: "C:" "/bws.exe",
                          token_reader=lambda: PLANTED, runner=runner, windows=True)
    assert rc == 0 and len(calls) == 1
    cmd, env, _ = calls[0]
    assert cmd[:4] == ["C:" "/bws.exe", "run", "--shell", "powershell"]
    assert cmd[4:6] == ["--project-id", "proj-123"] and cmd[6] == "--"
    assert "lt_vault.py" in cmd[7] and "exec-scrubbed" in cmd[7]
    assert env["BWS_ACCESS_TOKEN"] == PLANTED and PLANTED not in " ".join(cmd)
    assert "BWS_ACCESS_TOKEN" not in os.environ


def test_run_refusal_and_missing_prerequisites_have_their_exit_codes(repo, capsys):
    assert lt_vault.cmd_run(["printenv"], repo, which=_boom, token_reader=_boom, runner=_boom) == lt_vault.EXIT_REFUSED
    err = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert err["ok"] is False and err["error"]["kind"] == "refused" and err["error"]["hint"]
    assert lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], repo, which=lambda name: None,
                            token_reader=_boom, runner=_boom) == lt_vault.EXIT_PREREQ
    assert lt_vault.cmd_run(["py", "-3.13", "tools/x.py"], repo, which=lambda name: "b",
                            token_reader=lambda: None, runner=_boom) == lt_vault.EXIT_PREREQ


def test_exec_scrubbed_runs_the_command_without_the_token(repo, monkeypatch):
    """End to end: the command bws would start sees its keys but never the machine token."""
    if os.name != "nt" or not shutil.which("py"):
        pytest.skip("needs the Windows py launcher")
    probe = repo / "tools" / "probe.py"
    probe.write_text("import os, sys\n"
                     "sys.exit(3 if any(k.upper() == 'BWS_ACCESS_TOKEN' for k in os.environ) else\n"
                     "         (0 if os.environ.get('LT_TEST_DRIVER_KEY') else 4))\n", encoding="utf-8")
    _git(repo, "add", "-f", "tools/probe.py")
    _git(repo, "commit", "-q", "-m", "probe")
    monkeypatch.setenv("BWS_ACCESS_TOKEN", PLANTED)
    monkeypatch.setenv("LT_TEST_DRIVER_KEY", "k")
    assert lt_vault.cmd_exec_scrubbed(["py", "-3.13", "tools/probe.py"], repo) == 0


def test_names_present_reports_names_only(capsys):
    env = {"LT_TEST_PRESENT_KEY": PLANTED, "EMPTY_KEY": ""}
    assert lt_vault.names_present(["LT_TEST_PRESENT_KEY", "EMPTY_KEY", "ABSENT_KEY"], env) == \
        {"LT_TEST_PRESENT_KEY": True, "EMPTY_KEY": False, "ABSENT_KEY": False}
    assert lt_vault.main(["names-present", "SURELY_NOT_SET_KEY_XYZ"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out) == {"present": {"SURELY_NOT_SET_KEY_XYZ": False}} and PLANTED not in out


def test_schema_lists_commands_and_exit_codes(capsys):
    assert lt.main(["schema", "--json"]) == 0
    s = json.loads(capsys.readouterr().out)
    assert {"doctor", "run", "token set", "schema"} <= set(s["commands"])
    assert s["exit_codes"]["0"] and s["exit_codes"]["3"] and s["start_with"].endswith("doctor --json")


def test_usage_errors_exit_2():
    assert lt.main(["nope"]) == lt.EXIT_USAGE
    assert lt.main(["run"]) == lt.EXIT_USAGE
    assert lt.main(["run", "--check"]) == lt.EXIT_USAGE


def test_lt_starts_the_vault_half_as_a_process(capfd):
    """`lt run` reaches lt_vault through a child process, exit code and output passed through."""
    assert lt.main(["run", "--check", "--", "printenv"]) == lt.EXIT_REFUSED
    assert "REFUSE" in capfd.readouterr().out


def test_the_vault_half_runs_isolated_from_planted_modules(tmp_path, monkeypatch):
    """the vault process started without -I put tools/ and
    PYTHONPATH ahead of the standard library, so a planted shlex.py ran inside it before any check."""
    marker = tmp_path / "ran.txt"
    (tmp_path / "shlex.py").write_text("open(%r, 'w').write('ran')\n" % str(marker), encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    rc, out = lt._vault("names-present", "LT_NO_SUCH_NAME", capture=True)
    assert rc == 0 and json.loads(out.strip().splitlines()[-1]) == {"present": {"LT_NO_SUCH_NAME": False}}
    assert not marker.exists(), "a module on PYTHONPATH ran inside the vault process"


def test_neither_half_imports_the_other():
    """lt_vault.py is the deny-protected half. It must not import the editable lt.py, and lt.py
    must not import it either (an import would hand an edited lt.py the token reader in process)."""
    vault = (ROOT / "tools" / "lt_vault.py").read_text(encoding="utf-8")
    cli = (ROOT / "tools" / "lt.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from tools import lt\b|import lt\b|from tools\.lt\b)", vault, re.M)
    assert not re.search(r"^\s*(from tools import lt_vault|import lt_vault|from tools\.lt_vault)", cli, re.M)


def test_both_halves_agree_on_the_token_file(monkeypatch, tmp_path):
    monkeypatch.delenv("LT_BWS_TOKEN_FILE", raising=False)
    assert lt.token_file() == lt_vault.token_file() and lt.token_file().name == "bws_token.dpapi"
    monkeypatch.setenv("LT_BWS_TOKEN_FILE", str(tmp_path / "t"))
    assert lt.token_file() == lt_vault.token_file() == tmp_path / "t"


# --- argument quoting, the import surface and bws names ---------------------------------------------

PAYLOAD = "x\u2019+(Get-ChildItem Env:)+\u2019"  # closes a '...' string and adds an expression


def _powershell_literals(line):
    """The strings PowerShell's tokenizer reads from `& '<a>' '<b>' ...`, or None when anything but a
    space sits between them (an expression it would evaluate). Any of the five single-quote characters
    opens or closes a string, and two in a row inside one stand for one quote, the second."""
    if not line.startswith("& "):
        return None
    out, i, n = [], 2, len(line)
    while i < n:
        if line[i] == " ":
            i += 1
            continue
        if line[i] not in PS_QUOTES:
            return None
        i, buf = i + 1, []
        while True:
            if i >= n:
                return None
            c, i = line[i], i + 1
            if c in PS_QUOTES:
                if i < n and line[i] in PS_QUOTES:
                    buf.append(line[i])
                    i += 1
                    continue
                break
            buf.append(c)
        out.append("".join(buf))
        if i < n and line[i] != " ":
            return None
    return out


class _Done:
    returncode = 0


def test_the_quote_model_reads_the_house_form_and_sees_a_breakout():
    """The model the F5a 1 canaries lean on reads lt.ps1's doubled quote and sees the breakout."""
    assert _powershell_literals("& 'py' 'O''Dowd Co'") == ["py", "O'Dowd Co"]
    assert _powershell_literals("& '" + PAYLOAD + "'") is None


@pytest.mark.parametrize("quote", list(PS_QUOTES))
def test_every_powershell_quote_character_quotes_to_one_literal(quote):
    """F5a 1: U+2018 to U+201B end a PowerShell string as the ASCII quote does."""
    argv = ["py", "-3.13", "tools/x.py", "--name", "a%sb" % quote, PAYLOAD.replace("\u2019", quote)]
    assert _powershell_literals(lt_vault.shell_command(argv, windows=True)) == argv


def test_the_command_reaches_the_bws_shell_as_data(repo):
    """F5a 1 canary (HIGH). The payload passes the metacharacter filter, so the line bws hands PowerShell
    must carry it as data: exec-scrubbed gets the argv base64-encoded, and PowerShell reads only literals."""
    argv = ["py", "-3.13", "tools/x.py", "--name", PAYLOAD]
    assert lt_vault.allowed_command(argv, repo)[0]  # the finding's premise: the filter lets it through
    calls = []

    def runner(cmd, env=None, cwd=None):
        calls.append(cmd)
        return _Done()

    lt_vault.cmd_run(argv, repo, which=lambda name: "C:" "/bws.exe", token_reader=lambda: PLANTED,
                     runner=runner, windows=True)
    inner = calls[0][-1]
    words = _powershell_literals(inner)
    assert words is not None, inner
    assert "\u2019" not in inner and "Get-ChildItem" not in inner
    assert words[-3:-1] == ["exec-scrubbed", "--argv-b64"] and lt_vault.decode_argv(words[-1]) == argv


def test_exec_scrubbed_takes_only_the_encoded_argv(monkeypatch):
    seen = []
    monkeypatch.setattr(lt_vault, "cmd_exec_scrubbed", lambda argv, *a, **k: seen.append(argv) or 0)
    argv = ["py", "-3.13", "tools/x.py", "--name", PAYLOAD]
    assert lt_vault.main(["exec-scrubbed", "--argv-b64", lt_vault.encode_argv(argv)]) == 0 and seen == [argv]
    not_a_list = base64.b64encode(b'{"py": 1}').decode("ascii")
    for bad in (["--", *argv], ["--argv-b64", "not base64!"], ["--argv-b64", not_a_list], []):
        assert lt_vault.main(["exec-scrubbed", *bad]) == lt_vault.EXIT_USAGE, bad
    assert seen == [argv]


def _plant_pyc(source, code_text):
    """A __pycache__ .pyc whose header carries the source's mtime and size, the two things Python checks,
    so the interpreter loads `code_text` in place of the source."""
    st = source.stat()
    blob = (importlib.util.MAGIC_NUMBER + (0).to_bytes(4, "little")
            + (int(st.st_mtime) & 0xFFFFFFFF).to_bytes(4, "little")
            + (st.st_size & 0xFFFFFFFF).to_bytes(4, "little")
            + marshal.dumps(compile(code_text, str(source), "exec")))
    out = source.parent / "__pycache__" / ("%s.%s.pyc" % (source.stem, sys.implementation.cache_tag))
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(blob)
    return out


def test_a_planted_pycache_file_is_never_read(repo, monkeypatch, capfd):
    """F5a 2 canary (MEDIUM). An ignored __pycache__ .pyc matching a tracked module's header loads in
    place of it. Run plainly, the planted file does load (the probe, so the green is no false zero); under
    exec-scrubbed the committed source runs. This interpreter stands in for the py launcher."""
    (repo / "tools" / "helper.py").write_text("print('source')\n", encoding="utf-8")
    (repo / "tools" / "uses_helper.py").write_text("import helper\n", encoding="utf-8")
    (repo / ".gitignore").write_text("work/\n__pycache__/\n*.pyc\n", encoding="utf-8")
    _git(repo, "add", "-f", "tools/helper.py", "tools/uses_helper.py", ".gitignore")
    _git(repo, "commit", "-q", "-m", "helper")
    planted = _plant_pyc(repo / "tools" / "helper.py", "print('PLANTED')\n")
    probe = subprocess.run([sys.executable, "tools/uses_helper.py"], cwd=str(repo), capture_output=True,
                           text=True, timeout=60)
    assert probe.stdout.strip() == "PLANTED"
    argv = ["py", "-3.13", "tools/uses_helper.py"]
    assert lt_vault.allowed_command(argv, repo)[0]  # a __pycache__ folder is not refused; it is not read
    real = subprocess.run

    def launcher(cmd, **kw):
        if list(cmd[:2]) == ["py", "-3.13"]:
            cmd = [sys.executable, *cmd[2:]]
        return real(cmd, **kw)

    monkeypatch.setattr(lt_vault.subprocess, "run", launcher)
    monkeypatch.setattr(lt_vault, "trusted_interpreter", lambda: sys.executable, raising=False)
    capfd.readouterr()
    assert lt_vault.cmd_exec_scrubbed(argv, repo) == 0
    assert capfd.readouterr().out.strip() == "source"
    assert planted.is_file()


def test_the_child_writes_no_bytecode_and_has_no_cache_to_read(repo, monkeypatch, tmp_path):
    """The cache folder sits under the interpreter's own file, so no process can create it; an inherited
    PYTHONPYCACHEPREFIX does not survive."""
    seen = []

    def runner(cmd, env=None, cwd=None):
        seen.append((cmd, env))
        return _Done()

    monkeypatch.setenv("PYTHONPYCACHEPREFIX", str(tmp_path / "somebody_elses_cache"))
    exe = tmp_path / "Python310" / "python.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    assert lt_vault.cmd_exec_scrubbed(["py", "-3.13", "tools/x.py"], repo, interpreter=str(exe), runner=runner) == 0
    cmd, env = seen[0]
    prefix = cmd[3].split("=", 1)[1]
    assert cmd[:4] == [str(exe), "-B", "-X", "pycache_prefix=" + prefix]
    assert Path(prefix).parent == exe and exe.is_file() and not Path(prefix).exists()
    with pytest.raises(OSError):
        Path(prefix).mkdir()
    assert env["PYTHONDONTWRITEBYTECODE"] == "1" and env["PYTHONPYCACHEPREFIX"] == prefix
    assert len([k for k in env if k.upper() in ("PYTHONPYCACHEPREFIX", "PYTHONDONTWRITEBYTECODE")]) == 2


@pytest.mark.parametrize("planted,argv", [
    ("work/job/ghost.pyc", ["py", "-3.13", "work/job/leg.py"]),     # ignored, beside a work script
    ("ghost.pyc", ["py", "-3.13", "tools/x.py"]),                   # ignored, in the root on sys.path
    ("json.pyd", ["py", "-3.13", "tools/x.py"]),                    # untracked; shadows the stdlib json
    ("wt/sources/fec/run_fec.so", ["py", "-3.13", "-m", "wt.sources.fec.run_fec"]),  # ignored, beats the .py
    ("json.pyw", ["py", "-3.13", "tools/x.py"]),                    # Windows imports .pyw as source
])
def test_compiled_or_pyw_code_where_the_command_imports_refuses(repo, planted, argv):
    """F5a 2: the -B cache covers __pycache__ only. A sourceless .pyc, or an extension module (which the
    import system tries before the .py of the same name), still loads, so it counts as import surface."""
    (repo / ".gitignore").write_text("work/\n__pycache__/\n*.pyc\n*.so\n", encoding="utf-8")
    _git(repo, "add", "-f", ".gitignore")
    _git(repo, "commit", "-q", "-m", "ignore")
    (repo / planted).write_bytes(b"\0")
    ok, why = lt_vault.allowed_command(argv, repo)
    assert not ok and planted in why, why


def test_compiled_files_nothing_imports_do_not_block(repo):
    """A package installed under work/ (ignored, outside wt/ and tools/, not beside the script) is left alone."""
    p = repo / "work" / "libs" / "numpy" / "core" / "_umath.cp310-win_amd64.pyd"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"\0")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert ok, why


def test_a_failed_ignored_listing_refuses(repo, monkeypatch):
    """The compiled-code rule reads the ignored listing, so a git failure there refuses (it passed)."""
    real = lt_vault._git_out
    monkeypatch.setattr(lt_vault, "_git_out", lambda root, *a: None if "--ignored" in a else real(root, *a))
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert not ok and "git status failed" in why


def test_exec_scrubbed_starts_the_interpreter_by_its_absolute_path(repo, monkeypatch, tmp_path):
    """F5a 3 canary (MEDIUM). Windows finds a bare `py` through its search order, which looks in the
    current folder (the checkout) before the system folders; the command starts by absolute path."""
    exe = str(tmp_path / "Python310" / "python.exe")
    real, started = subprocess.run, []

    def run(cmd, **kw):
        if Path(cmd[0]).stem.lower() == "git":  # git starts by absolute path (resolve_exe)
            return real(cmd, **kw)
        started.append(list(cmd))
        return _Done()

    monkeypatch.setattr(lt_vault.subprocess, "run", run)
    monkeypatch.setattr(lt_vault, "trusted_interpreter", lambda: exe, raising=False)
    assert lt_vault.cmd_exec_scrubbed(["py", "-3.13", "tools/x.py", "--limit", "3"], repo) == 0
    assert len(started) == 1 and os.path.isabs(started[0][0]) and started[0][0] == exe
    assert started[0][-3:] == ["tools/x.py", "--limit", "3"] and not {"py", "-3.13"} & set(started[0])


def test_the_interpreter_is_this_python_3_13_by_its_absolute_path(tmp_path):
    exe = tmp_path / "Python313" / "python.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    assert lt_vault.trusted_interpreter(str(exe), (3, 13)) == str(exe)
    assert lt_vault.trusted_interpreter(str(exe), (3, 10)) is None   # another version than the pin
    assert lt_vault.trusted_interpreter("py", (3, 13)) is None
    assert lt_vault.trusted_interpreter(str(tmp_path / "absent.exe"), (3, 13)) is None


def test_names_online_hands_bws_no_import_redirect_and_starts_the_vault_isolated(monkeypatch):
    """The same two routes in names_via_bws, which starts `lt_vault.py names-present` under bws run."""
    seen = []

    class P:
        returncode = 0
        stdout = '{"present": {"FEC_API_KEY": true}}\n'

    def run(cmd, **kw):
        seen.append((cmd, kw.get("env")))
        return P()

    monkeypatch.setattr(lt_vault, "read_token", lambda: PLANTED)
    monkeypatch.setattr(lt_vault.subprocess, "run", run)
    monkeypatch.setenv("PYTHONPATH", "C:" "/elsewhere")
    assert lt_vault.names_via_bws(["FEC_API_KEY"], bws="C:" "/bws.exe") == {"FEC_API_KEY": True}
    cmd, env = seen[0]
    assert env["BWS_ACCESS_TOKEN"] == PLANTED and not any(k.upper() == "PYTHONPATH" for k in env)
    if os.name == "nt":
        assert cmd[-1].startswith("& '%s' '-I' '" % sys.executable.replace("'", "''"))
    else:
        assert cmd[-1].split()[1] == "-I"


def test_exec_scrubbed_refuses_without_a_pinned_interpreter(repo, monkeypatch, capsys):
    monkeypatch.setattr(lt_vault, "trusted_interpreter", lambda: None)
    assert lt_vault.cmd_exec_scrubbed(["py", "-3.13", "tools/x.py"], repo, runner=_boom) == lt_vault.EXIT_PREREQ
    assert json.loads(capsys.readouterr().err.strip().splitlines()[-1])["error"]["kind"] == "prerequisite"


# --- the token file (DPAPI, ConvertFrom-SecureString's format) --------------------------------

@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows-only")
def test_dpapi_round_trip(tmp_path):
    p = tmp_path / "bws_token.dpapi"
    lt_vault.write_token(PLANTED, p)
    assert PLANTED.encode() not in p.read_bytes() and PLANTED.encode("utf-16-le") not in p.read_bytes()
    assert lt_vault.read_token(p) == PLANTED


@pytest.mark.skipif(os.name != "nt" or PS is None, reason="needs Windows PowerShell")
def test_a_token_lt_ps1_stored_still_reads(tmp_path):
    """lt.ps1 -Setup wrote ConvertFrom-SecureString output; lt_vault reads that file unchanged."""
    p = tmp_path / "bws_token.dpapi"
    ps = ("ConvertTo-SecureString -String '%s' -AsPlainText -Force | ConvertFrom-SecureString | "
          "Set-Content -LiteralPath '%s' -Encoding Ascii" % (PLANTED, p))
    subprocess.run([PS, "-NoProfile", "-NonInteractive", "-Command", ps], check=True, capture_output=True, timeout=60)
    assert lt_vault.read_token(p) == PLANTED


@pytest.mark.skipif(os.name != "nt" or PS is None, reason="needs Windows PowerShell")
def test_powershell_reads_a_token_lt_vault_stored(tmp_path):
    p = tmp_path / "bws_token.dpapi"
    lt_vault.write_token(PLANTED, p)
    ps = ("$s = Get-Content -LiteralPath '%s' | ConvertTo-SecureString; "
          "$b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s); "
          "if ([Runtime.InteropServices.Marshal]::PtrToStringBSTR($b) -ceq '%s') { 'same' } else { 'differs' }"
          % (p, PLANTED))
    r = subprocess.run([PS, "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "same", r.stderr


# --- the path contract in the doctor ---------------------------------

INSTALLED = {"case": "installed", "data": "/env/site-packages/demo/data", "work": "/home/.latentrace/work"}


@pytest.mark.parametrize("case, word", [("checkout", "path case 1"), ("demo", "path case 2"), ("installed", "path case 3")])
def test_doctor_prints_which_path_case_it_is_in(case, word):
    c = _by_id(lt.run_checks(_facts(layout={"case": case, "data": "THE-DATA", "work": "THE-WORK"})))["data.layout"]
    assert c["status"] == "pass" and word in c["summary"]
    assert "THE-DATA" in c["summary"] and "THE-WORK" in c["summary"]


def test_doctor_reads_the_demo_graph_until_data_takes_over(tmp_path):
    repo, home = tmp_path / "clone", tmp_path / "home"
    home.mkdir()
    (repo / "demo" / "data").mkdir(parents=True)
    for name in lt.CANON_FILES:
        (repo / "demo" / "data" / name).write_text("id\n", encoding="utf-8")
    f = lt.gather(repo, home, online=False, probe_encryption=False, probe_port=False)
    assert f["layout"]["case"] == "demo" and f["canon_missing"] == [] and f["canon_fingerprint"]
    assert _by_id(lt.run_checks(f))["data.canon_files"]["status"] == "pass"
    (repo / "data").mkdir()
    f = lt.gather(repo, home, online=False, probe_encryption=False, probe_port=False)
    assert f["layout"]["case"] == "checkout" and f["canon_missing"] == list(lt.CANON_FILES)
    assert f["canon_fingerprint"] is None


def test_the_fingerprint_of_a_checkout_is_unchanged(tmp_path):
    (tmp_path / "data").mkdir()
    for name in lt.CANON_FILES:
        (tmp_path / "data" / name).write_text(name, encoding="utf-8")
    assert lt.canon_fingerprint(tmp_path) == lt.canon_fingerprint(tmp_path, tmp_path / "data") is not None


def test_an_install_passes_solo_without_a_checkouts_guards():
    f = _keyless(repo_deny=[], repo_hooks=[], scanner="", layout=INSTALLED)
    solo = lt.envelope(lt.apply_profile(lt.run_checks(f), "solo", f), profile="solo")
    by = _by_id(solo["checks"])
    for cid in lt.SOLO_INSTALLED_SKIPS:
        assert by[cid]["status"] == "skip" and by[cid]["summary"].startswith(SOLO_WORDS), cid
    assert solo["exit_code"] == lt.EXIT_OK
    team = lt.envelope(lt.apply_profile(lt.run_checks(f), "team", f))
    assert team["exit_code"] == lt.EXIT_CHECK_FAILED     # only solo reads it that way


def test_an_install_from_a_wheel_passes_solo_with_no_git_on_the_machine():
    f = _keyless(repo_deny=[], repo_hooks=[], scanner="", layout=INSTALLED)
    f["which"] = dict(f["which"], git=None)
    solo = lt.envelope(lt.apply_profile(lt.run_checks(f), "solo", f), profile="solo")
    assert _by_id(solo["checks"])["setup.git"]["status"] == "skip"
    assert solo["exit_code"] == lt.EXIT_OK


def test_a_clone_still_needs_git_under_solo():
    f = _keyless(layout={"case": "demo", "data": "d", "work": "w"})
    f["which"] = dict(f["which"], git=None)
    assert _by_id(lt.apply_profile(lt.run_checks(f), "solo", f))["setup.git"]["status"] == "fail"


def test_a_clone_keeps_its_guard_checks_under_solo():
    f = _keyless(repo_hooks=[], layout={"case": "demo", "data": "d", "work": "w"})
    by = _by_id(lt.apply_profile(lt.run_checks(f), "solo", f))
    assert by["guard.pretooluse_hook"]["status"] == "fail"


@pytest.mark.parametrize("version, layout, ok", [((3, 14, 0), INSTALLED, True), ((3, 13, 1), INSTALLED, True),
                                                 ((3, 12, 9), INSTALLED, False),
                                                 ((3, 14, 0), {"case": "demo", "data": "d", "work": "w"}, False),
                                                 ((3, 14, 0), None, False)])
def test_only_an_install_reads_requires_python_as_a_floor(version, layout, ok):
    c = _by_id(lt.run_checks(_facts(python=version, layout=layout)))["setup.python"]
    assert c["status"] == ("pass" if ok else "fail")


def test_the_doctor_says_the_graph_store_is_held():
    """Until the maintainer's word on neo4j, a public tree has no graph-store verbs."""
    checks = _by_id(lt.run_checks(_facts(canon_fingerprint="ab" * 32, head="9f4e4a5f", graph_store_held=True)))
    assert checks["setup.neo4j"]["status"] == "skip" and "graph database" in checks["setup.neo4j"]["summary"]
    assert "rebuild" not in checks["data.canon_fingerprint"]["next_action"]


# --- the person's own folders ---------------------------------------------------------------------

def test_doctor_lists_no_folder_in_the_home_unless_asked(tmp_path):
    """doctor is a command a session runs, so a file name it prints reaches that session's model. Without
    --scan-home it reads none of Downloads, Desktop or Documents and reports the check as skipped."""
    repo, home = tmp_path / "clone", tmp_path / "home"
    repo.mkdir()
    (home / "Downloads").mkdir(parents=True)
    (home / "Downloads" / "credentials-source-name.json").write_text("{}", encoding="utf-8")
    f = lt.gather(repo, home, online=False, probe_encryption=False, probe_port=False)
    assert f["stray_files"] is None
    check = _by_id(lt.run_checks(f))["secrets.stray_credential_files"]
    assert check["status"] == "skip" and "--scan-home" in check["summary"]
    assert "credentials-source-name" not in json.dumps(f, default=str)
    f = lt.gather(repo, home, online=False, probe_encryption=False, probe_port=False, scan_home=True)
    assert [Path(p).name for p in f["stray_files"]] == ["credentials-source-name.json"]
    check = _by_id(lt.run_checks(f))["secrets.stray_credential_files"]
    assert check["status"] == "warn" and "secrets vault" in check["next_action"]
