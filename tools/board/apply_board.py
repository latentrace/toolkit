#!/usr/bin/env python3
"""Apply Latent Trace board write-backs to the source checklists.

Consumes a queue JSON produced by the board's **Apply** button and applies two
kinds of change to the two living checklists:

  done     -> delete the item's line (+ its folded continuation / sub-bullets)
              from its source file        (delete-when-done convention)
  reclass  -> move the item's line (+ continuations) from its source file to the
              other file, under a provenance-tagged "Reclassified" section.

The two files this script will EVER touch are whitelisted; an item pointing
anywhere else is skipped and reported.

SAFETY CONTRACT
  * Each item is located by EXACT match of its stored raw line (compared after
    rstrip) and is acted on ONLY when that match is UNIQUE in the live file.
    Zero or multiple matches -> the item is skipped and reported, never guessed.
  * A "logical item" = the matched line plus immediately-following INDENTED
    continuation lines (wrapped text / sub-bullets), stopping at the first blank
    or non-indented line. The slice is conservative: it never crosses a blank
    line, so it can under-include but never eat a sibling item.
  * Default is DRY-RUN: prints a per-item report + a unified diff, writes
    nothing. Pass --apply to write; --apply drops a timestamped .bak beside each
    changed file first.
  * Idempotent: the queue's applyId is recorded in work/board_apply_last.txt;
    re-running the same or an older queue is a no-op (override with --force).

Usage
  python3 tools/board/apply_board.py --queue work/board_apply_queue.json           # dry-run
  python3 tools/board/apply_board.py --queue work/board_apply_queue.json --apply    # write
  python3 tools/board/apply_board.py --queue Q.json --repo /tmp/copy --apply        # test on a copy
"""
import argparse
import datetime
import difflib
import json
import os
import re
import shutil
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_DEFAULT = os.path.abspath(os.path.join(HERE, "..", ".."))

# The ONLY files this script will ever modify (repo-relative, posix).
TRACK_FILE = {
    "graph": "docs/tasks.md",
    "director": "docs/outreach/Director_Todo.md",
}
KNOWN_FILES = set(TRACK_FILE.values())
RECLASS_HEADING = {
    "docs/tasks.md": "## Reclassified from Director_Todo.md (via board)",
    "docs/outreach/Director_Todo.md": "## Reclassified from tasks.md (via board)",
}
MARKER_REL = "work/board_apply_last.txt"


# ----------------------------------------------------------------- file helpers
def abspath(repo, rel):
    return os.path.join(repo, *rel.split("/"))


def read_lines(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read().split("\n")


def write_text(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def slice_item(lines, i):
    """Return (start, end) inclusive for the logical item anchored at line i:
    the matched line plus contiguous indented continuation lines. Stops at the
    first blank or non-indented line (conservative: never crosses a blank)."""
    end = i
    j = i + 1
    while j < len(lines):
        l = lines[j]
        if l.strip() == "":
            break
        if re.match(r"^\s+\S", l):  # indented wrap or sub-bullet
            end = j
            j += 1
            continue
        break
    return i, end


# ----------------------------------------------------------------- core
def resolve_src(it):
    return it.get("srcFile") or TRACK_FILE.get(it.get("srcTrack"))


def resolve_dst(it):
    return it.get("dstFile") or TRACK_FILE.get(it.get("newTrack"))


def plan(queue, repo):
    """Locate every item; return (file_removals, file_appends, report)."""
    items = queue.get("items", [])
    file_cache = {}

    def get_lines(rel):
        if rel not in file_cache:
            p = abspath(repo, rel)
            if not os.path.exists(p):
                file_cache[rel] = None
            else:
                file_cache[rel] = read_lines(p)
        return file_cache[rel]

    file_removals = defaultdict(list)   # rel -> [(start, end, item)]
    file_appends = defaultdict(list)    # rel -> [(block_lines, item)]
    report = []                         # [(status, message)]

    for it in items:
        title = it.get("title") or it.get("origTitle") or "(untitled)"
        action = it.get("action")
        raw = (it.get("raw") or "")
        src = resolve_src(it)

        if action not in ("done", "reclass"):
            report.append(("skip", f"[{title}] unknown action {action!r}"))
            continue
        if not raw.strip():
            report.append(("skip", f"[{title}] no source line (board-only card?)"))
            continue
        if src not in KNOWN_FILES:
            report.append(("skip", f"[{title}] source {src!r} not a known checklist"))
            continue
        lines = get_lines(src)
        if lines is None:
            report.append(("skip", f"[{title}] source file missing: {src}"))
            continue

        target = raw.rstrip()
        idxs = [i for i, l in enumerate(lines) if l.rstrip() == target]
        if len(idxs) == 0:
            report.append(("skip", f"[{title}] line not found in {src} (changed since board loaded?)"))
            continue
        if len(idxs) > 1:
            report.append(("skip", f"[{title}] line matches {len(idxs)}x in {src} — ambiguous, skipped"))
            continue

        i = idxs[0]
        start, end = slice_item(lines, i)
        block = lines[start:end + 1]
        span = "" if start == end else f" (+{end - start} continuation line(s))"

        if action == "done":
            file_removals[src].append((start, end, it))
            report.append(("done", f"[{title}] remove from {src}{span}"))
        else:  # reclass
            dst = resolve_dst(it)
            if dst not in KNOWN_FILES or dst == src:
                report.append(("skip", f"[{title}] reclass target {dst!r} invalid"))
                continue
            file_removals[src].append((start, end, it))
            file_appends[dst].append((block, it))
            report.append(("reclass", f"[{title}] move {src} -> {dst}{span}"))

    return file_cache, file_removals, file_appends, report


def build_changes(file_cache, file_removals, file_appends, repo):
    """Return {rel: (old_text, new_text)} for every file that changes."""
    changes = {}
    rels = set(file_removals) | set(file_appends)
    today = datetime.date.today().isoformat()
    for rel in rels:
        original = file_cache[rel]
        lines = list(original)

        # removals first, bottom-up so earlier indices stay valid
        for (start, end, _it) in sorted(file_removals.get(rel, []), key=lambda x: -x[0]):
            del lines[start:end + 1]

        # appends (this file is a reclass destination)
        apps = file_appends.get(rel, [])
        if apps:
            heading = RECLASS_HEADING[rel]
            hidx = next((k for k, l in enumerate(lines) if l.rstrip() == heading), None)
            if hidx is None:
                if lines and lines[-1].strip() != "":
                    lines.append("")
                lines.append(heading)
                hidx = len(lines) - 1
            insert = []
            for (block, it) in apps:
                insert.append(f"<!-- moved from {resolve_src(it)} via board {today} -->")
                insert.extend(b for b in block)
            lines[hidx + 1:hidx + 1] = [""] + insert

        # Preserve the file's original trailing-newline state exactly (no
        # normalization) so a removal/move never shows up as an unrelated
        # last-line edit in the diff.
        new_text = "\n".join(lines)
        old_text = "\n".join(original)
        if new_text != old_text:
            changes[rel] = (old_text, new_text)
    return changes


def unified(rel, old_text, new_text):
    return "".join(difflib.unified_diff(
        old_text.splitlines(keepends=True),
        new_text.splitlines(keepends=True),
        fromfile=f"a/{rel}", tofile=f"b/{rel}",
    ))


# ----------------------------------------------------------------- idempotency
def marker_path(repo):
    return abspath(repo, MARKER_REL)


def last_applied(repo):
    p = marker_path(repo)
    if not os.path.exists(p):
        return None
    try:
        return open(p, "r", encoding="utf-8").read().strip()
    except Exception:
        return None


def record_applied(repo, apply_id):
    p = marker_path(repo)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    write_text(p, str(apply_id) + "\n")


def already_done(repo, apply_id):
    if apply_id is None:
        return False
    prev = last_applied(repo)
    if prev is None:
        return False
    try:
        return float(apply_id) <= float(prev)
    except (TypeError, ValueError):
        return str(apply_id) == str(prev)


# ----------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description="Apply board write-backs to the checklists.")
    ap.add_argument("--queue", required=True, help="path to the board queue JSON")
    ap.add_argument("--repo", default=REPO_DEFAULT, help="repo root (default: real repo)")
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    ap.add_argument("--force", action="store_true", help="ignore the idempotency marker")
    args = ap.parse_args(argv)

    with open(args.queue, "r", encoding="utf-8") as fh:
        queue = json.load(fh)
    apply_id = queue.get("applyId")

    if not args.force and already_done(args.repo, apply_id):
        print(f"queue applyId={apply_id} already applied (marker={last_applied(args.repo)}) — no-op")
        return 0

    file_cache, file_removals, file_appends, report = plan(queue, args.repo)
    changes = build_changes(file_cache, file_removals, file_appends, args.repo)

    acted = sum(1 for s, _ in report if s in ("done", "reclass"))
    skipped = sum(1 for s, _ in report if s == "skip")
    print(f"== board apply == queue applyId={apply_id} | items={len(queue.get('items', []))} "
          f"| actionable={acted} | skipped={skipped} | files changed={len(changes)}")
    for status, msg in report:
        print(f"  {status.upper():7} {msg}")

    if not changes:
        print("\nNo file changes to make.")
        return 0

    print()
    for rel, (old_text, new_text) in sorted(changes.items()):
        print(unified(rel, old_text, new_text))

    if not args.apply:
        print("DRY-RUN — nothing written. Re-run with --apply to write.")
        return 0

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    for rel, (_old, new_text) in sorted(changes.items()):
        p = abspath(args.repo, rel)
        shutil.copy2(p, p + f".bak_{stamp}")
        write_text(p, new_text)
        print(f"wrote {rel}  (.bak_{stamp} saved)")
    if apply_id is not None:
        record_applied(args.repo, apply_id)
    print("APPLIED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
