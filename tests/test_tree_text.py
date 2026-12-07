"""tests/tree_text.py, the file list the tree's own scans read: in a git checkout the files git tracks, and in a
tree with no .git of its own every file on disk. A file with a NUL byte near its start is binary and is skipped in
both. The suite's second run in one checkout failed tests/test_no_canon_ids.py on 133 ids in .pytest_cache/, a
folder git ignores, where the first run had stored its test node ids. Throwaway trees under tmp_path only."""
import shutil
import subprocess

import pytest

from tests.tree_text import text_files

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
ON_DISK = [".gitignore", ".pytest_cache/v/cache/nodeids", "kept.md", "loose.md"]


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _tree(root):
    """One file of each kind a scan meets: text, binary, a cache git ignores, and a file nobody added."""
    (root / ".pytest_cache" / "v" / "cache").mkdir(parents=True)
    (root / ".pytest_cache" / "v" / "cache" / "nodeids").write_text("[]\n", encoding="utf-8")
    (root / ".gitignore").write_text(".pytest_cache/\n", encoding="utf-8")
    (root / "kept.md").write_text("kept\n", encoding="utf-8")
    (root / "loose.md").write_text("loose\n", encoding="utf-8")
    (root / "image.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    return root


def _read(root):
    return [rel for rel, _ in text_files(root)]


@needs_git
def test_a_checkout_reads_the_files_git_tracks_and_nothing_it_ignores(tmp_path):
    """The binary file is tracked and still skipped. A tracked file deleted from disk is skipped, not an error."""
    root = _tree(tmp_path / "clone")
    (root / "gone.md").write_text("gone\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", ".gitignore", "kept.md", "image.bin", "gone.md")
    (root / "gone.md").unlink()
    assert _read(root) == [".gitignore", "kept.md"]


def test_a_tree_with_no_git_reads_every_file_on_disk(tmp_path):
    assert _read(_tree(tmp_path / "unpacked")) == ON_DISK


@needs_git
def test_a_tree_inside_another_repository_reads_every_file_on_disk(tmp_path):
    """git asked from the inner folder answers for the outer repository, which tracks none of it. A scan of that
    empty list would pass having read nothing."""
    _git(tmp_path, "init", "-q")
    assert _read(_tree(tmp_path / "unpacked")) == ON_DISK
