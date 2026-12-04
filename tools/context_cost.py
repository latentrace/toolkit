#!/usr/bin/env python3
"""Measure where a Claude Code session's context went, from the session's own transcript.

The maintainer asked what Latent Trace could take from Sri Chandrasekar,
"Connector sprawl shows up before the bill does" (srichandrasekar.com, 2026-10-01) [Secondary]:
a question routed through five connectors took about nine minutes and 1.9 million tokens and
still came back right, because the first cost of sprawl is time and tokens, not accuracy. His
habit is to ask the model why a question was slow, and to look at how many tool calls it made
and how much came back from each. Asked of the model, that answer is a recollection. The
transcript holds the numbers, so this reads them (the model-routing rule Tier 0: code, no model).

    python3 tools/context_cost.py [<transcript.jsonl> ...] [--all | --recent N] [--top N]
                                  [--json | --orient] [--projects-dir <dir>]

With no path it reads the newest transcript for this repository under
``$CLAUDE_CONFIG_DIR/projects/`` (default ``~/.claude/projects/``), in the folder Claude Code
names after the working directory; ``--all`` reads every transcript there and adds them up.

What it reports, per transcript and in total:
  floor  the context the first request carried: the system prompt, tool definitions, the skill
         listing, CLAUDE.md and the opening message, before any tool ran
  peak   the largest context any request carried
  read   the sum of every request's context. Each request re-reads everything before it, which
         is the compounding the essay describes; the cached share is printed beside it
  tools  per tool name: calls, characters returned, tokens estimated at four characters each
         (marked ~), the largest single result, seconds from call to result, errors, and
         results the harness persisted to disk because they were too large to inline
  top    the N heaviest results, by the tool and the input that produced them

An earlier job added what the five token-saving tools the maintainer asked about would act
on. A result is re-read by every later request until the context shrinks below the request that
first carried it (a compaction or a cleared result), so each result also carries
``carried``: its estimated tokens times those requests. ``floor share`` is the floor times the
requests over the total read, the part no output filter can reach. Shell results (Bash,
PowerShell) are grouped by the program that produced them, read from the model's own command
(an interpreter resolves to its script or module, git to its subcommand), which is the split an
output filter such as rtk is judged on.

Request tokens come from the API's own usage block. Tool results are measured in characters
because the transcript does not tokenize them. Subagent (sidechain) rows are left out of the
main session's numbers. A tool result is fetched content, so only its size leaves this script;
its text is never printed. Exit 0 on a report, 2 when no transcript is found. Stdlib only;
UTF-8 in, ASCII out.
"""
import argparse
import json
import os
import re
import shlex
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wt.paths import ROOT  # noqa

CHARS_PER_TOKEN = 4  # a rough English average; every figure derived from it is marked "~"
PERSISTED_MARK = "<persisted-output>"

# The input field that best names a call, per built-in tool; anything else falls back below.
_NAMING_FIELD = {"Bash": "description", "Read": "file_path", "Write": "file_path",
                 "Edit": "file_path", "Grep": "pattern", "Glob": "pattern", "WebFetch": "url",
                 "WebSearch": "query", "Agent": "description", "Skill": "skill",
                 "ToolSearch": "query"}
_FALLBACK_FIELDS = ("query", "url", "q", "description", "path", "file_path", "command",
                    "pattern", "endpoint_id")
SHELL_TOOLS = ("Bash", "PowerShell")
_PROGRAM_OK = re.compile(r"^[A-Za-z0-9._+-]{1,40}$")
_PYTHON = re.compile(r"^(python3?(\.\d+)?|py)(\.exe)?$", re.I)
_WRAPPERS = {"env", "time", "nohup", "nice", "timeout"}
# The programs whose output rtk's own README and feature page say it filters (read 2026-10-28,
# Tier B), plus every git subcommand. Names only: this decides which
# rows count toward the share an output filter could reach, nothing else.
FILTERED_PROGRAMS = {"ls", "tree", "cat", "head", "tail", "grep", "rg", "ast-grep", "find",
                     "cargo", "npm", "pnpm", "ruff", "mypy", "pytest", "pip", "go", "docker",
                     "gh", "kubectl"}
FILTER_BAR_PCT = 5  # below this share of the read, leave rtk alone


def _ascii(text):
    return str(text).encode("ascii", "replace").decode("ascii")


# -- locating transcripts ----------------------------------------------------------------------

def projects_dir(env=None):
    """``$CLAUDE_CONFIG_DIR/projects``, or ``~/.claude/projects`` when the variable is unset."""
    env = os.environ if env is None else env
    base = env.get("CLAUDE_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".claude") / "projects"


def repo_slug(root=ROOT):
    """Claude Code names a project's transcript folder after its path, every character outside
    [A-Za-z0-9] replaced by '-' (``/home/user/toolkit`` -> ``-home-user-toolkit``)."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(root))


def project_folder(base, root=ROOT):
    """The folder holding this repository's transcripts: the exact slug, then a case-insensitive
    match, then any folder ending in ``-<repo folder name>`` with the newest transcript (a clone
    at another path). None when nothing matches."""
    base = Path(base)
    if not base.is_dir():
        return None
    slug = repo_slug(root)
    if (base / slug).is_dir():
        return base / slug
    folders = [p for p in base.iterdir() if p.is_dir()]
    for p in folders:
        if p.name.lower() == slug.lower():
            return p
    tail = "-" + re.sub(r"[^A-Za-z0-9]", "-", Path(root).name)
    candidates = [p for p in folders if p.name.endswith(tail) and transcripts(p)]
    if not candidates:
        return None
    return max(candidates, key=lambda p: transcripts(p)[-1].stat().st_mtime)


def transcripts(folder):
    """The main-session transcripts directly in a project folder, oldest first by mtime."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)


def own_transcript(folder, env=None):
    """This session's transcript, ``<folder>/<CLAUDE_CODE_SESSION_ID>.jsonl``, when Claude Code names
    the session in the environment (it does for its Bash and PowerShell children, read 2026-12-03)
    and the file is there; else None. An id that is not a bare token is not followed."""
    env = os.environ if env is None else env
    sid = (env.get("CLAUDE_CODE_SESSION_ID") or "").strip()
    if not folder or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", sid):
        return None
    path = Path(folder) / (sid + ".jsonl")
    return path if path.is_file() else None


def _warn(msg):
    print(msg, file=sys.stderr)


def current_transcript(folder, env=None, warn=None):
    """The transcript a session means by "this session": its own (own_transcript), else the newest
    in the folder, with a warning naming it, because with two sessions in one folder the newest can
    be the other one's. None when the folder holds none."""
    own = own_transcript(folder, env)
    if own is not None:
        return own
    found = transcripts(folder) if folder else []
    if not found:
        return None
    (warn or _warn)("context_cost: this session's transcript is not identified "
                    "(CLAUDE_CODE_SESSION_ID); reading the newest, " + _ascii(found[-1].name))
    return found[-1]


def load(path):
    """``(rows, unreadable)`` for one transcript; a line that is not a JSON object is counted,
    never fatal, because the format is the harness's and can change under us."""
    rows, unreadable = [], 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                unreadable += 1
                continue
            if isinstance(obj, dict):
                rows.append(obj)
            else:
                unreadable += 1
    return rows, unreadable


# -- measuring ---------------------------------------------------------------------------------

def _ts(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _context(usage):
    """Tokens one request carried: uncached input plus cache reads plus cache writes."""
    return sum(int(usage.get(k) or 0) for k in
               ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


def result_size(content):
    """``(characters, images)`` of a tool_result's content, a string or a list of blocks. A block
    that is neither text nor image is counted at the length of its JSON."""
    if isinstance(content, str):
        return len(content), 0
    chars = images = 0
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            chars += len(block.get("text") or "")
        elif block.get("type") == "image":
            images += 1
        else:
            chars += len(json.dumps(block, ensure_ascii=False))
    return chars, images


def _first_text(content):
    if isinstance(content, str):
        return content
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "text":
            return block.get("text") or ""
    return ""


def describe(name, tool_input, width=70):
    """A short label for a call, from the model's own input (never from the result)."""
    if not isinstance(tool_input, dict) or not tool_input:
        return ""
    value = tool_input.get(_NAMING_FIELD.get(name, ""))
    if not value:
        value = next((tool_input[k] for k in _FALLBACK_FIELDS if tool_input.get(k)), None)
    if not value:
        key = next(iter(tool_input))
        value = f"{key}={tool_input[key]}"
    return _ascii(" ".join(str(value).split())[:width])


def _base(word):
    return re.split(r"[\\/]", word)[-1]


def _clean(word):
    return word if _PROGRAM_OK.match(word) else "<arg>"


def _name(word):
    """A program or script named by its last path component; a URL is never a name."""
    return "<arg>" if "://" in word else _clean(_base(word))


def program(command):
    """What produced a shell result, from the model's own command: the first program it names,
    a Python interpreter resolved to its script or module and git to its subcommand. A compound
    command (``a; b``, ``a && b``) is credited whole to its first program, so the split is exact
    only for single commands and pipelines. Nothing else of the command is kept, and a word that
    is not a plain name prints as ``<arg>``."""
    words = []
    for seg in re.split(r"\|\||&&|[|;\n]", str(command or "")):
        try:  # POSIX quoting eats a Windows path's backslashes, so such a segment splits plainly
            words = shlex.split(seg) if "\\" not in seg else seg.split()
        except ValueError:
            words = seg.split()
        while words:
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
                words.pop(0)
            elif _base(words[0]) in _WRAPPERS:
                wrapper = _base(words.pop(0))
                while words and words[0].startswith("-"):
                    words.pop(0)
                if wrapper == "timeout" and words:
                    words.pop(0)  # the duration
            else:
                break
        if words:  # a segment that only sets variables (W=...; ls) produced nothing
            break
    if not words:
        return "<none>"
    if "://" in words[0]:
        return "<arg>"
    head, rest = _base(words[0]), words[1:]
    if _PYTHON.match(head):
        while rest and rest[0].startswith("-") and rest[0] not in ("-m", "-c", "-"):
            if rest.pop(0) in ("-X", "-W") and rest:
                rest.pop(0)
        if rest[:1] == ["-m"] and len(rest) > 1:
            return _clean(rest[1])
        if rest[:1] in (["-c"], ["-"]):
            return _clean(head) + " " + rest[0]  # an inline or stdin script
        return _name(rest[0]) if rest else _clean(head)
    if head == "git":
        while rest and rest[0].startswith("-"):
            if rest.pop(0) in ("-C", "-c") and rest:
                rest.pop(0)
        return "git " + _clean(rest[0]) if rest else "git"
    return _clean(head)


def _carried(ctx, results):
    """Set each result's ``carried_requests``: the requests from the first one that carried it
    up to, not including, the first whose context is smaller than that one's (the result was
    compacted or cleared away). Next-smaller-element over the request contexts, one pass."""
    stop = [len(ctx)] * len(ctx)
    stack = []
    for j, c in enumerate(ctx):
        while stack and c < ctx[stack[-1]]:
            stop[stack.pop()] = j
        stack.append(j)
    for r in results:
        k = r.pop("after")
        r["carried_requests"] = stop[k] - k if k < len(ctx) else 0


def measure(rows):
    """The report for one transcript's parsed rows. Pure."""
    requests = {}   # message id -> usage, first-seen order (one response spans several rows)
    calls = {}      # tool_use id -> {name, label, ts}
    results = []
    answered = set()
    first = last = None
    sidechain = 0
    for row in rows:
        ts = _ts(row.get("timestamp")) if row.get("timestamp") else None
        if ts is not None:
            first = ts if first is None or ts < first else first
            last = ts if last is None or ts > last else last
        if row.get("isSidechain"):
            sidechain += 1
            continue
        msg = row.get("message")
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        if row.get("type") == "assistant":
            mid, usage = msg.get("id"), msg.get("usage")
            if mid and isinstance(usage, dict) and mid not in requests:
                requests[mid] = usage
            for b in blocks:
                if b.get("type") == "tool_use" and b.get("id"):
                    name = b.get("name") or "?"
                    tool_input = b.get("input") if isinstance(b.get("input"), dict) else {}
                    calls[b["id"]] = {
                        "name": name, "label": describe(name, tool_input), "ts": ts,
                        "program": (program(tool_input.get("command"))
                                    if name in SHELL_TOOLS else None)}
        elif row.get("type") == "user":
            for b in blocks:
                if b.get("type") != "tool_result":
                    continue
                answered.add(b.get("tool_use_id"))
                call = calls.get(b.get("tool_use_id"),
                                 {"name": "?", "label": "", "ts": None, "program": None})
                chars, images = result_size(b.get("content"))
                seconds = None
                if ts is not None and call["ts"] is not None:
                    seconds = max((ts - call["ts"]).total_seconds(), 0.0)
                results.append({
                    "tool": call["name"], "label": call["label"], "chars": chars,
                    "images": images, "seconds": seconds, "error": bool(b.get("is_error")),
                    "persisted": _first_text(b.get("content")).lstrip().startswith(PERSISTED_MARK),
                    "program": call["program"], "after": len(requests),
                })
    ctx = [_context(u) for u in requests.values()]
    _carried(ctx, results)
    return {
        "requests": len(ctx),
        "floor_tokens": ctx[0] if ctx else 0,
        "floor_carried_tokens": ctx[0] * len(ctx) if ctx else 0,
        "peak_tokens": max(ctx, default=0),
        "last_tokens": ctx[-1] if ctx else 0,
        "read_tokens": sum(ctx),
        "cached_read_tokens": sum(int(u.get("cache_read_input_tokens") or 0)
                                  for u in requests.values()),
        "output_tokens": sum(int(u.get("output_tokens") or 0) for u in requests.values()),
        "wall_seconds": (last - first).total_seconds() if first and last else 0.0,
        "sidechain_rows": sidechain,
        "unanswered_calls": len(set(calls) - answered),
        "results": results,
    }


# -- timing -----------------------------------------------------
# The cycle row's clock, read from the same transcript: where the wall time went between the model,
# the tools and a person. A person's message is a main-session `user` row with text and no
# tool_result, not marked isMeta, whose origin (when the row has one) is a person's; a launch or
# task notification has an origin of another kind and starts or wakes the session without being
# typed. Wait is the gap from the end of the assistant's turn (a reply with no tool call open) to the
# next such message, plus
# the time a question tool (ASK_TOOLS) sat open, since that is a person answering. Tool time is the
# union of call-to-result intervals of every other tool, so parallel calls are not counted twice.
# Idle is the same gap before a message nobody typed (a notification waking the session). Model
# time is what remains of the wall time. The first message has no wait before it.
ASK_TOOLS = {"AskUserQuestion"}
_HUMAN_ORIGINS = {"", "human", "user", "prompt", "typed"}


def _person_message(row):
    if row.get("type") != "user" or row.get("isSidechain") or row.get("isMeta"):
        return False
    origin = row.get("origin")
    if isinstance(origin, dict) and str(origin.get("kind") or "") not in _HUMAN_ORIGINS:
        return False
    msg = row.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, str):
        return bool(content.strip())
    if isinstance(content, list):
        kinds = {b.get("type") for b in content if isinstance(b, dict)}
        return "tool_result" not in kinds and bool(kinds & {"text", "image"})
    return False


def _union_seconds(spans):
    total, end = 0.0, None
    for a, b in sorted(spans):
        if end is None or a > end:
            total += (b - a).total_seconds()
            end = b
        elif b > end:
            total += (b - end).total_seconds()
            end = b
    return total


def timing(rows):
    """{start, end, wall_seconds, wait_seconds, tool_seconds, idle_seconds, model_seconds,
    human_turns, session_id} (idle: the gaps before a launch or notification, which nobody typed) for one transcript's parsed rows; start and end are ISO strings in UTC, or ""
    with no timestamp. Pure."""
    first = last = None
    last_assistant = None
    calls, tool_spans, wait_spans, idle_spans, turns, session = {}, [], [], [], 0, ""
    seen_first_message = False
    for row in rows:
        ts = _ts(row.get("timestamp")) if row.get("timestamp") else None
        if row.get("sessionId") and not session:
            session = str(row["sessionId"])
        if row.get("isSidechain") or ts is None:
            continue
        first = ts if first is None or ts < first else first
        last = ts if last is None or ts > last else last
        msg = row.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        if row.get("type") == "assistant":
            used = False
            for b in blocks:
                if b.get("type") == "tool_use" and b.get("id"):
                    calls[b["id"]] = (b.get("name") or "?", ts)
                    used = True
            # a wait opens only where the turn ended: a reply with no tool call and none still open
            # (a message typed while a tool runs is tool time, not waiting)
            last_assistant = None if (used or calls) else ts
        elif row.get("type") == "user":
            if not any(b.get("type") == "tool_result" for b in blocks):
                gap = ((last_assistant, ts)
                       if seen_first_message and last_assistant is not None and ts > last_assistant
                       else None)
                if _person_message(row):
                    turns += 1
                    if gap:
                        wait_spans.append(gap)
                elif gap:
                    idle_spans.append(gap)
                seen_first_message = True
                last_assistant = None   # one gap per turn end
            for b in blocks:
                if b.get("type") != "tool_result":
                    continue
                name, start = calls.pop(b.get("tool_use_id"), (None, None))
                if start is None or ts < start:
                    continue
                if name in ASK_TOOLS:
                    wait_spans.append((start, ts))
                else:
                    tool_spans.append((start, ts))
    wall = (last - first).total_seconds() if first and last else 0.0
    # Each second is counted once, in the first class that covers it: wait, then tools, then idle.
    wait = _union_seconds(wait_spans)
    tool = _union_seconds(wait_spans + tool_spans) - wait
    idle = _union_seconds(wait_spans + tool_spans + idle_spans) - wait - tool
    return {
        "start": _utc(first), "end": _utc(last), "wall_seconds": wall,
        "wait_seconds": wait, "tool_seconds": tool, "idle_seconds": idle,
        "model_seconds": max(wall - wait - idle - tool, 0.0), "human_turns": turns,
        "session_id": session,
    }


def _utc(d):
    if d is None:
        return ""
    from datetime import timezone
    if d.tzinfo is not None:
        d = d.astimezone(timezone.utc).replace(tzinfo=None)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def _carried_tokens(r):
    return (r["chars"] // CHARS_PER_TOKEN) * r.get("carried_requests", 0)


def by_tool(results):
    """Per tool name: calls, chars, ~tokens, ~tokens carried, largest result, seconds, errors,
    persisted, images."""
    table = {}
    for r in results:
        t = table.setdefault(r["tool"], {"calls": 0, "chars": 0, "max_chars": 0, "seconds": 0.0,
                                         "errors": 0, "persisted": 0, "images": 0,
                                         "carried_tokens": 0})
        t["calls"] += 1
        t["chars"] += r["chars"]
        t["max_chars"] = max(t["max_chars"], r["chars"])
        t["seconds"] += r["seconds"] or 0.0
        t["errors"] += r["error"]
        t["persisted"] += r["persisted"]
        t["images"] += r["images"]
        t["carried_tokens"] += _carried_tokens(r)
    for t in table.values():
        t["est_tokens"] = t["chars"] // CHARS_PER_TOKEN
    return dict(sorted(table.items(), key=lambda kv: (-kv[1]["chars"], kv[0])))


def by_program(results):
    """Shell results only, per producing program: calls, chars, ~tokens, ~tokens carried; the
    heaviest carried first."""
    table = {}
    for r in results:
        if not r.get("program"):
            continue
        t = table.setdefault(r["program"], {"calls": 0, "chars": 0, "carried_tokens": 0})
        t["calls"] += 1
        t["chars"] += r["chars"]
        t["carried_tokens"] += _carried_tokens(r)
    for t in table.values():
        t["est_tokens"] = t["chars"] // CHARS_PER_TOKEN
    return dict(sorted(table.items(), key=lambda kv: (-kv[1]["carried_tokens"], kv[0])))


def heaviest(results, n):
    return sorted(results, key=lambda r: -r["chars"])[:max(n, 0)]


# -- rendering ---------------------------------------------------------------------------------

def _clock(seconds):
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m:02d}m {s:02d}s" if h else f"{m}m {s:02d}s"


def _n(value):
    return f"{int(value):,}"


def shares(rep):
    """Percent of the total read that the floor and the tool results account for."""
    read = rep["read_tokens"]
    carried = sum(_carried_tokens(r) for r in rep["results"])
    return {"floor_pct": 100 * rep["floor_carried_tokens"] // read if read else 0,
            "results_carried_tokens": carried,
            "results_pct": 100 * carried // read if read else 0}


def headline(rep):
    cached = (100 * rep["cached_read_tokens"] // rep["read_tokens"]) if rep["read_tokens"] else 0
    chars = sum(r["chars"] for r in rep["results"])
    s = shares(rep)
    return [
        f"requests {rep['requests']} | wall {_clock(rep['wall_seconds'])} | "
        f"floor {_n(rep['floor_tokens'])} tok | peak {_n(rep['peak_tokens'])} tok | "
        f"read {_n(rep['read_tokens'])} tok ({cached}% cache reads) | "
        f"out {_n(rep['output_tokens'])} tok",
        f"tool results: {len(rep['results'])} calls, {_n(chars)} chars "
        f"(~{_n(chars // CHARS_PER_TOKEN)} tok)",
        f"of the read: floor x requests {s['floor_pct']}% | tool results carried "
        f"~{_n(s['results_carried_tokens'])} tok, ~{s['results_pct']}% | the rest is the "
        f"conversation (replies, prompts, attachments)",
    ]


def render(rep, top=10):
    lines = headline(rep)
    table = by_tool(rep["results"])
    if table:
        lines += ["", f"{'tool':<34}{'calls':>6}{'chars':>11}{'~tok':>9}{'~carried':>13}"
                      f"{'max':>9}{'secs':>8}{'err':>5}{'persisted':>11}"]
        for name, t in table.items():
            lines.append(f"{_ascii(name)[:33]:<34}{t['calls']:>6}{_n(t['chars']):>11}"
                         f"{_n(t['est_tokens']):>9}{_n(t['carried_tokens']):>13}"
                         f"{_n(t['max_chars']):>9}"
                         f"{t['seconds']:>8.1f}{t['errors']:>5}{t['persisted']:>11}")
    programs = by_program(rep["results"])
    if programs:
        lines += ["", f"shell results by program (top {min(top, len(programs))} of "
                      f"{len(programs)}, by ~carried)",
                  f"{'program':<34}{'calls':>6}{'chars':>11}{'~tok':>9}{'~carried':>13}"]
        for name, t in list(programs.items())[:max(top, 0)]:
            lines.append(f"{_ascii(name)[:33]:<34}{t['calls']:>6}{_n(t['chars']):>11}"
                         f"{_n(t['est_tokens']):>9}{_n(t['carried_tokens']):>13}")
    heavy = heaviest(rep["results"], top)
    if heavy:
        lines += ["", f"heaviest {len(heavy)} results"]
        for r in heavy:
            flag = "  [persisted]" if r["persisted"] else ""
            lines.append(f"  {_n(r['chars']):>9}  {_ascii(r['tool'])[:30]:<30}  {r['label']}{flag}")
    return "\n".join(lines)


def combine(reports):
    """One report over several sessions: sums, with floor the median session floor."""
    floors = sorted(r["floor_tokens"] for r in reports)
    return {
        "requests": sum(r["requests"] for r in reports),
        "floor_tokens": floors[len(floors) // 2] if floors else 0,
        "floor_carried_tokens": sum(r["floor_carried_tokens"] for r in reports),
        "peak_tokens": max((r["peak_tokens"] for r in reports), default=0),
        "last_tokens": reports[-1]["last_tokens"] if reports else 0,
        "read_tokens": sum(r["read_tokens"] for r in reports),
        "cached_read_tokens": sum(r["cached_read_tokens"] for r in reports),
        "output_tokens": sum(r["output_tokens"] for r in reports),
        "wall_seconds": sum(r["wall_seconds"] for r in reports),
        "sidechain_rows": sum(r["sidechain_rows"] for r in reports),
        "unanswered_calls": sum(r["unanswered_calls"] for r in reports),
        "results": [x for r in reports for x in r["results"]],
    }


def filtered(name):
    return name in FILTERED_PROGRAMS or name.startswith("git ")


def orient_lines(rep, sessions, top=5):
    """The short meter orient prints: what the mean request carried against the floor, the
    floor's and the tool results' shares of the read, the heaviest shell programs, and the share
    an output filter such as rtk could reach, against the bar. Pure."""
    read = rep["read_tokens"]
    if not rep["requests"] or not read:
        return ["  no requests in the newest %d transcript(s)" % sessions]
    mean = read // rep["requests"]
    floor = rep["floor_tokens"] or 1
    s = shares(rep)
    programs = by_program(rep["results"])
    pct = lambda tokens: 100.0 * tokens / read  # noqa
    reach = pct(sum(t["carried_tokens"] for n, t in programs.items() if filtered(n)))
    heavy = ", ".join("%s %.1f%%" % (_ascii(n), pct(t["carried_tokens"]))
                      for n, t in list(programs.items())[:top]) or "none"
    verdict = "under" if reach < FILTER_BAR_PCT else "AT OR OVER"
    return [
        "  newest %d session(s), %s requests: the mean request carried %s tok, %.1fx the floor; "
        "floor x requests %d%% of the read, tool results carried ~%d%%"
        % (sessions, _n(rep["requests"]), _n(mean), mean / floor, s["floor_pct"],
           s["results_pct"]),
        "  heaviest shell programs (share of the read): %s" % heavy,
        "  programs rtk filters carried %.1f%% of the read, %s the %d%% bar" % (reach, verdict, FILTER_BAR_PCT),
    ]


def _json_view(rep, top):
    view = {k: v for k, v in rep.items() if k != "results"}
    view.update(shares(rep))
    view["tools"] = by_tool(rep["results"])
    view["programs"] = by_program(rep["results"])
    view["heaviest"] = heaviest(rep["results"], top)
    return view


def main(argv=None):
    ap = argparse.ArgumentParser(description="Where a Claude Code session's context went.")
    ap.add_argument("paths", nargs="*", type=Path, help="transcript .jsonl files")
    ap.add_argument("--all", action="store_true",
                    help="every transcript in this repository's project folder")
    ap.add_argument("--projects-dir", type=Path, default=None,
                    help="override $CLAUDE_CONFIG_DIR/projects")
    ap.add_argument("--recent", type=int, default=None, metavar="N",
                    help="the newest N transcripts in this repository's project folder; N=1, the "
                         "default, reads this session's own (CLAUDE_CODE_SESSION_ID) when it is there")
    ap.add_argument("--orient", action="store_true",
                    help="the three-line meter orient prints, over the transcripts read")
    ap.add_argument("--top", type=int, default=10, help="heaviest results to list (default 10)")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    a = ap.parse_args(argv)

    paths = list(a.paths)
    if not paths:
        base = a.projects_dir or projects_dir()
        folder = project_folder(base)
        found = transcripts(folder) if folder else []
        if not found:
            print(f"context_cost: no transcript found for {_ascii(repo_slug())} under "
                  f"{_ascii(base)}")
            return 2
        if a.all:
            paths = found
        elif max(a.recent or 1, 1) == 1:
            paths = [current_transcript(folder)]       # this session's, not the newest (F4)
        else:
            paths = found[-a.recent:]

    if a.orient:
        reports = [measure(load(p)[0]) for p in paths]
        print("\n".join(orient_lines(combine(reports), len(reports))))
        return 0
    reports, out = [], {"sessions": []}
    for path in paths:
        rows, unreadable = load(path)
        rep = measure(rows)
        reports.append(rep)
        if a.json:
            out["sessions"].append({"path": _ascii(path), "unreadable_lines": unreadable,
                                    **_json_view(rep, a.top)})
        else:
            print(f"context_cost: {_ascii(path)} ({len(rows)} rows, {unreadable} unreadable, "
                  f"{rep['sidechain_rows']} sidechain rows left out)")
            print(render(rep, a.top) if len(paths) == 1 else "  " + "\n  ".join(headline(rep)))
    if len(reports) > 1:
        total = combine(reports)
        if a.json:
            out["total"] = _json_view(total, a.top)
        else:
            print(f"\ntotal over {len(reports)} transcripts (floor is the median session's)")
            print(render(total, a.top))
    if a.json:
        print(json.dumps(out, ensure_ascii=True, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
