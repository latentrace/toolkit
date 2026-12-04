"""The reading agents under .claude/agents/. `wt-locator`
is the one definition kept. `wt-reader` was retired on 2026-11-21, and its file
leaves by a staged patch that the maintainer applies, so until that patch carries its marker the file may still be here.

Two properties, both about what a leg that reads hostile text can do and whether its report can be
checked. A reading agent's definition lists read-only tools, pins a model below the session's, and
carries no key that widens what it may do. And a reply in the shape the definition asks for passes
`tools/loops/leg_report.py check` on a real file: the first draft of the locator told the leg to leave
`url` and `speaker_name` blank, and the checker refused every row.
"""
import importlib.util
import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("leg_report", _ROOT / "tools" / "loops" / "leg_report.py")
lr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lr)

AGENTS = sorted((_ROOT / ".claude" / "agents").glob("*.md"))
READ_ONLY = {"Read", "Grep", "Glob"}
ALLOWED_KEYS = {"name", "description", "tools", "model", "effort"}
# One level above the default: Claude Code runs Haiku 5.5 and Sonnet 5.5 at medium when a definition
# sets none (where the fourteen runs behind this level are scored).
EFFORT = "high"
MODELS = {"wt-locator": "haiku"}
# Retired, with the model its file pinned. The folder is root of trust, so the file leaves by the maintainer's own
# `git apply` of the staged patch. Until the patch carries its `.applied` marker the file may remain and is
# still held to its tools and model; once the marker stands, the file's presence fails the first test.
RETIRED = {"wt-reader": "sonnet"}
RETIRE_MARKER = _ROOT / "docs" / "security" / "patches" / "2026-11-21-wt-reader-retire.patch.applied"
PINS = {**MODELS, **RETIRED}


def _parse(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    assert m, "%s has no frontmatter block" % path.name
    front = dict(line.split(":", 1) for line in m.group(1).splitlines() if line.strip())
    return {k.strip(): v.strip() for k, v in front.items()}, m.group(2)


def test_the_kept_reading_agents_are_the_only_definitions():
    stems = [p.stem for p in AGENTS]
    if not RETIRE_MARKER.exists():
        stems = [s for s in stems if s not in RETIRED]
    assert stems == sorted(MODELS)


@pytest.mark.parametrize("path", AGENTS, ids=lambda p: p.stem)
def test_a_reading_agent_can_only_read_and_runs_on_its_pinned_model(path):
    front, _body = _parse(path)
    assert front["name"] == path.stem
    assert set(front) == ALLOWED_KEYS, "a key beyond %s widens the agent: hooks, permissionMode, " \
        "mcpServers and skills are the maintainer's to add" % sorted(ALLOWED_KEYS)
    assert {t.strip() for t in front["tools"].split(",")} == READ_ONLY
    assert front["model"] == PINS[path.stem]
    assert front["effort"] == EFFORT


@pytest.mark.parametrize("path", AGENTS, ids=lambda p: p.stem)
def test_a_reply_in_the_shape_the_definition_asks_for_passes_the_checker(path, tmp_path):
    _front, body = _parse(path)
    template = re.search(r"^```items\n(.*?)^```", body, re.S | re.M).group(1)
    keys = [line.split(":", 1)[0] for line in template.splitlines()]
    assert keys == list(lr.COLUMNS), "the items block in the definition is not the checker's columns in order"
    assert "```attest" in body and "probe: hit <probe id>" in body
    held = tmp_path / "held.md"
    held.write_text('The register entry names "the director", and the clerk.\nA second line stands here.\n',
                    encoding="utf-8")
    # fill the definition's own block: a value it fixes stays as written, a <placeholder> takes a value.
    # The quotation holds quotation marks and a comma, which the reply writes as they stand.
    fill = {"item": "Q1", "url": "held", "held_copy": str(held), "page": "", "page_kind": "record",
            "speaker": "record", "speaker_name": "the register",
            "quotation": 'The register entry names "the director", and the clerk.'}
    lines = []
    for line in template.splitlines():
        key, value = line.split(":", 1)
        lines.append("%s: %s" % (key, fill[key] if "<" in value else value.strip()))
    verdicts = lr.check_rows(lr.read_report("```items\n%s\n```\n" % "\n".join(lines)), tmp_path, _ROOT)
    assert [v["verdict"] for v in verdicts] == ["OK"], verdicts[0]["reasons"]
    if path.stem == "wt-locator":            # the two values the locator fixes, which the checker requires
        assert (verdicts[0]["row"]["url"], verdicts[0]["row"]["speaker_name"]) == ("repo", "repository")
    blank = "\n".join(ln for ln in lines if not ln.startswith(("url:", "speaker_name:")))
    assert lr.check_rows(lr.read_report("```items\n%s\n```\n" % blank), tmp_path, _ROOT)[0]["verdict"] == "REFUSED"
