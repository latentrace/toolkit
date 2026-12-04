#!/usr/bin/env python3
"""scope_check -- a branch's changed paths must sit inside its brief's guardrails block.

    python3 tools/loops/scope_check.py --brief docs/claude-code/<JOB>_<date>.md [--base origin/main]
        [--head HEAD] [--repo .]

"Scope matches intent" is held in part by pathspec-commit discipline and the cross-lane sweep tripwire,
both of which act at or after the commit; this check compares the delivered diff with what the brief
said the job could touch. The parse contract was settled by an earlier job's leg B.2 (2026-09-26): a
brief's Scope section carries a fenced ``guardrails`` block (``tools/loops/paste_prompt.py``
renders and parses it), and this check reads only that block, never the prose. Built 2026-10-03.

Allowed: the block's ``write_surfaces`` and ``closeout_paths``; the brief itself (its findings
section is the report step); and the bookkeeping ``tools/closeout.py`` writes on its own (the cycle
log, the context brief, the dated handoff). A surface ending in ``/`` covers its directory, a
``<placeholder>`` (``<date>``) matches any run of characters, and ``*`` globs work. A ``data/*.csv``
change under ``canon_rows: 0`` is a violation even when the file is listed: canon is written only
through the gate, with a kickoff.

The diff is ``git diff --name-only <merge-base of base and head>..head``. Exit 0 GREEN, 1 RED,
2 when the brief has no block (the check refuses to guess from prose). Stdlib only; ASCII stdout.

    python3 tools/loops/scope_check.py --auto [--branch <name>] [--base origin/main] [--summary PATH]

``--auto`` finds the branch's brief itself, for CI and ``tools/landing.py --plan``, which cannot be
told. In order: the ``docs/claude-code/*.md`` files the branch adds
that carry a block; else the ones it edits; else the brief its name maps to
(``claude/<job>-<YYYY-MM-DD>`` to ``docs/claude-code/<JOB>_<YYYY-MM-DD>.md``) when that file
carries a block at head. Several briefs (a landing branch stacks several jobs) check as a union: a
path passes when any one block covers it. None found prints ``SCOPE: SKIP`` with the reason and
exits 0.
"""
import argparse
import fnmatch
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STANDING = ("inputs/cycle_log.csv", "inputs/cycle_log/*.csv", "docs/context/Context_Brief_current.md",
            "docs/session-handoffs/Session_Handoff_*.md")
CANON = re.compile(r"^data/[^/]+\.csv$")


def _paste_prompt():
    spec = importlib.util.spec_from_file_location("paste_prompt", HERE / "paste_prompt.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pattern(surface):
    """A surface as an fnmatch pattern: placeholders become *, a directory covers what is under it."""
    s = re.sub(r"<[^>]*>", "*", surface.strip().split()[0]) if surface.strip() else ""
    return s + "*" if s.endswith("/") else s


def _allowed(path, patterns):
    return any(fnmatch.fnmatchcase(path, p) for p in patterns if p)


def _patterns(guardrails, brief_path):
    return [_pattern(s) for s in (guardrails.get("write_surfaces") or [])
            + (guardrails.get("closeout_paths") or [])] + [brief_path, *STANDING]


def scope_violations_any(changed, briefs):
    """One line per changed path that no brief's block covers, in the order given. `briefs` is
    [(brief_path, guardrails)]; a canon path needs a covering block with canon_rows above 0. Pure."""
    sets = [(_patterns(block, path), int(block.get("canon_rows") or 0)) for path, block in briefs]
    out = []
    for p in changed:
        eligible = [pats for pats, rows in sets if rows > 0 or not CANON.match(p)]
        if not eligible:
            out.append("%s: canon changed under canon_rows: 0" % p)
        elif not any(_allowed(p, pats) for pats in eligible):
            out.append("%s: outside the brief's write surfaces" % p)
    return out


def scope_violations(changed, guardrails, brief_path):
    """One line per changed path the block does not cover, in the order given. Pure."""
    return scope_violations_any(changed, [(brief_path, guardrails)])


BRIEF_FILE = re.compile(r"^docs/claude-code/[^/]+\.md$")
BRANCH_JOB = re.compile(r"^(?:[^/]+/)?(.+)-(\d{4}-\d{2}-\d{2})$")
_PP = []


def _block(text):
    if not text:
        return None
    if not _PP:
        _PP.append(_paste_prompt())
    return _PP[0].parse_guardrails(text)


def branch_briefs(name_status, read_text, branch=""):
    """([(brief_path, guardrails)], basis) for a branch: the briefs it adds, else the ones it edits,
    else the one its name maps to; ([], None) when there is none. `name_status` is [(status letter,
    path)] from the merge base; `read_text(path)` is the file at head or None. Pure."""
    added, edited = [], []
    for status, path in name_status:
        if status == "D" or not BRIEF_FILE.match(path):
            continue
        block = _block(read_text(path))
        if block:
            (added if status in "ACR" else edited).append((path, block))
    if added:
        return added, "added"
    if edited:
        return edited, "edited"
    m = BRANCH_JOB.match(branch or "")
    if m:
        path = "docs/claude-code/%s_%s.md" % (m.group(1).upper(), m.group(2))
        block = _block(read_text(path))
        if block:
            return [(path, block)], "branch name"
    return [], None


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True).stdout


def changed_paths(repo, base, head):
    # --no-renames: a rename is checked as its deletion and its addition, so moving a file from outside
    # the surfaces into them is not read as a change inside them
    mb = _git(repo, "merge-base", base, head).strip()
    return [p for p in _git(repo, "diff", "--no-renames", "--name-only", "%s..%s" % (mb, head)).splitlines()
            if p.strip()]


def name_status(repo, base, head):
    """[(status letter, path)] from the merge base to head; a rename reads as a deletion and an addition."""
    mb = _git(repo, "merge-base", base, head).strip()
    out = []
    for line in _git(repo, "diff", "--no-renames", "--name-status", "%s..%s" % (mb, head)).splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            out.append((parts[0][:1], parts[-1]))
    return out


def _show(repo, rev, path):
    r = subprocess.run(["git", "-C", str(repo), "show", "%s:%s" % (rev, path)], capture_output=True)
    return r.stdout.decode("utf-8", errors="replace") if r.returncode == 0 else None


def auto(repo, base="origin/main", head="HEAD", branch=""):
    """(exit code, lines): the branch's briefs found by branch_briefs and its diff checked against
    them. 0 for GREEN and SKIP, 1 for RED; git errors raise CalledProcessError."""
    ns = name_status(repo, base, head)
    briefs, basis = branch_briefs(ns, lambda p: _show(repo, head, p), branch)
    who = branch or head
    if not briefs:
        return 0, ["SCOPE: SKIP  no brief for %s: it adds or edits no docs/claude-code/*.md carrying a "
                   "guardrails block, and its name maps to none" % who]
    names = ", ".join(p for p, _ in briefs)
    changed = [p for _, p in ns]
    bad = scope_violations_any(changed, briefs)
    if bad:
        return 1, ["SCOPE: RED  %d of %d changed path(s) outside %s (brief by %s)"
                   % (len(bad), len(changed), names, basis)] + ["  " + b for b in bad]
    return 0, ["SCOPE: GREEN  %d changed path(s), all inside %s (brief by %s)" % (len(changed), names, basis)]


def _current_branch(repo, head):
    try:
        name = _git(repo, "rev-parse", "--abbrev-ref", head).strip()
    except subprocess.CalledProcessError:
        return ""
    return "" if name == "HEAD" else name


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--brief", help="the job brief, relative to the repository root")
    ap.add_argument("--auto", action="store_true", help="find the branch's brief (see the module docstring)")
    ap.add_argument("--branch", default="", help="with --auto: the branch name (default: the head's)")
    ap.add_argument("--summary", help="with --auto: append the verdict to this file ($GITHUB_STEP_SUMMARY)")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--repo", default=str(HERE.parents[1]))
    a = ap.parse_args(argv)
    repo = Path(a.repo)
    if a.auto:
        try:
            rc, lines = auto(repo, a.base, a.head, a.branch or _current_branch(repo, a.head))
        except subprocess.CalledProcessError as e:
            rc, lines = 2, ["SCOPE: ERROR  git could not read %s against %s: %s"
                            % (a.head, a.base, (e.stderr or "").strip()[:200])]
        for line in lines:
            print(line.encode("ascii", "replace").decode("ascii"))
        if a.summary:
            with open(a.summary, "a", encoding="utf-8") as f:
                f.write("### scope_check (advisory until its continue-on-error line in suite.yml is deleted)"
                        "\n\n```\n%s\n```\n\n" % "\n".join(lines))
        return rc
    if not a.brief:
        ap.error("--brief or --auto is required")
    text = (repo / a.brief).read_text(encoding="utf-8", errors="replace")
    block = _paste_prompt().parse_guardrails(text)
    if not block:
        print("SCOPE: REFUSED  %s has no guardrails block; the check reads only the block, never prose"
              % a.brief)
        return 2
    changed = changed_paths(repo, a.base, a.head)
    bad = scope_violations(changed, block, a.brief.replace("\\", "/"))
    if bad:
        print("SCOPE: RED  %d of %d changed path(s) outside %s" % (len(bad), len(changed), a.brief))
        for b in bad:
            print("  " + b)
        return 1
    print("SCOPE: GREEN  %d changed path(s), all inside %s" % (len(changed), a.brief))
    return 0


if __name__ == "__main__":
    sys.exit(main())
