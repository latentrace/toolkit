"""The post-commit digest must survive a canon commit whose diff carries non-ASCII bytes.

As for the branch scan (test_stranded_id_encoding.py): `_git` reads git output as UTF-8,
whatever the locale codec. On Windows the locale codec is cp1252, which leaves
0x81, 0x8d, 0x8f, 0x90 and 0x9d undefined, and UTF-8 canon carries those as continuation bytes.
The digest line, the phone notify and the commit-scope tripwire must all run on such a commit.

Pure-ish: builds a throwaway git repo in tmp_path. No live-repo read, no network.
"""
import hashlib
import subprocess

from wt.security import post_commit_digest

# U+0441 (d1 81), U+010D (c4 8d), U+201D (e2 80 9d): each holds a byte cp1252 leaves undefined.
NAME = "\u041f\u0440\u0438\u043c\u0435\u0440 \u010dlen \u201dquoted\u201d".encode("utf-8")


def _git(cwd, *args):
    r = subprocess.run(["git"] + list(args), cwd=str(cwd), capture_output=True)
    assert r.returncode == 0, "git %s failed: %r" % (" ".join(args), r.stderr)
    return r.stdout


def _canon_commit_with_non_cp1252_bytes(tmp_path):
    repo = tmp_path / "repo"
    (repo / "data").mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "commit.gpgsign", "false")
    nodes = repo / "data" / "nodes_v2.csv"
    nodes.write_bytes(b"id,schema,name\nO1,Organization,A\n")
    _git(repo, "add", "data/nodes_v2.csv")
    _git(repo, "commit", "-q", "-m", "baseline")
    nodes.write_bytes(b"id,schema,name\nO1,Organization,A\nO2,Organization," + NAME + b"\n")
    _git(repo, "add", "data/nodes_v2.csv")
    _git(repo, "commit", "-q", "-m", "add O2")
    return repo


def test_gather_reads_a_canon_diff_with_non_cp1252_bytes(tmp_path):
    repo = _canon_commit_with_non_cp1252_bytes(tmp_path)
    meta = post_commit_digest.gather("HEAD", repo=str(repo))
    assert meta["files"] == ["data/nodes_v2.csv"]
    assert meta["rows_added"] == 1
    assert meta["rows_changed"] == 0


def test_diff_hash_is_over_the_real_diff_bytes(tmp_path):
    """UTF-8 decode then UTF-8 encode round-trips valid canon, so the hash pins the bytes git
    wrote, not a locale-dependent re-encoding of them."""
    repo = _canon_commit_with_non_cp1252_bytes(tmp_path)
    raw = _git(repo, "show", "--format=", "HEAD")
    meta = post_commit_digest.gather("HEAD", repo=str(repo))
    assert meta["diff_hash"] == hashlib.sha256(raw).hexdigest()[:16]
