"""the installed skill store takes only skill text on origin/main.

`tools/sync_skills.py` copies a repo skill into the store only when its working-tree SKILL.md is
byte-identical to the blob on origin/main. A differing file is HELD, never installed, unless the
session runs with WT_SKILL_SYNC_WORKTREE=1, and every copy the override makes prints OVERRIDE. Orient
names each installed skill whose text differs from origin/main (`sync_skills.provenance_lines`).
no live data: a scratch git repository and a fake store under tmp_path; the live store is never read.
"""
import importlib.util
import pathlib
import subprocess

import pytest
from tests.repo_copy import copy_of

_ROOT = pathlib.Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("sync_skills_main_only", _ROOT / "tools" / "sync_skills.py")
ss = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ss)

MAIN_TEXT = "# Alpha\n\nThe reviewed text.\n\n## What this misses\n\n- one thing\n"
EDIT_TEXT = MAIN_TEXT + "- an unreviewed line an agent wrote\n"
STALE = b"# Alpha\n\nan older install\n"
OVERRIDE_ENV = "WT_SKILL_SYNC_WORKTREE"    # the contract's name, pinned here rather than imported


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def _repo(tmp_path, skills, main_ref=True):
    return copy_of((tuple(sorted(skills.items())), main_ref), lambda base: _build_repo(base, skills, main_ref),
                    tmp_path / "repo")


def _build_repo(tmp_path, skills, main_ref=True):
    """A repository whose `skills/<name>/SKILL.md` files are committed and, with main_ref, pointed at
    by refs/remotes/origin/main. `* -text` as in the real repository: no line-ending conversion."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "canary@example.org")
    _git(repo, "config", "user.name", "canary")
    (repo / ".gitattributes").write_text("* -text\n", encoding="utf-8")
    for name, text in skills.items():
        p = repo / "skills" / name / "SKILL.md"
        p.parent.mkdir(parents=True)
        p.write_bytes(text.encode("utf-8"))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    if main_ref:
        _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return repo


def _store(tmp_path, installed):
    """A fake installed store, shaped `<base>/<uuid>/skills/<name>/SKILL.md`."""
    base = tmp_path / "store"
    for name, data in installed.items():
        p = base / "0000-uuid" / "skills" / name / "SKILL.md"
        p.parent.mkdir(parents=True)
        p.write_bytes(data)
    return base


def _installed(base, name):
    return (base / "0000-uuid" / "skills" / name / "SKILL.md").read_bytes()


@pytest.fixture
def wire(monkeypatch):
    monkeypatch.delenv(OVERRIDE_ENV, raising=False)

    def _wire(repo, base):
        monkeypatch.setattr(ss, "REPO_SKILLS", repo / "skills")
        monkeypatch.setattr(ss, "_store_base", lambda: base)
    return _wire


# ---------------------------------------------------------------- the sync

def test_a_working_tree_equal_to_main_installs(tmp_path, wire, capsys):
    repo = _repo(tmp_path, {"alpha": MAIN_TEXT})
    base = _store(tmp_path, {"alpha": STALE})
    wire(repo, base)
    assert ss.main() == 0
    assert _installed(base, "alpha") == MAIN_TEXT.encode("utf-8")
    assert "SYNCED repo->installed: alpha" in capsys.readouterr().out


def test_a_working_tree_edit_is_held_and_never_installed(tmp_path, wire, capsys):
    repo = _repo(tmp_path, {"alpha": MAIN_TEXT})
    (repo / "skills" / "alpha" / "SKILL.md").write_bytes(EDIT_TEXT.encode("utf-8"))
    base = _store(tmp_path, {"alpha": STALE})
    wire(repo, base)
    assert ss.main() == 0
    assert _installed(base, "alpha") == STALE
    out = capsys.readouterr().out
    assert "sync_skills: HELD alpha (working tree differs from origin/main; not installed)" in out
    assert "SYNCED" not in out


def test_the_override_installs_the_working_tree_and_prints_override(tmp_path, wire, monkeypatch, capsys):
    repo = _repo(tmp_path, {"alpha": MAIN_TEXT})
    (repo / "skills" / "alpha" / "SKILL.md").write_bytes(EDIT_TEXT.encode("utf-8"))
    base = _store(tmp_path, {"alpha": STALE})
    wire(repo, base)
    monkeypatch.setenv(OVERRIDE_ENV, "1")
    assert ss.main() == 0
    assert _installed(base, "alpha") == EDIT_TEXT.encode("utf-8")
    out = capsys.readouterr().out
    assert "sync_skills: OVERRIDE alpha" in out
    assert "HELD" not in out


def test_a_skill_absent_on_main_is_held(tmp_path, wire, capsys):
    repo = _repo(tmp_path, {"alpha": MAIN_TEXT})
    new = repo / "skills" / "beta" / "SKILL.md"           # written on a branch, never merged
    new.parent.mkdir(parents=True)
    new.write_bytes(MAIN_TEXT.encode("utf-8"))
    base = _store(tmp_path, {"alpha": MAIN_TEXT.encode("utf-8"), "beta": STALE})
    wire(repo, base)
    assert ss.main() == 0
    assert _installed(base, "beta") == STALE
    assert "sync_skills: HELD beta (working tree differs from origin/main; not installed)" in capsys.readouterr().out


def test_no_reachable_main_prints_one_line_and_installs_nothing(tmp_path, wire, capsys):
    repo = _repo(tmp_path, {"alpha": MAIN_TEXT}, main_ref=False)
    base = _store(tmp_path, {"alpha": STALE})
    wire(repo, base)
    assert ss.main() == 0
    assert _installed(base, "alpha") == STALE
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "origin/main" in ln]
    assert len(lines) == 1 and "installed nothing" in lines[0]


# ---------------------------------------------------------------- orient's provenance lines

def test_provenance_names_each_installed_skill_that_differs_from_main(tmp_path, wire):
    repo = _repo(tmp_path, {"alpha": MAIN_TEXT, "beta": MAIN_TEXT})
    base = _store(tmp_path, {"alpha": MAIN_TEXT.encode("utf-8"),
                             "beta": EDIT_TEXT.encode("utf-8"),      # the planted drift
                             "docx": b"a skill the repo does not own\n"})
    wire(repo, base)
    lines = ss.provenance_lines()
    assert len(lines) == 1
    assert "beta" in lines[0] and "differs from origin/main" in lines[0]


def test_provenance_prints_nothing_when_every_installed_skill_matches(tmp_path, wire):
    repo = _repo(tmp_path, {"alpha": MAIN_TEXT})
    base = _store(tmp_path, {"alpha": MAIN_TEXT.encode("utf-8")})
    wire(repo, base)
    assert ss.provenance_lines() == []


def test_provenance_names_an_installed_repo_skill_absent_on_main(tmp_path, wire):
    repo = _repo(tmp_path, {"alpha": MAIN_TEXT})
    new = repo / "skills" / "beta" / "SKILL.md"
    new.parent.mkdir(parents=True)
    new.write_bytes(MAIN_TEXT.encode("utf-8"))
    base = _store(tmp_path, {"alpha": MAIN_TEXT.encode("utf-8"), "beta": MAIN_TEXT.encode("utf-8")})
    wire(repo, base)
    lines = ss.provenance_lines()
    assert len(lines) == 1 and "beta" in lines[0] and "absent on origin/main" in lines[0]


def test_provenance_says_the_check_did_not_run_without_a_store_or_a_main(tmp_path, wire):
    repo = _repo(tmp_path, {"alpha": MAIN_TEXT}, main_ref=False)
    wire(repo, None)
    lines = ss.provenance_lines()
    assert len(lines) == 1 and "did not run" in lines[0] and "store" in lines[0]
    wire(repo, _store(tmp_path, {"alpha": MAIN_TEXT.encode("utf-8")}))
    lines = ss.provenance_lines()
    assert len(lines) == 1 and "did not run" in lines[0] and "origin/main" in lines[0]
