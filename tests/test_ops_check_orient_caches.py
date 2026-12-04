"""The two caches that took orient from about a minute to seconds.

The stranded-canon scan keeps only zeros: a branch tip that added no canon commit beyond a commit
HEAD still contains. A tip that carries a canon commit is counted on every run, so the cache can
make the scan faster and cannot make it quieter. The work/ count stands for a week.
Root script, loaded by path (repo idiom)."""
import contextlib
import datetime
import importlib.util
import io
import json
import pathlib
import shutil
import subprocess

import pytest

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not available")


# --- known_zero_tips (pure) --------------------------------------------------

def test_a_saved_zero_is_skipped_while_its_anchor_is_an_ancestor():
    assert oc.known_zero_tips({"t1": "a1", "t2": "a1"}, ["t1", "t2", "t3"], lambda a: True) == {"t1", "t2"}


def test_a_saved_zero_is_recounted_when_its_anchor_left_head():
    """A reset or a rebase can drop the anchor from HEAD's history; the zero was counted against a
    commit HEAD no longer contains, so it says nothing about HEAD."""
    assert oc.known_zero_tips({"t1": "gone"}, ["t1"], lambda a: False) == set()


def test_a_tip_never_counted_is_never_skipped():
    assert oc.known_zero_tips({}, ["t1"], lambda a: True) == set()
    assert oc.known_zero_tips({"other": "a1"}, ["t1"], lambda a: True) == set()


def test_each_anchor_is_asked_once():
    asked = []

    def is_ancestor(anchor):
        asked.append(anchor)
        return anchor == "a1"

    saved = {"t1": "a1", "t2": "a1", "t3": "a2", "t4": "a2"}
    assert oc.known_zero_tips(saved, ["t1", "t2", "t3", "t4"], is_ancestor) == {"t1", "t2"}
    assert sorted(asked) == ["a1", "a2"]


# --- the scan, end to end ----------------------------------------------------

def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        + list(args), cwd=str(cwd), capture_output=True, text=True)


def _write_canon(root, extra=""):
    d = root / "data"
    d.mkdir(exist_ok=True)
    for f in oc.CANONICAL:
        (d / f).write_text("id,val\n" + extra, encoding="utf-8")


def _run(root):
    before = len(oc.warnings)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        oc.check_stranded_canon()
    return buf.getvalue(), oc.warnings[before:]


@pytest.fixture(scope="module")
def _repo_template(tmp_path_factory):
    """main with canon; `quiet` adds a note and no canon; `strand` adds one canon commit. Built once."""
    root = tmp_path_factory.mktemp("orient_caches") / "repo"
    root.mkdir()
    if _git(root, "init", "-q", "-b", "main").returncode != 0:
        pytest.skip("git init unsupported here")
    _write_canon(root)
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base canon")
    _git(root, "checkout", "-q", "-b", "quiet")
    (root / "note.txt").write_text("a note\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "a note, no canon")
    _git(root, "checkout", "-q", "main")
    _git(root, "checkout", "-q", "-b", "strand")
    _write_canon(root, extra="X1,1\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "strand +1 canon")
    _git(root, "checkout", "-q", "main")
    return root


@pytest.fixture
def repo(tmp_path, monkeypatch, _repo_template):
    """A test's own copy of the built repository."""
    root = pathlib.Path(shutil.copytree(_repo_template, tmp_path / "repo"))
    monkeypatch.setattr(oc, "ROOT", root)
    monkeypatch.setattr(oc, "warnings", [])
    monkeypatch.setenv("WT_GATE_FIRINGS_ROOT", str(tmp_path / "state"))
    return root


def _tip(root, ref):
    return _git(root, "rev-parse", ref).stdout.strip()


@needs_git
def test_the_cache_keeps_the_quiet_tip_and_never_the_stranded_one(repo):
    _out, warns = _run(repo)
    assert len(warns) == 1 and "strand" in warns[0] and "1 branch(es)" in warns[0]
    doc = json.loads(oc.stranded_zero_cache_path().read_text(encoding="utf-8"))
    assert _tip(repo, "quiet") in doc["zero"]
    assert _tip(repo, "strand") not in doc["zero"]
    # the second run reads the cache and says the same thing
    _out, warns = _run(repo)
    assert len(warns) == 1 and "strand" in warns[0] and "1 branch(es)" in warns[0]


@needs_git
def test_a_cached_branch_that_gains_a_canon_commit_is_seen(repo):
    _run(repo)                                   # caches quiet's tip as a zero
    _git(repo, "checkout", "-q", "quiet")
    _write_canon(repo, extra="Y1,1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "quiet now carries canon")
    _git(repo, "checkout", "-q", "main")
    _out, warns = _run(repo)
    assert len(warns) == 1 and "2 branch(es)" in warns[0]
    assert "quiet" in warns[0] and "strand" in warns[0]


@needs_git
def test_a_planted_zero_for_the_stranded_tip_is_ignored_when_its_anchor_is_not_in_head(repo):
    """The planted fault: a cache that calls the stranded tip a zero. Its anchor is the stranded
    commit itself, which HEAD does not contain, so the tip is counted again and the WARN stands."""
    strand = _tip(repo, "strand")
    path = oc.stranded_zero_cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    paths = ["data/" + f for f in oc.CANONICAL]
    path.write_text(json.dumps({"paths": paths, "zero": {strand: strand}}), encoding="utf-8")
    _out, warns = _run(repo)
    assert len(warns) == 1 and "strand" in warns[0]


@needs_git
def test_a_cache_written_for_other_canon_paths_is_discarded(repo):
    strand = _tip(repo, "strand")
    path = oc.stranded_zero_cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"paths": ["data/other.csv"], "zero": {strand: _tip(repo, "main")}}),
                    encoding="utf-8")
    _out, warns = _run(repo)
    assert len(warns) == 1 and "strand" in warns[0]


# --- work_size_reading (pure) ------------------------------------------------

TODAY = datetime.date(2026, 11, 9)


def _saved(date, root="R"):
    return {root: {"date": date, "files": 12, "mb": 7 / 2, "kept": 4}}


def test_a_count_from_this_week_is_read_back():
    assert oc.work_size_reading(_saved("2026-11-03"), "R", TODAY) == (12, 7 / 2, 4, "2026-11-03")


def test_a_count_a_week_old_is_taken_again():
    assert oc.work_size_reading(_saved("2026-11-02"), "R", TODAY) is None


def test_a_count_from_the_future_or_another_tree_is_not_trusted():
    assert oc.work_size_reading(_saved("2026-11-10"), "R", TODAY) is None
    assert oc.work_size_reading(_saved("2026-11-08", root="elsewhere"), "R", TODAY) is None


def test_a_malformed_record_costs_a_count_and_nothing_else():
    for bad in (None, [], {"R": "x"}, {"R": {"date": "soon"}}, {"R": {"date": "2026-11-08"}}):
        assert oc.work_size_reading(bad, "R", TODAY) is None


def test_a_cache_that_is_valid_json_and_not_a_mapping_is_no_cache():
    """A nonempty list, a string or a number parses as JSON and has no ``.get``; the read
    returns None for it, so no AttributeError leaves the check's handler and stops the checks after it."""
    for bad in ([1], ["R"], "R", 7, 7 / 2, True):
        assert oc.work_size_reading(bad, "R", TODAY) is None


def test_the_work_count_survives_a_cache_file_holding_a_list(tmp_path, monkeypatch):
    root = tmp_path / "tree"
    (root / "work").mkdir(parents=True)
    (root / "work" / "note.txt").write_text("x", encoding="utf-8")
    state = tmp_path / "state"
    (state / "work").mkdir(parents=True)
    (state / "work" / oc.WORK_SIZE_CACHE).write_text("[1, 2]", encoding="utf-8")
    monkeypatch.setattr(oc, "ROOT", root)
    monkeypatch.setattr(oc, "warnings", [])
    monkeypatch.setenv("WT_GATE_FIRINGS_ROOT", str(state))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        oc.check_work_size()
    assert "work/ holds 1 untracked scratch files" in buf.getvalue()
    saved = json.loads((state / "work" / oc.WORK_SIZE_CACHE).read_text(encoding="utf-8"))
    assert saved[str(root)]["files"] == 1
