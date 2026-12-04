"""A digest written from a worktree lands in the main checkout's log.

The one log outlives any worktree. Throwaway repos under tmp_path;
notify is replaced, never run.
"""
import subprocess

import pytest

from wt.security import post_commit_digest as pcd


def _git(cwd, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
                   + list(args), cwd=str(cwd), capture_output=True, check=True)


@pytest.fixture
def repo_and_worktree(tmp_path, monkeypatch):
    monkeypatch.setattr(pcd, "LOG", tmp_path / "fallback" / "digest_log.txt")
    monkeypatch.setattr(pcd, "notify", lambda text, env=None: True)
    main = tmp_path / "main"
    (main / "data").mkdir(parents=True)
    _git(tmp_path, "init", "-q", "-b", "main", str(main))
    (main / "data" / "nodes_v2.csv").write_text("id\nO1\n", encoding="utf-8")
    _git(main, "add", "data/nodes_v2.csv")
    _git(main, "commit", "-q", "-m", "base")
    wt = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "-b", "side", str(wt))
    return main, wt


def test_log_path_from_a_worktree_is_the_main_checkouts_log(repo_and_worktree):
    main, wt = repo_and_worktree
    want = (main / "work" / "adr018_partb" / "digest_log.txt").resolve()
    assert pcd.log_path(wt).resolve() == want
    assert pcd.log_path(main).resolve() == want


def test_a_worktree_commit_digest_lands_in_the_main_checkouts_log(repo_and_worktree,
                                                                  monkeypatch):
    main, wt = repo_and_worktree
    (wt / "data" / "nodes_v2.csv").write_text("id\nO1\nO2\n", encoding="utf-8")
    _git(wt, "commit", "-q", "-am", "worktree canon")
    monkeypatch.setattr(pcd.paths, "ROOT", wt)
    pcd.main(["HEAD"])
    log = main / "work" / "adr018_partb" / "digest_log.txt"
    assert log.is_file() and log.read_text(encoding="utf-8").count("commit:") == 1
    assert not pcd.LOG.exists()
