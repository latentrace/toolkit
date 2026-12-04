"""ops_check's stranded-work guard (run as an earlier job's leg B, 2026-10-16).
A pull request can merge with only its first commits while more keep landing on its branch, and
that work is not canon the data/*.csv guard would see. A squash merge leaves no
ancestry link, so the check matches by content without the GitHub API: a squash on main whose files
and blobs equal the branch's own commits up to some point marks the branch's PR as merged there, and
the branch's commits after that point are stranded unless main already holds their content. Tiny git
repos under tmp_path; skips where git is unavailable."""
import contextlib
import importlib.util
import io
import pathlib
import shutil
import subprocess

import pytest

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)


def test_segments_match_a_squash_by_files_and_content():
    commits = [("a1", {"docs/brief.md"}), ("a2", {"docs/b6.md"}), ("a3", {"docs/b6.md", "tools/x.py"})]
    squashes = [("s1", "brief (#7)", frozenset({"docs/brief.md"}))]
    same = lambda s, c, files: (s, c) == ("s1", "a1")  # noqa
    matched, after = oc.squash_segments(commits, squashes, same)
    assert matched == [("s1", "brief (#7)", 0)] and after == 1
    # a second squash that carries the rest lands the branch in full
    squashes.append(("s2", "b6 (#9)", frozenset({"docs/b6.md", "tools/x.py"})))
    same2 = lambda s, c, files: (s, c) in {("s1", "a1"), ("s2", "a3")}  # noqa
    matched, after = oc.squash_segments(commits, squashes, same2)
    assert [m[0] for m in matched] == ["s1", "s2"] and after == 3
    # the same files with other content is not the branch's squash
    assert oc.squash_segments(commits, squashes, lambda s, c, f: False) == ([], 0)


def test_another_jobs_commit_on_a_shared_branch_lands_through_its_own_squash():
    """The keyboard tree's branches carry other jobs' commits (SAMPLE-ONE on the
    POL-OKAFOR branch); a squash of the same codename after the commit lands it. One before it
    does not: a squash made before the job's later commits cannot carry them."""
    squashes = [("s1", "SAMPLE-ONE: the companies (#250)", frozenset(), 200),
                ("s2", "SAMPLE-TWO: job brief (#267)", frozenset(), 100)]
    assert oc.landed_later("SAMPLE-ONE: browser brief", 150, squashes)
    assert not oc.landed_later("SAMPLE-TWO: the custodian pulls", 150, squashes)
    assert not oc.landed_later("Claude/conf lessons legb", 50, squashes)
    # a follow-on job's squash carries the work (HARBOR-DRAFT-5's round 7 landed as -PDF)
    squashes.append(("s3", "HARBOR-DRAFT-5-PDF: judge round 7 applied (#243)", frozenset(), 300))
    assert oc.landed_later("HARBOR-DRAFT-5: judge round 7 on the prose scrub applied", 250, squashes)
    assert not oc.landed_later("HARBOR-DRAFT: a shorter name is not a follow-on", 250, squashes)


def _git(cwd, *args):
    r = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
                       + list(args), cwd=str(cwd), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _commit(root, files, msg):
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", msg)
    return _git(root, "rev-parse", "HEAD").strip()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_commits_after_the_branchs_own_squash_are_stranded(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _commit(root, {"README.md": "base\n"}, "base")
    # the job's branch: its brief, then two more commits after the PR opened
    _git(root, "checkout", "-q", "-b", "claude/job-a")
    _commit(root, {"docs/brief.md": "the brief\n"}, "JOB-A: job brief")
    # main squash-merges the PR as it stood: the brief only
    _git(root, "checkout", "-q", "main")
    _commit(root, {"docs/brief.md": "the brief\n"}, "JOB-A: job brief (#7)")
    _git(root, "checkout", "-q", "claude/job-a")
    _commit(root, {"docs/b1.md": "briefing one\n"}, "JOB-A: briefing 1")
    _commit(root, {"docs/b1.md": "briefing one v2\n"}, "JOB-A: briefing 1 v2")
    # a branch landed in full, and one never opened as a PR: neither is this class
    _git(root, "checkout", "-q", "-b", "claude/job-b", "main")
    _commit(root, {"tools/y.py": "y = 1\n"}, "JOB-B: tool")
    _git(root, "checkout", "-q", "main")
    _commit(root, {"tools/y.py": "y = 1\n"}, "JOB-B: tool (#8)")
    _git(root, "checkout", "-q", "-b", "claude/job-c", "main")
    _commit(root, {"tools/z.py": "z = 1\n"}, "JOB-C: never a PR")
    _git(root, "checkout", "-q", "main")

    got = oc.stranded_work(root, "main", since_days=3650)
    assert [(b, n) for b, _s, _subj, n in got] == [("claude/job-a", 2)]
    assert got[0][2] == "JOB-A: job brief (#7)"

    monkeypatch.setattr(oc, "ROOT", root)
    monkeypatch.setattr(oc, "warnings", [])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        oc.check_stranded_work()
    assert len(oc.warnings) == 1 and "claude/job-a" in oc.warnings[0]
    assert "2 commit(s) after its PR's squash merge" in oc.warnings[0]

    # the later commits land on main by content (a second PR): quiet
    _commit(root, {"docs/b1.md": "briefing one v2\n"}, "JOB-A: briefing 1 (#9)")
    assert oc.stranded_work(root, "main", since_days=3650) == []
