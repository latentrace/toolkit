#!/usr/bin/env python3
"""lt_vault: the one route by which a vaulted key reaches a process (it keeps the shape check
of tools/lt.ps1, the PowerShell runner before it).

    py -3.13 tools/lt.py run -- py -3.13 -m wt.sources.fec.run_fec --probe     (the usual door)
    py -3.13 tools/lt.py run --check -- py -3.13 ops_check.py                  (ALLOW or REFUSE, runs nothing)
    py -3.13 tools/lt.py token set                                             (the maintainer at a terminal, once)
    python3 tools/lt.py run -- python3 -m wt.sources.fec.run_fec --probe       (macOS, python3 being 3.13)

The keys live in Bitwarden Secrets Manager (organization "Latent Trace"; docs/sources/Access_Register.md,
Vault). `run` decrypts the machine account's access token, stored encrypted to this Windows login
(DPAPI, the format PowerShell's ConvertFrom-SecureString writes, so a token `lt.ps1 -Setup` stored still
reads) at ~/.lt/bws_token.dpapi or LT_BWS_TOKEN_FILE. On macOS the token sits in the login keychain instead
(service latent-trace.bws-token), stored and read only through the system's own /usr/bin/security by
absolute path; `token set` lets security ask for it, so it passes through no command line and no file of
this process. `run` then runs ONE command under `bws run`, which puts
the secrets into that command's environment. The token goes to the bws child only, and `exec-scrubbed`
removes it again before the command starts. The command reaches `exec-scrubbed` base64-encoded, so the
shell bws runs (PowerShell on Windows) parses none of its text, and `exec-scrubbed` starts the Python 3.13
it runs under by absolute path, never a bare `py` found through the search order.
LT_BWS_PROJECT_ID, when set, narrows the injection to one project, and
`run --keys A,B` narrows it to the names given: exec-scrubbed keeps
the environment bws started with and those keys, drops every other name bws added, and refuses with the name
of any key the vault did not supply. A key-shaped variable of the caller's own never reaches bws under --keys,
and a key already set in the caller's environment refuses, since it could not be told from the vault's.
    py -3.13 tools/lt.py run --keys FEC_API_KEY -- py -3.13 -m wt.sources.fec.run_fec --probe

Only these shapes run, from the repo root, and only when the command and everything it can import are the
committed code (no tracked or untracked module file changed anywhere in the checkout; no ignored one
beside the command on sys.path, under a package folder or in an ignored package beside it, and no ignored
compiled module under wt/ or tools/; no cached bytecode is read, so __pycache__ never loads; PYTHONPATH
and its kin are dropped from its environment and from bws's, and the inner lt_vault.py runs with -I):
    py -3.13 -m wt.<package>[.<module>...] [args]
    py -3.13 tools/<path>.py | work/<path>.py | ops_check.py | orient.py | state.py [args]
and, off Windows, the same with `python3` in place of `py -3.13` (macOS has no py launcher). The word is
a shape only: exec-scrubbed starts the Python 3.13 it runs under by absolute path, never the word itself.
Any other command, `py -c`, an unpinned interpreter, an absolute path, a parent-directory segment, an
argument holding a shell metacharacter, or a script that is untracked or modified is refused before
bws or the token is touched. The committed-file rule is there because a
script the agent writes under work/ could print what is injected; a tracked script edited in place is
refused the same way. It stays a tripwire, not a wall.
bws and git start by absolute path from a PATH folder outside the checkout, and an untracked or ignored
.exe, .com, .bat or .cmd in the repo root refuses, because Windows starts a bare program name from the
working directory before PATH.

This file is the deny-protected half (docs/security/patches/2026-10-17-bws-deny.patch protects it from
agent edits). It imports nothing from tools/lt.py, and tools/lt.py starts it as its own process rather
than importing it, so an edit to the editable half cannot widen what runs here or reach the token in
process. That stays a tripwire too: any code running as the Windows user can ask DPAPI to decrypt the
file, as any code running as the macOS user can ask security for the keychain item.
Stdlib only; ASCII output (Windows cp1252).

Exit codes: 2 usage; 3 refused; 4 bws or the token missing; else the command's own code.
"""
from __future__ import annotations

import base64
import getpass
import importlib.machinery
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("USERPROFILE") or Path.home())
TOKEN_ENV = "BWS_ACCESS_TOKEN"
EXIT_USAGE, EXIT_REFUSED, EXIT_PREREQ = 2, 3, 4
METACHAR = re.compile(r"[;|&<>`$\r\n]")
SCRIPT_OK = re.compile(r"(ops_check|orient|state)\.py|(tools|work)/[A-Za-z0-9_./-]+\.py")
MODULE_OK = re.compile(r"wt(\.[A-Za-z_][A-Za-z0-9_]*)+")
SELF = ("tools/lt.py", "tools/lt_vault.py")
NAME_OK = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")  # an environment-variable name
# lt run --keys: the command gets the secrets it names and no other
KEYS_FLAG = "--keys"
KEYS_ENV = "LT_RUN_KEYS"   # the names --keys asked for, set by run for exec-scrubbed
BASE_ENV = "LT_RUN_BASE"   # the names in the environment bws starts with, before it adds the vault's
KEY_SHAPED = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH", re.I)
# what Windows can start from the working directory: CreateProcess appends .exe, cmd.exe and shutil.which
# try PATHEXT (_exe_suffixes adds the live PATHEXT to these)
EXE_SUFFIXES = (".exe", ".com", ".bat", ".cmd")
# what Python imports from a sys.path folder: source, sourceless bytecode and extension modules (FileFinder),
# this platform's and the other's (.pyw and .pyd on Windows, .so elsewhere), and .pth files; compared
# lowercased, since Windows paths ignore case
MODULE_SUFFIXES = tuple({s.lower() for s in importlib.machinery.all_suffixes()}
                        | {".py", ".pyw", ".pyc", ".pyd", ".so", ".pth"})  # no .pyo: Python 3 never loads one
COMPILED = (".pyc", ".pyd", ".so")
IMPORT_TREES = ("wt/", "tools/")  # the packages committed code imports
# what PowerShell's tokenizer reads as a single quote (CharTraits.IsSingleQuote): ASCII and four typographic
PS_SINGLE_QUOTES = "'\u2018\u2019\u201a\u201b"
ARGV_FLAG = "--argv-b64"
# macOS: the token lives in the login keychain, reached only through the system's own
# tool by absolute path, never a `security` found on PATH
SECURITY = "/usr/bin/security"
KEYCHAIN_SERVICE = "latent-trace.bws-token"
KEYCHAIN_ACCOUNT = "lt"
KEYCHAIN_LABEL = "Latent Trace: Bitwarden machine-account token"


def token_file():
    return Path(os.environ.get("LT_BWS_TOKEN_FILE") or HOME / ".lt" / "bws_token.dpapi")


def _ascii(s):
    return str(s).encode("ascii", "replace").decode("ascii")


def resolve_exe(name, root=ROOT, path=None, windows=None):
    """The absolute path a bare program name starts from, or None. Only absolute PATH folders outside the
    checkout are searched, never the working directory: Windows CreateProcess tries the parent's working
    directory (the repo root here) before PATH, and Python's shutil.which puts it first too (3.13 does unless
    NoDefaultCurrentDirectoryInExePath is set, which this process does not set for itself), so a planted git.exe
    or bws.exe would start with the keys or the token in its environment. On Windows only
    NAME.exe, the one form CreateProcess appends; a .bat or .cmd shim would put cmd.exe's parser between
    this file and the arguments."""
    windows = (os.name == "nt") if windows is None else windows
    root = Path(root).resolve()
    exe = name if not windows or name.lower().endswith(".exe") else name + ".exe"
    for entry in (os.environ.get("PATH", "") if path is None else path).split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry or not os.path.isabs(entry):
            continue
        try:
            folder = Path(entry).resolve()
        except OSError:
            continue
        if folder == root or root in folder.parents:
            continue
        cand = folder / exe
        if cand.is_file() and (windows or os.access(cand, os.X_OK)):
            return str(cand)
    return None


def _git_ok(root, *args):
    git = resolve_exe("git", root)
    if not git:
        return False
    try:
        return subprocess.run([git, "-C", str(root), *args], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _git_out(root, *args):
    git = resolve_exe("git", root)
    if not git:
        return None
    try:
        p = subprocess.run([git, "-C", str(root), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        return p.stdout if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _porcelain_paths(text):
    for line in (text or "").splitlines():
        path = line[3:].split(" -> ")[-1].strip().strip('"')
        if path:
            yield line[:2], path


def _is_code(p):
    """A file Python would import by name (MODULE_SUFFIXES, any case). A __pycache__ folder's files are left
    out: exec-scrubbed points the bytecode cache at a folder that cannot exist, so they are never read."""
    p = str(p).replace("\\", "/")
    return p.lower().endswith(MODULE_SUFFIXES) and "__pycache__" not in p.split("/")


def _exe_suffixes():
    return EXE_SUFFIXES + tuple(e.strip().lower() for e in os.environ.get("PATHEXT", "").split(";") if e.strip())


def _runs_from_root(p):
    """An executable in the repo root, where the command starts: committed code that runs a bare `git`
    (ops_check.py, wt/security) would start it on Windows before the one on PATH. scrubbed_env turns that
    search off for CreateProcess and cmd.exe. Python 3.10's shutil.which in the child still made it; 3.13's
    honours the same NoDefaultCurrentDirectoryInExePath through NeedCurrentDirectoryForExePath (read in the
    3.13.17 stdlib), so under the pin the child's which skips the root too, and this check stays
    for any other interpreter the committed code might start."""
    return "/" not in p and p.lower().endswith(_exe_suffixes())


def _under_package(folder, packages):
    parts = folder.split("/")
    return any("/".join(parts[:i]) in packages for i in range(1, len(parts) + 1))


def _ignored_scope(root, packages, beside):
    """The pathspecs the ignored-file listing below needs, or None for the whole checkout. Every path that
    can refuse there lies under one of them: a package folder, wt/ or tools/, the script's own folder, a
    file directly in the repo root, or an __init__ file one folder below the root. The listing then never
    walks a checkout's bulk elsewhere: work/'s held files, its salvage, a venv. An unscoped listing
    over a checkout with many ignored files can run past the timeout, and a git call that fails
    refuses the keyed command. A root folder that cannot be read falls back
    to the whole checkout, which is slower and as strict."""
    trees = {t.rstrip("/") for t in IMPORT_TREES} | {p for p in packages if p != "."}
    trees |= {b for b in beside if b != "."}
    kept = []
    for t in sorted(trees, key=lambda s: (s.count("/"), s)):
        if not any(t == k or t.startswith(k + "/") for k in kept):
            kept.append(t)
    specs = [":(literal)" + t for t in sorted(kept)]
    try:
        with os.scandir(root) as top:
            for entry in top:
                if entry.name == ".git":
                    continue
                if not entry.is_dir(follow_symlinks=False):
                    specs.append(":(literal)" + entry.name)
                if entry.is_dir():
                    with os.scandir(entry.path) as below:
                        specs += [":(literal)%s/%s" % (entry.name, sub.name) for sub in below
                                  if sub.name.lower().startswith("__init__.")]
    except OSError:
        return None
    return specs


def import_surface_clean(root, path):
    """(ok, reason). What Python can import while the keyed command runs must be the committed code:
    no tracked module file (_is_code) modified or staged anywhere in the checkout, and no untracked one;
    no ignored one in the folders that sit first on sys.path (the repo root and the script's own folder),
    anywhere under a package folder (one holding a tracked __init__.py) or in an ignored package beside
    the command; and no ignored compiled module under wt/ or tools/. A clean entry point is
    not enough when an edited `wt/__init__.py` runs before it. An extension module loads
    before the .py of the same name and a sourceless .pyc loads where no .py is, so both count;
    __pycache__ does not. Nor may the repo root hold an uncommitted executable (_runs_from_root). A git
    call that fails refuses. The ignored-file listing reads only where a refusal can come from
    (_ignored_scope)."""
    rel = path.relative_to(root).as_posix()
    if not _git_ok(root, "ls-files", "--error-unmatch", "--", rel):
        return False, "%s is not committed" % rel
    status = _git_out(root, "status", "--porcelain=v1", "--untracked-files=all")
    if status is None:
        return False, "git status failed, so the import surface cannot be checked"
    for code, p in _porcelain_paths(status):
        how = "untracked" if code == "??" else "modified or staged"
        if _is_code(p):
            return False, "%s is %s; only committed, unmodified code runs with keys" % (p, how)
        if _runs_from_root(p):
            return False, "%s is %s, and Windows starts a bare program name from the repo root" % (p, how)
    inits = _git_out(root, "ls-files", "--", "*__init__.py")
    if inits is None:
        return False, "git status failed, so the import surface cannot be checked"
    packages = {Path(f).parent.as_posix() for f in inits.splitlines()}
    beside = {".", Path(rel).parent.as_posix()}
    scope = _ignored_scope(root, packages, beside)
    ignored = _git_out(root, "status", "--porcelain=v1", "--ignored", "--untracked-files=all",
                       *(["--", *scope] if scope is not None else []))
    if ignored is None:
        return False, "git status failed, so the import surface cannot be checked"
    for code, p in _porcelain_paths(ignored):
        if code != "!!":
            continue
        parent = Path(p).parent.as_posix()
        package_beside = Path(p).name.lower().startswith("__init__.") and Path(parent).parent.as_posix() in beside
        compiled_in_tree = p.startswith(IMPORT_TREES) and p.lower().endswith(COMPILED)
        if _is_code(p) and (parent in beside or package_beside or _under_package(parent, packages)
                            or compiled_in_tree):
            return False, "%s is an ignored module the command can import" % p
        if parent in beside and _runs_from_root(p):
            return False, "%s is ignored, and Windows starts a bare program name from the repo root" % p
    return True, "ok"


def tracked_clean(root, path):
    return import_surface_clean(root, path)[0]


def _module_file(root, mod):
    base = root.joinpath(*mod.split("."))
    for cand in (base.with_suffix(".py"), base / "__main__.py"):
        if cand.is_file():
            return cand
    return None


def interpreter_lead(argv, windows=None):
    """How many words name the interpreter: 2 for the pinned launcher (py -3.13), 1 for python3 off Windows
    (macOS has no py launcher; B7), else 0. A shape only: exec-scrubbed never starts the word."""
    windows = (os.name == "nt") if windows is None else windows
    if len(argv) >= 2 and argv[0].lower() in ("py", "py.exe") and argv[1] == "-3.13":
        return 2
    if not windows and argv[:1] == ["python3"]:
        return 1
    return 0


def allowed_command(argv, root=ROOT, is_clean=None, windows=None):
    """(ok, reason). The lt.ps1 shape check, plus: the command and everything it can import must be the
    committed code (import_surface_clean). `is_clean(root, path)` replaces that check in shape-only tests."""
    root = Path(root).resolve()
    windows = (os.name == "nt") if windows is None else windows
    if not argv:
        return False, "no command given"
    lead = interpreter_lead(argv, windows)
    if not lead:
        if argv[0].lower() in ("py", "py.exe"):
            return False, "the interpreter must be pinned as py -3.13"
        return False, ("only 'py -3.13 ...' runs under lt run" if windows
                       else "only 'py -3.13 ...' or 'python3 ...' runs under lt run")
    if len(argv) <= lead:
        return False, "the interpreter must be followed by -m wt.<module> or a script"
    for i, a in enumerate(argv):
        if METACHAR.search(a):
            return False, "argument %d holds a shell metacharacter" % i
    if argv[lead] == "-m":
        mod = argv[lead + 1] if len(argv) > lead + 1 else ""
        if not MODULE_OK.fullmatch(mod):
            return False, "a module must be wt.<package>[.<module>...]"
        path = _module_file(root, mod)
        if path is None:
            return False, "no module file for %s in this checkout" % mod
    elif argv[lead].startswith("-"):
        return False, "interpreter flags such as -c are refused"
    else:
        script = argv[lead].replace("\\", "/")
        if re.search(r"(^|/)\.\.(/|$)", script):
            return False, "no parent-directory segments"
        if not SCRIPT_OK.fullmatch(script):
            return False, "a script must be tools/*.py, work/*.py, ops_check.py, orient.py or state.py"
        if script in SELF:
            return False, "lt run does not run lt itself"
        path = root / script
        if not path.is_file():
            return False, "no such script: %s" % script
    if is_clean is not None:
        if not is_clean(root, path):
            return False, "%s is not committed as it stands" % path.relative_to(root).as_posix()
        return True, "ok"
    return import_surface_clean(root, path)


def shell_command(argv, windows):
    """One command line for bws run's shell: PowerShell on Windows (the call operator and single quotes,
    as lt.ps1 built it), sh elsewhere. PowerShell ends a single-quoted string on any of PS_SINGLE_QUOTES,
    so each is doubled, as PowerShell's own escaper does; doubling only the ASCII quote would let an argument
    holding U+2019 close its quotes and run a parenthesised subexpression. cmd_run hands it no text of the caller's in any case (encode_argv)."""
    if windows:
        return "& " + " ".join("'" + "".join(c * 2 if c in PS_SINGLE_QUOTES else c for c in a) + "'"
                               for a in argv)
    return shlex.join(argv)


def encode_argv(argv):
    """The command as exec-scrubbed receives it: base64 of a JSON list, so the shell bws starts it under
    sees only [A-Za-z0-9+/=] and parses no argument of the caller's."""
    return base64.b64encode(json.dumps(list(argv)).encode("ascii")).decode("ascii")


def decode_argv(text):
    """encode_argv reversed; ValueError for anything else."""
    argv = json.loads(base64.b64decode(text, validate=True).decode("utf-8"))
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        raise ValueError("not a list of strings")
    return argv


# variables that would load code from outside the checked import surface. The user site-packages stays
# on: the keyboard's Store Python keeps the project's packages there, so
# PYTHONNOUSERSITE or -s would break every keyed driver
IMPORT_ENV = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE", "PYTHONINSPECT", "PYTHONBREAKPOINT",
              "PYTHONCASEOK", "PYTHONPYCACHEPREFIX")


def scrubbed_env(env):
    """The command's environment: the vault's keys stay, the machine token goes, and so does every
    variable that points Python at code the import-surface check never saw. NoDefaultCurrentDirectoryInExePath
    is set, so CreateProcess and cmd.exe in the command never start a bare program name from the repo root
    (NeedCurrentDirectoryForExePathW: its existence is what counts, not its value)."""
    drop = {TOKEN_ENV} | set(IMPORT_ENV)
    out = {k: v for k, v in env.items() if k.upper() not in drop}
    out["NoDefaultCurrentDirectoryInExePath"] = "1"
    return out


def bws_env(token, env=None):
    """The environment bws runs in: the machine token added, and no variable that points Python at code the
    import-surface check never saw, since bws starts the keyed `lt_vault.py exec-scrubbed` itself, so
    the scrub comes before bws and again at the final command. That process starts with -I as well."""
    out = {k: v for k, v in (os.environ if env is None else env).items() if k.upper() not in set(IMPORT_ENV)}
    out[TOKEN_ENV] = token
    return out


def error(kind, message, hint, code):
    sys.stderr.write(json.dumps({"ok": False, "exit_code": code,
                                 "error": {"kind": kind, "message": _ascii(message), "hint": _ascii(hint)}}) + "\n")
    return code


# ---------------------------------------------------------------- the token (DPAPI; the macOS keychain)

def token_backend(platform=None):
    """Where the machine token lives: "dpapi" on Windows, "keychain" on macOS (B7), None elsewhere."""
    platform = sys.platform if platform is None else platform
    return {"win32": "dpapi", "darwin": "keychain"}.get(platform)


def token_where(backend=None):
    backend = token_backend() if backend is None else backend
    if backend == "keychain":
        return "the login keychain (service %s)" % KEYCHAIN_SERVICE
    return str(token_file())


def _py():
    """The interpreter words for a hint: the pinned launcher on Windows, python3 elsewhere."""
    return "py -3.13" if os.name == "nt" else "python3"


def keychain_read(runner=None, service=KEYCHAIN_SERVICE):
    """The token from the login keychain, or None. `find-generic-password -w` prints the password alone; it
    is captured here and never printed. security starts by absolute path (SECURITY)."""
    if runner is None:
        if not os.path.isfile(SECURITY):
            return None
        runner = subprocess.run
    try:
        p = runner([SECURITY, "find-generic-password", "-a", KEYCHAIN_ACCOUNT, "-s", service, "-w"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = (p.stdout or "").strip() if p.returncode == 0 else ""
    return value or None


def keychain_store(runner=None, interactive=None):
    """security asks for the token itself, hidden and twice (-w last, with no value), so the token passes
    through no command line and no buffer of this process; -U replaces an earlier one."""
    interactive = sys.stdin.isatty() if interactive is None else interactive
    if not interactive:
        return error("usage", "no terminal for the keychain to prompt on",
                     "run at a terminal: python3 tools/lt.py token set", EXIT_USAGE)
    if runner is None:
        if not os.path.isfile(SECURITY):
            return error("prerequisite", "%s is missing" % SECURITY, "this needs macOS's own security tool",
                         EXIT_PREREQ)
        runner = subprocess.run
    print("The keychain asks for the token twice, input hidden: paste the machine account's access token.")
    try:
        p = runner([SECURITY, "add-generic-password", "-U", "-a", KEYCHAIN_ACCOUNT, "-s", KEYCHAIN_SERVICE,
                    "-l", KEYCHAIN_LABEL, "-w"], timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        return error("prerequisite", "security did not run (%s)" % type(e).__name__,
                     "run it again at a terminal", EXIT_PREREQ)
    if p.returncode != 0:
        return error("prerequisite", "the keychain did not store the token (security exit %d)" % p.returncode,
                     "run it again at a terminal; macOS may first ask to unlock the login keychain", EXIT_PREREQ)
    print(_ascii("stored in %s" % token_where("keychain")))
    return 0


def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    inp = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inp), None, None, None, None, 0x01, ctypes.byref(out)):
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def write_token(value, path=None):
    """The ConvertFrom-SecureString form: hex of the DPAPI blob over the UTF-16LE text, ASCII. Windows only;
    on macOS `token set` hands the token to the keychain (keychain_store)."""
    if os.name != "nt":
        raise OSError("this token file uses Windows DPAPI; on macOS the token goes in the keychain")
    path = Path(path or token_file())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_dpapi(value.encode("utf-16-le"), True).hex(), encoding="ascii")


def read_token(path=None, backend=None, runner=None):
    backend = token_backend() if backend is None else backend
    if backend == "keychain":
        return keychain_read(runner)
    path = Path(path or token_file())
    if backend != "dpapi" or os.name != "nt" or not path.exists():
        return None
    try:
        blob = bytes.fromhex(path.read_text(encoding="ascii").strip())
        return _dpapi(blob, False).decode("utf-16-le")
    except (OSError, ValueError):
        return None


def cmd_token_set(from_stdin, backend=None, runner=None, interactive=None):
    backend = token_backend() if backend is None else backend
    if backend == "keychain":
        if from_stdin:
            return error("usage", "on macOS the keychain asks for the token itself, so --stdin is not taken",
                         "run at a terminal: python3 tools/lt.py token set", EXIT_USAGE)
        return keychain_store(runner, interactive)
    if backend != "dpapi" or os.name != "nt":
        return error("prerequisite", "the token is kept by Windows DPAPI or the macOS keychain; this OS has neither here",
                     "run keyed jobs from Windows or macOS",
                     EXIT_PREREQ)
    if from_stdin:
        value = sys.stdin.readline().strip()
    elif sys.stdin.isatty():
        value = getpass.getpass("Bitwarden machine-account access token (input hidden): ").strip()
    else:
        return error("usage", "no terminal to prompt on", "pipe the token in with --stdin", EXIT_USAGE)
    if not value:
        return error("usage", "empty token", "paste the machine account's access token", EXIT_USAGE)
    write_token(value)
    print(_ascii("stored, encrypted to this Windows login: %s" % token_file()))
    return 0


# ---------------------------------------------------------------- run

def _bws_argv(bws, inner, windows):
    out = [bws, "run"]
    if windows:
        out += ["--shell", "powershell"]
    if os.environ.get("LT_BWS_PROJECT_ID"):
        out += ["--project-id", os.environ["LT_BWS_PROJECT_ID"]]
    return out + ["--", inner]


def parse_keys(text):
    """The names `--keys A,B` asks for, upper-cased (each vault name is upper case; Windows names ignore case),
    deduplicated, in order. ValueError otherwise: an entry that is not a variable name is named by its position
    and length, never its text, since a value pasted by mistake would otherwise reach the terminal; and the
    machine token, the runner's own markers and the import variables cannot be asked for."""
    reserved = {TOKEN_ENV, KEYS_ENV, BASE_ENV, "NODEFAULTCURRENTDIRECTORYINEXEPATH", "PYTHONDONTWRITEBYTECODE"} \
        | set(IMPORT_ENV)
    names = []
    for i, raw in enumerate((text or "").split(","), 1):
        entry = raw.strip()
        if not entry:
            continue
        if not NAME_OK.fullmatch(entry):
            raise ValueError("--keys entry %d is not a variable name (length %d)" % (i, len(entry)))
        name = entry.upper()
        if name in reserved:
            raise ValueError("%s cannot be asked for with --keys" % name)
        if name not in names:
            names.append(name)
    if not names:
        raise ValueError("--keys named no key")
    return names


def keyed_bws_env(env, keys):
    """The environment bws starts with under --keys: no variable whose name reads as a secret (a session's
    own tokens never reach the command), the names that are left recorded in BASE_ENV and the keys asked for in
    KEYS_ENV, so exec-scrubbed can tell what bws added. Without --keys, only inherited markers are dropped."""
    out = {k: v for k, v in env.items() if k.upper() not in (KEYS_ENV, BASE_ENV)}
    if not keys:
        return out
    out = {k: v for k, v in out.items() if k.upper() == TOKEN_ENV or not KEY_SHAPED.search(k)}
    out[BASE_ENV] = ",".join(sorted({k.upper() for k in out if k.upper() != TOKEN_ENV}))
    out[KEYS_ENV] = ",".join(keys)
    return out


def cmd_run(argv, root=ROOT, which=None, token_reader=None, runner=subprocess.run, windows=None,
            check_only=False, keys=None):
    root = Path(root).resolve()
    windows = (os.name == "nt") if windows is None else windows
    ok, why = allowed_command(argv, root)
    if ok and keys:
        here = sorted(k for k in keys if os.environ.get(k))
        if here:  # a key already here could not be told from the vault's; --keys takes keys from the vault only
            ok, why = False, ("%s already set in this environment; lt run --keys takes keys from the vault only: "
                              "unset %s first" % (", ".join(here), "it" if len(here) == 1 else "them"))
    if check_only:
        print("ALLOW: " + _ascii(" ".join(argv)) + ("  (keys %s)" % ",".join(keys) if keys else "") if ok
              else "REFUSE: " + _ascii(why))
        return 0 if ok else EXIT_REFUSED
    if not ok:
        return error("refused", why, "run committed repo code: py -3.13 -m wt.<module> or a tracked "
                     "tools/ or work/ script; py -3.13 tools/lt.py schema --json", EXIT_REFUSED)
    bws = which("bws") if which else resolve_exe("bws", root)
    if not bws:
        return error("prerequisite", "bws is not on PATH outside the checkout",
                     "py -3.13 tools/lt.py doctor --gate secrets", EXIT_PREREQ)
    token = (token_reader or read_token)()
    if not token:
        return error("prerequisite", "no stored machine-account token in %s" % token_where(),
                     "a person runs: %s tools/lt.py token set" % _py(), EXIT_PREREQ)
    inner = shell_command([sys.executable, "-I", str(root / "tools" / "lt_vault.py"), "exec-scrubbed", ARGV_FLAG,
                           encode_argv(argv)], windows)
    return runner(_bws_argv(bws, inner, windows), env=keyed_bws_env(bws_env(token), keys), cwd=str(root)).returncode


def narrow_env(env):
    """(environment, missing) as exec-scrubbed hands it on. With KEYS_ENV set (lt run --keys): the names bws
    started with and the keys asked for, and no other name, so every other secret bws added stays out of the
    command; `missing` names each asked-for key the vault did not supply (absent or empty). Without it, the
    environment as it came, less the markers."""
    keys = [k for k in (env.get(KEYS_ENV) or "").split(",") if k]
    marks = (KEYS_ENV, BASE_ENV)
    if not keys:
        return {k: v for k, v in env.items() if k.upper() not in marks}, []
    keep = {n for n in (env.get(BASE_ENV) or "").split(",") if n} | set(keys)
    have = {k.upper() for k, v in env.items() if v}
    missing = [k for k in keys if k not in have]
    return {k: v for k, v in env.items() if k.upper() in keep and k.upper() not in marks}, missing


def cmd_exec_keyed(argv, root=ROOT, environ=None):
    """exec-scrubbed's entry: narrow the environment to what lt run --keys asked for, fail closed on a key the
    vault did not supply (its name printed, never a value), then run the command as cmd_exec_scrubbed does."""
    env, missing = narrow_env(dict(os.environ if environ is None else environ))
    if missing:
        return error("missing-key", "the vault did not supply %s" % ", ".join(missing),
                     "a secret's name in the vault is exactly the name asked for, and the machine token must read "
                     "its project; %s tools/lt.py doctor --online names what resolves" % _py(), EXIT_PREREQ)
    os.environ.clear()
    os.environ.update(env)
    return cmd_exec_scrubbed(argv, root)


def trusted_interpreter(executable=None, version=None):
    """The interpreter a keyed command runs under: this Python by absolute path when it is 3.13, the one
    `py -3.13` chose to start lt; else None. Windows finds a bare `py` through its search order, which
    looks in the working folder (the checkout) before the system folders, and a PATH
    folder outside the checkout can still be one the user can write to; this process already holds the
    keys, so starting it again adds no trust."""
    exe = sys.executable if executable is None else executable
    version = tuple(sys.version_info[:2] if version is None else version)
    if version == (3, 13) and exe and os.path.isabs(exe) and os.path.isfile(exe):
        return exe
    return None


def no_bytecode_prefix(interpreter):
    """A bytecode cache folder that cannot exist: a path under the interpreter's own file. Python reads no
    cached bytecode from it and, with -B, writes none, so a .pyc planted in a __pycache__ of the checkout
    never loads. A fresh temporary folder would leave a window in which a process of the
    same user could seed it; a folder here appears only if the interpreter's
    file is replaced, and whoever can do that already controls the interpreter."""
    return os.path.join(interpreter, "no-bytecode")


def child_command(argv, interpreter, env):
    """(argv, env) for an allowed `py -3.13 ...` or `python3 ...`: the interpreter by absolute path, writing no bytecode
    (-B) and reading none (no_bytecode_prefix). The two variables carry the same to any Python it starts."""
    lead = interpreter_lead(argv)
    if not lead:
        raise ValueError("not an allowed interpreter shape")
    cache = no_bytecode_prefix(interpreter)
    cmd = [interpreter, "-B", "-X", "pycache_prefix=%s" % cache, *argv[lead:]]
    child = {k: v for k, v in scrubbed_env(env).items() if k.upper() != "PYTHONDONTWRITEBYTECODE"}
    child.update(PYTHONDONTWRITEBYTECODE="1", PYTHONPYCACHEPREFIX=cache)
    return cmd, child


# ---------------------------------------------------------------- output redaction
# A keyed child holds the vault's values in its environment, and anything it prints reaches a terminal, a
# session transcript or a log. A traceback can print a key: an HTTP error whose message
# carries the request URL, or an invalid-URL error that quotes it.
# Fixing each script leaves the class open, so the runner,
# the one process that knows every value, takes the child's stdout and stderr through pipes and replaces
# each value before a byte is written on.

REDACTED = b"[REDACTED]"
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH", re.I)
SECRET_MIN = 8


def secret_values(env):
    """The byte strings a keyed child's output must never carry: the value of every variable whose name reads
    as a secret (an API key, a token, a password), SECRET_MIN characters or more, as it stands and in the two
    URL encodings a request line or a log can print it in, and line by line when it holds newlines; longest
    first, so a value holding another is replaced whole."""
    forms = set()
    for name, value in env.items():
        if value and len(value) >= SECRET_MIN and SECRET_NAME.search(name):
            for form in (value, urllib.parse.quote(value, safe=""), urllib.parse.quote_plus(value)):
                forms.add(form.encode("utf-8"))
            # the pumps match line by line, so a value holding newlines (a PEM key) is also caught line by line:
            # each of its lines of SECRET_MIN characters or more is a form of its own
            for part in value.splitlines():
                part = part.strip()
                if len(part) >= SECRET_MIN:
                    forms.add(part.encode("utf-8"))
    return sorted(forms, key=len, reverse=True)


def redact(data, secrets):
    """``data`` (bytes) with every secret form replaced by REDACTED."""
    for form in secrets:
        if form in data:
            data = data.replace(form, REDACTED)
    return data


def _binary(stream):
    return getattr(stream, "buffer", None) or stream


def _pump(fd, out, secrets):
    """Copy one pipe to ``out`` line by line, redacted. A secret holds no newline, so no value is split across
    two reads; a final line without one comes through at end of file."""
    sink = _binary(out)
    with os.fdopen(fd, "rb") as src:
        for line in iter(src.readline, b""):
            clean = redact(line, secrets)
            try:
                sink.write(clean)
            except TypeError:  # a text-only stream (a test's capture)
                sink.write(clean.decode("utf-8", "replace"))
            sink.flush()


def run_redacted(cmd, env, cwd, secrets, runner=None, out=None, err=None):
    """Run the keyed child with its stdout and stderr on pipes that two threads read and write on through
    redact(), so its output still streams and its exit code is still the child's. The child call stays
    subprocess.run (or ``runner``)."""
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    r_out, w_out = os.pipe()
    r_err, w_err = os.pipe()
    pumps = [threading.Thread(target=_pump, args=(r_out, out, secrets), daemon=True),
             threading.Thread(target=_pump, args=(r_err, err, secrets), daemon=True)]
    for t in pumps:
        t.start()
    try:
        p = (runner or subprocess.run)(cmd, env=env, cwd=cwd, stdout=w_out, stderr=w_err)
    finally:
        os.close(w_out)
        os.close(w_err)
        for t in pumps:
            t.join(timeout=30)
    return p.returncode


def cmd_exec_scrubbed(argv, root=ROOT, interpreter=None, runner=None):
    ok, why = allowed_command(argv, root)
    if not ok:
        return error("refused", why, "exec-scrubbed runs only what lt run allows", EXIT_REFUSED)
    interpreter = interpreter or trusted_interpreter()
    if not interpreter or not os.path.isabs(interpreter):
        return error("prerequisite", "keyed commands run under Python 3.13 by absolute path; this is %s at %s"
                     % (sys.version.split()[0], sys.executable),
                     "start lt with the launcher: py -3.13 tools/lt.py run -- <command>" if os.name == "nt"
                     else "start lt with a python3 that is 3.13 (python.org's, the onboarding page's stage 3): "
                          "python3 tools/lt.py run -- <command>", EXIT_PREREQ)
    cmd, env = child_command(argv, interpreter, os.environ)
    if runner is not None:  # the tests' seam: a runner that records the call and starts nothing
        return runner(cmd, env=env, cwd=str(root)).returncode
    return run_redacted(cmd, env, str(root), secret_values({**os.environ, **env}))


# ---------------------------------------------------------------- doctor --online

def names_present(names, env=None):
    env = os.environ if env is None else env
    have = {k.upper() for k, v in env.items() if v}
    return {n: n.upper() in have for n in names}


def names_via_bws(names, root=ROOT, bws=None):
    """{name: bool} as the vault resolves them, through bws run and this file's names-present; names only."""
    bws = bws or resolve_exe("bws", root)
    token = read_token()
    if not bws or not token or not names:
        return None
    if not all(NAME_OK.fullmatch(n) for n in names):
        return None  # a name is an environment-variable name; anything else is not put on a command line
    windows = os.name == "nt"
    inner = shell_command([sys.executable, "-I", str(Path(root) / "tools" / "lt_vault.py"), "names-present", *names],
                          windows)
    try:
        p = subprocess.run(_bws_argv(bws, inner, windows), env=bws_env(token), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60, cwd=str(root))
        return json.loads(p.stdout.strip().splitlines()[-1])["present"] if p.returncode == 0 else None
    except (OSError, ValueError, IndexError, KeyError, subprocess.TimeoutExpired):
        return None


def main(argv=None):
    """Entry points, each its own process: tools/lt.py starts this file and never imports it,
    so an edit to the editable half has no in-process handle on the token."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        return error("usage", "no subcommand", "use: py -3.13 tools/lt.py run -- <command>", EXIT_USAGE)
    head, rest = argv[0], argv[1:]
    if head == "run":
        check, keys = False, None
        while rest and rest[0] != "--":
            if rest[0] == "--check" and not check:
                check, rest = True, rest[1:]
            elif (rest[0] == KEYS_FLAG or rest[0].startswith(KEYS_FLAG + "=")) and keys is None:
                if rest[0] == KEYS_FLAG:
                    if len(rest) < 2 or rest[1] == "--":
                        return error("usage", "--keys needs a comma-separated list of names",
                                     "py -3.13 tools/lt.py run --keys FEC_API_KEY -- <command>", EXIT_USAGE)
                    text, rest = rest[1], rest[2:]
                else:
                    text, rest = rest[0][len(KEYS_FLAG) + 1:], rest[1:]
                try:
                    keys = parse_keys(text)
                except ValueError as e:
                    return error("usage", str(e), "py -3.13 tools/lt.py run --keys FEC_API_KEY,GOVINFO_API_KEY "
                                 "-- <command>", EXIT_USAGE)
            elif rest[0] in ("--check", KEYS_FLAG) or rest[0].startswith(KEYS_FLAG + "="):
                return error("usage", "%s given twice" % rest[0].split("=")[0],
                             "py -3.13 tools/lt.py run [--check] [--keys A,B] -- <command>", EXIT_USAGE)
            else:
                break
        if rest[:1] == ["--"]:
            rest = rest[1:]
        if not rest:
            return error("usage", "run needs a command after --",
                         "py -3.13 tools/lt.py run -- py -3.13 -m wt.<module>", EXIT_USAGE)
        return cmd_run(rest, check_only=check, keys=keys)
    if head == "token":
        if rest[:1] != ["set"] or [a for a in rest[1:] if a != "--stdin"]:
            return error("usage", "token takes: set [--stdin]", "py -3.13 tools/lt.py token set", EXIT_USAGE)
        return cmd_token_set("--stdin" in rest)
    if head == "exec-scrubbed":
        try:
            if len(rest) != 2 or rest[0] != ARGV_FLAG:
                raise ValueError(rest)
            command = decode_argv(rest[1])
        except ValueError:
            return error("usage", "exec-scrubbed takes %s and the base64 JSON argv lt run builds" % ARGV_FLAG,
                         "py -3.13 tools/lt.py run -- <command>", EXIT_USAGE)
        return cmd_exec_keyed(command)
    if head == "names-present":
        print(json.dumps({"present": names_present(rest)}))
        return 0
    if head == "names-online":
        print(json.dumps({"present": names_via_bws(rest)}))
        return 0
    return error("usage", "unknown subcommand %r" % head, "use: py -3.13 tools/lt.py run -- <command>", EXIT_USAGE)


if __name__ == "__main__":
    sys.exit(main())
