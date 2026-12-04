#!/usr/bin/env python3
"""A remote lane commits under a chosen identity, never as the container's default AI identity.

    python3 tools/remote_setup/lane_identity.py --apply     # set the repo-local identity if needed
    python3 tools/remote_setup/lane_identity.py --check [--base origin/main]

the hard rules: cloud containers arrive with the assistant vendor's global git
identity, every lane commit is authored by it, and GitHub's squash merge then writes a Co-authored-by line
for that identity into the squash message on `main`. No message or command-string check can see that trailer; it comes from author metadata.
The name and the address come from LT_LANE_NAME and LT_LANE_EMAIL. Use a noreply address so no personal address
enters branch history: GitHub matches a squash's co-authors by email, not by account. With either unset, --apply
writes nothing and --check still reports.

`--apply` (orient runs it first thing; `setup_env.sh` too) writes the identity into the repository's
local config ONLY when the effective identity is an AI default or unset. A person's own identity at
the keyboard is left alone. `--check` exits 1 when the effective identity is an AI default, or when
a commit on the branch since its merge-base with `--base` was authored or committed by one: those
commits will put the trailer in the squash pre-fill, and since history on a pushed branch is not
rewritten, the merge box is where it is deleted. Stdlib only; ASCII stdout.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

NAME = os.environ.get("LT_LANE_NAME", "")
EMAIL = os.environ.get("LT_LANE_EMAIL", "")
AI_EMAILS = ()  # add your vendor's default address; the name check below already catches the usual one
AI_NAMES = ("claude",)
ROOT = Path(__file__).resolve().parents[2]


def is_ai(name, email):
    """True for an AI default identity (or none at all). Pure."""
    name, email = (name or "").strip().lower(), (email or "").strip().lower()
    return not email or email in AI_EMAILS or name in AI_NAMES


def _git(repo, *args, runner=subprocess.run):
    r = runner(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=20)
    return r.returncode, (r.stdout or "").strip()


def effective(repo, runner=subprocess.run):
    """(name, email) git would commit with here."""
    return (_git(repo, "config", "user.name", runner=runner)[1],
            _git(repo, "config", "user.email", runner=runner)[1])


def ensure(repo=ROOT, runner=subprocess.run):
    """'set' when an AI default identity was replaced in the repo-local config, 'ok' otherwise."""
    if not (NAME and EMAIL) or not is_ai(*effective(repo, runner)):
        return "ok"
    _git(repo, "config", "--local", "user.name", NAME, runner=runner)
    _git(repo, "config", "--local", "user.email", EMAIL, runner=runner)
    return "set"


def ai_commits(repo=ROOT, base="origin/main", head="HEAD", runner=subprocess.run):
    """[(short sha, 'author' | 'committer', 'Name <email>')] for each branch commit an AI identity
    authored or committed, since the merge-base of base and head. [] when base is unreadable."""
    rc, mb = _git(repo, "merge-base", base, head, runner=runner)
    if rc or not mb:
        return []
    _, log = _git(repo, "log", "--format=%h%x09%an%x09%ae%x09%cn%x09%ce", "%s..%s" % (mb, head),
                  runner=runner)
    out = []
    for line in log.splitlines():
        sha, an, ae, cn, ce = (line.split("\t") + [""] * 5)[:5]
        if is_ai(an, ae):
            out.append((sha, "author", "%s <%s>" % (an, ae)))
        elif is_ai(cn, ce):
            out.append((sha, "committer", "%s <%s>" % (cn, ce)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="set the lane identity when an AI default is in effect")
    ap.add_argument("--check", action="store_true", help="exit 1 on an AI identity or AI-authored branch commits")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--repo", default=str(ROOT))
    a = ap.parse_args(argv)
    repo = Path(a.repo)
    if a.apply:
        if ensure(repo) == "set":
            print("IDENTITY: set repo-local git identity to %s <%s> (was an AI default)" % (NAME, EMAIL))
    if not a.check:
        return 0
    name, email = effective(repo)
    bad = ai_commits(repo, a.base)
    if is_ai(name, email):
        print("IDENTITY: RED  git would commit as %s <%s>; run with --apply" % (name, email))
        return 1
    if bad:
        print("IDENTITY: RED  %d branch commit(s) carry an AI identity; the squash pre-fill will add a "
              "Co-authored-by line for it, delete that line in the merge box:" % len(bad))
        for sha, role, who in bad:
            print("  %s %s %s" % (sha, role, who))
        return 1
    print("IDENTITY: GREEN  commits as %s <%s>; no AI-identity commit on the branch" % (name, email))
    return 0


if __name__ == "__main__":
    sys.exit(main())
