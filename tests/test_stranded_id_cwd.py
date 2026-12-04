"""The branch-collision scan must work from ANY cwd inside the repo, above all from the canon
dir - because that is the ONE cwd safe_apply ever calls it with.

What this pins: `find_branch_id_collisions` builds
repo-root-relative paths ("data/<file>") for `rev-list -- <path>` and `show <sha>:data/<file>`,
and `safe_apply` binds the git runner to `canon_dir` (data/). The runner anchors every command
at the repository root, so those paths name the canon files from any cwd.

Pure-ish: builds a throwaway git repo in tmp_path. No live-repo read, no network.
"""
import pathlib
import shutil
import subprocess

import pytest

from wt.security import stranded_id


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo)] + list(args),
                          capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="module")
def _repo_template(tmp_path_factory):
    """A repo whose off-HEAD branch 'sibling' holds data/documents_v2.csv carrying S90763. Built once."""
    repo = tmp_path_factory.mktemp("stranded_cwd") / "r"
    (repo / "data").mkdir(parents=True)
    _git(repo.parent, "init", "-q", str(repo))
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    doc = repo / "data" / "documents_v2.csv"
    doc.write_text("id,name\nS90001,base\n", encoding="utf-8")
    _git(repo, "add", "data/documents_v2.csv")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "sibling")
    doc.write_text("id,name\nS90001,base\nS90763,the sibling lane's mint\n", encoding="utf-8")
    _git(repo, "add", "data/documents_v2.csv")
    _git(repo, "commit", "-q", "-m", "sibling mints S90763")
    _git(repo, "checkout", "-q", "master" if _has(repo, "master") else "main")
    return repo


@pytest.fixture
def repo_with_sibling_branch(tmp_path, _repo_template):
    """A test's own copy of the built repository."""
    return pathlib.Path(shutil.copytree(_repo_template, tmp_path / "r"))


def _has(repo, branch):
    out = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", branch],
                         capture_output=True, text=True)
    return out.returncode == 0


def test_scan_finds_the_collision_from_the_repo_root(repo_with_sibling_branch):
    hits = stranded_id.find_branch_id_collisions(
        {"documents_v2.csv": ["S90763"]}, repo_with_sibling_branch)
    assert hits, "the scan must see S90763 on the sibling branch"
    assert "S90763" in next(iter(hits.values()))["documents_v2.csv"]


def test_scan_finds_the_collision_from_the_canon_dir(repo_with_sibling_branch):
    """safe_apply passes canon_dir, never the repo root, and the scan finds the collision from there."""
    hits = stranded_id.find_branch_id_collisions(
        {"documents_v2.csv": ["S90763"]}, repo_with_sibling_branch / "data")
    assert hits, "the scan is inert from the canon dir - safe_apply's only cwd"
    assert "S90763" in next(iter(hits.values()))["documents_v2.csv"]


def test_scan_agrees_from_both_cwds(repo_with_sibling_branch):
    root = stranded_id.find_branch_id_collisions(
        {"documents_v2.csv": ["S90763"]}, repo_with_sibling_branch)
    canon = stranded_id.find_branch_id_collisions(
        {"documents_v2.csv": ["S90763"]}, repo_with_sibling_branch / "data")
    assert root == canon


def test_a_non_colliding_id_still_passes_from_the_canon_dir(repo_with_sibling_branch):
    """A branch with no collision is not a false STOP."""
    assert stranded_id.find_branch_id_collisions(
        {"documents_v2.csv": ["S90999"]}, repo_with_sibling_branch / "data") == {}


def test_outside_a_repo_degrades_to_no_op_not_a_stop(tmp_path):
    assert stranded_id.find_branch_id_collisions({"documents_v2.csv": ["S90763"]}, tmp_path) == {}
