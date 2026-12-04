"""Tests for tools/id_collision_sweep.py - the backward-looking half of the branch-collision guard.

The guard (`wt.security.stranded_id`) refuses an apply whose new ids are already committed
elsewhere. It looks forward only, so this tool answers the other question: has any id space
already forked?

The hard part is not finding differences - it is NOT crying wolf. No filter at all flags every
stale branch that carries an older state of a row, and an ancestry filter flags the same
branches where a repository squash-merges, since a merged branch's commits are never
ancestors of main. What separates a fork from a repair is WHEN the id was born: flag only ids
absent at the merge base.

Pure-ish: throwaway git repos in tmp_path. No live-repo read, no network.
"""
import importlib.util
import pathlib
import shutil
import subprocess

import pytest

_TOOL = pathlib.Path(__file__).resolve().parents[1] / "tools" / "id_collision_sweep.py"
_spec = importlib.util.spec_from_file_location("id_collision_sweep", _TOOL)
sw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sw)

HDR = "id,name\n"


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo)] + list(args),
                          capture_output=True, text=True, check=True).stdout


def _commit(repo, text, msg):
    (repo / "data" / "documents_v2.csv").write_text(text, encoding="utf-8")
    _git(repo, "add", "data/documents_v2.csv")
    _git(repo, "commit", "-q", "-m", msg)


@pytest.fixture(scope="module")
def _repo_template(tmp_path_factory):
    """The base repository, built once. Each test works in its own copy."""
    tmp_path = tmp_path_factory.mktemp("id_collision")
    r = tmp_path / "r"
    (r / "data").mkdir(parents=True)
    _git(tmp_path, "init", "-q", str(r))
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    _commit(r, HDR + "S90001,base row\n", "base")
    return r


@pytest.fixture
def repo(tmp_path, _repo_template):
    return pathlib.Path(shutil.copytree(_repo_template, tmp_path / "r"))


# --- identity_map: what the comparison is actually over -------------------------

def test_identity_map_keys_on_id_and_values_on_the_identity_column():
    m = sw.identity_map(HDR + "S90001,a name\n", "documents_v2.csv")
    assert m == {"S90001": ("a name",)}


def test_identity_map_uses_edge_id_and_the_edge_triple():
    text = ("edge_id,source,target,relationship_canonical\n"
            "E1,O1,O2,DONATED_TO\n")
    assert sw.identity_map(text, "edges_v2.csv") == {"E1": ("O1", "O2", "DONATED_TO")}


def test_a_notes_only_difference_is_invisible_to_the_comparison():
    """A stamp must never read as a fork: notes are not an identity column."""
    a = sw.identity_map("id,name,notes\nS90001,same name,first note\n", "documents_v2.csv")
    b = sw.identity_map("id,name,notes\nS90001,same name,second note\n", "documents_v2.csv")
    assert a == b


# --- the discriminator ----------------------------------------------------------

def test_flags_the_same_new_id_minted_independently_by_two_branches(repo):
    """THE REAL CASE: a pair of earlier jobs both minted S90763."""
    _git(repo, "checkout", "-q", "-b", "lane-a")
    _commit(repo, HDR + "S90001,base row\nS90763,the Printwell briefing\n", "lane a mints S90763")
    _git(repo, "checkout", "-q", "-")
    _git(repo, "checkout", "-q", "-b", "lane-b")
    _git(repo, "reset", "-q", "--hard", "HEAD~0")
    _commit(repo, HDR + "S90001,base row\nS90763,a Holland and Knight FARA filing\n", "lane b mints S90763")
    # HEAD is lane-b; lane-a is the other lane
    findings, skipped, behind = sw.sweep(["lane-a"], str(repo))
    assert [f["id"] for f in findings] == ["S90763"]
    assert behind == 0


def test_does_not_flag_a_repair_of_a_row_that_existed_at_the_merge_base(repo):
    """The E91147 shape: one side corrected a pre-existing row. A repair is not a fork."""
    _commit(repo, HDR + "S90001,base row\nE91147,wrong target\n", "both sides share this")
    _git(repo, "checkout", "-q", "-b", "stale")
    _git(repo, "checkout", "-q", "-")
    _commit(repo, HDR + "S90001,base row\nE91147,target corrected\n", "HEAD repairs it")
    findings, skipped, behind = sw.sweep(["stale"], str(repo))
    assert findings == []
    assert behind == 1  # counted and reported, never silently dropped


def test_an_identical_file_is_not_compared_at_all(repo):
    _git(repo, "checkout", "-q", "-b", "twin")
    _git(repo, "checkout", "-q", "-")
    findings, skipped, behind = sw.sweep(["twin"], str(repo))
    assert (findings, skipped, behind) == ([], [], 0)


def test_unrelated_history_is_reported_as_skipped_never_as_clean(repo, tmp_path):
    """No merge base means the sweep cannot judge; it must SAY so, not report a clean zero."""
    other = tmp_path / "o"
    (other / "data").mkdir(parents=True)
    _git(tmp_path, "init", "-q", str(other))
    _git(other, "config", "user.email", "t@t")
    _git(other, "config", "user.name", "t")
    _commit(other, HDR + "S90763,some other lane's row\n", "unrelated root")
    _git(repo, "remote", "add", "other", str(other))
    _git(repo, "fetch", "-q", "other")
    findings, skipped, behind = sw.sweep(["other/" + _default_branch(other)], str(repo))
    assert findings == []
    assert skipped and skipped[0][2] == "no merge base"


def _default_branch(repo):
    return _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
