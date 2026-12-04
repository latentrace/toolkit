#!/usr/bin/env python3
"""git_unlock.py - clear a STALE .git/index.lock safely.

The recurring failure: a git process is killed / guardrail-declined / crashes and leaves
.git/index.lock behind; every later commit then fails with 'Unable to create index.lock:
File exists' until a human deletes it by hand. This encodes exactly the human judgment:

A lock is STALE (safe to remove) only if ALL three hold:
  1. NO git process is running on the host (tasklist / pgrep);
  2. the lock file is EMPTY (0 bytes) -- a live git writes the new index into it;
  3. it is older than --age seconds (default 60).
Anything else is treated as LIVE and left alone (exit 1).

Usage:
  py -3.13 tools/git_unlock.py            # check + remove if stale
  py -3.13 tools/git_unlock.py --check    # report only, never remove
  py -3.13 tools/git_unlock.py --age 120  # stricter age threshold

Exit codes: 0 = no lock, or stale lock removed; 1 = lock present but LIVE (left alone);
2 = unexpected error. Designed as a preflight for prepare_commit.ps1 / tools/commit_canon.py
(wire-up is a the maintainer-ratified change; this script standalone changes no behavior).
ASCII-only output; stdlib-only.
"""
import argparse
import os
import subprocess
import sys
import time
from collections import namedtuple

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = os.path.join(ROOT, ".git", "index.lock")

Assessment = namedtuple("Assessment", ["state", "size", "age", "running"])
# state: 'absent' (no lock) | 'stale' (safe to remove) | 'live' (leave alone)


def assess(lock_path=None, age_threshold=60, running=None):
    """Pure-ish assessment of the lock (running is injectable for tests). STALE requires
    ALL of: no git process, 0-byte lock, older than age_threshold. Anything else = LIVE."""
    lock_path = lock_path or LOCK
    if not os.path.exists(lock_path):
        return Assessment("absent", 0, 0, False)
    st = os.stat(lock_path)
    age = time.time() - st.st_mtime
    if running is None:
        running = git_running()
    stale = (not running) and st.st_size == 0 and age >= age_threshold
    return Assessment("stale" if stale else "live", st.st_size, int(age), running)


def clear_if_stale(lock_path=None, age_threshold=60, running=None):
    """Remove the lock IFF assess() says stale. Returns the Assessment (post-decision)."""
    a = assess(lock_path, age_threshold, running)
    if a.state == "stale":
        os.remove(lock_path or LOCK)
    return a


def git_running():
    """True if any git process is alive (Windows tasklist, POSIX pgrep fallback)."""
    try:
        if os.name == "nt":
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq git.exe", "/NH"],
                capture_output=True, text=True, timeout=15).stdout.lower()
            return "git.exe" in out
        return subprocess.run(["pgrep", "-x", "git"],
                              capture_output=True, timeout=15).returncode == 0
    except Exception:
        return True  # cannot verify -> fail SAFE (treat as running, do not remove)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--age", type=int, default=60,
                    help="minimum lock age in seconds to count as stale (default 60)")
    ap.add_argument("--check", action="store_true", help="report only, never remove")
    a = ap.parse_args()

    ax = assess(age_threshold=a.age)
    if ax.state == "absent":
        print("git_unlock: no index.lock present -- nothing to do")
        return 0
    print("git_unlock: index.lock present  size=%dB  age=%ds  git-running=%s"
          % (ax.size, ax.age, ax.running))
    if ax.state == "live":
        why = []
        if ax.running:
            why.append("a git process is running")
        if ax.size != 0:
            why.append("lock is non-empty (%dB)" % ax.size)
        if ax.age < a.age:
            why.append("lock is only %ds old (< --age %d)" % (ax.age, a.age))
        print("git_unlock: NOT stale (%s) -- left in place" % "; ".join(why))
        return 1
    if a.check:
        print("git_unlock: STALE (would remove; --check so leaving in place)")
        return 0
    os.remove(LOCK)
    print("git_unlock: STALE lock removed OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
