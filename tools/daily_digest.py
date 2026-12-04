#!/usr/bin/env python3
"""daily_digest -- one page a day: what waits on the maintainer, what landed, what is still open.

    py -3.13 tools/daily_digest.py [--no-fetch] [--dry-run] [--repo DIR] [--days 7]

The maintainer that day: "i shouldnt
have to be checking in all the time". A session parks a step that is his by rule in the decisions queue
(`docs/queue/<JOB>.md`, form in `docs/queue/README.md`) and works on; this script is where he reads the
queue, once a day, beside what reached origin/main since the last digest and which `claude/` branches
have not landed. A scheduled task in the desktop app runs it at 07:00 and shows the output.

Deterministic, no model, at most 40 lines, ASCII. It reads git only (`git fetch origin --prune` first,
unless --no-fetch), so it never calls GitHub and needs no credential beyond the fetch. Three sections:

  1. Decisions waiting: open queue entries, oldest first, read from origin/main and from every recent
     unlanded `claude/` branch (an entry whose PR cannot merge until the maintainer answers is on its branch only).
     An entry answered on any ref that carries it is closed.
  2. Landed: commits on origin/main since the last digest's commit (the last 24 hours on a first run).
  3. Open branches: `origin/claude/*` whose tip is at most --days old and whose content is not on
     origin/main. A squash merge leaves the branch unmerged in git's eyes, so the test is the tree: a
     branch that merges into origin/main with no change has landed. Older branches are one count.

It writes two files under `work/digest/` (gitignored): `<date>.txt`, the digest as printed, and
`state.json`, the origin/main commit this run read up to. --dry-run writes neither. Nothing else is
written, nothing is sent, and it is wired into no gate.

Exit 0 always when git answers; 2 when the folder is not a repository with an origin/main.
"""
import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wt.paths import ROOT  # noqa

MAX_LINES = 40
QUEUE_DIR = "docs/queue"
MAIN = "origin/main"
SHOW_QUEUE, SHOW_LANDED, SHOW_BRANCHES = 8, 10, 6
FIELDS = ("status", "date", "kind", "blocked", "meanwhile", "resolve")
_HEAD = re.compile(r"^##\s+(.+?)\s*$")
_FIELD = re.compile(r"^-\s+(%s):\s*(.*)$" % "|".join(FIELDS), re.I)


def make_runner(repo):
    """A function (args) -> (returncode, stdout) that runs git in ``repo``. I/O."""
    def run(args, timeout=120):
        try:
            p = subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            return 1, ""
        return p.returncode, p.stdout.decode("utf-8", "replace")
    return run


def parse_queue(text, job):
    """The entries of one queue shard: a `## ` heading is the question, the `- Field: value` lines
    under it are its fields. Pure."""
    out, cur = [], None
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        h = _HEAD.match(line)
        if h:
            cur = {"job": job, "question": h.group(1), **{f: "" for f in FIELDS}}
            out.append(cur)
            continue
        f = _FIELD.match(line)
        if f and cur is not None:
            cur[f.group(1).lower()] = f.group(2).strip()
    return out


def is_open(entry):
    return entry.get("status", "").strip().lower().startswith("open")


def landed(run, last_sha):
    """Commits on origin/main after ``last_sha``; the last 24 hours when there is no usable mark."""
    fmt = "--format=%h%x09%cs%x09%s"
    if last_sha and run(["cat-file", "-e", last_sha + "^{commit}"])[0] == 0:
        _, out = run(["log", fmt, "%s..%s" % (last_sha, MAIN)])
        label = "since the last digest"
    else:
        _, out = run(["log", fmt, "--since=24 hours ago", MAIN])
        label = "in the last 24 hours"
    rows = [tuple(line.split("\t", 2)) for line in out.splitlines() if line.count("\t") >= 2]
    return rows, label


def open_branches(run, today, days=7):
    """(recent unlanded branches newest first, count of older branches). A branch has landed when it is
    an ancestor of origin/main or merges into it with no change to the tree."""
    _, out = run(["for-each-ref", "refs/remotes/origin/claude",
                   "--format=%(refname:short)%09%(committerdate:short)%09%(objectname:short)"])
    main_tree = run(["rev-parse", MAIN + "^{tree}"])[1].strip()
    recent, older = [], 0
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        ref, date, sha = parts
        try:
            age = (today - datetime.date.fromisoformat(date)).days
        except ValueError:
            continue
        if age > days:
            older += 1
            continue
        if run(["merge-base", "--is-ancestor", ref, MAIN])[0] == 0:
            continue
        rc, tree = run(["merge-tree", "--write-tree", MAIN, ref])
        if rc == 0 and tree.split("\n")[0].strip() == main_tree:
            continue
        recent.append({"ref": ref, "date": date, "age": age, "sha": sha})
    recent.sort(key=lambda b: b["ref"])
    recent.sort(key=lambda b: b["date"], reverse=True)
    return recent, older


def queue_entries(run, refs):
    """Open entries across ``refs``, oldest first. An entry (shard, question) answered on any ref that
    carries it is closed."""
    seen = {}
    for ref in refs:
        rc, out = run(["ls-tree", "-r", "--name-only", ref, QUEUE_DIR + "/"])
        if rc != 0:
            continue
        for path in out.splitlines():
            name = path.rsplit("/", 1)[-1]
            if not name.endswith(".md") or name.lower() == "readme.md":
                continue
            rc, text = run(["show", "%s:%s" % (ref, path)])
            if rc != 0:
                continue
            for e in parse_queue(text, name[:-3]):
                key = (e["job"], e["question"])
                if key not in seen or not is_open(e):
                    seen[key] = e
    return sorted((e for e in seen.values() if is_open(e)), key=lambda e: (e["date"] or "9999", e["job"]))


def _age(date, today):
    try:
        return "%dd" % (today - datetime.date.fromisoformat(date)).days
    except ValueError:
        return "?"


def render(queue, commits, label, branches, older, today, fetched=True, max_lines=MAX_LINES):
    """The digest's lines, at most ``max_lines``. Pure. A section with nothing in it is one line."""
    lines = ["Latent Trace digest, %s%s" % (today.isoformat(), "" if fetched else " (fetch failed: refs as last fetched)")]
    if queue:
        lines.append("Decisions waiting on the maintainer: %d, oldest first" % len(queue))
        for n, e in enumerate(queue[:SHOW_QUEUE], 1):
            lines.append("  %d. [APPROVE] %s, %s (%s): %s" % (n, e["job"], e["date"] or "undated",
                                                           _age(e["date"], today), e["question"]))
            lines.append("     resolve: %s" % (e["resolve"] or "not stated; see %s/%s.md" % (QUEUE_DIR, e["job"])))
        if len(queue) > SHOW_QUEUE:
            lines.append("  ... and %d more in %s/" % (len(queue) - SHOW_QUEUE, QUEUE_DIR))
    else:
        lines.append("Decisions waiting on the maintainer: none")
    if commits:
        lines.append("Landed on main %s: %d" % (label, len(commits)))
        for sha, date, subject in commits[:SHOW_LANDED]:
            lines.append("  %s %s %s" % (sha, date, subject if len(subject) <= 110 else subject[:107] + "..."))
        if len(commits) > SHOW_LANDED:
            lines.append("  ... and %d more" % (len(commits) - SHOW_LANDED))
    else:
        lines.append("Landed on main %s: nothing" % label)
    if branches:
        lines.append("Open claude/ branches, not on main: %d, newest first" % len(branches))
        for b in branches[:SHOW_BRANCHES]:
            lines.append("  %s  tip %s (%dd) %s" % (b["ref"], b["date"], b["age"], b["sha"]))
        if len(branches) > SHOW_BRANCHES:
            lines.append("  ... and %d more" % (len(branches) - SHOW_BRANCHES))
    else:
        lines.append("Open claude/ branches, not on main: none")
    if older:
        lines.append("Older claude/ branches on origin, not checked: %d" % older)
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + ["... cut at %d lines" % max_lines]
    return [line.encode("ascii", "replace").decode("ascii") for line in lines]


def build(run, today, last_sha="", days=7, fetched=True):
    """(lines, head sha) for the repository ``run`` reads."""
    commits, label = landed(run, last_sha)
    branches, older = open_branches(run, today, days)
    queue = queue_entries(run, [MAIN] + [b["ref"] for b in branches])
    head = run(["rev-parse", MAIN])[1].strip()
    return render(queue, commits, label, branches, older, today, fetched), head


def main(argv=None):
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--repo", default=str(ROOT))
    ap.add_argument("--no-fetch", action="store_true", help="read the refs as last fetched")
    ap.add_argument("--dry-run", action="store_true", help="print only; write no file under work/digest/")
    ap.add_argument("--days", type=int, default=7, help="a branch older than this is counted, not checked")
    ap.add_argument("--out-dir", default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    repo = Path(a.repo)
    run = make_runner(repo)
    fetched = True
    if not a.no_fetch:
        fetched = run(["fetch", "origin", "--prune", "--quiet"], timeout=180)[0] == 0
    if run(["rev-parse", "--verify", "--quiet", MAIN])[0] != 0:
        print("daily_digest: %s is not a git repository with an origin/main" % repo)
        return 2
    out_dir = Path(a.out_dir) if a.out_dir else repo / "work" / "digest"
    state_path = out_dir / "state.json"
    last_sha = ""
    if state_path.is_file():
        try:
            last_sha = json.loads(state_path.read_text(encoding="utf-8")).get("last_sha", "")
        except ValueError:
            last_sha = ""
    today = datetime.date.today()
    lines, head = build(run, today, last_sha, a.days, fetched)
    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    if not a.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / (today.isoformat() + ".txt")).write_text(text, encoding="utf-8", newline="\n")
        state_path.write_text(json.dumps({"last_sha": head, "last_run": today.isoformat()}, indent=1) + "\n",
                              encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
