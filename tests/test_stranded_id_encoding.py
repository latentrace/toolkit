"""The branch-collision scan must READ a branch whose canon blob carries non-ASCII bytes.

What this pins: `_default_git` decodes git's stdout as UTF-8 with replacement, whatever the
locale codec. On Windows the locale codec is
cp1252, which leaves 0x81, 0x8d, 0x8f, 0x90 and 0x9d undefined; UTF-8 canon text carries those
bytes as continuation bytes (Cyrillic "s" U+0441 = d1 81, U+010D = c4 8d, the right double
quotation mark = e2 80 9d). The scan must read such a branch and report its collision.

Two blobs: a valid-UTF-8 one (the production shape; red under a cp1252 locale) and one with a
raw 0x8d (invalid in UTF-8 too, so red under any strict locale, the POSIX container included).

Pure-ish: builds a throwaway git repo in tmp_path. No live-repo read, no network.
"""
import pathlib
import subprocess

import pytest

from wt.security import stranded_id
from tests.repo_copy import copy_of

# U+0441 (d1 81), U+010D (c4 8d), U+201D (e2 80 9d): each holds a byte cp1252 leaves undefined.
UTF8_NAME = "\u0421\u0438\u0441\u0442\u0435\u043c\u0430 \u010dlen \u201dquoted\u201d".encode("utf-8")
RAW_8D_NAME = b"raw \x8d byte"


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo)] + list(args),
                          capture_output=True, check=True).stdout


def _has(repo, branch):
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", branch],
                          capture_output=True).returncode == 0


def _repo_with_sibling_blob(tmp_path, name_bytes):
    return copy_of(name_bytes, lambda base: _build_repo_with_sibling_blob(base, name_bytes), tmp_path / "r")


def _build_repo_with_sibling_blob(tmp_path, name_bytes):
    """A repo whose off-HEAD branch 'sibling' holds data/nodes_v2.csv carrying P91065 on a row
    whose name is `name_bytes` (written as raw bytes, so the blob holds exactly those bytes)."""
    repo = tmp_path / "r"
    (repo / "data").mkdir(parents=True)
    _git(repo.parent, "init", "-q", str(repo))
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    nodes = repo / "data" / "nodes_v2.csv"
    nodes.write_bytes(b"id,name\nP90001,base\n")
    _git(repo, "add", "data/nodes_v2.csv")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "sibling")
    nodes.write_bytes(b"id,name\nP90001,base\nP91065," + name_bytes + b"\n")
    _git(repo, "add", "data/nodes_v2.csv")
    _git(repo, "commit", "-q", "-m", "sibling mints P91065")
    _git(repo, "checkout", "-q", "master" if _has(repo, "master") else "main")
    return repo


@pytest.mark.parametrize("name_bytes", [UTF8_NAME, RAW_8D_NAME], ids=["utf8", "raw-0x8d"])
def test_default_runner_reads_a_non_cp1252_blob(tmp_path, name_bytes):
    repo = _repo_with_sibling_blob(tmp_path, name_bytes)
    blob = stranded_id._default_git(repo)("show", "sibling:data/nodes_v2.csv")
    assert blob is not None, "the runner lost a blob it could read: a decode failure read as 'no data'"
    assert "P91065" in blob


def test_utf8_blob_decodes_as_utf8(tmp_path):
    repo = _repo_with_sibling_blob(tmp_path, UTF8_NAME)
    blob = stranded_id._default_git(repo)("show", "sibling:data/nodes_v2.csv")
    assert blob is not None and UTF8_NAME.decode("utf-8") in blob


@pytest.mark.parametrize("name_bytes", [UTF8_NAME, RAW_8D_NAME], ids=["utf8", "raw-0x8d"])
def test_scan_reports_the_collision_on_a_non_cp1252_branch(tmp_path, name_bytes):
    """The default runner reads the branch and reports the collision."""
    repo = _repo_with_sibling_blob(tmp_path, name_bytes)
    for cwd in (repo, repo / "data"):
        hits = stranded_id.find_branch_id_collisions({"nodes_v2.csv": {"P91065"}}, cwd)
        assert hits, "the scan skipped a branch it never read (cwd=%s)" % cwd.name
        assert next(iter(hits.values()))["nodes_v2.csv"] == ["P91065"]


def test_non_colliding_id_still_passes_on_a_non_cp1252_branch(tmp_path):
    """A branch with no collision is not a false STOP."""
    repo = _repo_with_sibling_blob(tmp_path, UTF8_NAME)
    assert stranded_id.find_branch_id_collisions({"nodes_v2.csv": {"P99999"}}, repo) == {}
