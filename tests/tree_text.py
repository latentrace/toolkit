"""The files the tree's own scans read (tests/test_no_codename.py and tests/test_no_canon_ids.py).

In a git checkout a scan reads the files git tracks, which are the files a commit ships. It read every file on disk
until 2026-12-07, and so read what git ignores: the suite's second run in one checkout failed
tests/test_no_canon_ids.py on 133 ids in .pytest_cache/v/cache/nodeids, where the first run had stored its test node
ids. The same walk read scratch under work/ and the canonical tables a person keeps under data/. A tree with no .git
of its own, such as a release unpacked from its archive, still has every file on disk read."""
import os
import subprocess


def _tracked(root):
    """The files git tracks under root, or None when root has no .git of its own or git cannot list them. Asked from
    a folder with no .git, git answers for whatever repository holds the folder, which may track none of it, and a
    scan of that list would pass having read nothing."""
    if not (root / ".git").exists():
        return None
    try:
        listing = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True,
                                 timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return {root / os.fsdecode(name) for name in listing.split(b"\0") if name}


def text_files(root):
    """(path relative to root, text) for each file a scan reads, in path order. A file with a NUL byte in its first
    8,000 bytes is binary and is skipped, and so is a tracked file missing from disk."""
    paths = _tracked(root)
    for p in sorted(root.rglob("*") if paths is None else paths):
        if ".git" in p.parts or not p.is_file():
            continue
        data = p.read_bytes()
        if b"\x00" in data[:8000]:
            continue
        yield p.relative_to(root).as_posix(), data.decode("utf-8", errors="replace")
