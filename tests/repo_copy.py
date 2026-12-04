"""One throwaway git repository per recipe, copied for each test (shared
here since an earlier job).

`copy_of(key, build, dest)` calls `build(base)` the first time a test module asks for `key`, keeps the
directory it returns until the session ends, and hands every caller its own `shutil.copytree` of it
at `dest`. The copy keeps modification times, and git refreshes its index against the new inodes on
the first `status`, so a copied repository reads the same as a built one. Keys are held per test
module (the module that defined `build`), as each module's own dictionary held them before.
"""
from __future__ import annotations

import atexit
import shutil
import tempfile
from pathlib import Path

_TEMPLATES = {}


def copy_of(key, build, dest):
    """Build a throwaway repository once per recipe; each caller gets its own copy of the directory."""
    slot = (build.__module__, key)
    if slot not in _TEMPLATES:
        base = Path(tempfile.mkdtemp(prefix="wt_repo_template_"))
        atexit.register(shutil.rmtree, base, ignore_errors=True)
        _TEMPLATES[slot] = build(base)
    return Path(shutil.copytree(_TEMPLATES[slot], dest, ignore=_skip_git_locks))


def _skip_git_locks(directory, names):
    """Leave git's own lock files out of a copy. Git's background maintenance holds
    `.git/objects/maintenance.lock` for a moment after a commit and removes it on its own, so a copy
    that listed the file can find it gone, and a copied lock would block git in the copy."""
    if ".git" not in Path(directory).parts:
        return []
    return [n for n in names if n.endswith(".lock")]
