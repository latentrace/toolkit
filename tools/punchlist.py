#!/usr/bin/env python3
"""Deterministic decision punch-list generator.

The 7am red/yellow/green view of what the loops decided, what waits on the maintainer, and
what is due. Aggregates structured repo state into four sections, emits Markdown
and JSON, and tags every line R/Y/G with a source pointer (file + the row/commit
it came from). No LLM in the core: build_punchlist() is a pure function of a
{source -> raw text} dict, so the same inputs always yield the same byte output.
Any natural-language summary is a later Cowork concern, out of scope here.

Sources and classification (one rule per source, all deterministic):

  Decisions waiting on you (Y, or R when BLOCKED)
    docs/Open_Loops.md  "## Open" table : stage rec|action AND owner contains the maintainer
    work/RUNNING.md     job blocks       : status contains "awaiting" (Y) / "BLOCKED" (R)
    docs/pending.md     "## Open questions" : each undecided question (a the maintainer call)

  Decisions made (FYI) (G)
    docs/Open_Loops.md  "## Open" table : stage contains "outcome"
    docs/Open_Loops.md  "## Closed"     : each closed bullet
    git (recent commits since the newest handoff) : each commit subject

  Due this week (Y)
    docs/outreach/Director_Todo.md "## This week (do in order)" : each card title

  Red/Yellow flags (Y warn, R fail)
    ops_check output : WARN (Y) / FAIL (R)
    docs/tasks.md    : a backlog card whose STATE contains "HIGH priority" (Y)

IO is separated from logic. load_sources_from_dir(root) reads the seven source
files by relative path; a missing file degrades to an empty source (no crash).
load_sources_live(root) additionally shells out to git and ops_check.py to refresh
the two capture sources -- never used in the golden test, which reads frozen
captures (git_recent.txt, ops_check.txt) from the fixture dir instead.

the frozen-fixture rule / brief: tests read tests/fixtures/punchlist/** only, never live state.
This tool writes NO data/*.csv and creates no Cowork artifact or schedule.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

# ----------------------------------------------------------------- layout ----
SECTION_WAITING = "Decisions waiting on you"
SECTION_FYI = "Decisions made (FYI)"
SECTION_DUE = "Due this week"
SECTION_FLAGS = "Red/Yellow flags"
SECTION_TITLES = [SECTION_WAITING, SECTION_FYI, SECTION_DUE, SECTION_FLAGS]

# source-name -> path relative to the root the sources are read from.
SOURCE_FILES = {
    "open_loops": "docs/Open_Loops.md",
    "running": "work/RUNNING.md",
    "pending": "docs/pending.md",
    "director_todo": "docs/outreach/Director_Todo.md",
    "tasks": "docs/tasks.md",
    "ops_check": "ops_check.txt",
    "git": "git_recent.txt",
    "loop_mine": "work/loop_mine/findings.json",
}

_MAX_TEXT = 240  # defensive clip for long live status strings; fixtures are short


def _item(tag: str, text: str, source: str) -> dict:
    text = text.strip()
    if len(text) > _MAX_TEXT:
        text = text[: _MAX_TEXT - 3] + "..."
    return {"tag": tag, "text": text, "source": source}


# -------------------------------------------------------- table-row helpers ----
def _table_cells(line: str):
    """Split a pipe table row into stripped cells, or None if not a table row."""
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")):
        return None
    return [c.strip() for c in s[1:-1].split("|")]


def _is_separator(cells) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-+:?", c or "-") for c in cells)


def _table_kv(line: str):
    """Parse a 2-column `| key | value |` row, preserving '|' inside value."""
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")):
        return None
    inner = s[1:-1]
    if "|" not in inner:
        return None
    key, value = inner.split("|", 1)
    return key.strip().lower(), value.strip()


def _iter_sections(text: str):
    """Yield (heading_or_None, line) so parsers can scope to a '## ' section."""
    heading = None
    for line in text.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
        yield heading, line


# ------------------------------------------------------------ per-source ----
def parse_open_loops(text: str):
    """Return (waiting_items, fyi_items) from the Open table + Closed list."""
    waiting, outcome, closed = [], [], []
    for heading, line in _iter_sections(text):
        if heading == "Open":
            cells = _table_cells(line)
            if not cells or len(cells) < 3 or _is_separator(cells):
                continue
            loop, stage, owner = cells[0], cells[1], cells[2]
            if loop.lower() == "loop" and stage.lower() == "stage":
                continue  # header
            stage_l = stage.lower()
            src = "docs/Open_Loops.md | Open"
            if "outcome" in stage_l:
                outcome.append(_item("G", loop, src))
            elif (stage_l.startswith("rec") or stage_l.startswith("action")) and "the maintainer" in owner:
                waiting.append(_item("Y", loop, src))
        elif heading == "Closed":
            s = line.strip()
            if s.startswith("- "):
                closed.append(_item("G", s[2:], "docs/Open_Loops.md | Closed"))
    return waiting, outcome + closed


def parse_running(text: str):
    """Return waiting items from job blocks whose status awaits/blocks a decision."""
    records, cur = [], None
    for line in text.splitlines():
        kv = _table_kv(line)
        if not kv:
            continue
        key, value = kv
        if key == "job":
            cur = {"job": value, "status": ""}
            records.append(cur)
        elif key == "status" and cur is not None and not cur["status"]:
            cur["status"] = value
    items = []
    for rec in records:
        status = rec["status"]
        status_l = status.lower()
        src = f"work/RUNNING.md | job {rec['job']}"
        text_line = f"{rec['job']}: {status}" if status else rec["job"]
        if "blocked" in status_l:
            items.append(_item("R", text_line, src))
        elif "awaiting" in status_l:
            items.append(_item("Y", text_line, src))
    return items


def parse_pending(text: str):
    """Return waiting items from the '## Open questions' bullets."""
    items = []
    for heading, line in _iter_sections(text):
        if heading != "Open questions":
            continue
        s = line.strip()
        if not s.startswith("- "):
            continue
        m = re.search(r"\*\*(.+?)\*\*", s)
        title = m.group(1) if m else s[2:]
        items.append(_item("Y", title, "docs/pending.md | Open questions"))
    return items


def parse_director_todo(text: str):
    """Return due-this-week items from the '## This week ...' cards."""
    items = []
    for heading, line in _iter_sections(text):
        if not (heading and heading.startswith("This week")):
            continue
        m = re.match(r"- \[ \] \*\*(.+?)\*\*", line.strip())
        if m:
            items.append(_item("Y", m.group(1), "docs/outreach/Director_Todo.md | This week"))
    return items


def parse_tasks(text: str):
    """Return yellow flags for backlog cards whose STATE is HIGH priority."""
    items, title, emitted = [], None, True
    for line in text.splitlines():
        m = re.match(r"- \[[ x]\] \*\*(.+?)\*\*", line.strip())
        if m:
            title, emitted = m.group(1), False
            continue
        if line.startswith("## "):
            title, emitted = None, True
            continue
        if title and not emitted and "high priority" in line.lower():
            items.append(_item("Y", title, "docs/tasks.md | STATE: HIGH priority"))
            emitted = True
    return items


_OPS_SECTION = re.compile(r"^--\s+(.*?)\s+-+\s*$")
_OPS_STATUS = re.compile(r"^\s+(WARN|FAIL)\s{2,}(.+?)\s*$")


def parse_ops_check(text: str):
    """Return flags: WARN -> yellow, FAIL -> red, scoped to the current section."""
    items, section = [], "(unknown)"
    for line in text.splitlines():
        ms = _OPS_SECTION.match(line)
        if ms:
            section = ms.group(1).strip()
            continue
        mst = _OPS_STATUS.match(line)
        if mst:
            level, msg = mst.group(1), mst.group(2)
            tag = "Y" if level == "WARN" else "R"
            items.append(_item(tag, msg, f"ops_check | {section}"))
    return items


def parse_loop_mine(text: str):
    """Return yellow flags for loop_mine's >=2x recurrences (a recurring lesson/stall
    is a class, not a one-off -- surface it at session start mapped to its standing fix).

    `text` is the work/loop_mine/findings.json sidecar (pinned schema: surface / key /
    count / standing_fix). The sidecar contains ONLY >=2x findings by construction, so
    every record renders as Y. An empty / absent / malformed sidecar -> no items
    (degrade-to-empty), so the golden path with no sidecar stays byte-stable. The source
    pointer is the mandatory file + which finding it came from."""
    if not text or not text.strip():
        return []
    try:
        findings = json.loads(text)
    except (ValueError, TypeError):
        return []
    if not isinstance(findings, list):
        return []
    items = []
    for f in findings:
        if not isinstance(f, dict):
            continue
        surface = f.get("surface", "")
        key = f.get("key", "")
        try:
            count = int(f.get("count"))
        except (TypeError, ValueError):
            continue
        if not surface or not key:
            continue
        fix = f.get("standing_fix") or ""
        noun = "lesson" if surface == "deltas-lesson" else "stall"
        if fix:
            text_line = (f"recurring {noun} `{key}` (x{count}) -- standing fix: {fix}; "
                         "if still recurring, the fix is not binding")
        else:
            text_line = (f"recurring {noun} `{key}` (x{count}) -- NO standing fix; "
                         "propose a pre-flight / skill rule for this class")
        items.append(_item("Y", text_line, f"loop_mine | {surface}:{key} (x{count})"))
    return items


def parse_git(text: str):
    """Return FYI items from `git log --oneline` lines (hash + subject)."""
    items = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        parts = s.split(None, 1)
        if len(parts) < 2:
            continue
        sha, subject = parts
        items.append(_item("G", subject, f"git {sha}"))
    return items


# ----------------------------------------------------------- aggregation ----
def build_punchlist(sources: dict) -> dict:
    """Pure: a {source -> raw text} dict in, the structured punch-list out."""
    g = lambda k: sources.get(k, "") or ""
    ol_waiting, ol_fyi = parse_open_loops(g("open_loops"))

    waiting = ol_waiting + parse_running(g("running")) + parse_pending(g("pending"))
    fyi = ol_fyi + parse_git(g("git"))
    due = parse_director_todo(g("director_todo"))
    flags = parse_ops_check(g("ops_check")) + parse_tasks(g("tasks")) + parse_loop_mine(g("loop_mine"))

    by_title = {
        SECTION_WAITING: waiting,
        SECTION_FYI: fyi,
        SECTION_DUE: due,
        SECTION_FLAGS: flags,
    }
    return {"sections": [{"title": t, "items": by_title[t]} for t in SECTION_TITLES]}


# -------------------------------------------------------------- rendering ----
def render_markdown(punchlist: dict, as_of: str) -> str:
    lines = [
        f"# Latent Trace decision punch-list - {as_of}",
        "",
        "_Deterministic aggregation. Tags: [R] red, [Y] yellow, [G] green. "
        "Each line cites its source._",
    ]
    for sec in punchlist["sections"]:
        lines.append("")
        lines.append(f"## {sec['title']}")
        lines.append("")
        if not sec["items"]:
            lines.append("- _(none)_")
            continue
        for it in sec["items"]:
            lines.append(f"- [{it['tag']}] {it['text']}")
            lines.append(f"  - source: {it['source']}")
    return "\n".join(lines) + "\n"


def render_json(punchlist: dict, as_of: str) -> str:
    obj = {
        "as_of": as_of,
        "sections": [
            {
                "title": sec["title"],
                "items": [
                    {"tag": it["tag"], "text": it["text"], "source": it["source"]}
                    for it in sec["items"]
                ],
            }
            for sec in punchlist["sections"]
        ],
    }
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


# ------------------------------------------------------------------- IO ----
def load_sources_from_dir(root) -> dict:
    """Read the seven source files under root; a missing file -> empty string."""
    root = Path(root)
    out = {}
    for name, rel in SOURCE_FILES.items():
        p = root / rel
        try:
            out[name] = p.read_text(encoding="utf-8")
        except (FileNotFoundError, NotADirectoryError, OSError):
            out[name] = ""
    # per-job running shards parse alongside the
    # legacy RUNNING.md -- parse_running walks | job | / | status | rows either way
    shard_dir = root / "work" / "running"
    if shard_dir.is_dir():
        shard_texts = []
        for p in sorted(shard_dir.glob("*.md")):
            try:
                shard_texts.append(p.read_text(encoding="utf-8"))
            except OSError:
                continue
        if shard_texts:
            out["running"] = "\n".join([out.get("running", "")] + shard_texts)
    return out


def _newest_handoff_date(root: Path):
    """Newest date among the tracked day files and the stanza folders (jobs commit shards;
    the day files stopped at 2026-09-22)."""
    base = root / "docs" / "session-handoffs"
    names = [p.name for p in base.glob("Session_Handoff_*.md")]
    if (base / "stanzas").is_dir():
        names += [p.name for p in (base / "stanzas").iterdir() if p.is_dir()]
    dates = sorted(m.group(1) for m in (re.search(r"(\d{4}-\d{2}-\d{2})", n) for n in names) if m)
    return dates[-1] if dates else None


def _run_git_recent(root: Path) -> str:
    since = _newest_handoff_date(root)
    cmd = ["git", "log", "--oneline", "--no-color"]
    if since:
        cmd.append(f"--since={since} 00:00:00")
    else:
        cmd.append("-n30")
    try:
        r = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, timeout=30)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _run_ops_check(root: Path) -> str:
    for argv in (["py", "-3.13", "ops_check.py"], [sys.executable, "ops_check.py"]):
        try:
            r = subprocess.run(argv, cwd=str(root), capture_output=True, text=True, timeout=120)
            if r.stdout:
                return r.stdout
        except (OSError, subprocess.SubprocessError):
            continue
    return ""


def load_sources_live(root) -> dict:
    """Like load_sources_from_dir, but refresh git + ops_check from the live repo."""
    root = Path(root)
    sources = load_sources_from_dir(root)
    sources["git"] = _run_git_recent(root)
    sources["ops_check"] = _run_ops_check(root)
    return sources


# ------------------------------------------------------------------ CLI ----
def _emit(text: str, dest):
    if dest in (None, "-"):
        sys.stdout.buffer.write(text.encode("utf-8"))
    else:
        Path(dest).write_text(text, encoding="utf-8", newline="\n")


def main(argv=None) -> int:
    here = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser(description="Deterministic R/Y/G decision punch-list.")
    ap.add_argument("--root", default=str(here),
                    help="dir to read sources from (default: repo root)")
    ap.add_argument("--as-of", default=None,
                    help="date stamp in the header (default: today)")
    ap.add_argument("--live", action="store_true",
                    help="refresh git + ops_check from the live repo (else read capture files)")
    ap.add_argument("--format", choices=["md", "json", "both"], default="md")
    ap.add_argument("--md-out", default="-", help="markdown destination ('-' = stdout)")
    ap.add_argument("--json-out", default="-", help="json destination ('-' = stdout)")
    args = ap.parse_args(argv)

    as_of = args.as_of
    if as_of is None:
        import datetime
        as_of = datetime.date.today().isoformat()

    root = Path(args.root)
    sources = load_sources_live(root) if args.live else load_sources_from_dir(root)
    punchlist = build_punchlist(sources)

    if args.format in ("md", "both"):
        _emit(render_markdown(punchlist, as_of), args.md_out)
    if args.format in ("json", "both"):
        _emit(render_json(punchlist, as_of), args.json_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
