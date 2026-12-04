"""tools/daily_digest.py: the queue parser, the 40-line page, and the landed test on a real scratch repository.

Frozen fixture: tests/fixtures/daily_digest/QUEUE-SAMPLE.md. The scratch repository is built under tmp_path
with its own bare origin, so nothing here reads this checkout's refs.
"""
import datetime
import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "daily_digest" / "QUEUE-SAMPLE.md"
TODAY = datetime.date(2026, 11, 23)


def _load():
    spec = importlib.util.spec_from_file_location("daily_digest_under_test", ROOT / "tools" / "daily_digest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dd = _load()


def test_parse_queue_reads_question_and_fields():
    entries = dd.parse_queue(FIXTURE.read_text(encoding="utf-8"), "QUEUE-SAMPLE")
    assert [e["question"] for e in entries] == [
        "Add python-dateutil for the FARA date fix?",
        "Push the root-of-trust patch for the Stop hook?",
        "Approve the 9 tier upgrades for the court-confirmed edges?",
    ]
    first = entries[0]
    assert first["job"] == "QUEUE-SAMPLE" and first["kind"] == "dependency" and first["date"] == "2026-11-20"
    assert first["resolve"].startswith("`py -3.13 -m pip install")
    assert [dd.is_open(e) for e in entries] == [True, False, True]


def test_parse_queue_ignores_text_outside_an_entry():
    assert dd.parse_queue("# title\n- Status: open\nprose\n", "X") == []


def test_render_leads_with_the_queue_oldest_first():
    entries = sorted((e for e in dd.parse_queue(FIXTURE.read_text(encoding="utf-8"), "QUEUE-SAMPLE") if dd.is_open(e)),
                     key=lambda e: e["date"])
    lines = dd.render(entries, [("abc1234", "2026-11-22", "A commit (#1)")], "since the last digest", [], 0, TODAY)
    assert lines[0] == "Latent Trace digest, 2026-11-23"
    assert lines[1] == "Decisions waiting on the maintainer: 2, oldest first"
    assert lines[2] == "  1. [APPROVE] QUEUE-SAMPLE, 2026-11-18 (5d): Approve the 9 tier upgrades for the court-confirmed edges?"
    assert lines[3] == '     resolve: reply "apply" in the job\'s session'
    assert "2026-11-20 (3d)" in lines[4]
    assert "Landed on main since the last digest: 1" in lines


def test_render_is_quiet_when_nothing_waits():
    lines = dd.render([], [], "in the last 24 hours", [], 0, TODAY)
    assert lines == ["Latent Trace digest, 2026-11-23",
                     "Decisions waiting on the maintainer: none",
                     "Landed on main in the last 24 hours: nothing",
                     "Open claude/ branches, not on main: none"]


def test_render_never_passes_forty_lines_and_stays_ascii():
    queue = [{"job": "J%d" % n, "question": "Do the thing — number %d?" % n, "date": "2026-11-%02d" % (n % 20 + 1),
              "resolve": "", "status": "open"} for n in range(30)]
    commits = [("%07x" % n, "2026-11-22", "Subject é " + "x" * 200) for n in range(50)]
    branches = [{"ref": "origin/claude/b%d" % n, "date": "2026-11-20", "age": 3, "sha": "abc1234"} for n in range(25)]
    lines = dd.render(queue, commits, "since the last digest", branches, 99, TODAY, fetched=False)
    assert len(lines) <= dd.MAX_LINES == 40
    assert all(line.isascii() for line in lines)
    assert "fetch failed" in lines[0]
    assert any(line.startswith("  ... and 22 more in docs/queue/") for line in lines)
    assert any("not stated; see docs/queue/J0.md" in line for line in lines)
    assert max(len(line) for line in lines if line.startswith("  0")) < 140


def test_render_cuts_at_the_cap():
    queue = [{"job": "J", "question": "Q%d?" % n, "date": "2026-11-01", "resolve": "r", "status": "open"} for n in range(8)]
    lines = dd.render(queue, [], "x", [], 0, TODAY, max_lines=6)
    assert len(lines) == 6 and lines[-1] == "... cut at 6 lines"


def _git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org",
                        "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"] + list(args),
                       capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _write(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture(scope="module")
def scratch(tmp_path_factory):
    """A clone whose origin holds main, a squash-landed branch, an open branch with a queue entry, and a
    branch that answers an entry main still shows open."""
    tmp_path = tmp_path_factory.mktemp("digest_repo")
    origin = tmp_path / "origin.git"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True)
    subprocess.run(["git", "clone", str(origin), str(repo)], check=True, capture_output=True)
    _git(repo, "checkout", "-b", "main")
    _write(repo, "a.txt", "one\n")
    _write(repo, "docs/queue/README.md", "## Not an entry\n- Status: open\n")
    _write(repo, "docs/queue/OLD-JOB.md", "## Rotate the key?\n- Status: open\n- Date: 2026-11-10\n- Resolve: rotate it\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "base")
    _git(repo, "push", "origin", "main")
    base = _git(repo, "rev-parse", "HEAD")
    # a branch whose change then lands on main as a different commit (a squash merge)
    _git(repo, "checkout", "-b", "claude/landed")
    _write(repo, "b.txt", "two\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "work on b")
    _git(repo, "push", "origin", "claude/landed")
    _git(repo, "checkout", "main")
    _write(repo, "b.txt", "two\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "Squash of b (#1)")
    _git(repo, "push", "origin", "main")
    # an open branch that parks a question
    _git(repo, "checkout", "-b", "claude/open", base)
    _write(repo, "c.txt", "three\n")
    _write(repo, "docs/queue/NEW-JOB.md", "## Approve the apply?\n- Status: open\n- Date: 2026-11-22\n- Resolve: say apply\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "work on c")
    _git(repo, "push", "origin", "claude/open")
    # an open branch that answers main's old entry
    _git(repo, "checkout", "-b", "claude/answers", base)
    _write(repo, "docs/queue/OLD-JOB.md", "## Rotate the key?\n- Status: yes 2026-11-23\n- Date: 2026-11-10\n- Resolve: rotate it\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "answer")
    _git(repo, "push", "origin", "claude/answers")
    _git(repo, "checkout", "main")
    _git(repo, "fetch", "origin")
    return repo, base


def test_a_squash_landed_branch_is_not_open(scratch):
    repo, _ = scratch
    today = datetime.date.today()
    recent, older = dd.open_branches(dd.make_runner(repo), today)
    assert [b["ref"] for b in recent] == ["origin/claude/answers", "origin/claude/open"]
    assert older == 0
    recent, older = dd.open_branches(dd.make_runner(repo), today + datetime.timedelta(days=30))
    assert recent == [] and older == 3


def test_queue_reads_open_branches_and_an_answer_on_any_ref_closes_the_entry(scratch):
    repo, _ = scratch
    run = dd.make_runner(repo)
    assert [e["job"] for e in dd.queue_entries(run, ["origin/main"])] == ["OLD-JOB"]
    refs = ["origin/main", "origin/claude/answers", "origin/claude/open"]
    assert [(e["job"], e["question"]) for e in dd.queue_entries(run, refs)] == [("NEW-JOB", "Approve the apply?")]


def test_landed_counts_from_the_last_digest_commit(scratch):
    repo, base = scratch
    run = dd.make_runner(repo)
    rows, label = dd.landed(run, base)
    assert label == "since the last digest" and [r[2] for r in rows] == ["Squash of b (#1)"]
    rows, label = dd.landed(run, "0" * 40)
    assert label == "in the last 24 hours" and len(rows) == 2


def test_main_writes_only_under_its_out_dir_and_dry_run_writes_nothing(scratch, tmp_path, capsys):
    repo, _ = scratch
    out = tmp_path / "digest"
    assert dd.main(["--repo", str(repo), "--no-fetch", "--dry-run", "--out-dir", str(out)]) == 0
    assert not out.exists()
    first = capsys.readouterr().out
    assert "Decisions waiting on the maintainer: 1, oldest first" in first and "NEW-JOB" in first
    assert dd.main(["--repo", str(repo), "--no-fetch", "--out-dir", str(out)]) == 0
    capsys.readouterr()
    assert sorted(p.name for p in out.iterdir()) == ["%s.txt" % datetime.date.today().isoformat(), "state.json"]
    assert dd.main(["--repo", str(repo), "--no-fetch", "--out-dir", str(out)]) == 0
    assert "Landed on main since the last digest: nothing" in capsys.readouterr().out
    assert _git(repo, "status", "--porcelain") == ""


def test_main_says_so_outside_a_repository(tmp_path, capsys):
    assert dd.main(["--repo", str(tmp_path), "--no-fetch", "--dry-run"]) == 2
    assert "not a git repository" in capsys.readouterr().out
