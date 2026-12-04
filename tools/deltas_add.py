#!/usr/bin/env python3
"""Append ONE deltas row to a job's shard in the file's own style; prior bytes untouched.

    python3 tools/deltas_add.py <JOB> --type <lesson_type> --delta "..." --source "..." \
        --red "exit 1 pre-run (the check)" --green "exit 0 post-run (same check)" [--date YYYY-MM-DD]
        [--shard <FILE-STEM>] [--root <repo>] [--caught-by <suite|ci|gate-tool|judge|jkr|...>]
        [--guards canon|secrets|injection]

A planted-fault canary is owed only where the check that passed the fault guards canon, secrets or
injection. Such a row
carries `--guards` and names the canary in `--green` as `tests/<file>.py::<test>`. The tool proves
it before it writes: the test passes on the working tree and fails at `--canary-base` (default the
merge base with origin/main), run in a throwaway worktree with the test file as it stands now.
Without `--guards` a row owes no canary and none is proven. A row dated after 2026-10-04 must say
what caught it (`--caught-by`).

`--caught-by` records what first exposed the failure in the
sidecar inputs/deltas_signature.csv, so the miner can say which checks catch what and how much
lands on the maintainer; the shard keeps its seven columns.

Why: `inputs/deltas/*.csv` is CRLF and quoted as the csv module quotes (a field with a comma, a
quote or a newline is quoted; the rest bare). A DictWriter round trip re-quotes
every row of a shard and turns a one-line diff into a whole-file diff, and
every close-out appends a row. The writer here
is `receipt_writers.deltas_row` (the controlled vocab and the failure-first pair, fail-closed)
and `append_deltas` (the file's own newline, one csv line appended); the tool adds the
`RED ` / `GREEN ` prefixes when they are missing, prints the line it wrote and proves the
prior bytes unchanged before it returns 0.

`--shard` names the file when the row's job column differs from the shard (JOB-2
rows live in JOB.csv). ASCII-only stdout; files UTF-8.
"""
import argparse
import datetime as _dt
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "loops"))

import receipt_writers as rw  # noqa
import shard_logs  # noqa


def _prefixed(value, prefix):
    v = (value or "").strip()
    if not v or v.startswith(prefix):
        return v
    return prefix + v


def needs_canary(guards):
    """A row whose miss was in a check that guards canon, secrets or injection."""
    return guards in rw.KERNEL_GUARDS


def unresolved_canaries(row, root, guards=None):
    """The canary refs in a row that needs one (needs_canary) whose file is missing under root or
    does not define the test. I/O (reads the test files)."""
    if not needs_canary(guards):
        return []
    out = []
    for rel, name in rw.canary_refs(row.get("green_after", "")):
        p = Path(root) / rel
        text = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None
        if text is None:
            out.append("%s (file missing)" % rel)
        elif not re.search(r"^\s*def %s\(" % re.escape(name), text, re.M):
            out.append("%s::%s (test not defined)" % (rel, name))
    return out


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root)] + list(args), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def default_base(root):
    """The branch's starting point: the merge base with origin/main, else HEAD."""
    r = _git(root, "merge-base", "HEAD", "origin/main")
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else "HEAD"


def _pytest(cwd, rel, name):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           "%s::%s" % (rel, name)], cwd=str(cwd), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def prove_canary(root, rel, name, base):
    """(ok, note). The canary must pass on the working tree and fail at `base` (the commit before
    the fix): the test file as it stands now is copied into a throwaway worktree of `base` and run
    there. pytest exit 1 (a failed test) or 2 (an error at collection) is red; exit 0 at the base
    means the canary does not catch the fault. I/O (git worktree, two pytest runs)."""
    g = _pytest(root, rel, name)
    if g.returncode != 0:
        return False, "%s::%s does not pass on the working tree (pytest exit %d)" % (rel, name, g.returncode)
    sha = _git(root, "rev-parse", "--verify", "%s^{commit}" % base)
    if sha.returncode != 0:
        return False, "base %r is not a commit" % base
    sha12 = sha.stdout.strip()[:12]
    tmp = Path(tempfile.mkdtemp(prefix="canary-"))
    wt = tmp / "base"
    try:
        add = _git(root, "worktree", "add", "--detach", str(wt), sha.stdout.strip())
        if add.returncode != 0:
            return False, "could not check out base %s: %s" % (sha12, add.stderr.strip()[:200])
        dst = wt / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(root) / rel, dst)
        r = _pytest(wt, rel, name)
    finally:
        _git(root, "worktree", "remove", "--force", str(wt))
        shutil.rmtree(tmp, ignore_errors=True)
    if r.returncode == 0:
        return False, "%s::%s passes at base %s, so it does not catch the fault" % (rel, name, sha12)
    if r.returncode not in (1, 2):
        return False, "%s::%s did not run at base %s (pytest exit %d)" % (rel, name, sha12, r.returncode)
    how = "failed" if r.returncode == 1 else "errored at collection"
    return True, "canary %s::%s red at %s (%s), green on the working tree" % (rel, name, sha12, how)


def main(argv):
    ap = argparse.ArgumentParser(description="Append one deltas row to a job's shard.")
    ap.add_argument("job", help="the row's job column (JOB-2)")
    ap.add_argument("--type", required=True, dest="lesson_type",
                    help="one of %s" % ", ".join(sorted(rw.LESSON_TYPE_VOCAB)))
    ap.add_argument("--delta", required=True, help="the lesson, '[slug] ...' by house form")
    ap.add_argument("--source", required=True, help="where it was learned (stanza, PR, file)")
    ap.add_argument("--red", default="", help="the acceptance check observed failing before the work")
    ap.add_argument("--green", default="", help="the same check passing after")
    ap.add_argument("--date", default=_dt.date.today().isoformat())
    ap.add_argument("--shard", default=None, help="the shard's file stem when it differs from the job")
    ap.add_argument("--root", default=str(ROOT), help="the repository root (tests pass a throwaway)")
    ap.add_argument("--caught-by", default="", choices=("",) + shard_logs.CAUGHT_BY,
                    help="what first exposed the failure; written to inputs/deltas_signature.csv "
                         "(required for a row dated after %s)" % rw.GATE_CANARY_AFTER)
    ap.add_argument("--guards", default="", choices=("",) + rw.KERNEL_GUARDS,
                    help="set when the check that passed the fault guards canon, secrets or "
                         "injection: the row then owes a planted-fault canary in --green")
    ap.add_argument("--canary-base", default=None,
                    help="the commit before the fix, where the canary must fail "
                         "(default: the merge base with origin/main)")
    a = ap.parse_args(argv)

    if str(a.date) > rw.GATE_CANARY_AFTER and not a.caught_by:
        print("refusing: a row dated after %s says what caught the failure (--caught-by %s)"
              % (rw.GATE_CANARY_AFTER, "|".join(shard_logs.CAUGHT_BY)))
        return 2
    try:
        row = rw.deltas_row(a.job, a.lesson_type, a.delta, a.source, a.date,
                            red_before=_prefixed(a.red, "RED "), green_after=_prefixed(a.green, "GREEN "),
                            caught_by=a.caught_by or None, guards=a.guards or None)
    except rw.ReceiptError as e:
        print("refusing: %s" % e)
        return 2
    missing = unresolved_canaries(row, a.root, a.guards)
    if missing:
        print("refusing: the canary does not resolve: %s (the file must exist under the root and "
              "define the test)" % "; ".join(missing))
        return 2
    basis = "deltas_add --caught-by"
    if needs_canary(a.guards) and rw.canary_refs(row["green_after"]):
        base = a.canary_base or default_base(a.root)
        notes = []
        for rel, name in rw.canary_refs(row["green_after"]):
            ok, note = prove_canary(a.root, rel, name, base)
            if not ok:
                print("refusing: %s" % note)
                return 2
            notes.append(note)
        basis = "deltas_add: " + "; ".join(notes)
    shard = a.shard or a.job
    path = shard_logs.deltas_shard_path(shard, a.root)
    before = path.read_bytes() if path.exists() else b""
    try:
        shard_logs.append_deltas_shard(shard, row, a.root)
    except rw.ReceiptError as e:
        print("refusing: %s" % e)
        return 2
    after = path.read_bytes()
    if not after.startswith(before):
        print("FAIL prior bytes changed in %s; inspect before committing" % path)
        return 1
    if a.caught_by:
        shard_logs.append_signature(a.root, {"date": row["date"], "job": row["job"],
                                             "delta_sha12": shard_logs.delta_sha12(row["delta"]),
                                             "lesson_type": "", "caught_by": a.caught_by,
                                             "basis": basis})
    added = after[len(before):].decode("utf-8")
    lines = [ln for ln in added.replace("\r\n", "\n").split("\n") if ln]
    term = "CRLF" if after.endswith(b"\r\n") else "LF"
    print("appended 1 row (%s) to %s; %d prior bytes unchanged" % (term, path.relative_to(Path(a.root)), len(before)))
    for ln in lines[-1:]:
        print("  " + ln[:200].encode("ascii", "replace").decode("ascii") + ("..." if len(ln) > 200 else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
