"""tools/context_meter.py: the context note a PostToolUse hook hands the model (the hard rules once applied).

Every test builds a synthetic transcript under a temporary directory, in the record shapes of a real
Claude Code session read on 2026-10-31 (field names only: one record per content block, blocks of one
request sharing `message.id`, `usage` with input, cache-creation and cache-read tokens), with invented
text. No test reads a real transcript.
"""
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import context_meter as cm  # noqa

T0 = "2026-10-31T09:00:00.000Z"


def stamp(minute):
    return f"2026-10-31T{9 + minute // 60:02d}:{minute % 60:02d}:00.000Z"


def request(n, ctx, minute, tools=("t",), model="claude-opus-5-5", sidechain=False):
    """The records of one request: a text block, then one tool_use block per tool id."""
    usage = {"input_tokens": 2, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": ctx - 1002,
             "output_tokens": 50}
    blocks = [{"type": "text", "text": f"FIXTURE-REQUEST-{n}"}] + [
        {"type": "tool_use", "id": f"{tid}-{n}", "name": "Bash", "input": {"command": "true"}} for tid in tools]
    return [{"type": "assistant", "isSidechain": sidechain, "uuid": f"a-{n}-{i}", "timestamp": stamp(minute),
             "sessionId": "fixture-meter-0001",
             "message": {"id": f"msg-{n}", "model": model, "role": "assistant", "content": [b], "usage": usage}}
            for i, b in enumerate(blocks)]


def result(n, tid="t", size=10):
    return {"type": "user", "isSidechain": False, "timestamp": stamp(0), "uuid": f"r-{n}",
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"{tid}-{n}",
                                                     "content": "x" * size}]}}


def write(tmp_path, records):
    path = tmp_path / "t.jsonl"
    first = {"type": "user", "timestamp": T0, "uuid": "u-0", "sessionId": "fixture-meter-0001",
             "origin": {"kind": "human"}, "message": {"role": "user", "content": "FIXTURE-START"}}
    path.write_text("".join(json.dumps(r) + "\n" for r in [first] + records), encoding="utf-8")
    return path


def hook(monkeypatch, capsys, transcript, tool_use_id, **extra):
    payload = {"session_id": "fixture-meter-0001", "transcript_path": str(transcript),
               "hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_use_id": tool_use_id, **extra}
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode()), encoding="utf-8"))
    assert cm.main(["--hook"]) == 0
    out = capsys.readouterr().out
    if not out:
        return None
    reply = json.loads(out)
    assert reply["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    return reply["hookSpecificOutput"]["additionalContext"]


@pytest.fixture(autouse=True)
def no_override(monkeypatch):
    monkeypatch.delenv("WT_CONTEXT_WINDOW", raising=False)


# -- what the note says ------------------------------------------------------------------------

def test_the_first_request_gets_the_note_with_its_window_and_time(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 422_059, 158))
    note = hook(monkeypatch, capsys, t, "t-1")
    assert note == ("Context meter: 422,059 of 1,000,000 tokens (42%) at the request that made this call, "
                    "2h38m into the session.")


def test_the_window_comes_from_the_model_and_an_unknown_one_says_so(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 150_000, 5, model="claude-sonnet-x-fixture"))
    note = hook(monkeypatch, capsys, t, "t-1")
    assert note.startswith("Context meter: 150,000 tokens (window unknown for claude-sonnet-x-fixture)")


def test_the_desk_s_model_has_its_window_and_its_high_zone(tmp_path, monkeypatch, capsys):
    """claude-fable-5-2 has a row: without one a note carries a token count with no share, and
    with no window the every-request rule from 80 percent cannot fire. The first figure is
    a session's own (307,688 of 1,000,000)."""
    t = write(tmp_path, request(1, 307_688, 5, model="claude-fable-5-2"))
    note = hook(monkeypatch, capsys, t, "t-1")
    assert note is not None and "307,688 of 1,000,000 tokens (30%)" in note
    high = write(tmp_path, request(1, 850_000, 5, model="claude-fable-5-2") + [result(1)]
                 + request(2, 860_000, 6, model="claude-fable-5-2"))
    note = hook(monkeypatch, capsys, high, "t-2")
    assert note is not None and "860,000 of 1,000,000 tokens (86%)" in note


def test_the_window_can_be_set_by_the_environment(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WT_CONTEXT_WINDOW", "200000")
    t = write(tmp_path, request(1, 150_000, 5))
    assert "150,000 of 200,000 tokens (75%)" in hook(monkeypatch, capsys, t, "t-1")


# -- when it speaks ----------------------------------------------------------------------------

def test_silent_while_the_context_stays_in_its_tenth(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 410_000, 1) + [result(1)] + request(2, 430_000, 2))
    assert hook(monkeypatch, capsys, t, "t-2") is None


def test_speaks_when_the_context_crosses_into_a_new_tenth(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 495_000, 1) + [result(1)] + request(2, 505_000, 2))
    assert "505,000 of 1,000,000 tokens (50%)" in hook(monkeypatch, capsys, t, "t-2")


def test_speaks_on_every_request_from_eighty_percent(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 810_000, 1) + [result(1)] + request(2, 812_000, 2))
    assert "812,000 of 1,000,000 tokens (81%)" in hook(monkeypatch, capsys, t, "t-2")


def test_speaks_once_per_request_not_once_per_call(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 820_000, 1, tools=("a", "b")))
    assert hook(monkeypatch, capsys, t, "a-1") is not None
    assert hook(monkeypatch, capsys, t, "b-1") is None


def test_a_compaction_drop_is_a_new_tenth(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 899_000, 1) + [result(1)] + request(2, 61_000, 2))
    assert "61,000 of 1,000,000 tokens (6%)" in hook(monkeypatch, capsys, t, "t-2")


def test_with_no_window_it_speaks_on_each_new_hundred_thousand(tmp_path, monkeypatch, capsys):
    a = request(1, 190_000, 1, model="m-fixture") + [result(1)] + request(2, 195_000, 2, model="m-fixture")
    b = request(1, 195_000, 1, model="m-fixture") + [result(1)] + request(2, 205_000, 2, model="m-fixture")
    assert hook(monkeypatch, capsys, write(tmp_path, a), "t-2") is None
    assert hook(monkeypatch, capsys, write(tmp_path, b), "t-2") is not None


def test_a_subagent_call_gets_no_note(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 422_059, 5))
    assert hook(monkeypatch, capsys, t, "t-1", agent_id="agent-fixture") is None


def test_sidechain_records_are_not_the_session_s_context(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 495_000, 1) + [result(1)] + request(9, 990_000, 2, sidechain=True)
              + request(2, 499_000, 3))
    assert hook(monkeypatch, capsys, t, "t-2") is None      # 495k to 499k; the sidechain's 990k is ignored


def test_the_previous_request_is_found_past_a_large_tool_result(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cm, "TAIL_BYTES", 4096)
    t = write(tmp_path, request(1, 410_000, 1) + [result(1, size=50_000)] + request(2, 430_000, 2))
    assert hook(monkeypatch, capsys, t, "t-2") is None      # read back far enough to see request 1


# -- failure is visible, never fatal -----------------------------------------------------------

def test_an_unreadable_transcript_is_named_and_exits_zero(tmp_path, monkeypatch, capsys):
    note = hook(monkeypatch, capsys, tmp_path / "missing.jsonl", "t-1")
    assert note.startswith("Context meter: not read (FileNotFoundError)")


def test_a_transcript_without_usage_says_nothing(tmp_path, monkeypatch, capsys):
    assert hook(monkeypatch, capsys, write(tmp_path, []), "t-1") is None


def test_bad_stdin_prints_the_failure_line(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"{not json"), encoding="utf-8"))
    assert cm.main(["--hook"]) == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply["hookSpecificOutput"]["additionalContext"].startswith("Context meter failed: ")


def test_the_cli_prints_ascii_and_exits_zero(tmp_path):
    t = write(tmp_path, request(1, 422_059, 158))
    payload = {"transcript_path": str(t), "tool_use_id": "t-1", "hook_event_name": "PostToolUse"}
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "context_meter.py"), "--hook"],
                          input=json.dumps(payload).encode(), capture_output=True)
    assert proc.returncode == 0
    proc.stdout.decode("ascii")
    assert "422,059" in proc.stdout.decode("ascii")


def test_a_non_ascii_model_id_rides_as_an_escape(tmp_path, monkeypatch, capsys):
    t = write(tmp_path, request(1, 150_000, 5, model="mödel-fixture"))
    payload = {"transcript_path": str(t), "tool_use_id": "t-1"}
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode()), encoding="utf-8"))
    cm.main(["--hook"])
    out = capsys.readouterr().out
    out.encode("ascii")                                     # raises on any non-ASCII character
    assert "window unknown for mödel-fixture" in json.loads(out)["hookSpecificOutput"]["additionalContext"]


def test_print_mode_shows_the_note_whatever_the_band(tmp_path, capsys):
    t = write(tmp_path, request(1, 410_000, 1) + [result(1)] + request(2, 430_000, 2))
    assert cm.main(["--transcript", str(t)]) == 0
    assert "430,000 of 1,000,000 tokens (43%)" in capsys.readouterr().out
