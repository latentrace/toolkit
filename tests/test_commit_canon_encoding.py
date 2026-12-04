"""commit_canon reads git output as UTF-8, and the Tier-B token binds the staged diff's raw bytes.

On Windows the locale codec is cp1252, which leaves 0x81, 0x8d, 0x8f,
0x90 and 0x9d undefined, and UTF-8 canon carries those as continuation bytes. The hash reads the
raw bytes of the staged diff, so no
locale codec or newline translation sits between the diff and the token, and two diffs that differ
in any byte never share a hash.

no live data: a throwaway git repo under tmp_path; commit_canon loaded by path.
"""
import hashlib
import importlib.util
import pathlib
import subprocess

import pytest

from tests.repo_copy import copy_of

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("commit_canon_enc", _ROOT / "tools" / "commit_canon.py")
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)

# U+0421 U+0438 U+0441 ... (Cyrillic, d1 81), U+010D (c4 8d), U+201D (e2 80 9d): each holds a
# byte cp1252 leaves undefined.
NAME = b"\xd0\xa1\xd0\xb8\xd1\x81\xd1\x82\xd0\xb5\xd0\xbc\xd0\xb0 \xc4\x8dlen \xe2\x80\x9dq\xe2\x80\x9d"


def _g(repo, *args):
    return subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True,
                          check=True).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repo with data/nodes_v2.csv committed, ROOT pointed at it."""
    root = copy_of("base", _build_repo, tmp_path / "repo")
    monkeypatch.setattr(cc, "ROOT", root)
    return root


def _build_repo(root):
    (root / "data").mkdir()
    _g(root, "init", "-q")
    _g(root, "config", "user.email", "t@t")
    _g(root, "config", "user.name", "t")
    _g(root, "config", "commit.gpgsign", "false")
    (root / "data" / "nodes_v2.csv").write_bytes(b"id,name\nO1,A\n")
    _g(root, "add", "data/nodes_v2.csv")
    _g(root, "commit", "-q", "-m", "base")
    return root


def _stage(repo, name_bytes):
    (repo / "data" / "nodes_v2.csv").write_bytes(b"id,name\nO1,A\nO2," + name_bytes + b"\n")
    _g(repo, "add", "data/nodes_v2.csv")


def test_git_reads_a_staged_diff_with_non_cp1252_bytes(repo):
    _stage(repo, NAME)
    out = cc._git(["diff", "--staged"])
    assert out is not None, "the stream was lost to a decode error"
    assert NAME.decode("utf-8") in out


def test_token_hash_binds_the_raw_staged_diff_bytes(repo):
    _stage(repo, NAME)
    raw = _g(repo, "diff", "--staged")
    assert cc._staged_diff_hash() == hashlib.sha256(raw).hexdigest()


def test_token_hash_separates_diffs_that_differ_only_in_undecodable_bytes(repo):
    _stage(repo, b"x \x8d")
    h1 = cc._staged_diff_hash()
    _stage(repo, b"x \x8f")
    assert cc._staged_diff_hash() != h1


def test_git_failure_message_reaches_stderr_as_ascii(repo, capsys):
    """A non-ASCII path in git's error arrives in the message, escaped so a cp1252 stderr
    can print it."""
    missing = "HEAD:data/" + NAME.decode("utf-8") + ".csv"
    with pytest.raises(SystemExit) as e:
        cc._git(["show", missing])
    assert e.value.code == 3
    err = capsys.readouterr().err
    assert err.startswith("git show ") and err.isascii()
