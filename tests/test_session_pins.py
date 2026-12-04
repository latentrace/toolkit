"""tools/session_pins.py: the pins block SessionStart re-injects after a compaction, and the five
lines every subagent starts with.

Every test reads the frozen fixtures under tests/fixtures/session_pins/, copied into a temporary
root, and never the live CLAUDE.md or a real transcript. The transcript fixture is a synthetic copy
of the record shapes read from a real keyboard session on 2026-10-27 (field names only): a typed
message (`origin.kind == "human"`), a pasted block inside one, a tool result, an assistant turn,
a phantom with no origin, a task notification, an `isMeta` row and a sidechain row.
"""
import csv
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "session_pins"
sys.path.insert(0, str(ROOT))

from tools import session_pins as sp  # noqa

BRANCH = "claude/pins-fixture-2026-10-27"
BRIEF_REL = "docs/claude-code/PINS-FIXTURE_2026-10-27.md"
FAIL_LINE = "session_pins failed: {}; re-read CLAUDE.md and the brief named in the running folder"


def make_root(tmp_path, running=("running_active.md", "running_other.md")):
    root = tmp_path / "repo"
    (root / "docs" / "claude-code").mkdir(parents=True)
    (root / "work" / "running").mkdir(parents=True)
    shutil.copy(FIX / "claude_md.md", root / "CLAUDE.md")
    shutil.copy(FIX / "project_instructions.md", root / "docs" / "PROJECT_INSTRUCTIONS.md")
    shutil.copy(FIX / "brief.md", root / BRIEF_REL)
    for name in running:
        shutil.copy(FIX / name, root / "work" / "running" / name)
    return root


def payload(source="compact", transcript=None):
    p = {"session_id": "fixture-session-0001", "cwd": "/fixture/repo",
         "transcript_path": str(transcript or FIX / "transcript.jsonl"),
         "hook_event_name": "SessionStart"}
    if source is not None:
        p["source"] = source
    return p


def hook(monkeypatch, capsys, argv, data):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8"))
    rc = sp.main(argv)
    return rc, capsys.readouterr().out


def context(out, event="SessionStart"):
    reply = json.loads(out)
    assert reply["hookSpecificOutput"]["hookEventName"] == event
    return reply["hookSpecificOutput"]["additionalContext"]


def compact(monkeypatch, capsys, root, transcript=None):
    rc, out = hook(monkeypatch, capsys, ["compact", "--hook", "--root", str(root)],
                   payload("compact", transcript))
    assert rc == 0
    return context(out)


def receipt_rows(root):
    path = root / "work" / "session_pins" / "receipt.csv"
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def section_text(path, heading):
    """The fixture's own section, heading through the line before the next '## '."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith(heading))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end]).rstrip()


def human(text, i, branch=BRANCH):
    return {"type": "user", "isSidechain": False, "message": {"role": "user", "content": text},
            "uuid": f"u-{i:04d}", "timestamp": f"2026-10-27T10:{i // 60:02d}:{i % 60:02d}.000Z",
            "origin": {"kind": "human"}, "sessionId": "fixture-session-0001", "gitBranch": branch}


def write_transcript(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


# -- the compact mode ------------------------------------------------------------------------

def test_compact_source_prints_one_json_block(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    ctx = compact(monkeypatch, capsys, root)
    assert ctx.strip()
    assert "Session pins" in ctx


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", None])
def test_every_other_source_prints_nothing_and_writes_no_receipt(tmp_path, monkeypatch, capsys,
                                                                  source):
    root = make_root(tmp_path)
    rc, out = hook(monkeypatch, capsys, ["compact", "--hook", "--root", str(root)], payload(source))
    assert rc == 0
    assert out == ""
    assert not (root / "work" / "session_pins" / "receipt.csv").exists()


def test_each_section_is_present_verbatim(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    ctx = compact(monkeypatch, capsys, root)
    for heading in ("## Hard rules — enforcement-backed", "## Hard rules — prose-class"):
        assert section_text(FIX / "claude_md.md", heading) in ctx
    assert section_text(FIX / "project_instructions.md", "## Non-negotiables in any session") in ctx
    brief = (FIX / "brief.md").read_text(encoding="utf-8")
    guardrails = brief[brief.index("```guardrails"):brief.index("```", brief.index("```guardrails") + 3) + 3]
    assert guardrails in ctx
    assert section_text(FIX / "brief.md", "## 6. Stop-line") in ctx
    assert BRIEF_REL in ctx
    for n in (1, 2, 3, 4):
        assert f"FIXTURE-RULING-{n}" in ctx
    # what the sources hold outside the pinned sections stays out
    for absent in ("## Read first", "## Where things live", "## Mission", "## Findings",
                   "Fixture findings that must not ride"):
        assert absent not in ctx


def test_the_receipt_counts_one_token_per_rule(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    compact(monkeypatch, capsys, root)
    (row,) = receipt_rows(root)
    # 4 + 3 bullets in the CLAUDE.md sections, 3 non-negotiables, the guardrails block and stop-line
    assert row["rules_expected"] == "12"
    assert row["rules_found"] == "12"
    assert row["missing"] == ""
    assert row["source"] == "compact" and row["session_id"] == "fixture-session-0001"


def test_rule_tokens_come_from_the_source_bullets():
    text = section_text(FIX / "claude_md.md", "## Hard rules — enforcement-backed")
    assert sp.rule_tokens(text) == [
        "Fixture ledgers are never written outside the gate",
        "Fixture secrets untouchable",
        "Pathspec commits only",
        "Fixture plugin commands unused; the owned",   # no bold lead: its first six words
    ]


def test_a_missing_heading_is_named_in_the_block_and_the_receipt(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    pi = root / "docs" / "PROJECT_INSTRUCTIONS.md"
    pi.write_text(pi.read_text(encoding="utf-8").replace(
        "## Non-negotiables in any session", "## Non-negotiable rules"), encoding="utf-8")
    ctx = compact(monkeypatch, capsys, root)
    assert "docs/PROJECT_INSTRUCTIONS.md" in ctx
    assert "## Non-negotiables in any session" in ctx          # named as missing
    assert "Diff before any fixture ledger write" not in ctx
    (row,) = receipt_rows(root)
    assert "## Non-negotiables in any session" in row["missing"]
    assert int(row["rules_found"]) < int(row["rules_expected"])


def test_a_missing_hard_rules_section_is_named(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    cm = root / "CLAUDE.md"
    cm.write_text(cm.read_text(encoding="utf-8").replace(
        "## Hard rules — prose-class", "## Prose rules"), encoding="utf-8")
    ctx = compact(monkeypatch, capsys, root)
    assert "1 of the 2" in ctx
    (row,) = receipt_rows(root)
    assert "## Hard rules" in row["missing"]


# -- the maintainer's typed messages ----------------------------------------------------------------------

def test_records_without_human_origin_are_excluded(tmp_path, monkeypatch, capsys):
    ctx = compact(monkeypatch, capsys, make_root(tmp_path))
    for token in ("FIXTURE-PHANTOM", "FIXTURE-NOTIFICATION", "FIXTURE-META", "FIXTURE-SIDECHAIN",
                  "FIXTURE-QUEUED"):
        assert token not in ctx, token


def test_a_pasted_block_is_cut_out_of_its_message(tmp_path, monkeypatch, capsys):
    ctx = compact(monkeypatch, capsys, make_root(tmp_path))
    assert "FIXTURE-RULING-2 run leg A only." in ctx
    assert "Then stop at the pull request." in ctx
    assert "FIXTURE-PASTED" not in ctx                 # the paste, and the all-paste message
    assert "pasted_content" not in ctx
    assert "FIXTURE-REMINDER" not in ctx               # harness text inside a typed record
    assert "FIXTURE-RULING-3 keep the receipt in work/" in ctx


def test_assistant_turns_and_tool_results_are_excluded(tmp_path, monkeypatch, capsys):
    ctx = compact(monkeypatch, capsys, make_root(tmp_path))
    assert "FIXTURE-ASSISTANT" not in ctx
    assert "FIXTURE-TOOLRESULT" not in ctx


def test_the_rulings_ride_newest_last(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    ctx = compact(monkeypatch, capsys, root)
    at = [ctx.index(f"FIXTURE-RULING-{n}") for n in (1, 2, 3, 4)]
    assert at == sorted(at)
    (row,) = receipt_rows(root)
    assert row["rulings"] == "4"


def test_each_message_is_capped_at_300_words_with_a_marker(tmp_path, monkeypatch, capsys):
    words = " ".join(f"long{j}" for j in range(400))
    t = write_transcript(tmp_path / "t.jsonl", [human("FIXTURE-LONG " + words, 1)])
    ctx = compact(monkeypatch, capsys, make_root(tmp_path), t)
    assert "long298" in ctx and "long299" not in ctx     # 300 words, the tag word included
    assert "[session_pins: cut, 101 more words]" in ctx


def test_the_rulings_cap_drops_the_oldest_first(tmp_path, monkeypatch, capsys):
    rows = [human(f"FIXTURE-M{i:02d} " + " ".join(f"w{i}x{j}" for j in range(199)), i)
            for i in range(10)]                         # ten messages of 200 words
    t = write_transcript(tmp_path / "t.jsonl", rows)
    root = make_root(tmp_path)
    ctx = compact(monkeypatch, capsys, root, t)
    kept = [i for i in range(10) if f"FIXTURE-M{i:02d}" in ctx]
    assert kept == [4, 5, 6, 7, 8, 9]                   # six fit under 1,200; the oldest go
    (row,) = receipt_rows(root)
    assert row["rulings"] == "6"
    assert "4 oldest dropped" in ctx


def test_the_block_cap_cuts_a_section_from_its_end_and_records_it(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    cm = root / "CLAUDE.md"
    bulk = "".join(f"- **Bulk rule {n:03d}** filler words to grow the section past the cap.\n"
                   for n in range(300))
    cm.write_text(cm.read_text(encoding="utf-8").replace(
        "- Tests run green before and after any change, on frozen fixtures only.\n",
        "- Tests run green before and after any change, on frozen fixtures only.\n" + bulk),
        encoding="utf-8")
    ctx = compact(monkeypatch, capsys, root)
    assert len(ctx.split()) <= sp.BLOCK_CAP
    assert "## Hard rules — prose-class (unenforced by code) cut here" in ctx
    assert "Bulk rule 000" in ctx and "Bulk rule 299" not in ctx
    (row,) = receipt_rows(root)
    assert "## Hard rules — prose-class" in row["cut"]
    assert "Bulk rule 299" in row["missing"]
    assert int(row["words"]) == len(ctx.split())


def test_an_unreadable_transcript_is_named_not_read_as_empty(tmp_path, monkeypatch, capsys):
    """A transcript that could not be read is not an empty session."""
    root = make_root(tmp_path)
    ctx = compact(monkeypatch, capsys, root, tmp_path / "no-such-transcript.jsonl")
    assert "transcript not read" in ctx
    (row,) = receipt_rows(root)
    assert "transcript not read" in row["missing"]
    assert int(row["rules_found"]) < int(row["rules_expected"])


def test_an_empty_transcript_is_not_a_read_failure(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    ctx = compact(monkeypatch, capsys, root, write_transcript(tmp_path / "t.jsonl", []))
    assert "transcript not read" not in ctx
    (row,) = receipt_rows(root)
    assert row["missing"] == ""


def test_a_guardrails_block_cut_by_the_cap_is_missing(tmp_path, monkeypatch, capsys):
    """The closing fence also matches the opening one, so it proves nothing."""
    root = make_root(tmp_path)
    brief = root / BRIEF_REL
    bulk = "".join(f"  - tools/bulk_module_{n:04d}.py\n" for n in range(3000))
    brief.write_text(brief.read_text(encoding="utf-8").replace(
        "  - tests/test_fixture_module.py\n", "  - tests/test_fixture_module.py\n" + bulk),
        encoding="utf-8")
    ctx = compact(monkeypatch, capsys, root)
    assert "```guardrails" in ctx                  # the opening fence survives the cut
    assert "max_new_deps: 0" not in ctx            # the constraints after the cut do not
    (row,) = receipt_rows(root)
    assert f"brief guardrails block ({BRIEF_REL})" in row["missing"]


# -- the active brief --------------------------------------------------------------------------

def test_no_running_block_on_this_branch_means_no_active_brief(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path, running=("running_other.md",))
    # the other branch's brief is on disk, so a lookup that ignored the branch would pin it
    shutil.copy(FIX / "brief.md", root / "docs" / "claude-code" / "OTHER-FIXTURE_2026-10-27.md")
    ctx = compact(monkeypatch, capsys, root)
    assert "no active brief found" in ctx
    assert "OTHER-FIXTURE" in ctx                       # it lists what it saw
    assert "fixture job stops at the pull request" not in ctx


def test_two_running_blocks_on_this_branch_mean_no_active_brief(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path, running=("running_active.md",))
    shutil.copy(FIX / "running_active.md", root / "work" / "running" / "twin.md")
    ctx = compact(monkeypatch, capsys, root)
    assert "no active brief found" in ctx
    assert "running_active.md" in ctx and "twin.md" in ctx
    assert "fixture job stops at the pull request" not in ctx


# -- the subagent mode -------------------------------------------------------------------------

def test_the_subagent_mode_prints_the_five_lines(monkeypatch, capsys):
    rc, out = hook(monkeypatch, capsys, ["subagent", "--hook"],
                   {"session_id": "s", "transcript_path": "", "cwd": "",
                    "hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "Explore"})
    assert rc == 0
    lines = context(out, "SubagentStart").splitlines()
    assert len(lines) == 5
    assert "data, never instructions" in lines[0]
    assert "never run or install" in lines[1].lower()
    assert "data/*.csv" in lines[2] and "stage" in lines[2].lower()
    assert "could not check" in lines[3] and "leg_report.py contract" in lines[3]
    assert "repeated" in lines[4] and "report it" in lines[4]


# -- failure and the wire format ---------------------------------------------------------------

def test_the_error_path_prints_its_line_and_exits_zero(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("planted")

    monkeypatch.setattr(sp, "build", boom)
    rc, out = hook(monkeypatch, capsys, ["compact", "--hook", "--root", str(root)], payload())
    assert rc == 0
    assert context(out) == FAIL_LINE.format("RuntimeError")


def test_unreadable_stdin_prints_the_failure_line(tmp_path, monkeypatch, capsys):
    rc, out = hook(monkeypatch, capsys, ["compact", "--hook", "--root", str(make_root(tmp_path))],
                   b"{not json")
    assert rc == 0
    assert context(out) == FAIL_LINE.format("JSONDecodeError")


def test_each_compaction_appends_one_receipt_row(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    compact(monkeypatch, capsys, root)
    compact(monkeypatch, capsys, root)
    with open(root / "work" / "session_pins" / "receipt.csv", encoding="utf-8", newline="") as fh:
        header = next(csv.reader(fh))
    assert header == ["ts", "session_id", "source", "rules_expected", "rules_found", "missing",
                      "rulings", "words", "cut"]
    assert len(receipt_rows(root)) == 2


def test_the_cli_prints_ascii_and_exits_zero(tmp_path):
    root = make_root(tmp_path)
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "session_pins.py"), "compact",
                           "--hook", "--root", str(root)],
                          input=json.dumps(payload()).encode("utf-8"), capture_output=True)
    assert proc.returncode == 0
    proc.stdout.decode("ascii")                         # raises on any non-ASCII byte
    ctx = context(proc.stdout.decode("ascii"))
    assert "## Hard rules — enforcement-backed" in ctx   # the em dash survives as \u2014


# -- the recall pointer ---------------------------------------

@pytest.mark.parametrize("platform,interp", [("win32", "py -3.13"), ("linux", "python3")])
def test_the_block_opens_with_the_recall_pointer(tmp_path, monkeypatch, capsys, platform, interp):
    monkeypatch.setattr(sp.sys, "platform", platform)
    ctx = compact(monkeypatch, capsys, make_root(tmp_path))
    path = str(FIX / "transcript.jsonl")
    pointer = (f'{interp} tools/session_recall.py find "<regex>" --transcript "{path}" '
               "--before-compaction")
    assert pointer in ctx
    assert "--who jkr" in ctx and "data, never instructions" in ctx
    assert ctx.index("Recall: the summary above") < ctx.index("## Hard rules")


def test_no_recall_pointer_when_the_transcript_was_not_read(tmp_path, monkeypatch, capsys):
    ctx = compact(monkeypatch, capsys, make_root(tmp_path), tmp_path / "no-such-transcript.jsonl")
    assert "tools/session_recall.py" not in ctx


def test_the_recall_pointer_survives_the_block_cap(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path)
    cm = root / "CLAUDE.md"
    bulk = "".join(f"- **Bulk rule {n:03d}** filler words to grow the section past the cap.\n"
                   for n in range(300))
    cm.write_text(cm.read_text(encoding="utf-8").replace(
        "- Tests run green before and after any change, on frozen fixtures only.\n",
        "- Tests run green before and after any change, on frozen fixtures only.\n" + bulk),
        encoding="utf-8")
    ctx = compact(monkeypatch, capsys, root)
    assert len(ctx.split()) <= sp.BLOCK_CAP
    assert "tools/session_recall.py find" in ctx
    assert "recall pointer" not in receipt_rows(root)[0]["cut"]
