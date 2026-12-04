"""commit_canon --dry-run leaves the index as it found it.

A dry run prints ALLOW and the would-be message. A staged set that no commit follows would ride
the next commit of the whole index, so the wrapper unstages what its own run
staged, on a dry run and on every refusal after staging; a path staged before the run stays staged.

no live data: a throwaway git repo under tmp_path; commit_canon loaded by path.
"""
import importlib.util
import pathlib
import subprocess
import sys

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("commit_canon_dry", _ROOT / "tools" / "commit_canon.py")
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, text=True, check=True).stdout


def _staged(repo):
    return sorted(_git(repo, "diff", "--cached", "--name-only").split())


@pytest.fixture
def repo(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.org")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    _git(tmp_path, "add", "--", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "seed")
    (tmp_path / "a.txt").write_text("two\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("new\n", encoding="utf-8")
    (tmp_path / "c.txt").write_text("pre-staged by another lane\n", encoding="utf-8")
    _git(tmp_path, "add", "--", "c.txt")
    monkeypatch.setattr(cc, "ROOT", tmp_path)
    return tmp_path


def test_a_dry_run_unstages_what_it_staged_and_keeps_what_was_staged_before(repo, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["commit_canon.py", "--message", "docs", "--add", "a.txt", "b.txt",
                                      "--dry-run"])
    monkeypatch.setattr(cc, "_preflight_index_lock", lambda: None)
    cc.main()
    out = capsys.readouterr().out
    assert "DRY-RUN" in out
    assert _staged(repo) == ["c.txt"]                      # a.txt and b.txt are back out of the index
    assert "unstaged" in out and "a.txt" in out and "b.txt" in out


def test_the_restore_helper_leaves_a_path_staged_before_the_run(repo):
    before = cc._staged_paths()
    cc._git(cc._add_argv(["a.txt", "b.txt", "c.txt"]))
    assert _staged(repo) == ["a.txt", "b.txt", "c.txt"]
    undone = cc._unstage_this_run(before)
    assert sorted(undone) == ["a.txt", "b.txt"]
    assert _staged(repo) == ["c.txt"]
