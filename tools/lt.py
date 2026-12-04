#!/usr/bin/env python3
"""lt: Latent Trace's command line for setting a machine up and running keyed jobs.

    py -3.13 tools/lt.py doctor [--json] [--gate GATE] [--online] [--scan-home] [--root DIR] [--profile solo]
    py -3.13 tools/lt.py run [--check] -- py -3.13 -m wt.sources.fec.run_fec --probe
    py -3.13 tools/lt.py token set [--stdin]          (a person, at a terminal, once)
    py -3.13 tools/lt.py schema --json
    py -3.13 tools/lt.py mcp catalogue                (the read-only catalogue server, over stdio)
    py -3.13 tools/lt.py gate                         (one console: wt.cli's read-only verbs forward whole)

Start with `doctor`. It runs every onboarding gate a machine can check (the plan's gates, the onboarding document) and reports each with its gate, status, owner (agent or human) and the exact next action.
Do the agent-owned next actions, hand the human-owned ones to the person, run it again. It
reads names and value kinds only, never a value, and calls nothing on the network unless `--online` is
passed (then `bws` asks Bitwarden which vaulted names resolve, names only). It lists no folder outside the
checkout unless `--scan-home` is passed (then it names credential-named files in Downloads, Desktop and
Documents). `--profile solo` is one
investigator on a machine with no keys: the checks the vault and the canon-write approval own report
skip with the reason, and the exit is 0 when nothing else fails.

`run` and `token` live in tools/lt_vault.py, the deny-protected half, which
keeps the shape check of the PowerShell runner before it: only committed, unmodified `py -3.13 -m wt.<...>` or `py -3.13` with a tools/,
work/ or root-driver script, run under `bws run` with the vault's keys injected into that one process.

Exit codes (stable): 0 ok; 1 doctor found a failing check; 2 usage; 3 run refused the command; 4 a
prerequisite is missing (bws, the token); any other code from `run` is the command's own. `--json` writes
one JSON document to stdout; errors go to stderr as one JSON line; ASCII only (Windows cp1252). Stdlib
only. """
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("USERPROFILE") or Path.home())
# The deny-protected half. Started as its own process, never imported: an edit here
# then has no in-process handle on the token or on the run check.
VAULT = ROOT / "tools" / "lt_vault.py"
TOKEN_ENV = "BWS_ACCESS_TOKEN"
# where the vault half keeps the token on macOS (a test pins these to lt_vault's)
SECURITY = "/usr/bin/security"
KEYCHAIN_SERVICE = "latent-trace.bws-token"
KEYCHAIN_ACCOUNT = "lt"
FDESETUP = "/usr/bin/fdesetup"

EXIT_OK, EXIT_CHECK_FAILED, EXIT_USAGE, EXIT_REFUSED, EXIT_PREREQ = 0, 1, 2, 3, 4
GRAPH_STORE_HELD = "the graph-store verbs need a graph database and are not in this release"
EXIT_CODES = {
    "0": "ok (doctor: no failing check)",
    "1": "doctor found at least one failing check",
    "2": "usage error",
    "3": "run refused the command (not committed repo code in an allowed shape)",
    "4": "a prerequisite is missing (bws on PATH, the machine-account token)",
}
CANON_FILES = ("nodes_v2.csv", "edges_v2.csv", "edges_v2_leaf.csv", "documents_v2.csv", "deals_v2.csv")
# role -> file, the roles wt.graphdb.verify fingerprints by (a test pins the two fingerprints equal)
CANON_ROLES = {"deals": "deals_v2.csv", "documents": "documents_v2.csv", "edges": "edges_v2.csv",
               "edges_leaf": "edges_v2_leaf.csv", "nodes": "nodes_v2.csv"}
SECRET_NAME = re.compile(r"(?i)(KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASS)$")
STRAY = re.compile(r"(?i)^(credentials.*\.json|.*\.pem|.*\.key|\.env(\..*)?|.*bws.*token.*)$")
DENY_NEEDED = ("Read(.env)", "Read(.env.*)", "Read(~/.lt/**)", "Bash(bws *)", "PowerShell(bws *)",
               "Bash(*bws_token*)", "Edit(tools/lt_vault.py)")
SECTION = re.compile(r"^#\s*\[([^\]]+)\]")
NAME_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
# the two-command rule's one console: these verbs belong to wt.cli, the read-only dispatcher, and forward to it whole. Its inclusion
# predicate stands, so nothing that mutates canon is here. A test pins this list to wt.cli's own.
DISPATCHED = ("orient", "state", "gate", "ops", "query", "dossier", "ftm", "graphdb", "source")


def _ascii(s):
    return str(s).encode("ascii", "replace").decode("ascii")


def token_file():
    """Where the vault half keeps the token (the same rule as lt_vault.token_file; a test pins them)."""
    return Path(os.environ.get("LT_BWS_TOKEN_FILE") or HOME / ".lt" / "bws_token.dpapi")


def token_stored(platform=None, runner=None):
    """Whether the vault half has a token to read, never the token. On macOS (B7) whether the login keychain
    holds the item, asked without -w so security prints the item's attributes and not the password;
    elsewhere whether the token file exists."""
    platform = sys.platform if platform is None else platform
    if platform != "darwin":
        return token_file().exists()
    if runner is None:
        if not os.path.isfile(SECURITY):
            return False
        runner = subprocess.run
    try:
        return runner([SECURITY, "find-generic-password", "-a", KEYCHAIN_ACCOUNT, "-s", KEYCHAIN_SERVICE],
                      capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _py(platform):
    """The interpreter words for a hint: the pinned launcher on Windows, python3 elsewhere."""
    return "py -3.13" if platform == "win32" else "python3"


def _vault(*args, capture=False):
    """Run tools/lt_vault.py as its own process; its exit code, or (code, stdout) when captured. -I keeps
    tools/, PYTHONPATH and the user site off its sys.path, so nothing planted runs before its checks."""
    cmd = [sys.executable, "-I", str(VAULT), *args]
    if capture:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=120, cwd=str(ROOT))
        return p.returncode, p.stdout
    return subprocess.run(cmd, cwd=str(ROOT)).returncode


def names_online(names):
    """{name: bool} as the vault resolves them (bws through the vault half), or None."""
    try:
        rc, out = _vault("names-online", *names, capture=True)
        return json.loads(out.strip().splitlines()[-1])["present"] if rc == 0 else None
    except (OSError, ValueError, IndexError, KeyError, subprocess.TimeoutExpired):
        return None


# ---------------------------------------------------------------- env.tpl (format)

def _home(section):
    s = re.sub(r"\s+", "", section.lower())
    if s.startswith("vault:") and len(s) > 6:
        return s
    if s.startswith("config"):
        return "config"
    if s == "reserved":
        return "reserved"
    return None


def read_env_tpl(path):
    """[{name, where, optional}] from env.tpl: `NAME=` lines under `# [vault: <project>]`,
    `# [config: .env]` or `# [reserved]` headers. A line carrying a value, a name before any section
    or an unknown section refuses, so the template can never hold a secret or a misfiled name."""
    out, home = [], None
    for i, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        m = SECTION.match(line)
        if m:
            home = _home(m.group(1))
            if home is None:
                raise ValueError("env.tpl line %d: unknown section [%s]" % (i, m.group(1)))
            continue
        if not line or line.startswith("#"):
            continue
        m = NAME_LINE.match(line)
        if not m:
            raise ValueError("env.tpl line %d: expected NAME=" % i)
        if m.group(2).strip():
            raise ValueError("env.tpl line %d: %s carries a value; the template holds names only" % (i, m.group(1)))
        if home is None:
            raise ValueError("env.tpl line %d: %s sits before any [section]" % (i, m.group(1)))
        out.append({"name": m.group(1), "where": home, "optional": home == "reserved"})
    return out


# ---------------------------------------------------------------- facts (the only reads)

def _run(cmd, timeout=20):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def _load_json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _own_wt():
    """Put lt's own checkout or install on the path, so `wt` means the one that shipped with it."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))


def _env_kinds(root):
    """Names and kinds from <root>/.env through the single reader, wt.graphdb._env (imported from lt's
    own checkout, never from the folder being checked)."""
    if not (root / ".env").exists():
        return None
    _own_wt()
    from wt.graphdb import _env
    return _env.key_kinds(root)


def _layout(root):
    """Which case of the path contract the folder being checked is in (wt.paths.layout)."""
    _own_wt()
    from wt import paths
    lay = paths.layout(root)
    return {"case": lay.case, "data": str(lay.data), "work": str(lay.work)}


def desktop_config(platform=None, home=HOME):
    """Claude Desktop's config file: %APPDATA% on Windows, ~/Library/Application Support on macOS, so the
    check reads the file on either system; None elsewhere."""
    platform = sys.platform if platform is None else platform
    if platform == "darwin":
        return Path(home) / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    appdata = os.environ.get("APPDATA")
    return Path(appdata) / "Claude" / "claude_desktop_config.json" if appdata else None


def _desktop_literals(path=None):
    path = desktop_config() if path is None else path
    if not path:
        return []
    d = _load_json(path)
    out = []
    for server, cfg in sorted((d.get("mcpServers") or {}).items()):
        for name, value in sorted(((cfg or {}).get("env") or {}).items()):
            v = str(value or "").strip()
            if SECRET_NAME.search(name) and v and not v.startswith(("${", "op://", "bws://")):
                out.append((server, name))
    return out


def _pin_mismatches(root):
    from importlib import metadata
    out = []
    for req in sorted(root.glob("requirements*.txt")):
        for line in req.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*([A-Za-z0-9_.\-]+)==([^\s;#]+)", line)
            if not m:
                continue
            try:
                have = metadata.version(m.group(1))
            except metadata.PackageNotFoundError:
                have = None
            if have != m.group(2):
                out.append((m.group(1), m.group(2), have))
    return out


def filevault_state(text):
    """fdesetup status, read: 1 on, 2 off, 3 encrypting or decrypting, None when unreadable (B7)."""
    if "FileVault is On" in text:
        return 1
    if "FileVault is Off" in text:
        return 2
    if "Encryption in progress" in text or "Decryption in progress" in text:
        return 3
    return None


def _encryption(platform=None):
    """C: BitLocker/Device-encryption state without elevation, through the Shell volume property:
    1 on, 2 off, 3 encrypting, 5 suspended, 6 on and locked; None when unreadable. On macOS, FileVault
    through fdesetup by absolute path, which reads its status without elevation (B7)."""
    platform = sys.platform if platform is None else platform
    if platform == "darwin":
        if not os.path.isfile(FDESETUP):
            return None
        rc, out = _run([FDESETUP, "status"])
        return filevault_state(out) if rc == 0 else None
    if os.name != "nt":
        return None
    ps = ("(New-Object -ComObject Shell.Application).NameSpace('C:').Self."
          "ExtendedProperty('System.Volume.BitLockerProtection')")
    rc, out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps])
    return int(out.strip()) if rc == 0 and out.strip().isdigit() else None


def _port_open(host="127.0.0.1", port=7687):
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def _bws_off_path():
    """The folder of a bws.exe sitting where Bitwarden's installer puts it while PATH lacks it, or None.
    A terminal can find bws where a desktop session's PATH does not, and this tells an install that
    PATH lacks from one that is absent."""
    d = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local") / "Programs" / "Bitwarden"
    return str(d) if (d / "bws.exe").exists() else None


def _scanner(root):
    """Where gitleaks runs: "hook" (the pre-commit hook at git's own hooks path names it, which also finds
    the shared hook from a linked worktree), "ci" (a workflow names it), "config" (a .gitleaks.toml or a
    pre-commit config only, which enforce nothing until a hook runs them), or "".
    A config alone does not pass."""
    rc, out = _run(["git", "-C", str(root), "rev-parse", "--git-path", "hooks/pre-commit"])
    if rc == 0 and out.strip():
        hook = Path(out.strip())
        try:
            if "gitleaks" in (hook if hook.is_absolute() else root / hook).read_text(encoding="utf-8",
                                                                                     errors="replace"):
                return "hook"
        except OSError:
            pass
    if any("gitleaks" in p.read_text(encoding="utf-8", errors="replace")
           for p in (root / ".github" / "workflows").glob("*.yml")):
        return "ci"
    cfg = root / ".pre-commit-config.yaml"
    if (root / ".gitleaks.toml").exists() or (cfg.exists() and "gitleaks" in cfg.read_text(encoding="utf-8")):
        return "config"
    return ""


def canon_fingerprint(root, data=None):
    """One sha256 over the five canonical CSVs (wt.graphdb.verify's algorithm, stdlib here), or None.
    Two machines on the same canon print the same value, which is the Data gate's first half. data is where
    the path contract found them, <root>/data when it is not given."""
    import hashlib
    per = {}
    for role, name in sorted(CANON_ROLES.items()):
        p = (Path(data) if data else root / "data") / name
        if not p.exists():
            return None
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        per[role] = h.hexdigest()
    return hashlib.sha256("".join("%s=%s\n" % kv for kv in sorted(per.items())).encode()).hexdigest()


def _codeowners_data(root):
    for p in (root / "CODEOWNERS", root / ".github" / "CODEOWNERS", root / "docs" / "CODEOWNERS"):
        if p.exists() and re.search(r"(?m)^/?data/", p.read_text(encoding="utf-8")):
            return True
    return False


def gather(root=ROOT, home=HOME, online=False, probe_encryption=True, probe_port=True, scan_home=False):
    """Every fact the checks need, as plain data. Names and kinds only, never a value. The person's
    Downloads, Desktop and Documents folders are listed only with scan_home:
    doctor is a command a session runs, and the names it prints reach that session's model."""
    root, home = Path(root), Path(home)
    which = {t: shutil.which(t) for t in ("git", "gh", "node", "bws")}
    rc, out = _run(["git", "-C", str(root), "config", "--get-all", "credential.helper"])
    tpl, tpl_error = [], None
    # the template ships with the toolkit: an older checkout without one is read against lt's own
    tpl_path = root / "env.tpl" if (root / "env.tpl").exists() else ROOT / "env.tpl"
    try:
        tpl = read_env_tpl(tpl_path)
    except (OSError, ValueError) as e:
        tpl_error = _ascii(e)
    repo_settings = _load_json(root / ".claude" / "settings.json")
    user_settings = _load_json(home / ".claude" / "settings.json")
    layout = _layout(root)
    stray = [] if scan_home else None
    for d in (("Downloads", "Desktop", "Documents") if scan_home else ()):
        try:
            stray += [str(p) for p in sorted((home / d).iterdir()) if p.is_file() and STRAY.match(p.name)]
        except OSError:
            pass
    facts = {
        "platform": sys.platform,
        "python": tuple(sys.version_info[:3]),
        "which": which,
        "bws_off_path": None if which.get("bws") else _bws_off_path(),
        "credential_helpers": [l.strip() for l in out.splitlines() if l.strip()] if rc == 0 else [],
        "git_credentials_file": (home / ".git-credentials").exists(),
        "env_kinds": _env_kinds(Path(layout["work"]).parent),
        "tpl": tpl,
        "tpl_error": tpl_error,
        "desktop_literals": _desktop_literals(desktop_config(home=home)),
        "stray_files": stray,
        "token_file": token_stored(),
        "token_in_env": TOKEN_ENV in os.environ,
        "repo_deny": (repo_settings.get("permissions") or {}).get("deny") or [],
        "repo_hooks": sorted((repo_settings.get("hooks") or {}).keys()),
        "user_deny": (user_settings.get("permissions") or {}).get("deny") or [],
        "scanner": _scanner(root),
        "codeowners_data": _codeowners_data(root),
        "pin_mismatches": _pin_mismatches(root),
        "encryption": _encryption() if probe_encryption else None,
        "neo4j_port": _port_open() if probe_port else False,
        "graph_store_held": not (Path(root) / "wt" / "graphdb" / "verify.py").exists(),
        "layout": layout,
        "canon_missing": [n for n in CANON_FILES if not (Path(layout["data"]) / n).exists()],
        "canon_fingerprint": canon_fingerprint(root, layout["data"]),
        "head": (_run(["git", "-C", str(root), "rev-parse", "--short=12", "HEAD"])[1].strip() or None),
        "online": None,
    }
    if online and which["bws"] and facts["token_file"] and tpl:
        facts["online"] = names_online([e["name"] for e in tpl if e["where"].startswith("vault:")])
    return facts


# ---------------------------------------------------------------- checks (pure)

def _c(cid, status, owner, summary, next_action=""):
    return {"id": cid, "gate": cid.split(".")[0], "status": status, "owner": owner,
            "summary": _ascii(summary), "next_action": _ascii(next_action)}


LAYOUT_WORDS = {
    "checkout": "path case 1, a checkout: DATA is %s, WORK is %s",
    "demo": "path case 2, a clone with no data/: DATA is the demo graph at %s, WORK is %s; add data/ and it takes over",
    "installed": "path case 3, an installed tool: DATA is %s (the packaged demo graph, read-only, until LT_HOME/data "
                 "exists), WORK is %s",
}


def run_checks(f):
    """Pure: facts in, one result per check out, in gate order."""
    out = []
    tpl = {e["name"].upper(): e for e in f["tpl"]}
    grants = [e["name"] for e in f["tpl"] if e["where"] == "vault:lt-grants"]

    # secrets
    store = [h for h in f["credential_helpers"] if h.split()[0:1] == ["store"]]
    out.append(_c("secrets.git_credential_helper", "fail" if store else "pass", "human",
                  "git credential.helper is 'store': the GitHub token sits in plaintext" if store
                  else "git credential.helper is %s" % (", ".join(f["credential_helpers"]) or "unset"),
                  "git config --global credential.helper manager; then revoke the stored token in GitHub "
                  "settings and delete ~/.git-credentials" if store else ""))
    out.append(_c("secrets.git_credentials_file", "fail" if f["git_credentials_file"] else "pass", "human",
                  "~/.git-credentials exists (a plaintext token file)" if f["git_credentials_file"]
                  else "no ~/.git-credentials",
                  "revoke the token it holds, then delete ~/.git-credentials" if f["git_credentials_file"] else ""))
    if f["tpl_error"]:
        out.append(_c("secrets.env_tpl", "fail", "agent", "env.tpl unreadable: %s" % f["tpl_error"],
                      "fix env.tpl: NAME= lines under # [vault: <project>], # [config: .env] or # [reserved]"))
    if f["env_kinds"] is None:
        out.append(_c("secrets.env_plaintext", "skip", "agent", "no .env in this checkout"))
        out.append(_c("secrets.env_untemplated", "skip", "agent", "no .env in this checkout"))
    else:
        def home(n):
            # a name the template does not file counts as vaulted when it is secret-shaped, whether or
            # not the template exists, so neither a missing env.tpl nor a new untemplated key can turn
            # a plaintext secret into a pass
            e = tpl.get(n.upper())
            return e["where"] if e else ("vault:?" if SECRET_NAME.search(n) else "config")
        plain = [(n, home(n)) for n, kind in f["env_kinds"] if kind == "literal" and home(n).startswith("vault:")]
        projects = sorted({w.split(":", 1)[1].replace("?", "(file it in env.tpl first)") for _, w in plain})
        out.append(_c("secrets.env_plaintext", "fail" if plain else "pass", "human",
                      "%d key(s) still in plaintext in .env: %s" % (len(plain), ", ".join(n for n, _ in plain))
                      if plain else "no vaulted key holds a value in .env",
                      "paste each value into Bitwarden project(s) %s under the same name, rotate it at the "
                      "provider, then delete its .env line" % ", ".join(projects) if plain else ""))
        loose = [n for n, _ in f["env_kinds"] if n.upper() not in tpl]
        out.append(_c("secrets.env_untemplated", "warn" if loose else "pass", "agent",
                      "%d .env name(s) env.tpl does not list: %s" % (len(loose), ", ".join(loose)) if loose
                      else "every .env name is in env.tpl",
                      "add each to env.tpl under its section, and to the Access Register" if loose else ""))
    dl = ["%s/%s" % (s, n) for s, n in f["desktop_literals"]]
    out.append(_c("secrets.desktop_mcp_literals", "fail" if dl else "pass", "human",
                  "Claude Desktop config holds %d literal secret(s): %s" % (len(dl), ", ".join(dl)) if dl
                  else "no literal secrets in Claude Desktop's MCP config",
                  "delete servers a claude.ai connector already covers (firecrawl); vault and rotate the rest "
                  "(%s)" % ("~/Library/Application Support/Claude/claude_desktop_config.json"
                            if f["platform"] == "darwin" else "%APPDATA%\\Claude\\claude_desktop_config.json")
                  if dl else ""))
    if f["stray_files"] is None:
        out.append(_c("secrets.stray_credential_files", "skip", "human",
                      "Downloads, Desktop and Documents not listed (pass --scan-home to list credential-named "
                      "files there; the names, never the contents, are printed, and a session that runs doctor "
                      "sends them to its model)"))
    else:
        out.append(_c("secrets.stray_credential_files", "warn" if f["stray_files"] else "pass", "human",
                      "%d credential-named file(s) in Downloads/Desktop/Documents: %s"
                      % (len(f["stray_files"]), ", ".join(Path(p).name for p in f["stray_files"]))
                      if f["stray_files"] else "no credential-named files in Downloads, Desktop or Documents",
                      "move each value into a secrets vault (Bitwarden Secrets Manager is one, and the one "
                      "`lt run` reads), then delete the file" if f["stray_files"] else ""))
    have_bws = bool(f["which"].get("bws"))
    if not have_bws and f.get("bws_off_path"):
        out.append(_c("secrets.vault_cli", "fail", "human",
                      "bws is installed in %s but that folder is not on this shell's PATH" % f["bws_off_path"],
                      "add %s to the User PATH, then restart the app or shell that runs lt" % f["bws_off_path"]))
    else:
        out.append(_c("secrets.vault_cli", "pass" if have_bws else "fail", "human",
                      "bws (Bitwarden Secrets Manager CLI) on PATH" if have_bws else "bws is not on PATH",
                      "" if have_bws else "install bws from Bitwarden's release page (a new dependency: vet it first)"))
    if f["token_in_env"]:
        out.append(_c("secrets.vault_token", "warn", "human",
                      "BWS_ACCESS_TOKEN is set in this session's environment, where an agent can print it",
                      "unset it and store it with: %s tools/lt.py token set" % _py(f["platform"])))
    else:
        stored_in = "in the login keychain" if f["platform"] == "darwin" else "encrypted to this login"
        out.append(_c("secrets.vault_token", "pass" if f["token_file"] else "fail", "human",
                      "machine-account token stored (%s)" % stored_in if f["token_file"]
                      else "no machine-account token stored",
                      "" if f["token_file"] else "create the machine account in Bitwarden, then run "
                      "%s tools/lt.py token set at a terminal" % _py(f["platform"])))
    if f["online"] is None:
        out.append(_c("secrets.vault_names_resolve", "skip", "agent",
                      "not checked offline (or bws or the token is missing)",
                      "py -3.13 tools/lt.py doctor --online  (asks Bitwarden which names resolve; names only)"))
    else:
        absent = sorted(n for n, ok in f["online"].items() if not ok)
        out.append(_c("secrets.vault_names_resolve", "fail" if absent else "pass", "human",
                      "%d vaulted name(s) the vault does not resolve: %s" % (len(absent), ", ".join(absent))
                      if absent else "every vaulted name resolves (%d)" % len(f["online"]),
                      "add each under that exact name in its Bitwarden project, readable by the machine "
                      "account" if absent else ""))

    # guardrails
    missing = [r for r in DENY_NEEDED if r not in f["repo_deny"]]
    out.append(_c("guard.deny_rules", "fail" if missing else "pass", "human",
                  "repo deny rules lack: %s" % ", ".join(missing) if missing else "repo deny rules cover .env, bws and the token",
                  "add the rules named to permissions.deny in .claude/settings.json by hand" if missing else ""))
    hook = "PreToolUse" in f["repo_hooks"]
    out.append(_c("guard.pretooluse_hook", "pass" if hook else "fail", "human",
                  "PreToolUse guard wired" if hook else "no PreToolUse hook in .claude/settings.json",
                  "" if hook else "wire tools/hooks/pretooluse_guard.sh (tools/security/apply_pretooluse_hook.py)"))
    user_ok = any(".env" in r for r in f["user_deny"])
    out.append(_c("guard.user_deny", "pass" if user_ok else "warn", "human",
                  "user-level deny rules cover .env" if user_ok
                  else "no user-level deny rules: sessions outside this repo can read .env files",
                  "" if user_ok else "add Read(**/.env) and Read(**/.env.*) to permissions.deny in ~/.claude/settings.json"))
    where = {"hook": "the pre-commit hook", "ci": "CI"}.get(f["scanner"])
    if where:
        out.append(_c("guard.secret_scanner", "pass", "human", "gitleaks runs in %s" % where, ""))
    elif f["scanner"]:
        out.append(_c("guard.secret_scanner", "warn", "human",
                      "gitleaks configured, not enforced: no pre-commit hook or CI step runs it",
                      "copy docs/security/hooks/pre-commit-gitleaks to .git/hooks/pre-commit (the root of trust, "
                      "so a person places it)"))
    else:
        out.append(_c("guard.secret_scanner", "fail", "human", "no secret scanner in pre-commit or CI",
                      "vet gitleaks (new dependency), then add it as a pre-commit hook and a step in "
                      ".github/workflows/suite.yml"))
    out.append(_c("guard.codeowners", "pass" if f["codeowners_data"] else "fail", "agent",
                  "CODEOWNERS covers data/" if f["codeowners_data"] else "no CODEOWNERS entry for data/",
                  "" if f["codeowners_data"] else "add .github/CODEOWNERS with `/data/ @latentrace` (advisory until "
                  "branch protection, which needs GitHub Team)"))

    # setup
    # An install's interpreter is the one uv chose, and requires-python is its floor. A checkout keeps the pin.
    installed = (f.get("layout") or {}).get("case") == "installed"
    py_ok = tuple(f["python"][:2]) == (3, 13) or (installed and tuple(f["python"][:2]) >= (3, 13))
    out.append(_c("setup.python", "pass" if py_ok else "fail", "human",
                  "Python %s" % ".".join(map(str, f["python"])),
                  "" if py_ok else ("install Python 3.13 and run tools through `py -3.13`"
                                    if f["platform"] == "win32" else
                                    "install Python 3.13 from python.org so that python3 answers 3.13 ("
                                    "the onboarding page, stage 3)")))
    git_ok = bool(f["which"].get("git"))
    out.append(_c("setup.git", "pass" if git_ok else "fail", "human",
                  "git on PATH" if git_ok else "git is not on PATH", "" if git_ok else "install Git"))
    opt = [t for t in ("gh", "node") if not f["which"].get(t)]
    out.append(_c("setup.optional_tools", "warn" if opt else "pass", "human",
                  "missing: %s" % ", ".join(opt) if opt else "gh and node on PATH",
                  "install %s (gh opens PRs; node runs the npx MCP servers and render checks)" % ", ".join(opt)
                  if opt else ""))
    pm = ["%s (want %s, have %s)" % (n, w, h or "none") for n, w, h in f["pin_mismatches"]]
    out.append(_c("setup.pins", "warn" if pm else "pass", "human",
                  "%d pinned package(s) differ: %s" % (len(pm), "; ".join(pm)) if pm else "installed packages match the pins",
                  "%s -m pip install -r requirements-test.txt -r requirements-render.txt" % _py(f["platform"])
                  if pm else ""))
    enc = f["encryption"]
    if enc is None:
        out.append(_c("setup.disk_encryption", "skip", "human", "disk encryption not readable here",
                      "check it by hand: Windows Device encryption, FileVault, or LUKS"))
    else:
        on = enc in (1, 6)
        if f["platform"] == "darwin":
            out.append(_c("setup.disk_encryption", "pass" if on else "fail", "human",
                          "FileVault is on" if on else "FileVault is not on (state %d)" % enc,
                          "" if on else "turn on System Settings > Privacy & Security > FileVault"))
        else:
            out.append(_c("setup.disk_encryption", "pass" if on else "fail", "human",
                          "C: encrypted (BitLocker protection %d)" % enc if on else "C: not encrypted (state %d)" % enc,
                          "" if on else "turn on Settings > Privacy & security > Device encryption"))
    if f.get("graph_store_held"):
        out.append(_c("setup.neo4j", "skip", "human", GRAPH_STORE_HELD))
    else:
        out.append(_c("setup.neo4j", "pass" if f["neo4j_port"] else "warn", "human",
                      "Neo4j answers on 7687" if f["neo4j_port"] else "nothing listening on 127.0.0.1:7687",
                      "" if f["neo4j_port"] else "start the DBMS in Neo4j Desktop (needed for the rebuild check)"))

    # data
    lay = f.get("layout")
    if lay:
        out.append(_c("data.layout", "pass", "agent", LAYOUT_WORDS[lay["case"]] % (lay["data"], lay["work"])))
    cm = f["canon_missing"]
    out.append(_c("data.canon_files", "fail" if cm else "pass", "agent",
                  "canonical files missing: %s" % ", ".join(cm) if cm else "the five canonical CSVs are present",
                  "clone the repo again; never write data/*.csv by hand" if cm else ""))
    fp = f.get("canon_fingerprint")
    out.append(_c("data.canon_fingerprint", "pass" if fp else "skip", "agent",
                  "canon %s at %s; the same value on both machines means the same canon" % (fp[:16], f.get("head") or "?")
                  if fp else "no fingerprint (canon incomplete)",
                  ("" if f.get("graph_store_held") else "then the graph: py -3.13 tools/lt.py rebuild --verify --live")
                  if fp else "restore the five CSVs from git first"))
    return out


# --profile solo: one investigator on a machine with no keys. The checks the
# vault and the canon-write approval own report skip with the reason, so a keyless machine exits 0. The
# default profile is the house's (a vault and a second reader) and is unchanged.
DEFAULT_PROFILE = "team"
PROFILES = (DEFAULT_PROFILE, "solo")
SOLO_SKIPS = {
    "secrets.env_tpl": "the vault's name template is read only where a vault holds the keys",
    "secrets.vault_cli": "no vault on this machine, so no vault CLI is needed",
    "secrets.vault_token": "no vault on this machine, so there is no machine-account token to store",
    "secrets.vault_names_resolve": "no vault on this machine, so no vaulted name to resolve",
    "guard.codeowners": "the canon-write approval's second reader: one investigator reads their own diff",
}
SOLO_NO_CANON = "this checkout carries no canonical table yet (load the demo graph or start your own)"
# An installed tool has no checkout, and these three guard a session working in one. A clone carries them.
SOLO_INSTALLED_SKIPS = {
    "guard.deny_rules": "an installed tool has no checkout whose settings could hold them; a clone carries them",
    "guard.pretooluse_hook": "an installed tool has no checkout whose settings could wire it; a clone carries it",
    "guard.secret_scanner": "an installed tool has no commits to scan; a clone carries the scanner's wiring",
    "setup.git": "an installed tool comes from a wheel and needs no git; a clone does",
}


def apply_profile(checks, profile, facts=None):
    """The checks as a profile reads them. The default profile returns them as they are. Under solo each
    check in SOLO_SKIPS reports skip with its reason, and so does data.canon_files when the checkout
    holds none of the canonical files (a canon with some files gone is still a fault), and each check in
    SOLO_INSTALLED_SKIPS on an installed tool."""
    if profile != "solo":
        return checks
    facts = facts or {}
    bare = len(facts.get("canon_missing") or []) == len(CANON_FILES)
    installed = (facts.get("layout") or {}).get("case") == "installed"
    out = []
    for c in checks:
        why = (SOLO_SKIPS.get(c["id"]) or (SOLO_INSTALLED_SKIPS.get(c["id"]) if installed else None)
               or (SOLO_NO_CANON if bare and c["id"] == "data.canon_files" else None))
        out.append(_c(c["id"], "skip", c["owner"], "skipped under --profile solo: " + why) if why else c)
    return out


def envelope(checks, gate=None, profile=None):
    if gate:
        checks = [c for c in checks if c["gate"] == gate]
    summary = {s: sum(1 for c in checks if c["status"] == s) for s in ("pass", "fail", "warn", "skip")}
    code = EXIT_CHECK_FAILED if summary["fail"] else EXIT_OK
    nxt = [{"id": c["id"], "owner": c["owner"], "next_action": c["next_action"]}
           for status in ("fail", "warn") for c in checks if c["status"] == status and c["next_action"]]
    env = {"schema_version": 1, "command": "doctor", "ok": code == EXIT_OK, "exit_code": code,
           "summary": summary, "checks": checks, "next_actions": nxt}
    if profile and profile != DEFAULT_PROFILE:
        env["profile"] = profile          # named only when it is not the default, whose envelope is unchanged
    return env


def render_text(env):
    lines = []
    for c in env["checks"]:
        lines.append("%-4s  %-34s [%s] %s" % (c["status"].upper(), c["id"], c["owner"], c["summary"]))
        if c["status"] in ("fail", "warn") and c["next_action"]:
            lines.append("      next: %s" % c["next_action"])
    s = env["summary"]
    lines.append("%d pass, %d fail, %d warn, %d skip" % (s["pass"], s["fail"], s["warn"], s["skip"]))
    return _ascii("\n".join(lines))


# ---------------------------------------------------------------- cli

SCHEMA = {
    "schema_version": 1,
    "commands": {
        "doctor": {"args": ["--json", "--gate {secrets,guard,setup,data}", "--online", "--scan-home", "--root DIR",
                            "--profile {team,solo}"],
                   "safety": "read_only", "network": "only with --online (bws asks Bitwarden)"},
        "run": {"args": ["--check", "--", "py", "-3.13", "-m wt.<module> | tools/<x>.py | work/<x>.py | "
                         "ops_check.py | orient.py | state.py", "..."],
                "safety": "runs one committed command with vault keys; --check runs nothing",
                "network": "bws, then the command"},
        "token set": {"args": ["--stdin"], "safety": "writes ~/.lt/bws_token.dpapi; a person runs it", "network": "none"},
        "rebuild --verify": {"args": ["--live", "--json"],
                             "safety": "needs a graph database and is not in this release",
                             "network": "none"},
        "schema": {"args": ["--json"], "safety": "read_only", "network": "none"},
        "mcp catalogue": {"args": ["--table FILE", "--clients FILE"], "safety": "read_only", "network": "none"},
        "<dispatched verb>": {"args": list(DISPATCHED),
                              "safety": "forwards whole to wt.cli, read-only or writing only under --out",
                              "network": "the verb's own"},
    },
    "exit_codes": EXIT_CODES,
    "start_with": "py -3.13 tools/lt.py doctor --json",
}


def _mcp(rest):
    """`lt mcp catalogue`: the catalogue server. Its stdout is the protocol, so a usage error goes to stderr."""
    if not rest or rest[0] != "catalogue":
        print("usage: lt mcp catalogue [--table FILE] [--clients FILE]", file=sys.stderr)
        return EXIT_USAGE
    _own_wt()
    from wt.mcp_catalogue import server
    return server.main(rest[1:])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "run":
        return _vault("run", *argv[1:])
    if argv and argv[0] == "mcp":
        return _mcp(argv[1:])
    if argv and argv[0] in DISPATCHED:
        _own_wt()
        from wt import cli
        return cli.dispatch(argv)
    ap = argparse.ArgumentParser(prog="lt", description="Latent Trace machine setup and keyed runs. Start: doctor --json",
                                 epilog="Also forwarded to the read-only dispatcher: " + ", ".join(DISPATCHED))
    sub = ap.add_subparsers(dest="cmd")
    d = sub.add_parser("doctor", help="check every onboarding gate this machine can check")
    d.add_argument("--json", action="store_true")
    d.add_argument("--gate", choices=("secrets", "guard", "setup", "data"))
    d.add_argument("--online", action="store_true", help="ask Bitwarden which vaulted names resolve")
    d.add_argument("--scan-home", action="store_true",
                   help="also list credential-named files in Downloads, Desktop and Documents (names only)")
    d.add_argument("--root", default=str(ROOT), help="the checkout to check (default: this one)")
    d.add_argument("--profile", choices=PROFILES, default=DEFAULT_PROFILE,
                   help="solo: one investigator with no vault and no second reader; those "
                        "checks report skip and a keyless machine exits 0")
    t = sub.add_parser("token", help="store the Bitwarden machine-account token")
    t.add_argument("action", choices=("set",))
    t.add_argument("--stdin", action="store_true")
    s = sub.add_parser("schema", help="the command tree and exit codes")
    s.add_argument("--json", action="store_true")
    rb = sub.add_parser("rebuild", help="needs a graph database and is not in this release")
    rb.add_argument("--verify", action="store_true", required=True)
    rb.add_argument("--live", action="store_true", help="compare the live graph too (the password comes from the vault)")
    rb.add_argument("--json", action="store_true")
    sub.add_parser("run", help="run [--check] -- <command>: one command with vault keys injected")
    sub.add_parser("mcp", help="mcp catalogue: the read-only catalogue server, over stdio")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code else EXIT_OK
    if a.cmd == "doctor":
        facts = gather(root=Path(a.root).resolve(), online=a.online, scan_home=a.scan_home)
        env = envelope(apply_profile(run_checks(facts), a.profile, facts), gate=a.gate, profile=a.profile)
        print(json.dumps(env, indent=1) if a.json else render_text(env))
        return env["exit_code"]
    if a.cmd == "token":
        return _vault("token", "set", *(["--stdin"] if a.stdin else []))
    if a.cmd == "rebuild":
        if not (ROOT / "wt" / "graphdb" / "verify.py").exists():
            print("lt rebuild --verify needs a graph database and is not in this release; "
                  "`lt doctor` prints the canon fingerprint.", file=sys.stderr)
            return EXIT_PREREQ
        flags = ["--json"] if a.json else []
        if a.live:
            # the Neo4j password is vaulted, so the live count runs through the vault half
            return _vault("run", "--", "py", "-3.13", "-m", "wt.graphdb.verify", *flags)
        rc = subprocess.run([sys.executable, "-m", "wt.graphdb.verify", "--offline", *flags], cwd=str(ROOT)).returncode
        if rc == 0 and not a.json:
            print("next: load the graph, then compare it:\n"
                  "  py -3.13 tools/lt.py run -- py -3.13 -m wt.graphdb.load\n"
                  "  py -3.13 tools/lt.py rebuild --verify --live")
        return rc
    if a.cmd == "schema":
        print(json.dumps(SCHEMA, indent=1) if a.json else _ascii(__doc__))
        return EXIT_OK
    ap.print_help(sys.stderr)
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
