"""The close-out reads the stanza's claims against the records the run wrote. A stanza states suite
counts and gate words by hand. The step reads every count and gate word, backs the after-count with
this run's own suite line and every other claim with a capture under ``work/`` the stanza's
``Captures:`` line names, and prints the claims no record backs. It reports and never blocks. The
stanza fixture is synthetic, and captures are written under tmp_path."""
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "closeout_claims"
TRIPLE = "4358 passed, 16 skipped, 8 deselected"
RUN_LINE = "SUITE: GREEN  %s in 94.28s" % TRIPLE


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rc = _load("remote_closeout", "tools/remote_closeout.py")
co = _load("closeout", "tools/closeout.py")


def _stanza():
    return (FIX / "stanza_papers_jobs.md").read_text(encoding="utf-8")


def _capture(repo, rel, text=None, encoding="utf-8"):
    p = Path(repo) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    data = (FIX / "suite_before.txt").read_text(encoding="utf-8") if text is None else text
    p.write_bytes(data.encode(encoding))
    return p


def _unbacked(lines):
    return [ln for ln in lines if ln.startswith("CLAIMS: UNBACKED")]


# ---------------------------------------------------------------- the reader

def test_the_reader_finds_each_count_and_gate_word_with_its_tag_and_line():
    claims = rc.read_claims(_stanza())
    got = [(c.line, c.kind, c.text, c.tag) for c in claims]
    assert got == [(31, "suite", TRIPLE, "before"),
                   (32, "suite", TRIPLE, "after"),
                   (32, "gate", "exit 0", "after"),
                   (33, "gate", "GREEN", None)]


def test_a_claim_in_a_fence_or_a_quotation_counts_and_timing_is_not_part_of_it():
    text = ("## J\n\n### Did\n\n- Suite after:\n\n```\n12 passed, 1 skipped in 3.10s\n```\n\n"
            "> expected-delta MATCH, 4 rows\n")
    got = [(c.kind, c.text, c.tag) for c in rc.read_claims(text)]
    assert got == [("suite", "12 passed, 1 skipped", None), ("gate", "MATCH", None)]


def test_a_thousands_comma_and_a_capital_exit_are_read_whole(tmp_path):
    """A stanza may write "2,551 passed" or open a sentence with "Exit 0". The count is read with its
    thousands comma, and the capital form is read as an exit claim."""
    text = "- Suite after: 2,551 passed, 7 skipped. Exit 0 on ops_check.\n\nCaptures: work/j/ops.txt\n"
    got = [(c.text, c.tag) for c in rc.read_claims(text)]
    assert got == [("2,551 passed, 7 skipped", "after"), ("Exit 0", None)]
    _capture(tmp_path, "work/j/ops.txt", "ops_check: warn\nexit 0\n")
    assert rc.claims_step(tmp_path, text, "SUITE: GREEN  2551 passed, 7 skipped in 300.0s") == [
        "CLAIMS: OK 2 of 2 backed"]


def test_lowercase_words_and_red_before_columns_are_not_gate_words():
    text = "- The suite went green, the red_before column is set, RED_BEFORE too, and a mismatch was fixed.\n"
    assert rc.read_claims(text) == []


def test_capture_refs_keep_work_paths_and_refuse_the_rest():
    text = ("Captures: work/j/suite_before.txt, `work/j/scope.txt` docs/j/suite.txt ../work/j/x.txt "
            "C:" "/Users/x/work/j.txt /tmp/work/j.txt work/../data/nodes_v2.csv\n")
    paths, refused = rc.capture_refs(text)
    assert paths == [(1, "work/j/suite_before.txt"), (1, "work/j/scope.txt")]
    assert [p for _n, p in refused] == ["docs/j/suite.txt", "../work/j/x.txt", "C:" "/Users/x/work/j.txt",
                                        "/tmp/work/j.txt", "work/../data/nodes_v2.csv"]


# ---------------------------------------------------------------- the planted cases (brief section 5)

def test_an_after_count_the_run_does_not_show_is_unbacked(tmp_path):
    lines = rc.claims_step(tmp_path, _stanza(), "SUITE: GREEN  4359 passed, 16 skipped, 8 deselected in 90.1s")
    assert 'CLAIMS: UNBACKED L32 "%s" (after)' % TRIPLE in lines


def test_an_after_count_equal_to_the_run_is_backed_whatever_the_timing(tmp_path):
    lines = rc.claims_step(tmp_path, _stanza(), RUN_LINE)
    assert not any("L32 \"%s\"" % TRIPLE in ln for ln in lines)


def test_a_before_count_with_no_capture_is_unbacked(tmp_path):
    lines = rc.claims_step(tmp_path, _stanza(), RUN_LINE)
    assert 'CLAIMS: UNBACKED L31 "%s" (before)' % TRIPLE in lines
    assert "CLAIMS: MISSING L35 work/papers_jobs/suite_before.txt (named, not on disk; it backs nothing)" in lines


def test_a_before_count_with_a_capture_holding_the_line_is_backed(tmp_path):
    _capture(tmp_path, "work/papers_jobs/suite_before.txt")
    lines = rc.claims_step(tmp_path, _stanza(), RUN_LINE)
    assert not any(ln.startswith("CLAIMS: UNBACKED L31") for ln in lines)
    # the capture also records the exit code, so exit 0 is backed; GREEN is in no capture
    assert _unbacked(lines) == ['CLAIMS: UNBACKED L33 "GREEN"']
    assert lines[-1] == "CLAIMS: 3 of 4 backed (the step reports and never blocks)"


def test_every_claim_backed_prints_ok(tmp_path):
    _capture(tmp_path, "work/papers_jobs/suite_before.txt")
    _capture(tmp_path, "work/papers_jobs/suite_after.txt", "SCOPE: GREEN  15 changed path(s)\n")
    assert rc.claims_step(tmp_path, _stanza(), RUN_LINE) == ["CLAIMS: OK 4 of 4 backed"]


def test_a_match_claim_with_no_capture_is_unbacked(tmp_path):
    text = "### Did\n\n- Staged the diff: expected-delta MATCH, 12 rows.\n"
    assert rc.claims_step(tmp_path, text, RUN_LINE) == [
        'CLAIMS: UNBACKED L3 "MATCH"', "CLAIMS: 0 of 1 backed (the step reports and never blocks)"]


def test_a_capture_outside_work_is_refused_and_backs_nothing(tmp_path):
    _capture(tmp_path, "docs/j/suite_before.txt")
    text = "- Suite before: `%s`.\n\nCaptures: docs/j/suite_before.txt\n" % TRIPLE
    lines = rc.claims_step(tmp_path, text, RUN_LINE)
    assert lines[0] == 'CLAIMS: REFUSED L3 docs/j/suite_before.txt (a capture is a file under work/; it backs nothing)'
    assert 'CLAIMS: UNBACKED L1 "%s" (before)' % TRIPLE in lines


# ---------------------------------------------------------------- the traps

def test_a_count_that_leaves_out_a_failure_is_unbacked(tmp_path):
    _capture(tmp_path, "work/j/suite.txt", "4358 passed, 1 failed, 16 skipped in 9.0s\n")
    text = "- Suite before: 4358 passed.\n\nCaptures: work/j/suite.txt\n"
    assert _unbacked(rc.claims_step(tmp_path, text, RUN_LINE)) == ['CLAIMS: UNBACKED L1 "4358 passed" (before)']
    ok = "- Suite before: 4358 passed, 16 skipped.\n\nCaptures: work/j/suite.txt\n"
    _capture(tmp_path, "work/j/suite.txt", "4358 passed, 16 skipped, 8 deselected, 3 warnings in 9.0s\n")
    assert rc.claims_step(tmp_path, ok, RUN_LINE) == ["CLAIMS: OK 1 of 1 backed"]


def test_a_powershell_redirect_capture_is_read(tmp_path):
    """Windows PowerShell 5.1 writes ``*>`` redirects as UTF-16 with a byte-order mark."""
    _capture(tmp_path, "work/j/suite_before.txt", "\ufeff" + "%s in 480.53s\n" % TRIPLE, encoding="utf-16-le")
    text = "- Suite before: `%s`.\n\nCaptures: work/j/suite_before.txt\n" % TRIPLE
    assert rc.claims_step(tmp_path, text, RUN_LINE) == ["CLAIMS: OK 1 of 1 backed"]


def test_an_unreadable_capture_is_reported_and_the_step_goes_on(tmp_path, monkeypatch):
    """A named capture that exists but cannot be read (a permission or a Windows sharing lock)
    is reported as unread, and the step goes on to the other claims."""
    _capture(tmp_path, "work/j/locked.txt")
    _capture(tmp_path, "work/j/suite_before.txt")
    real = rc.read_capture

    def locked(path):
        if Path(path).name == "locked.txt":
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(rc, "read_capture", locked)
    text = "- Suite before: `%s`.\n\nCaptures: work/j/locked.txt work/j/suite_before.txt\n" % TRIPLE
    assert rc.claims_step(tmp_path, text, RUN_LINE) == [
        "CLAIMS: UNREADABLE L3 work/j/locked.txt (PermissionError; it backs nothing)", "CLAIMS: OK 1 of 1 backed"]


def test_an_untagged_count_is_not_backed_by_the_run(tmp_path):
    text = "- Suite: `%s`.\n" % TRIPLE
    assert _unbacked(rc.claims_step(tmp_path, text, RUN_LINE)) == ['CLAIMS: UNBACKED L1 "%s"' % TRIPLE]


def test_a_stanza_with_no_claims_is_ok(tmp_path):
    assert rc.claims_step(tmp_path, "### Did\n\n- One change.\n", RUN_LINE) == ["CLAIMS: OK 0 of 0 backed"]


# ---------------------------------------------------------------- both close-outs

BRIEF = "docs/claude-code/JOB_2026-10-27.md"
STANZA = "docs/session-handoffs/stanzas/2026-10-27/JOB.md"
STANZA_TEXT = ("## Terminal session, JOB (the claims step; no canon touch)\n\n### Did\n\n"
               "- Suite before: `9 passed, 1 skipped`. Suite after: `9 passed, 1 skipped`. Expected-delta MATCH.\n")


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "canary@example.org")
    _git(repo, "config", "user.name", "canary")
    brief = repo / BRIEF
    brief.parent.mkdir(parents=True)
    brief.write_text("# JOB BRIEF: JOB (the claims step)\n\n```guardrails\nwrite_surfaces:\n  - tools/x.py\n"
                     "canon_rows: 0\ncloseout_paths:\n  - docs/session-handoffs/stanzas/<date>/JOB.md\n"
                     "max_new_deps: 0\n```\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "claude/job")
    (repo / "tools").mkdir()
    (repo / "tools/x.py").write_text("x = 1\n", encoding="utf-8")
    s = repo / STANZA
    s.parent.mkdir(parents=True)
    s.write_text(STANZA_TEXT, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "the job")
    return repo


def _suite():
    return [sys.executable, "-c", "print('9 passed, 1 skipped in 0.2s')"]


def test_the_remote_close_out_reports_unbacked_claims_and_stays_green(tmp_path):
    repo, body = _repo(tmp_path), tmp_path / "body.md"
    lines = []
    assert rc.closeout(repo, [BRIEF], STANZA, base="main", suite_cmd=_suite(),
                       qa=lambda md, pdf: (True, ["RENDER QA - PASS"]), body_out=body, out=lines.append) == 0
    want = ['CLAIMS: UNBACKED L5 "9 passed, 1 skipped" (before)', 'CLAIMS: UNBACKED L5 "MATCH"',
            "CLAIMS: 1 of 3 backed (the step reports and never blocks)"]
    assert [ln for ln in lines if ln.startswith("CLAIMS")] == want
    assert lines.index(want[0]) > lines.index("STANZA: GREEN  no open item that the stanza records done")
    ver = body.read_text(encoding="utf-8").split("## Verification\n", 1)[1].split("## Decisions", 1)[0]
    assert ver.strip().split("\n")[-3:] == ["- " + w for w in want]


def test_the_keyboard_body_carries_the_claims_and_stays_green(tmp_path):
    repo, body = _repo(tmp_path), tmp_path / "body.md"
    lines = []
    assert co.body_out_step(repo, [BRIEF], STANZA, body, base="main", suite_cmd=_suite(), out=lines.append) == 0
    assert 'CLAIMS: UNBACKED L5 "MATCH"' in lines
    ver = body.read_text(encoding="utf-8").split("## Verification\n", 1)[1].split("## Decisions", 1)[0]
    assert ver.strip().split("\n")[1] == "- SUITE: GREEN  9 passed, 1 skipped in 0.2s"
    assert '- CLAIMS: UNBACKED L5 "MATCH"' in ver
