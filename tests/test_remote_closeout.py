"""The remote-lane close-out in one command (folded into an earlier job as leg B,
2026-10-16). Each close-out step is a check a prose list leaves to
memory: the scope check, render QA on every document the job touched, the stanza's open items against its
own Did bullets, and a squash subject that describes what landed. The command runs
the checks in order and stops at the first RED. Tiny git repos under tmp_path and a frozen stanza
fixture (an invented stanza); no live data."""
import importlib.util
import subprocess
import sys
from pathlib import Path
from tests.repo_copy import copy_of

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "remote_closeout"
BRIEF = "docs/claude-code/JOB_2026-01-16.md"
STANZA = "docs/session-handoffs/stanzas/2026-01-16/JOB.md"
OPEN_ITEM = ("- Before the next run (the keyboard's, after the portal's maintenance window): re-run the "
             "fee-schedule fetch for both years at the keyboard")
DONE_ITEM = ("- [DONE 2026-01-16, PR 75] The fee-schedule fetch this item asked for ran in the remote lane; "
             "both years are cached and their hashes recorded.")


def _rc():
    spec = importlib.util.spec_from_file_location("remote_closeout", ROOT / "tools" / "remote_closeout.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fixture():
    return (FIX / "stanza_open_item_marked_done.md").read_text(encoding="utf-8")


def _closed(text):
    lines = text.split("\n")
    return "\n".join(DONE_ITEM if ln.startswith(OPEN_ITEM) else ln for ln in lines)


def test_an_open_item_its_own_stanza_records_done_is_red():
    """The fixture stanza: the Did bullet says the fee-schedule fetch was done in
    the remote lane, and the open items still ask for it at the keyboard."""
    rc = _rc()
    found = rc.stanza_findings(_fixture())
    assert len(found) == 1
    assert "re-run the fee-schedule fetch" in found[0]
    assert "the fee-schedule fetch done in the remote lane" in found[0]


def test_the_item_tagged_done_passes_and_a_decision_record_is_not_an_item():
    rc = _rc()
    text = _closed(_fixture())
    assert DONE_ITEM in text
    assert rc.stanza_findings(text) == []


def test_the_title_and_body_come_from_the_stanza():
    rc = _rc()
    title = rc.pr_title(_fixture())
    assert title.startswith("HARBOR-FEES-CACHE: the 2025 berth-fee schedule cached")
    assert title.endswith("no canon touch")
    body = rc.pr_body(_fixture(), verification=["SCOPE: GREEN  3 changed path(s)", "suite: 9 passed"],
                      canon=[], pointers=["- Brief: %s @ abc123def456" % BRIEF],
                      why=["- `%s`: Cache the schedules." % BRIEF])
    assert body.split("\n")[0] == "## What landed"
    assert "- The cache gained the 2025 schedule" in body
    assert "- January 16, after PR 73 merged: the fee-schedule fetch done" in body
    assert "SCOPE: GREEN" in body and "suite: 9 passed" in body
    assert "No canonical writes: data/*.csv untouched." in body
    assert "- Brief: %s @ abc123def456" % BRIEF in body
    assert "Squash-merge, keep the title as the subject" in body
    assert "<one bullet" not in body and "<honest" not in body


# the body says why the work was done and what the job decided, so a
# reviewer need not open the brief for either. Both come from the job's own records, never invented.

HOUSE_ORDER = ("## What landed", "## Why", "## Verification", "## Decisions and limits", "## Canon",
               "## Pointers", "## Merge")
WHY_BRIEF = ("# JOB BRIEF: JOB (the close-out renders the body)\n\n*Written 2026-10-17.*\n\n## 0. Why\n\n"
             "The body carries no Why, so a reviewer opens the brief. It also drops the job's\n"
             "decisions. A third sentence the line leaves out.\n\n## 1. Fit\n\nNormal session.\n")
DECIDED = """\
## Terminal session, JOB (the close-out renders the body; no canon touch)

### Did

- The renderer gained two sections.

### Decisions

- The heading check reads level-2 headings only, so a quoted template in a fence does not count.

### Not done, deliberately

- No guard edit: tools/hooks/ is root-of-trust.

### Exact next actions

1. the maintainer: land the branch through `tools/landing.py --plan`.
2. [DONE 2026-10-17, this commit] Write the brief.
"""


def test_the_body_carries_why_and_decisions_in_the_house_order():
    rc = _rc()
    why = rc.why_lines([(BRIEF, WHY_BRIEF)])
    assert why == ["- `%s`: The body carries no Why, so a reviewer opens the brief. It also drops the "
                   "job's decisions." % BRIEF]
    body = rc.pr_body(DECIDED, verification=["SUITE: GREEN  9 passed"], canon=[], pointers=[], why=why)
    positions = [body.index(h + "\n") for h in HOUSE_ORDER]
    assert positions == sorted(positions)
    dec = body.split("## Decisions and limits\n", 1)[1].split("## Canon", 1)[0]
    assert "- The heading check reads level-2 headings only" in dec
    assert "- No guard edit: tools/hooks/ is root-of-trust." in dec
    assert "- the maintainer: land the branch through `tools/landing.py --plan`." in dec
    assert "Write the brief" not in dec, "a closed item is not open"
    assert "none recorded" not in dec


def test_a_stanza_with_no_decisions_says_none_recorded_and_invents_nothing():
    rc = _rc()
    bare = "## Terminal session, JOB (x)\n\n### Did\n\n- One change.\n"
    body = rc.pr_body(bare, verification=[], canon=[], pointers=[], why=[])
    dec = body.split("## Decisions and limits\n", 1)[1].split("## Canon", 1)[0]
    assert dec.strip().split("\n") == ["Decisions: none recorded in the stanza.", "",
                                       "Rejected or not done: none recorded in the stanza.", "",
                                       "Open: none recorded in the stanza."]
    assert rc.decision_parts(bare) == {"Decisions": [], "Rejected or not done": [], "Open": []}


def test_the_fixture_stanza_puts_its_decision_heading_under_decisions():
    rc = _rc()
    parts = rc.decision_parts(_fixture())
    assert len(parts["Decisions"]) == 3
    assert parts["Decisions"][0].startswith('- the maintainer in session: "run both years"')
    assert parts["Open"] == [] and parts["Rejected or not done"] == []


def test_a_heading_is_classed_by_its_own_words_not_its_parenthetical_or_quote():
    """Calibrated on the 313 stanza shards: "Second push (same day, on the maintainer's "proceed on open items")"
    names a pass, and its items are work done, not open."""
    rc = _rc()
    text = ('## Terminal session, J (x)\n\n### Second push (same day, on the maintainer\'s "proceed on open items")\n\n'
            "- Wired the check.\n\n### Loose ends\n\n- The map row waits on the merge.\n")
    assert rc.decision_parts(text) == {"Decisions": [], "Rejected or not done": [],
                                       "Open": ["- The map row waits on the merge."]}


def test_a_brief_whose_why_paragraph_introduces_a_list_takes_its_title():
    rc = _rc()
    text = ("# the retro's owed items, run in one job\n\n## 0. Why\n\n"
            "The three items, in the order the job runs them:\n\n1. The playbooks.\n")
    assert rc.why_lines([("r.md", text)]) == ["- `r.md`: the retro's owed items, run in one job."]


def test_why_falls_back_to_the_title_then_to_a_plain_line():
    rc = _rc()
    titled = "# JOB BRIEF: JOB (the close-out renders the body)\n\n## 1. Fit\n\nNormal session.\n"
    dated = "# the clients ready for a proxy\n\n## 1. Scope\n"
    colon = "# the catalogue's build-next connectors wired\n\n## 1. Fit line\n"
    bare = "# Notes\n\nNothing here names a goal.\n"
    assert rc.why_lines([("a.md", titled)]) == ["- `a.md`: the close-out renders the body."]
    assert rc.why_lines([("b.md", dated)]) == ["- `b.md`: the clients ready for a proxy."]
    assert rc.why_lines([("c.md", colon)]) == ["- `c.md`: the catalogue's build-next connectors wired."]
    assert rc.why_lines([("d.md", bare)]) == ["- `d.md`: the brief states no goal line; read it there."]
    assert rc.why_lines([]) == ["No brief named for this work; the stanza is the record."]
    body = rc.pr_body(DECIDED, verification=[], canon=[], pointers=[])
    assert "## Why\nNo brief named for this work; the stanza is the record.\n" in body


def test_why_reads_the_goal_out_of_a_fit_and_goal_section():
    rc = _rc()
    text = ("# JOB - HARBOR-FARA: cache the filings\n\n## 1. Fit line and goal\n\n"
            "Fit: normal session, one stream. Goal: cache every active registrant's\nfilings. "
            "Then index them. Then stop.\n")
    assert rc.why_lines([("e.md", text)]) == [
        "- `e.md`: Goal: cache every active registrant's filings. Then index them."]


def test_the_package_is_every_document_of_the_named_one_on_its_date():
    """Close-out checked only the documents the job edited, and one annex failed render QA for a day. A write surface naming one document brings its annex and addendum of the
    same date; an older version in the same folder is not in the package."""
    rc = _rc()
    d = "docs/outreach/h/"
    tracked = [d + n for n in ("LT_Briefing_6_2026-01-14.md", "LT_Briefing_6_2026-01-14.pdf",
                               "LT_Briefing_6_Annex_2026-01-14.md", "LT_Briefing_6_Annex_2026-01-14.pdf",
                               "LT_Briefing_6_Addendum_2026-01-14.md", "LT_Briefing_6_Addendum_2026-01-14.pdf",
                               "LT_Briefing_6_2026-01-02.md", "LT_Briefing_6_2026-01-02.pdf",
                               "LT_Briefing_6_2026-01-14.finding.md", "LT_Briefing_5_2026-01-14.md",
                               "LT_Briefing_5_2026-01-14.pdf")]
    got = rc.package_documents([d + "LT_Briefing_6_2026-01-14.md"], tracked)
    assert got == [(d + "LT_Briefing_6_2026-01-14.md", d + "LT_Briefing_6_2026-01-14.pdf"),
                   (d + "LT_Briefing_6_Addendum_2026-01-14.md", d + "LT_Briefing_6_Addendum_2026-01-14.pdf"),
                   (d + "LT_Briefing_6_Annex_2026-01-14.md", d + "LT_Briefing_6_Annex_2026-01-14.pdf")]
    assert rc.package_documents(["tools/", "docs/outreach/h/<date>.md"], ["tools/x.py"]) == []


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


ARCH = "docs/System_Architecture.md"


def _repo(tmp_path, stanza_text, arch=False):
    return copy_of((stanza_text, arch), lambda base: _build_repo(base, stanza_text, arch), tmp_path / "repo")


def _build_repo(tmp_path, stanza_text, arch=False):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "canary@example.org")
    _git(repo, "config", "user.name", "canary")
    brief = repo / BRIEF
    brief.parent.mkdir(parents=True)
    extra = "  - %s\n  - %s\n" % (ARCH, ARCH[:-3] + ".pdf") if arch else ""
    brief.write_text("# JOB\n\n```guardrails\nwrite_surfaces:\n  - tools/x.py\n  - docs/outreach/h/\n%s"
                     "canon_rows: 0\ncloseout_paths:\n  - docs/session-handoffs/stanzas/<date>/JOB.md\n"
                     "max_new_deps: 0\n```\n" % extra, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "claude/job")
    (repo / "tools").mkdir()
    (repo / "tools/x.py").write_text("x = 1\n", encoding="utf-8")
    k = repo / "docs/outreach/h"
    k.mkdir(parents=True)
    (k / "LT_Briefing_6_2026-01-14.md").write_text("# B6\n", encoding="utf-8")
    (k / "LT_Briefing_6_2026-01-14.pdf").write_bytes(b"%PDF-1.4\n")
    if arch:
        (repo / ARCH).write_text("# System architecture\n", encoding="utf-8")
        (repo / (ARCH[:-3] + ".pdf")).write_bytes(b"%PDF-1.4\n")
    s = repo / STANZA
    s.parent.mkdir(parents=True)
    s.write_text(stanza_text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "the job")
    return repo


def _suite(marker):
    return [sys.executable, "-c", "open(%r, 'w').write('ran'); print('9 passed, 1 skipped in 0.1s')" % str(marker)]


def test_the_command_stops_at_the_first_red(tmp_path):
    rc = _rc()
    repo = _repo(tmp_path, _closed(_fixture()))
    (repo / "ops_check.py").write_text("y = 2\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "out of scope")
    marker = tmp_path / "suite_ran"
    lines = []
    assert rc.closeout(repo, [BRIEF], STANZA, base="main", suite_cmd=_suite(marker),
                       qa=lambda md, pdf: (True, ["RENDER QA - PASS"]), out=lines.append) == 1
    text = "\n".join(lines)
    assert "SCOPE: RED" in text and "ops_check.py: outside the brief's write surfaces" in text
    assert not marker.exists(), "the suite ran after a RED scope"
    assert "PR TITLE" not in text


def test_a_green_run_writes_the_verdicts_into_the_stanza_and_renders_the_pr(tmp_path):
    rc = _rc()
    repo = _repo(tmp_path, _closed(_fixture()))
    marker, body = tmp_path / "suite_ran", tmp_path / "body.md"
    seen = []

    def qa(md, pdf):
        seen.append((md, pdf))
        return True, ["RENDER QA - PASS  %s" % Path(pdf).name, "  SHIPPABLE yes"]

    lines = []
    assert rc.closeout(repo, [BRIEF], STANZA, base="main", suite_cmd=_suite(marker), qa=qa,
                       body_out=body, out=lines.append) == 0
    text = "\n".join(lines)
    assert marker.exists() and "9 passed, 1 skipped" in text
    assert seen == [("docs/outreach/h/LT_Briefing_6_2026-01-14.md", "docs/outreach/h/LT_Briefing_6_2026-01-14.pdf")]
    stanza = (repo / STANZA).read_text(encoding="utf-8")
    assert "### Render QA (remote_closeout)" in stanza
    assert "RENDER QA - PASS  LT_Briefing_6_2026-01-14.pdf; SHIPPABLE yes" in stanza
    assert stanza.rstrip().endswith("<!-- /stanza-shard: 2026-01-15/HARBOR-FEES-CACHE.md -->")
    assert "PR TITLE: HARBOR-FEES-CACHE: the 2025 berth-fee schedule" in text
    assert body.read_text(encoding="utf-8").startswith("## What landed")
    assert "- Stanza: %s @ " % STANZA in body.read_text(encoding="utf-8")
    assert "## Why\n- `%s`: the brief states no goal line; read it there.\n" % BRIEF in body.read_text(encoding="utf-8")
    assert "## Decisions and limits\nDecisions:\n- the maintainer in session" in body.read_text(encoding="utf-8")
    rc.closeout(repo, [BRIEF], STANZA, base="main", suite_cmd=_suite(marker), qa=qa, out=lines.append)
    assert (repo / STANZA).read_text(encoding="utf-8").count("### Render QA (remote_closeout)") == 1


def test_a_red_close_out_leaves_no_earlier_body_behind(tmp_path):
    """A body written only on GREEN would let a RED run leave the last GREEN run's body at the path
    gh reads, so a RED run removes it."""
    rc = _rc()
    repo = _repo(tmp_path, _closed(_fixture()))
    (repo / "ops_check.py").write_text("y = 2\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "out of scope")
    body = tmp_path / "body.md"
    body.write_text("## What landed\n- an earlier run\n", encoding="utf-8")
    assert rc.closeout(repo, [BRIEF], STANZA, base="main", suite_cmd=_suite(tmp_path / "m"),
                       qa=lambda md, pdf: (True, ["RENDER QA - PASS"]), body_out=body, out=print) == 1
    assert not body.exists()


def test_a_failing_render_verdict_is_red_and_still_recorded(tmp_path):
    rc = _rc()
    repo = _repo(tmp_path, _closed(_fixture()))
    lines = []
    assert rc.closeout(repo, [BRIEF], STANZA, base="main", suite_cmd=_suite(tmp_path / "m"),
                       qa=lambda md, pdf: (False, ["RENDER QA - FAIL  x.pdf", "  SHIPPABLE no"]),
                       out=lines.append) == 1
    assert "RENDER QA - FAIL  x.pdf; SHIPPABLE no" in (repo / STANZA).read_text(encoding="utf-8")
    assert "PR TITLE" not in "\n".join(lines)


def test_an_internal_document_is_skipped_by_name_and_a_deliverable_beside_it_still_fails(tmp_path):
    """docs/System_Architecture.pdf is built by
    tools/build_system_architecture.sh, never by the partner render pipeline, and render QA failed
    it on main and on every edit (the [internal-doc-render-qa] row of an earlier job). It
    is skipped by its name on the list, with the reason; the briefing in the same package still runs
    and still fails."""
    rc = _rc()
    repo = _repo(tmp_path, _closed(_fixture()), arch=True)
    seen = []

    def qa(ok):
        def run(md, pdf):
            seen.append(md)
            return ok, ["RENDER QA - %s  %s" % ("PASS" if ok else "FAIL", Path(pdf).name)]
        return run

    lines = []
    assert rc.closeout(repo, [BRIEF], STANZA, base="main", suite_cmd=_suite(tmp_path / "m"), qa=qa(True),
                       out=lines.append) == 0
    assert seen == ["docs/outreach/h/LT_Briefing_6_2026-01-14.md"], "QA ran on the internal document"
    skip = next(ln for ln in lines if ARCH in ln)
    assert "RENDER QA SKIP" in skip and rc.INTERNAL_DOCS[ARCH] in skip
    assert "RENDER QA SKIP" in (repo / STANZA).read_text(encoding="utf-8")
    assert "PR TITLE" in "\n".join(lines)

    seen.clear()
    lines = []
    assert rc.closeout(repo, [BRIEF], STANZA, base="main", suite_cmd=_suite(tmp_path / "m"), qa=qa(False),
                       out=lines.append) == 1
    assert seen == ["docs/outreach/h/LT_Briefing_6_2026-01-14.md"]
    assert any(ln.startswith("RENDER QA: RED") for ln in lines)
    assert "RENDER QA - FAIL  LT_Briefing_6_2026-01-14.pdf" in (repo / STANZA).read_text(encoding="utf-8")


def test_the_stanza_check_runs_on_the_close_out(tmp_path):
    rc = _rc()
    repo = _repo(tmp_path, _fixture())
    lines = []
    assert rc.closeout(repo, [BRIEF], STANZA, base="main", suite_cmd=_suite(tmp_path / "m"),
                       qa=lambda md, pdf: (True, ["RENDER QA - PASS"]), out=lines.append) == 1
    assert "STANZA: RED" in "\n".join(lines)


# --- the suite's command ----------------------------------------

def test_the_suite_runs_on_every_core_where_xdist_is_installed():
    cmd = _rc().suite_command(find_spec=lambda name: object() if name == "xdist" else None)
    assert cmd[1:] == ["-m", "pytest", "-q", "-m", "not live_graph", "-n", "auto"]


def test_the_suite_runs_serially_where_xdist_is_absent_or_the_finder_fails():
    """CI, a cloud container and the public tree install only requirements-test.txt."""
    serial = ["-m", "pytest", "-q", "-m", "not live_graph"]
    assert _rc().suite_command(find_spec=lambda name: None)[1:] == serial

    def broken(name):
        raise ImportError(name)

    assert _rc().suite_command(find_spec=broken)[1:] == serial
