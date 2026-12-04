"""tools/landing.py: the day's landing plan. The classes are pure; the ref
reading runs on a throwaway repository built here, never on this one."""
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("landing_under_test", _ROOT / "tools" / "landing.py")
landing = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = landing
_spec.loader.exec_module(landing)


def test_a_branch_is_classed_by_the_files_it_changes():
    assert landing.classify(["docs/claude-code/X.md", "wt/patterns/registry.py"]) == "stack"
    assert landing.classify(["docs/x.md", "data/nodes_v2.csv"]) == "canon"
    assert landing.classify(["tools/hooks/pretooluse_guard.py"]) == "review"
    assert landing.classify(["skills/lt-editorial-judge/SKILL.md"]) == "review"
    assert landing.classify(["CLAUDE.md"]) == "review" and landing.classify(["docs/adr/Architecture_Decisions.md"]) == "review"
    # canon outranks review
    assert landing.classify(["data/edges_v2.csv", ".claude/settings.json"]) == "canon"
    # a skill's reference file holds its rules, so it is read first like the SKILL.md;
    # another file beside a SKILL.md still stacks
    assert landing.classify(["skills/lt-investigation-scoping/references/first-pass-checks.md"]) == "review"
    assert landing.classify(["skills/lt-editorial-judge/references/numbers.md"]) == "review"
    assert landing.classify(["skills/lt-registry-kit/sites/lbr.md"]) == "stack"
    assert landing.classify(["skills/lt-editorial-judge/evals/evals.json"]) == "stack"


def test_the_landing_table_is_the_review_tier_table():
    """one table. CANON is pr_tier's canon rows; REVIEW its tier-3 rows plus every
    SKILL.md and skill reference file, so a CI workflow, the security tools, the wrapper and the hard rules land alone."""
    spec = importlib.util.spec_from_file_location("pr_tier_for_landing", _ROOT / "tools" / "pr_tier.py")
    pt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pt)
    assert (landing.CANON, landing.REVIEW) == pt.landing_tables()
    for path in (".github/workflows/suite.yml", "tools/security/apply_deny_rules.py", "tools/lt.ps1",
                 "docs/Rule_Map.md", "docs/security/patches/x.patch"):
        assert landing.classify([path]) == "review", path
    assert landing.classify(["docs/outreach/x.md", "wt/a.py"]) == "stack"


def test_a_squash_merged_or_empty_branch_is_landed_and_a_dirty_merge_is_a_conflict():
    assert landing.classify(["docs/x.md"], adds_nothing=True) == "landed"
    assert landing.classify([]) == "landed"
    assert landing.classify(["docs/x.md"], merges_clean=False) == "conflict"
    assert landing.classify(["data/nodes_v2.csv"], merges_clean=False) == "canon"       # it lands alone either way


def test_the_plan_prints_the_stack_in_order_and_names_what_lands_alone():
    found = [{"branch": "claude/a", "date": "2026-10-05", "ahead": 2, "files": ["docs/a.md"], "class": "stack"},
             {"branch": "claude/b", "date": "2026-10-05", "ahead": 1, "files": ["data/nodes_v2.csv"], "class": "canon"},
             {"branch": "claude/c", "date": "2026-10-05", "ahead": 3, "files": ["wt/x.py"], "class": "stack"},
             {"branch": "claude/d", "date": "2026-10-04", "ahead": 4, "files": ["docs/d.md"], "class": "landed"}]
    lines = landing.plan_lines(found, "2026-10-05")
    text = "\n".join(lines)
    assert "stack: 2; land alone: 1; already landed: 1" in text
    assert text.index("merge --no-ff origin/claude/a") < text.index("merge --no-ff origin/claude/c")
    assert "claude/landing-2026-10-05" in text and "alone: claude/b (canon, through its own gate)" in text
    assert "merge --no-ff origin/claude/b" not in text and "merge --no-ff origin/claude/d" not in text
    assert all(ord(ch) < 128 for ch in text)
    assert landing.plan_lines([], "2026-10-05")[0].endswith("0 branch(es) ahead")


def test_the_plan_covers_the_days_work_and_counts_the_older_branches():
    # a remote can hold many branches ahead of main, most of them squash-merged weeks before
    found = [{"branch": "claude/old", "date": "2026-08-18", "ahead": 3, "files": ["a"], "class": "conflict"},
             {"branch": "claude/yesterday", "date": "2026-10-04", "ahead": 1, "files": ["b"], "class": "stack"},
             {"branch": "claude/today", "date": "2026-10-05", "ahead": 1, "files": ["c"], "class": "stack"}]
    kept, older = landing.recent(found, "2026-10-05", 2)
    assert [b["branch"] for b in kept] == ["claude/yesterday", "claude/today"]
    assert [b["branch"] for b in older] == ["claude/old"]
    assert landing.recent(found, "2026-10-05", 0)[0] == [found[2]]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_branches_reads_a_throwaway_repository(tmp_path):
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"

    def g(*args, cwd):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    g("init", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    g("clone", str(origin), str(clone), cwd=tmp_path)
    for k, v in (("user.email", "t@example.org"), ("user.name", "t"), ("commit.gpgsign", "false")):
        g("config", k, v, cwd=clone)
    (clone / "data").mkdir()
    (clone / "data" / "nodes_v2.csv").write_text("id\n", encoding="utf-8")
    (clone / "README.md").write_text("base\n", encoding="utf-8")
    g("add", "-A", cwd=clone)
    g("commit", "-m", "base", cwd=clone)
    g("push", "origin", "HEAD:main", cwd=clone)

    def branch(name, path, text):
        g("checkout", "-b", name, "origin/main", cwd=clone)
        (clone / path).parent.mkdir(parents=True, exist_ok=True)
        (clone / path).write_text(text, encoding="utf-8")
        g("add", "-A", cwd=clone)
        g("commit", "-m", name, cwd=clone)
        g("push", "origin", name, cwd=clone)

    branch("claude/docs-job", "docs/a.md", "a\n")
    branch("claude/canon-job", "data/nodes_v2.csv", "id\nP1\n")
    branch("claude/hook-job", "tools/hooks/guard.py", "x = 1\n")
    # a branch whose change is already on main (a squash): merging it adds nothing
    branch("claude/landed-job", "docs/landed.md", "landed\n")
    g("checkout", "-B", "main", "origin/main", cwd=clone)
    (clone / "docs").mkdir(exist_ok=True)
    (clone / "docs" / "landed.md").write_text("landed\n", encoding="utf-8")
    g("add", "-A", cwd=clone)
    g("commit", "-m", "squash of landed-job", cwd=clone)
    g("push", "origin", "main", cwd=clone)
    # a second squashed branch whose file main then changed again: a merge test reads it as a conflict,
    # and its content is still in main's history
    g("fetch", "origin", cwd=clone)
    branch("claude/landed-then-moved", "docs/moved.md", "first\n")
    g("checkout", "-B", "main", "origin/main", cwd=clone)
    (clone / "docs" / "moved.md").write_text("first\n", encoding="utf-8")
    g("add", "-A", cwd=clone)
    g("commit", "-m", "squash of landed-then-moved", cwd=clone)
    (clone / "docs" / "moved.md").write_text("first\nsecond, by a later job\n", encoding="utf-8")
    g("add", "-A", cwd=clone)
    g("commit", "-m", "a later job edits the same file", cwd=clone)
    g("push", "origin", "main", cwd=clone)
    g("fetch", "origin", "--prune", cwd=clone)

    found = {b["branch"]: b for b in landing.branches(repo=clone)}
    assert {k: v["class"] for k, v in found.items()} == {
        "claude/docs-job": "stack", "claude/canon-job": "canon", "claude/hook-job": "review",
        "claude/landed-job": "landed", "claude/landed-then-moved": "landed"}
    assert found["claude/docs-job"]["files"] == ["docs/a.md"] and found["claude/docs-job"]["ahead"] == 1
    # the review tier of every branch it read: a doc is tier 0, a hook tier 3, a landed branch unread
    assert found["claude/docs-job"]["tier"]["tier"] == 0 and found["claude/hook-job"]["tier"]["tier"] == 3
    assert found["claude/canon-job"]["tier"]["tag"] == "canon" and "tier" not in found["claude/landed-job"]


def test_the_plan_prints_each_branchs_review_tier():
    """the plan does not depend on Actions: the tier is read
    where it runs, on a local machine, so the plan prints it for every branch it read, a STOP included."""
    found = [{"branch": "claude/a", "date": "2026-10-17", "ahead": 1, "files": ["docs/a.md"], "class": "stack",
              "tier": {"tier": 0, "tag": "record", "stops": []}},
             {"branch": "claude/h", "date": "2026-10-17", "ahead": 1, "files": [".github/workflows/suite.yml"],
              "class": "review", "tier": {"tier": 3, "tag": "root-of-trust",
                                          "stops": ["merge-conflict marker added in docs/a.md"]}},
             {"branch": "claude/d", "date": "2026-10-16", "ahead": 1, "files": ["docs/d.md"], "class": "landed"}]
    lines = landing.plan_lines(found, "2026-10-17")
    text = "\n".join(lines)
    assert "tier 0 record" in text and "claude/a" in text
    assert any("tier 3 root-of-trust" in ln and "claude/h" in ln and "STOP" in ln for ln in lines)
    assert not [ln for ln in lines if ln.strip().startswith("tier ") and "claude/d" in ln]   # landed: not read
    assert all(ord(ch) < 128 for ch in text)


def test_the_plan_prints_each_stack_branchs_scope_verdict():
    # the stack is checked against its briefs before it is merged
    found = [{"branch": "claude/a", "date": "2026-10-16", "ahead": 2, "files": ["docs/a.md"], "class": "stack",
              "scope": "GREEN  2 changed path(s), all inside docs/claude-code/A_2026-10-16.md (brief by added)"},
             {"branch": "claude/c", "date": "2026-10-16", "ahead": 1, "files": ["wt/x.py"], "class": "stack",
              "scope": "SKIP  no brief"},
             {"branch": "claude/b", "date": "2026-10-16", "ahead": 1, "files": ["data/nodes_v2.csv"],
              "class": "canon"}]
    lines = landing.plan_lines(found, "2026-10-16")
    text = "\n".join(lines)
    assert "scope GREEN  claude/a" in text and "scope SKIP   claude/c" in text
    assert not [ln for ln in lines if ln.strip().startswith("scope ") and "claude/b" in ln]   # only the stack
    # the verdicts print before the merge commands they bear on
    assert text.index("scope GREEN") < text.index("merge --no-ff origin/claude/a")
    assert all(ord(ch) < 128 for ch in text)


def test_the_plan_prints_the_catalogue_claims_before_the_merge_commands():
    """two open branches that took one catalogue id for different sources
    collide when the second lands, so the plan says so beside the stack, before the commands that merge it."""
    found = [{"branch": "claude/a", "date": "2026-10-21", "ahead": 1, "files": ["docs/sources/data_catalogue.csv"],
              "class": "stack"},
             {"branch": "claude/b", "date": "2026-10-21", "ahead": 1, "files": ["docs/sources/data_catalogue.csv"],
              "class": "stack"}]
    claims = ["claim-check against origin/main: READ 2 recent claude/* branch(es); 2 claimant(s) add catalogue ids",
              "COLLISION NET-02 is claimed for 2 sources:", "    claude/a: Alpha", "    claude/b: Beta",
              "1 collision(s)."]
    lines = landing.plan_lines(found, "2026-10-21", catalogue=claims)
    text = "\n".join(lines)
    assert "catalogue claims" in text and "COLLISION NET-02" in text and "claude/b: Beta" in text
    assert text.index("COLLISION NET-02") < text.index("merge --no-ff origin/claude/a")
    assert all(ord(ch) < 128 for ch in text)
    # a plan with no catalogue lines prints none, so every earlier plan reads as it did
    assert "catalogue claims" not in "\n".join(landing.plan_lines(found, "2026-10-21"))
    # claims show even when nothing stacks: the collision is between branches that land alone
    alone = [dict(found[0], **{"class": "review"}), dict(found[1], **{"class": "review"})]
    assert "COLLISION NET-02" in "\n".join(landing.plan_lines(alone, "2026-10-21", catalogue=claims))


def _catalogue_origin(tmp_path, with_branches=True):
    """A bare origin and a clone whose docs/sources/data_catalogue.csv holds two rows (id and source are the
    columns the claim check reads), plus, with branches, two claude/* branches that take NET-02 for different
    sources and one that takes NET-03."""
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"

    def g(*args, cwd=clone):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    g("init", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    g("clone", str(origin), str(clone), cwd=tmp_path)
    for k, v in (("user.email", "t@example.org"), ("user.name", "t"), ("commit.gpgsign", "false")):
        g("config", k, v)
    cat = clone / "docs" / "sources" / "data_catalogue.csv"
    cat.parent.mkdir(parents=True)

    def write(extra):
        cat.write_text("id,source\nCORP-01,Registry\nNET-01,Archive\n" + "".join("%s,%s\n" % e for e in extra),
                       encoding="utf-8")

    write([])
    g("add", "-A")
    g("commit", "-m", "base")
    g("push", "origin", "HEAD:main")
    if with_branches:
        for name, rows in (("claude/a", [("NET-02", "Alpha")]), ("claude/b", [("NET-02", "Beta")]),
                           ("claude/c", [("NET-03", "Gamma")])):
            g("checkout", "-b", name, "origin/main")
            write(rows)
            g("add", "-A")
            g("commit", "-m", name)
            g("push", "origin", name)
        g("checkout", "-B", "scratch", "origin/main")
        g("fetch", "origin", "--prune")
    return clone


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_catalogue_lines_report_a_collision_between_open_branches(tmp_path):
    lines = landing.catalogue_lines(repo=_catalogue_origin(tmp_path))
    text = "\n".join(lines)
    assert "COLLISION NET-02" in text and "claude/a: Alpha" in text and "claude/b: Beta" in text
    assert "COLLISION NET-03" not in text                      # one branch took it
    assert "next id" in text and all(ord(ch) < 128 for ch in text)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_catalogue_lines_say_when_they_could_not_check(tmp_path):
    # no claude/* ref to read: the plan still prints, with one line saying the claims were not checked
    lines = landing.catalogue_lines(repo=_catalogue_origin(tmp_path, with_branches=False))
    assert len(lines) == 1 and "not checked" in lines[0] and "claude" in lines[0]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_branches_reads_each_stack_branchs_scope(tmp_path):
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"

    def g(*args, cwd=clone):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    g("init", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    g("clone", str(origin), str(clone), cwd=tmp_path)
    for k, v in (("user.email", "t@example.org"), ("user.name", "t"), ("commit.gpgsign", "false")):
        g("config", k, v)
    (clone / "README.md").write_text("base\n", encoding="utf-8")
    g("add", "-A")
    g("commit", "-m", "base")
    g("push", "origin", "HEAD:main")

    def branch(name, files):
        g("checkout", "-b", name, "origin/main")
        for path, text in files.items():
            (clone / path).parent.mkdir(parents=True, exist_ok=True)
            (clone / path).write_text(text, encoding="utf-8")
        g("add", "-A")
        g("commit", "-m", name)
        g("push", "origin", name)

    fence = "`" * 3
    brief = "# J\n\n%sguardrails\nwrite_surfaces:\n  - wt/j/\ncanon_rows: 0\n%s\n" % (fence, fence)
    branch("claude/in-scope", {"docs/claude-code/J_2026-10-16.md": brief, "wt/j/a.py": "a = 1\n"})
    branch("claude/out-of-scope", {"docs/claude-code/K_2026-10-16.md": brief.replace("wt/j/", "wt/k/"),
                                   "wt/j/b.py": "b = 1\n"})
    branch("claude/no-brief", {"docs/n.md": "n\n"})
    g("fetch", "origin", "--prune")

    found = {b["branch"]: b for b in landing.branches(repo=clone)}
    assert {k: v["class"] for k, v in found.items()} == {
        "claude/in-scope": "stack", "claude/out-of-scope": "stack", "claude/no-brief": "stack"}
    assert found["claude/in-scope"]["scope"].startswith("GREEN")
    assert found["claude/out-of-scope"]["scope"].startswith("RED") and "wt/j/b.py" in found["claude/out-of-scope"]["scope"]
    assert found["claude/no-brief"]["scope"].startswith("SKIP")
