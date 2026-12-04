"""The import-surface check reads only the ignored files that can refuse.

`lt run` refused a deploy on a local machine with "git status failed, so the import surface cannot be checked".
The check listed every ignored file in the checkout: 133,232 on the main tree that day, 96,000 of them in one
salvage folder under work/, in 31 s against a 60 s timeout. tools/lt_vault.py::_ignored_scope now names the
places a refusal can come from, and the listing reads those alone.

The rule must not move. Each case here runs the patched check and the old one, kept below as the oracle
(`_reference`), on the same planted file, and the two must agree, verdict and reason. Fixtures only:
a throwaway repo under tmp_path; nothing calls bws."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import lt_vault  # noqa

V = lt_vault


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _reference(root, path):
    """import_surface_clean as it stood before the scope: the same checks over the whole ignored listing."""
    rel = path.relative_to(root).as_posix()
    if not V._git_ok(root, "ls-files", "--error-unmatch", "--", rel):
        return False, "%s is not committed" % rel
    status = V._git_out(root, "status", "--porcelain=v1", "--untracked-files=all")
    if status is None:
        return False, "git status failed, so the import surface cannot be checked"
    for code, p in V._porcelain_paths(status):
        how = "untracked" if code == "??" else "modified or staged"
        if V._is_code(p):
            return False, "%s is %s; only committed, unmodified code runs with keys" % (p, how)
        if V._runs_from_root(p):
            return False, "%s is %s, and Windows starts a bare program name from the repo root" % (p, how)
    inits = V._git_out(root, "ls-files", "--", "*__init__.py")
    ignored = V._git_out(root, "status", "--porcelain=v1", "--ignored", "--untracked-files=all")
    if inits is None or ignored is None:
        return False, "git status failed, so the import surface cannot be checked"
    packages = {Path(f).parent.as_posix() for f in inits.splitlines()}
    beside = {".", Path(rel).parent.as_posix()}
    for code, p in V._porcelain_paths(ignored):
        if code != "!!":
            continue
        parent = Path(p).parent.as_posix()
        package_beside = Path(p).name.lower().startswith("__init__.") and Path(parent).parent.as_posix() in beside
        compiled_in_tree = p.startswith(V.IMPORT_TREES) and p.lower().endswith(V.COMPILED)
        if V._is_code(p) and (parent in beside or package_beside or V._under_package(parent, packages)
                              or compiled_in_tree):
            return False, "%s is an ignored module the command can import" % p
        if parent in beside and V._runs_from_root(p):
            return False, "%s is ignored, and Windows starts a bare program name from the repo root" % p
    return True, "ok"


IGNORE = ("work/\n__pycache__/\n*.pyc\n*.pyd\n*.so\n*.exe\n.venv/\nshadow/\npkgx/\nwt/vendored/\nlib/build/\n")


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    r = tmp_path_factory.mktemp("scope") / "r"
    for d in ("wt/sources", "tools", "work/job", "lib"):
        (r / d).mkdir(parents=True)
    # tools/ holds no __init__.py here, so only IMPORT_TREES puts it in the scope; lib/ is a package
    # outside wt/ and tools/, so only the package roots do.
    for p in ("wt/__init__.py", "wt/sources/__init__.py", "wt/sources/run.py", "tools/x.py", "work/job/leg.py",
              "ops_check.py", "lib/__init__.py", "lib/core.py"):
        (r / p).write_text("print('hi')\n", encoding="utf-8")
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.org")
    _git(r, "config", "user.name", "t")
    (r / ".gitignore").write_text(IGNORE, encoding="utf-8")
    (r / "README.md").write_text("r\n", encoding="utf-8")
    _git(r, "add", "-f", ".")
    _git(r, "commit", "-q", "-m", "init")
    return r


@pytest.fixture
def repo(template, tmp_path):
    """A fresh copy of the committed template for each test: one git init per module, not per case."""
    r = tmp_path / "r"
    shutil.copytree(template, r)
    return r


# A root script's checks are a subset of each of these two: the root is beside every command.
SCRIPTS = ("tools/x.py", "work/job/leg.py")
# (planted file, the scripts it refuses; every other script passes)
CASES = [
    ("ghost.pyc", SCRIPTS),                                  # ignored, in the root on sys.path
    ("git.exe", SCRIPTS),                                    # ignored executable in the root
    ("shadow/__init__.py", SCRIPTS),                         # an ignored package beside the root
    ("pkgx/__INIT__.pyd", SCRIPTS),                          # the same, any case, a compiled form
    ("notes.py", SCRIPTS),                                   # untracked, not ignored
    ("wt/graph.pyd", SCRIPTS),                               # ignored inside a package
    ("wt/vendored/mod.py", SCRIPTS),                         # an ignored folder inside a package
    ("tools/thing.pyc", SCRIPTS),                            # compiled, under tools/
    ("lib/build/mod.py", SCRIPTS),                           # inside a package outside wt/ and tools/
    ("lib/fast.so", SCRIPTS),
    ("work/job/helper.pyd", ("work/job/leg.py",)),           # beside the work script only
    ("work/job/sub/__init__.py", ("work/job/leg.py",)),      # an ignored package beside the work script
    ("work/other/helper.py", ()),
    ("work/_salvage/2026-11-09/a/b/mod.py", ()),             # the bulk the scope leaves out
    ("work/_salvage/2026-11-09/a/git.exe", ()),
    (".venv/Lib/site-packages/mod.py", ()),                  # a root venv, ignored
    ("tools/dossier_build/node_modules/x.js", ()),           # not code
    ("README2.md", ()),
    (None, ()),
]


@pytest.mark.parametrize("planted, refuses", CASES, ids=[str(c[0]) for c in CASES])
def test_the_scoped_check_agrees_with_the_whole_listing(repo, planted, refuses):
    if planted:
        (repo / planted).parent.mkdir(parents=True, exist_ok=True)
        (repo / planted).write_bytes(b"\x00planted\x00")
    for script in SCRIPTS:
        got = V.import_surface_clean(repo, repo / script)
        assert got == _reference(repo, repo / script), (planted, script)
        assert got[0] is (script not in refuses), (planted, script, got)


def _recording(monkeypatch):
    calls = []
    real = V._git_out

    def rec(root, *args):
        calls.append(args)
        return real(root, *args)

    monkeypatch.setattr(V, "_git_out", rec)
    return calls


def _scope_of(calls):
    listing = [a for a in calls if "--ignored" in a]
    assert len(listing) == 1, calls
    args = listing[0]
    return args[args.index("--") + 1:] if "--" in args else None


def test_the_listing_names_the_trees_the_root_and_the_script_folder_and_nothing_else(repo, monkeypatch):
    calls = _recording(monkeypatch)
    assert V.import_surface_clean(repo, repo / "work/job/leg.py") == (True, "ok")
    scope = _scope_of(calls)
    for spec in ("wt", "tools", "lib", "work/job", "ops_check.py", ".gitignore", "README.md"):
        assert ":(literal)" + spec in scope, (spec, scope)
    assert ":(literal)work" not in scope and ":(literal).git" not in scope
    calls.clear()
    assert V.import_surface_clean(repo, repo / "tools/x.py") == (True, "ok")
    assert not [s for s in _scope_of(calls) if s.startswith(":(literal)work")]


def test_a_bulky_ignored_folder_is_never_listed(repo, monkeypatch):
    bulk = repo / "work" / "_salvage" / "2026-11-09"
    for i in range(400):
        (bulk / ("d%03d" % (i % 20))).mkdir(parents=True, exist_ok=True)
        (bulk / ("d%03d" % (i % 20)) / ("f%03d.py" % i)).write_text("x\n", encoding="utf-8")
    calls = []
    real = V._git_out
    sizes = []

    def rec(root, *args):
        out = real(root, *args)
        calls.append(args)
        if "--ignored" in args:
            sizes.append(len((out or "").splitlines()))
        return out

    monkeypatch.setattr(V, "_git_out", rec)
    assert V.import_surface_clean(repo, repo / "tools/x.py") == (True, "ok")
    assert sizes and sizes[0] < 20, sizes
    whole = real(repo, "status", "--porcelain=v1", "--ignored", "--untracked-files=all")
    assert len(whole.splitlines()) >= 400


def test_an_unreadable_root_folder_falls_back_to_the_whole_listing(repo, monkeypatch):
    (repo / "ghost.pyc").write_bytes(b"\x00")

    def no_scan(path):
        raise PermissionError(path)

    monkeypatch.setattr(V.os, "scandir", no_scan)
    calls = _recording(monkeypatch)
    ok, why = V.import_surface_clean(repo, repo / "tools/x.py")
    assert not ok and "ghost.pyc" in why
    assert _scope_of(calls) is None
    monkeypatch.setattr(V.os, "scandir", os.scandir)


def test_a_failed_listing_still_refuses(repo, monkeypatch):
    real = V._git_out
    monkeypatch.setattr(V, "_git_out", lambda root, *a: None if "--ignored" in a else real(root, *a))
    ok, why = V.import_surface_clean(repo, repo / "tools/x.py")
    assert not ok and "cannot be checked" in why
