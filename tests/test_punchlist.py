"""Tests for the deterministic decision punch-list generator (tools/punchlist.py).

The generator aggregates repo
state into four R/Y/G sections (Decisions waiting on you / Decisions made FYI /
Due this week / Red-Yellow flags), Markdown + JSON, one source pointer per line.

The core is deterministic with no LLM and no live git/ops_check in the golden
path: build_punchlist() is a pure function of a {source -> raw text} dict, and the
golden test runs against a FROZEN fixture set (tests/fixtures/punchlist/**), never
the live docs/work files. tools/ is not a package -> load the module by path, the
established repo idiom (cf. test_cycle_outcome / test_pretooluse_guard).

Live gate (known-answer, no external API): the four pinned classification rules
from the brief plus a byte-match of the emitted Markdown against the committed
golden. A mismatch is a STOP to root-cause, never a loosened assertion.
"""
import importlib.util
import json
import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_TOOL = _ROOT / "tools" / "punchlist.py"
_FIXDIR = _ROOT / "tests" / "fixtures" / "punchlist"

_spec = importlib.util.spec_from_file_location("punchlist", _TOOL)
pl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pl)

# Pinned as_of for the frozen golden (the renderer takes it as an explicit param,
# so the output carries no wall-clock and stays byte-stable).
AS_OF = "2026-06-25"


# ---------------------------------------------------------------- helpers ----
def _fixture_punchlist():
    sources = pl.load_sources_from_dir(_FIXDIR)
    return pl.build_punchlist(sources)


def _section(punchlist, title):
    for sec in punchlist["sections"]:
        if sec["title"] == title:
            return sec
    raise AssertionError(f"section {title!r} not in punchlist")


def _texts(punchlist, title):
    return [it["text"] for it in _section(punchlist, title)["items"]]


def _item(punchlist, title, needle):
    for it in _section(punchlist, title)["items"]:
        if needle in it["text"]:
            return it
    return None


# ------------------------------------------------------- structural shape ----
def test_four_sections_in_fixed_order():
    pljson = _fixture_punchlist()
    titles = [s["title"] for s in pljson["sections"]]
    assert titles == [
        "Decisions waiting on you",
        "Decisions made (FYI)",
        "Due this week",
        "Red/Yellow flags",
    ]


def test_every_item_carries_tag_and_source():
    pljson = _fixture_punchlist()
    for sec in pljson["sections"]:
        for it in sec["items"]:
            assert it["tag"] in {"R", "Y", "G"}
            assert it["text"]
            assert it["source"]


# ---------------------------------- the four pinned known-answer classifies ----
def test_open_loops_rec_or_action_owner_jkr_waits_on_you():
    pljson = _fixture_punchlist()
    waiting = _texts(pljson, "Decisions waiting on you")
    # rec + the maintainer, and action + "the maintainer + ME" both wait on you, tagged yellow.
    assert "Alpha decision" in waiting
    assert "Beta staging" in waiting
    assert _item(pljson, "Decisions waiting on you", "Alpha decision")["tag"] == "Y"
    # action whose owner is NOT the maintainer (terminal) does not wait on you.
    assert "Gamma cleanup" not in waiting
    for sec in pljson["sections"]:
        assert "Gamma cleanup" not in [it["text"] for it in sec["items"]]


def test_open_loops_outcome_is_decision_made_fyi():
    pljson = _fixture_punchlist()
    fyi = _texts(pljson, "Decisions made (FYI)")
    assert "Delta ADR" in fyi
    assert _item(pljson, "Decisions made (FYI)", "Delta ADR")["tag"] == "G"


def test_ops_check_warn_is_yellow_fail_is_red():
    pljson = _fixture_punchlist()
    flags = _section(pljson, "Red/Yellow flags")["items"]
    warn = next(i for i in flags if "13628 files" in i["text"])
    fail = next(i for i in flags if "dangling edge source" in i["text"])
    assert warn["tag"] == "Y"
    assert fail["tag"] == "R"
    assert warn["source"] == "ops_check | work/ size"
    assert fail["source"] == "ops_check | Referential integrity"


def test_running_block_awaiting_or_blocked_waits_on_you():
    pljson = _fixture_punchlist()
    awaiting = _item(pljson, "Decisions waiting on you", "DEMO-AWAITING")
    blocked = _item(pljson, "Decisions waiting on you", "DEMO-BLOCKED")
    assert awaiting is not None and awaiting["tag"] == "Y"
    assert blocked is not None and blocked["tag"] == "R"
    # A plain RUNNING block with nothing to decide is not surfaced.
    for sec in pljson["sections"]:
        assert "DEMO-RUNNING" not in [it["text"] for it in sec["items"]]


# ------------------------------------------- secondary source classifies ----
def test_pending_open_questions_wait_on_you():
    pljson = _fixture_punchlist()
    waiting = _texts(pljson, "Decisions waiting on you")
    assert "Event-vs-Deal modeling convention." in waiting
    assert "Open vs gated access model." in waiting


def test_director_todo_this_week_is_due_this_week():
    pljson = _fixture_punchlist()
    due = _texts(pljson, "Due this week")
    assert "Call NWRA to confirm RA service" in due
    assert "File the name change and purpose amendment" in due
    # later Director_Todo sections are not "this week"
    assert "Open the Mercury account" not in due


def test_git_recent_commits_are_decisions_made():
    pljson = _fixture_punchlist()
    fyi = _section(pljson, "Decisions made (FYI)")["items"]
    c2 = next(i for i in fyi if "Fixture commit two" in i["text"])
    assert c2["tag"] == "G"
    assert c2["source"] == "git abc1234"


def test_tasks_high_priority_is_a_yellow_flag():
    pljson = _fixture_punchlist()
    flags = _section(pljson, "Red/Yellow flags")["items"]
    high = next(i for i in flags if "Arm the the canon-write approval model" in i["text"])
    assert high["tag"] == "Y"
    # an ordinary backlog card (no HIGH priority) is not surfaced.
    assert all("source-checker framework" not in i["text"] for i in flags)


# -------------------------------------------------- golden byte-match (md) ----
def test_markdown_byte_matches_golden():
    pljson = _fixture_punchlist()
    rendered = pl.render_markdown(pljson, as_of=AS_OF)
    golden = (_FIXDIR / "expected.md").read_text(encoding="utf-8")
    assert rendered == golden


def test_json_content_matches_known_answer():
    pljson = _fixture_punchlist()
    rendered = pl.render_json(pljson, as_of=AS_OF)
    got = json.loads(rendered)
    assert got["as_of"] == AS_OF
    assert [s["title"] for s in got["sections"]] == [
        "Decisions waiting on you",
        "Decisions made (FYI)",
        "Due this week",
        "Red/Yellow flags",
    ]
    waiting = got["sections"][0]["items"]
    assert waiting[0] == {
        "tag": "Y",
        "text": "Alpha decision",
        "source": "docs/Open_Loops.md | Open",
    }


def test_json_byte_matches_golden():
    pljson = _fixture_punchlist()
    rendered = pl.render_json(pljson, as_of=AS_OF)
    golden = (_FIXDIR / "expected.json").read_text(encoding="utf-8")
    assert rendered == golden
    # the committed golden parses back to the same content (no blessed garbage)
    assert json.loads(golden) == json.loads(rendered)


# ----------------------------------------- graceful degrade (no crashes) ----
def test_missing_files_degrade_to_empty_sections(tmp_path):
    # an empty root: every named source absent -> all sections present, empty.
    sources = pl.load_sources_from_dir(tmp_path)
    pljson = pl.build_punchlist(sources)
    titles = [s["title"] for s in pljson["sections"]]
    assert titles == [
        "Decisions waiting on you",
        "Decisions made (FYI)",
        "Due this week",
        "Red/Yellow flags",
    ]
    for sec in pljson["sections"]:
        assert sec["items"] == []


def test_render_empty_punchlist_does_not_crash(tmp_path):
    sources = pl.load_sources_from_dir(tmp_path)
    pljson = pl.build_punchlist(sources)
    md = pl.render_markdown(pljson, as_of=AS_OF)
    js = pl.render_json(pljson, as_of=AS_OF)
    assert "Decisions waiting on you" in md
    assert "_(none)_" in md  # empty sections render a placeholder
    assert json.loads(js)["sections"][0]["items"] == []


def test_nonexistent_root_is_all_empty():
    sources = pl.load_sources_from_dir(_ROOT / "no" / "such" / "dir")
    pljson = pl.build_punchlist(sources)
    assert all(sec["items"] == [] for sec in pljson["sections"])


def test_partial_sources_only_open_loops(tmp_path):
    # only Open_Loops present -> only its items appear; no crash on the rest.
    d = tmp_path / "docs"
    d.mkdir()
    (d / "Open_Loops.md").write_text(
        "## Open\n\n| Loop | Stage | Owner | Next step |\n|---|---|---|---|\n"
        "| Solo wait | rec | the maintainer | decide |\n",
        encoding="utf-8",
    )
    sources = pl.load_sources_from_dir(tmp_path)
    pljson = pl.build_punchlist(sources)
    assert "Solo wait" in _texts(pljson, "Decisions waiting on you")
    assert _texts(pljson, "Due this week") == []
