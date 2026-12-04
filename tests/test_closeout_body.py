"""Keyboard parity for the house PR body. The remote close-out renders
the body from the stanza, and the keyboard close-out does the same. ``tools/closeout.py --body-out`` renders it through the remote
close-out's own ``render_pr``, with the scope verdict and the suite run by the shared code. Tiny git
repos under tmp_path; no live data."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
from tests.repo_copy import copy_of

ROOT = Path(__file__).resolve().parents[1]
BRIEF = "docs/claude-code/JOB_2026-10-17.md"
STANZA = "docs/session-handoffs/stanzas/2026-10-17/JOB.md"
HOUSE = ("## What landed", "## Why", "## Verification", "## Decisions and limits", "## Canon", "## Pointers")
STANZA_TEXT = """\
## Terminal session, JOB (the keyboard renders the body; no canon touch)

### Did

- closeout.py gained --body-out.

### Decisions

- The keyboard body reuses the remote renderer, so the two lanes cannot drift.
"""


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


co = _load("closeout", "tools/closeout.py")
rc = _load("remote_closeout", "tools/remote_closeout.py")


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def _repo(tmp_path, guardrails=True, extra=None):
    return copy_of((guardrails, tuple(extra or ())), lambda base: _build_repo(base, guardrails, extra),
                    tmp_path / "repo")


def _build_repo(tmp_path, guardrails=True, extra=None):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "canary@example.org")
    _git(repo, "config", "user.name", "canary")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "claude/job")
    brief = repo / BRIEF
    brief.parent.mkdir(parents=True)
    block = ("```guardrails\nwrite_surfaces:\n  - tools/x.py\n  - " + BRIEF + "\ncanon_rows: 0\ncloseout_paths:\n"
             "  - docs/session-handoffs/stanzas/<date>/JOB.md\nmax_new_deps: 0\n```\n") if guardrails else ""
    brief.write_text("# JOB BRIEF: JOB (the keyboard close-out renders the house body)\n\n## 3. Scope\n\n" + block,
                     encoding="utf-8")
    (repo / "tools").mkdir()
    (repo / "tools/x.py").write_text("x = 1\n", encoding="utf-8")
    for rel in extra or []:
        (repo / rel).write_text("y = 2\n", encoding="utf-8")
    s = repo / STANZA
    s.parent.mkdir(parents=True)
    s.write_text(STANZA_TEXT, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "the job")
    return repo


def _suite(code, marker=None):
    write = "open(%r, 'w').write('ran'); " % str(marker) if marker else ""
    return [sys.executable, "-c", "import sys; %sprint('9 passed in 0.1s'); sys.exit(%d)" % (write, code)]


def test_the_keyboard_body_is_the_remote_renderer_with_the_keyboard_checks(tmp_path):
    repo = _repo(tmp_path)
    out_file, lines = tmp_path / "body.md", []
    checks = ["ops_check: warn", "loop_check: ran"]
    assert co.body_out_step(repo, [BRIEF], STANZA, out_file, base="main", check_lines=checks,
                            suite_cmd=_suite(0), out=lines.append) == 0
    body = out_file.read_text(encoding="utf-8")
    for h in HOUSE:
        assert h + "\n" in body, h
    ver = body.split("## Verification\n", 1)[1].split("## Decisions", 1)[0]
    assert ver.split("\n")[:4] == ["- ops_check: warn", "- loop_check: ran",
                                   "- SCOPE: GREEN  3 changed path(s), all inside %s" % BRIEF,
                                   "- SUITE: GREEN  9 passed in 0.1s"]
    assert "- `%s`: the keyboard close-out renders the house body." % BRIEF in body
    assert "- The keyboard body reuses the remote renderer" in body
    title, same = rc.render_pr(repo, [BRIEF], STANZA, [v[2:] for v in ver.strip().split("\n")], base="main")
    assert same == body, "the keyboard body is not the remote renderer's"
    assert "PR TITLE: JOB: the keyboard renders the body; no canon touch" in lines


def test_a_red_suite_writes_no_body(tmp_path):
    repo = _repo(tmp_path)
    out_file, lines = tmp_path / "body.md", []
    assert co.body_out_step(repo, [BRIEF], STANZA, out_file, base="main", suite_cmd=_suite(1),
                            out=lines.append) == 1
    assert not out_file.exists()
    assert any(ln.startswith("SUITE: RED") for ln in lines)


def test_a_red_scope_writes_no_body_and_runs_no_suite(tmp_path):
    repo = _repo(tmp_path, extra=["ops_check.py"])
    out_file, marker, lines = tmp_path / "body.md", tmp_path / "suite_ran", []
    assert co.body_out_step(repo, [BRIEF], STANZA, out_file, base="main", suite_cmd=_suite(0, marker),
                            out=lines.append) == 1
    assert not out_file.exists() and not marker.exists()
    assert any("ops_check.py" in ln for ln in lines)


def test_a_brief_without_a_guardrails_block_skips_the_scope_and_still_renders(tmp_path):
    repo = _repo(tmp_path, guardrails=False)
    out_file = tmp_path / "body.md"
    assert co.body_out_step(repo, [BRIEF], STANZA, out_file, base="main", suite_cmd=_suite(0), out=print) == 0
    assert "- SCOPE: SKIP  no guardrails block in %s" % BRIEF in out_file.read_text(encoding="utf-8")


def test_a_brief_that_does_not_exist_is_refused_not_skipped(tmp_path):
    """A typo'd --brief is not a brief without a guardrails block: the step names the missing file and
    exits 2 before the suite runs, and writes no body."""
    repo = _repo(tmp_path)
    out_file, marker, lines = tmp_path / "body.md", tmp_path / "suite_ran", []
    assert co.body_out_step(repo, ["docs/claude-code/JOB_2026-10-71.md"], STANZA, out_file, base="main",
                            suite_cmd=_suite(0, marker), out=lines.append) == 2
    assert not out_file.exists() and not marker.exists()
    assert "docs/claude-code/JOB_2026-10-71.md" in "\n".join(lines) and "not found" in "\n".join(lines)


def test_a_red_run_leaves_no_earlier_body_behind(tmp_path):
    """A RED run removes an earlier run's body from the path the next --body-file reads, so a
    stale diff and verification cannot be uploaded."""
    repo = _repo(tmp_path)
    out_file = tmp_path / "body.md"
    out_file.write_text("## What landed\n- an earlier run\n", encoding="utf-8")
    assert co.body_out_step(repo, [BRIEF], STANZA, out_file, base="main", suite_cmd=_suite(1), out=print) == 1
    assert not out_file.exists()


def test_no_brief_renders_the_plain_why_line(tmp_path):
    repo = _repo(tmp_path)
    out_file = tmp_path / "body.md"
    assert co.body_out_step(repo, [], STANZA, out_file, base="main", suite_cmd=_suite(0), out=print) == 0
    body = out_file.read_text(encoding="utf-8")
    assert "## Why\nNo brief named for this work; the stanza is the record.\n" in body
    assert "- SCOPE: SKIP  no brief named" in body


def test_the_cli_refuses_body_out_without_a_stanza(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["closeout.py", "--no-checks", "--body-out", "work/x/pr_body.md"])
    assert co.main() == 2
    assert "--body-out needs --stanza" in capsys.readouterr().out


def test_the_cli_wires_body_out_to_the_step(monkeypatch, tmp_path):
    seen = {}

    def fake(repo, briefs, stanza, body_out, base="origin/main", head="HEAD", check_lines=(), suite_cmd=None,
             out=print):
        seen.update(briefs=briefs, stanza=stanza, body_out=body_out, base=base, checks=list(check_lines))
        return 1

    monkeypatch.setattr(co, "body_out_step", fake)
    monkeypatch.setattr(sys, "argv", ["closeout.py", "--no-checks", "--body-out", str(tmp_path / "b.md"),
                                      "--brief", BRIEF.replace("/", "\\"), "--stanza", STANZA.replace("/", "\\")])
    assert co.main() == 1
    assert seen == {"briefs": [BRIEF], "stanza": STANZA, "body_out": str(tmp_path / "b.md"),
                    "base": "origin/main", "checks": ["ops_check and loop_check: skipped (--no-checks)"]}


@pytest.mark.parametrize("line,first", [("  ops_check: warn\n    WARN  x\n    done", "ops_check: warn"),
                                        ("  loop_check: ran\n    ok", "loop_check: ran")])
def test_a_check_line_contributes_its_verdict_line_only(line, first):
    assert co.check_verdict(line) == first
