"""End-to-end (git-spawning) smoke test for ops_check.check_stranded_canon -- locks the full
wrapper glue (for-each-ref -> select_branch_refs -> rev-list -> warn) that the pure unit tests
in test_ops_check_stranded_canon.py do not exercise. An origin/HEAD double count would arise
in this glue, so a synthetic repo holds it. Builds throwaway
repos under tmp_path; skips cleanly where git is unavailable (the sandbox)."""
import contextlib
import importlib.util
import io
import pathlib
import shutil
import subprocess

import pytest

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not available")


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        + list(args), cwd=str(cwd), capture_output=True, text=True)


def _write_canon(root, extra=""):
    d = root / "data"
    d.mkdir(exist_ok=True)
    for f in oc.CANONICAL:
        (d / f).write_text("id,val\n" + extra, encoding="utf-8")


def _run(root):
    oc.ROOT = pathlib.Path(root)
    before = len(oc.warnings)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        oc.check_stranded_canon()
    return buf.getvalue(), oc.warnings[before:]


def test_stranded_canon_full_lifecycle(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    if _git(root, "init", "-q", "-b", "main").returncode != 0:
        pytest.skip("git init unsupported here")
    monkeypatch.setattr(oc, "ROOT", root)       # auto-restored after the test
    monkeypatch.setattr(oc, "warnings", [])      # isolate the module's warnings list
    _write_canon(root)
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base canon")
    main_sha = _git(root, "rev-parse", "HEAD").stdout.strip()

    # A real strand: a branch carrying a canon commit main lacks -> the check FIRES.
    _git(root, "checkout", "-q", "-b", "feat")
    _write_canon(root, extra="X1,1\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "strand +1 canon")
    feat_sha = _git(root, "rev-parse", "HEAD").stdout.strip()
    _git(root, "checkout", "-q", "main")
    out, warns = _run(root)
    assert len(warns) == 1 and "feat" in warns[0]
    assert "NOT merged" in warns[0] and "1 branch(es)" in warns[0]

    # origin/HEAD symref + a pushed local/remote twin must NOT inflate the count or phantom-list.
    _git(root, "update-ref", "refs/remotes/origin/main", main_sha)
    _git(root, "update-ref", "refs/remotes/origin/feat", feat_sha)
    _git(root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    out, warns = _run(root)
    assert len(warns) == 1 and "1 branch(es)" in warns[0]          # de-duped, not 2 or 3
    assert " origin (" not in warns[0] and "origin/feat" not in warns[0]

    # Merged into main -> quiet (no false positive after reconcile).
    _git(root, "merge", "-q", "--no-ff", "-m", "merge feat", "feat")
    out, warns = _run(root)
    assert warns == [] and "no canon stranded" in out

    # Detached HEAD -> skip cleanly (no false-positive storm).
    _git(root, "checkout", "-q", feat_sha)
    out, warns = _run(root)
    assert warns == [] and "detached HEAD" in out
