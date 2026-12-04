"""ops_check.check_main_provenance, the keyboard stand-in for CI's main-push-provenance job
(SAMPLE-JOB 2026-10-19). Throwaway repositories under tmp_path: a squash
commit passes, a direct commit without (#N) warns, a rewound origin/main warns and keeps warning
until the old head is back. The last-seen record goes to the folder WT_GATE_FIRINGS_ROOT names,
pointed at tmp_path here, so no test writes the real work/."""
import contextlib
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


def _git(cwd, *args):
    r = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
                       + list(args), cwd=str(cwd), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _commit(root, msg, name="f.txt"):
    (root / name).write_text(msg + "\n", encoding="utf-8")
    _git(root, "add", name)
    _git(root, "commit", "-qm", msg)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def _repo_template(tmp_path_factory):
    """main with its start commit, built once. Each test works in its own copy."""
    root = tmp_path_factory.mktemp("provenance") / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    return root, _commit(root, "Merge branch 'main' of the remote")


@pytest.fixture
def repo(tmp_path, monkeypatch, _repo_template):
    template, start = _repo_template
    root = pathlib.Path(shutil.copytree(template, tmp_path / "repo"))
    monkeypatch.setattr(oc, "ROOT", root)
    monkeypatch.setattr(oc, "warnings", [])
    monkeypatch.setattr(oc, "MAIN_PROVENANCE_START", start)
    monkeypatch.setenv("WT_GATE_FIRINGS_ROOT", str(tmp_path / "firings"))
    return root


def _push(root, sha):
    """What a fetch does to the local ref after a push to main."""
    _git(root, "update-ref", "refs/remotes/origin/main", sha)


def _run():
    before = len(oc.warnings)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        oc.check_main_provenance()
    return buf.getvalue(), oc.warnings[before:]


def _recorded(tmp_root):
    return json.loads((tmp_root / "firings" / "work" / oc.MAIN_PROVENANCE_STATE)
                      .read_text(encoding="utf-8"))["head"]


@needs_git
def test_a_squash_commit_passes_and_records_the_head(repo):
    head = _commit(repo, "SAMPLE-JOB: the keyboard stand-ins (#288)")
    _push(repo, head)
    out, warns = _run()
    assert warns == []
    assert "squash-merged" in out and "first run, head recorded" in out
    assert _recorded(repo.parent) == head
    nxt = _commit(repo, "NEXT-JOB: the next one (#289)")
    _push(repo, nxt)
    out, warns = _run()
    assert warns == [] and "never moved backwards" in out
    assert _recorded(repo.parent) == nxt


@needs_git
def test_a_direct_commit_without_the_suffix_warns(repo):
    _commit(repo, "JOB-A: landed through a pull request (#10)")
    direct = _commit(repo, "hotfix straight to main")
    _push(repo, direct)
    _out, warns = _run()
    assert len(warns) == 1
    assert "1 first-parent commit(s)" in warns[0] and direct[:9] in warns[0]
    assert "hotfix straight to main" in warns[0] and "MAIN_PROVENANCE_START" in warns[0]


@needs_git
def test_a_merge_of_main_on_the_first_parent_line_warns(repo):
    """The 'Merge branch main' shape: a two-parent commit with no (#N)."""
    _git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, "side work", name="side.txt")
    _git(repo, "checkout", "-q", "main")
    _commit(repo, "JOB-B: a squash (#11)")
    _git(repo, "merge", "-q", "--no-ff", "-m", "Merge branch 'side'", "side")
    _push(repo, _git(repo, "rev-parse", "HEAD"))
    _out, warns = _run()
    assert len(warns) == 1 and "Merge branch 'side'" in warns[0]
    assert "side work" not in warns[0]     # first-parent only: the merged branch's own commits are not main's


@needs_git
def test_a_rewound_main_warns_until_the_old_head_returns(repo):
    first = _commit(repo, "JOB-C: one (#12)")
    second = _commit(repo, "JOB-D: two (#13)")
    _push(repo, second)
    assert _run()[1] == []
    _push(repo, first)                     # main force-pushed back one commit, then fetched
    _out, warns = _run()
    assert len(warns) == 1 and "moved BACKWARDS" in warns[0]
    assert second[:9] in warns[0] and first[:9] in warns[0]
    assert _recorded(repo.parent) == second          # the record holds: the WARN repeats
    assert len(_run()[1]) == 1
    _push(repo, second)                    # the old head is back on main: quiet again
    assert _run()[1] == []


@needs_git
def test_a_recorded_head_unknown_to_the_clone_warns(repo):
    """A force-push and a gc can leave the recorded commit absent: merge-base exits 128, not 1."""
    head = _commit(repo, "JOB-E: three (#14)")
    _push(repo, head)
    state = repo.parent / "firings" / "work" / oc.MAIN_PROVENANCE_STATE
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"head": "ab" * 20}), encoding="utf-8")
    _out, warns = _run()
    assert len(warns) == 1 and "moved BACKWARDS" in warns[0] and "ababababa" in warns[0]


@needs_git
def test_a_main_that_no_longer_descends_from_the_start_warns(repo):
    _git(repo, "checkout", "-q", "--orphan", "rewritten")
    head = _commit(repo, "a rewritten history (#99)")
    _push(repo, head)
    _out, warns = _run()
    assert len(warns) == 1 and "no longer descends" in warns[0]


@needs_git
def test_no_origin_main_or_no_start_commit_skips_cleanly(repo, monkeypatch):
    out, warns = _run()
    assert warns == [] and "no origin/main ref here" in out
    head = _commit(repo, "an unsquashed commit")
    _push(repo, head)
    monkeypatch.setattr(oc, "MAIN_PROVENANCE_START", "cd" * 20)   # a shallow clone lacks the start
    out, warns = _run()
    assert warns == [] and "start commit not in this clone" in out


@needs_git
def test_the_record_lives_in_the_main_checkouts_work_for_every_worktree(repo, tmp_path, monkeypatch):
    monkeypatch.delenv("WT_GATE_FIRINGS_ROOT")
    wt = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", str(wt), "-b", "claude/job")
    expected = (repo / "work" / oc.MAIN_PROVENANCE_STATE).resolve()
    assert oc.main_provenance_state_path(wt).resolve() == expected
    assert oc.main_provenance_state_path(repo).resolve() == expected


def test_unsquashed_commits_reads_only_the_trailing_suffix():
    lines = ["a1\tJOB: done (#204)", "b2\tJOB: mentions (#5) mid-subject", "c3\tMerge branch 'main'",
             "d4\tJOB: trailing space (#7) ", ""]
    assert oc.unsquashed_commits(lines) == [("b2", "JOB: mentions (#5) mid-subject"),
                                             ("c3", "Merge branch 'main'")]
