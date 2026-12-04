#!/usr/bin/env python3
"""board_lag -- the board-drift closer.

ONE home for parsing docs/tasks.md cards + their path anchors:

  PREVENTION  tools/closeout.py loads this module and refuses --commit when the
              commit scope touches an open card's anchored paths without also
              touching docs/tasks.md (override: --no-board "<reason>", logged) --
              the same fail-closed shape as its the handoff rule handoff refusal.

The detection half, an orient advisory for cards whose anchored paths had commits
newer than the card's own newest date, was retired 2026-10-04 with the board as a
work queue; the parser and this check stay for closeout.

Why: 5 of ~30 open cards were found STALE-DONE because the close-out that landed
the work never touched tasks.md (remote PRs #5/#17, an unfilled-kickoff archive,
out-of-session taps). The prose board-update rule did not bind; this is its
code-true replacement.

Anchor contract (mirrors ops_check.enforcement_map_anchors): a card anchor is a
BACKTICKED token that contains "/" and no glob/expansion chars. Bare prose paths,
`data/*.csv` globs, and slash-less names never count -- so a card opts its paths
into the gate simply by backticking them, which the card standard already does.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TASKS = ROOT / "docs" / "tasks.md"

CARD_RE = re.compile(r"^- \[ \] \*\*(.+?)\*\*")
ANCHOR_RE = re.compile(r"`([^`\s]+)`")
GLOB_CHARS = set("*?[]{}$<>")


def _norm(p):
    return p.replace("\\", "/").strip()


def parse_cards(text):
    """docs/tasks.md text -> [{title, anchors (sorted, deduped, dir anchors keep no
    trailing slash)}]. Only lines INSIDE a card body count toward its anchors; a
    card runs from its `- [ ] **title**` line to the next card or section header.
    Pure."""
    cards, cur, body = [], None, []

    def flush():
        if cur is None:
            return
        anchors = set()
        joined = "\n".join(body)
        for tok in ANCHOR_RE.findall(joined):
            tok = _norm(tok)
            if "/" in tok and not (set(tok) & GLOB_CHARS):
                anchors.add(tok.rstrip("/"))
        cards.append({"title": cur, "anchors": sorted(anchors)})

    for line in text.splitlines():
        m = CARD_RE.match(line)
        if m:
            flush()
            cur, body = m.group(1).strip(), [line]
        elif line.startswith("#"):
            flush()
            cur, body = None, []
        elif cur is not None:
            body.append(line)
    flush()
    return cards


def _covers(anchor, path):
    """True iff path IS the anchor or sits under it as a directory (component-
    boundary, never string-prefix)."""
    return path == anchor or path.startswith(anchor + "/")


def board_touch_violations(named, cards):
    """Commit-scope paths vs open-card anchors -> [(card_title, [hit paths])].
    Empty when docs/tasks.md is itself in scope (the card was touched) or nothing
    intersects. Pure."""
    scope = [_norm(p) for p in named]
    if any(p == "docs/tasks.md" for p in scope):
        return []
    out = []
    for c in cards:
        hits = sorted({p for p in scope for a in c["anchors"] if _covers(a, p)})
        if hits:
            out.append((c["title"], hits))
    return out
