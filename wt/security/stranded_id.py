"""wt.security.stranded_id - the point-of-harm branch-collision check.

The apply path already hard-stops on an id collision against LOCAL canon (minting an id that
already exists is always an error, never legitimate). That check reads the local tree. A diff
committed on a branch the current base does not contain is absent from LOCAL canon, so a
re-apply on that base would FORK canon -- the same id minted twice, guaranteed to collide when
the branch later merges.

This module extends the check to branches: before a gated write, verify none of the NEW ids being minted are
already committed as a canon row-id on an off-HEAD branch. It is NOT a new friction gate -- it is
the existing collision check made complete, and it fires only on a near-certain-fork signature
(near-zero false positive), so it is fail-closed like gate.py's truncation check, not the
"guard blocks good work" class. Detection layer: ops_check.check_stranded_canon (WARN at orient).

Git-based, so terminal-only: the git runner returns None where git is unavailable (the sandbox),
and the scan then finds no collision and lets the apply proceed (the local collision check + the
orient WARN still stand). The git runner is injectable so the logic is unit-tested without git.
ASCII-only.
"""
import csv
import io
import subprocess

# id column per canonical file (by HEADER NAME, not position; mirrors wt.security.gate).
ID_COL = {"nodes_v2.csv": "id", "edges_v2.csv": "edge_id", "edges_v2_leaf.csv": "edge_id",
          "deals_v2.csv": "id", "documents_v2.csv": "id"}


def _ids_from_rows(rows, id_col):
    """The set of ids in the `id_col` column of `rows` (rows = header + data lists). Empty if the
    header lacks the column (defensive: never guess a position)."""
    if not rows or id_col not in rows[0]:
        return set()
    i = rows[0].index(id_col)
    return {r[i] for r in rows[1:] if len(r) > i and r[i]}


def _ids_from_text(text, id_col):
    """`_ids_from_rows` over CSV `text` (e.g. a `git show <sha>:data/<file>` blob)."""
    return _ids_from_rows(list(csv.reader(io.StringIO(text))), id_col)


def proposed_new_ids(cur_rows, merged_rows, id_col):
    """The ids the apply would MINT: present in merged_rows, absent from cur_rows (pure)."""
    return _ids_from_rows(merged_rows, id_col) - _ids_from_rows(cur_rows, id_col)


# --- branch enumeration: same shape as ops_check.select_branch_refs (duplicated because
# ops_check.py is deliberately stdlib-only and does not import wt.*; both are unit-tested). ---
def select_offhead_refs(ref_lines, head_sha):
    """Pure. `ref_lines` = `git for-each-ref --format='%(objectname) %(refname)'` over
    refs/heads + refs/remotes. Returns (short_name, sha) for branches to scan: drops the
    refs/remotes/*/HEAD symref, drops refs at head_sha (current branch / detached commit),
    de-dupes by tip sha (a pushed branch's local + origin/ twin)."""
    out, seen = [], set()
    for line in ref_lines:
        line = line.strip()
        if not line or " " not in line:
            continue
        sha, full = line.split(" ", 1)
        if full.endswith("/HEAD") or sha == head_sha or sha in seen:
            continue
        seen.add(sha)
        if full.startswith("refs/heads/"):
            short = full[len("refs/heads/"):]
        elif full.startswith("refs/remotes/"):
            short = full[len("refs/remotes/"):]
        else:
            short = full
        out.append((short, sha))
    return out


def _toplevel(cwd):
    """The repo root for `cwd`, or `cwd` unchanged when that cannot be resolved (not a repo,
    git absent). Callers below build REPO-ROOT-RELATIVE pathspecs ("data/<file>"), so the runner
    must be anchored at the root or those paths silently resolve to nothing."""
    try:
        r = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=30)
    except Exception:
        return cwd
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else cwd


def _default_git(cwd):
    """A git runner anchored at the REPO ROOT for `cwd`: (*args) -> stdout str, or None on any
    failure (git absent, non-zero exit, timeout). None makes the caller treat the result as
    'no data' and skip -- the terminal-only graceful-degrade the sibling checks use.

    Anchoring is load-bearing. safe_apply calls the branch scan with cwd=canon_dir (data/), and
    the scan's pathspecs are root-relative, so every command must run at the root for them to
    name the canon files. Resolve the root once, bind every command to it.

    Output is decoded as UTF-8 with replacement, whatever the locale codec, because canon is
    UTF-8 and the scan must read every branch's rows. Ids are ASCII, so a replaced byte
    elsewhere in a row cannot hide one."""
    root = _toplevel(cwd)

    def run(*args):
        try:
            r = subprocess.run(["git"] + list(args), cwd=str(root),
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30)
        except Exception:
            return None
        return r.stdout if r.returncode == 0 else None
    return run


def fetch_origin(cwd, git=None):
    """Best-effort `git fetch origin --prune --quiet` so refs/remotes reflects the CURRENT
    remote picture before the branch scan: a mint already merged on the remote is visible to
    the scan only once it is fetched.
    Returns True on a completed fetch, False on any failure (offline, no remote named origin,
    git absent, timeout) -- the scan then runs on the last-fetched picture exactly as before,
    never a new STOP. Time-boxed by the runner's own timeout."""
    run = git or _default_git(cwd)
    return run("fetch", "origin", "--prune", "--quiet") is not None


def find_branch_id_collisions(new_ids_by_file, cwd, git=None):
    """Scan off-HEAD branches for any of the NEW ids already committed as a canon row-id.

    new_ids_by_file  {canonical filename: set of new ids the apply would mint}
    cwd              a path inside the git repo (e.g. the canon dir); the git runner uses it.
    git              injectable runner (*args)->str|None; default = git bound to cwd.

    Returns {branch_short_name: {filename: sorted[colliding ids]}}. Empty == no collision (also
    the result when git is unavailable -- the check degrades to a no-op, never a false STOP)."""
    run = git or _default_git(cwd)
    new_ids_by_file = {f: set(ids) for f, ids in new_ids_by_file.items() if ids}
    if not new_ids_by_file:
        return {}
    head = run("rev-parse", "HEAD")
    refs = run("for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", "refs/remotes")
    if head is None or refs is None:
        return {}
    collisions = {}
    for short, sha in select_offhead_refs(refs.splitlines(), head.strip()):
        for fname, ids in new_ids_by_file.items():
            # cheap pre-filter: skip a branch that does not even change this file vs HEAD.
            cnt = run("rev-list", "--count", "HEAD.." + sha, "--", "data/" + fname)
            if not cnt or not cnt.strip().isdigit() or int(cnt.strip()) == 0:
                continue
            blob = run("show", "%s:data/%s" % (sha, fname))
            if blob is None:
                continue
            hit = sorted(ids & _ids_from_text(blob, ID_COL.get(fname, "id")))
            if hit:
                collisions.setdefault(short, {})[fname] = hit
    return collisions


def format_collisions(collisions):
    """A one-line, actionable STOP message for a non-empty `collisions` map."""
    parts = []
    for branch, byfile in sorted(collisions.items()):
        ids = sorted({i for hits in byfile.values() for i in hits})
        show = ", ".join(ids[:6]) + (" ..." if len(ids) > 6 else "")
        parts.append("%s (%s)" % (branch, show))
    return ("point-of-harm STOP: %d proposed id(s) are ALREADY committed as canon row-ids on an "
            "off-HEAD branch -- this diff is applied there; re-applying here FORKS canon (the "
            "ids collide when that branch merges). Reconcile that branch into the tree instead of "
            "applying. Branches: %s. (Run "
            "`git fetch --prune` for the current remote picture.)"
            % (sum(len({i for hits in bf.values() for i in hits}) for bf in collisions.values()),
               "; ".join(parts)))
