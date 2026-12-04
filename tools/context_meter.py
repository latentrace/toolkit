#!/usr/bin/env python3
"""The context note a PostToolUse hook hands the model: how much of its window the session holds.

Mainplane
ends every tool result with `time 3m12s context 48210`, so its model watches its budget fall. Claude
Code tracks the same number for the session (`context_usage`) but, in the transcripts read on
2026-10-31, hands the model none of it. This reads the transcript's own usage blocks and says it
(the model-routing rule Tier 0: code, no model). It reads and never writes.

    python3 tools/context_meter.py --hook                 PostToolUse hook, JSON on stdin
    python3 tools/context_meter.py --transcript PATH      print the note for the newest request

The context of a request is its input, cache-creation and cache-read tokens, from the newest
main-chain (not sidechain) assistant record's `usage`. The window comes from WT_CONTEXT_WINDOW, else
from the model id (WINDOWS: each figure is the `context_usage.max_tokens` a session of that model
reported, or the house's record of the model), else the note says the window is unknown. Time runs
from the transcript's first record to that request.

It speaks once per request, on the request's first tool call, and only when the context has crossed
into a new tenth of the window since the request before (a compaction's drop counts), and on every
request from 80% of the window. With no window it speaks on each new hundred thousand tokens. A
subagent's call (the payload names an agent_id) gets no note: its context is not the session's.

Fail-open: exit 0 always. A transcript that cannot be read is named in the note; any other error
prints one line of context in its place. Stdlib only; UTF-8 in, ASCII JSON out.
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

# The window of each model, matched as a prefix of the model id. Sources: claude-opus-5-5 and
# claude-fable-5-1, the context_usage.max_tokens their sessions reported to the Remote API on
# 2026-10-31 (1,000,000 each); the Haiku pair, leg C;
# claude-fable-5-2, the window a keyboard session's own process reported on 2026-11-10 (1,000,000, with
# 307,688 in use), the day the hook was wired and that session's note came out with no share.
WINDOWS = {"claude-opus-5-5": 1_000_000, "claude-fable-5-1": 1_000_000, "claude-fable-5-2": 1_000_000,
           "claude-haiku-5-5": 1_000_000, "claude-haiku-4-5": 200_000}
TAIL_BYTES = 2 * 1024 * 1024    # read from the end first; doubled until two requests are in reach
HEAD_BYTES = 64 * 1024
HIGH = 80                       # from this percent of the window, every request gets the note
FAIL = "Context meter failed: {}"


def _int(value):
    return value if isinstance(value, int) else 0


def context_of(usage):
    return (_int(usage.get("input_tokens")) + _int(usage.get("cache_creation_input_tokens"))
            + _int(usage.get("cache_read_input_tokens")))


def _lines(path, nbytes):
    """The whole lines in the last nbytes of the file, and whether the read reached its start."""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        start = max(0, size - nbytes)
        fh.seek(start)
        data = fh.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    return (lines if start == 0 else lines[1:]), start == 0


def requests(lines):
    """[{id, context, model, ts, first_tool}] for each main-chain request with usage, in file order."""
    out, by_id = [], {}
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict) or rec.get("type") != "assistant" or rec.get("isSidechain"):
            continue
        msg = rec.get("message")
        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
            continue
        mid = msg.get("id") or rec.get("uuid")
        req = by_id.get(mid)
        if req is None:
            req = {"id": mid, "context": context_of(msg["usage"]), "model": str(msg.get("model") or ""),
                   "ts": rec.get("timestamp"), "first_tool": None}
            by_id[mid] = req
            out.append(req)
        for block in msg.get("content") if isinstance(msg.get("content"), list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and req["first_tool"] is None:
                req["first_tool"] = block.get("id")
    return out


def last_two(path):
    """The newest request and the one before it (or None), reading back from the end of the file."""
    n = TAIL_BYTES
    while True:
        lines, whole = _lines(path, n)
        reqs = requests(lines)
        if len(reqs) >= 2 or whole:
            return (reqs[-1] if reqs else None), (reqs[-2] if len(reqs) >= 2 else None)
        n *= 2


def first_stamp(path):
    with open(path, "rb") as fh:
        head = fh.read(HEAD_BYTES).decode("utf-8", errors="replace")
    for line in head.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("timestamp"):
            return rec["timestamp"]
    return None


def _when(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def elapsed(start, end):
    a, b = _when(start), _when(end)
    if not a or not b:
        return None
    minutes = max(0, int((b - a).total_seconds() // 60))
    return f"{minutes // 60}h{minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m"


def window_for(model):
    env = os.environ.get("WT_CONTEXT_WINDOW", "").replace(",", "").strip()
    if env.isdigit() and int(env) > 0:
        return int(env)
    return next((w for prefix, w in WINDOWS.items() if model.startswith(prefix)), None)


def band(context, window):
    return context * 10 // window if window else context // 100_000


def should_speak(cur, prev, window):
    if prev is None or band(cur["context"], window) != band(prev["context"], window):
        return True
    return bool(window) and cur["context"] * 100 >= HIGH * window


def note(cur, window, start):
    ctx = f"{cur['context']:,}"
    size = (f"{ctx} of {window:,} tokens ({cur['context'] * 100 // window}%)" if window
            else f"{ctx} tokens (window unknown for {cur['model'] or 'an unnamed model'})")
    when = elapsed(start, cur["ts"])
    return (f"Context meter: {size} at the request that made this call"
            + (f", {when} into the session." if when else "."))


def build(payload, force=False):
    """The note for this call, or None when the meter has nothing to say."""
    if payload.get("agent_id"):
        return None
    path = payload.get("transcript_path")
    try:
        cur, prev = last_two(path)
        start = first_stamp(path)
    except (OSError, TypeError) as exc:
        return f"Context meter: not read ({type(exc).__name__}); the session's context use is unknown."
    if cur is None:
        return None
    tool = payload.get("tool_use_id")
    if not force and tool and cur["first_tool"] and tool != cur["first_tool"]:
        return None
    window = window_for(cur["model"])
    if not force and not should_speak(cur, prev, window):
        return None
    return note(cur, window, start)


def _emit(text):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}},
                     ensure_ascii=True))


def main(argv=None):
    ap = argparse.ArgumentParser(description="The context note for a PostToolUse hook.")
    ap.add_argument("--hook", action="store_true", help="hook mode: PostToolUse JSON on stdin")
    ap.add_argument("--transcript", type=Path, default=None, help="print mode: the transcript to read")
    a = ap.parse_args(argv)
    if not a.hook:
        text = build({"transcript_path": a.transcript}, force=True)
        print((text or f"context meter: no request with usage in {a.transcript}")
              .encode("ascii", "replace").decode("ascii"))
        return 0
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
        text = build(payload if isinstance(payload, dict) else {})
    except Exception as exc:        # a hook must never break the session it serves
        text = FAIL.format(type(exc).__name__)
    if text:
        _emit(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
