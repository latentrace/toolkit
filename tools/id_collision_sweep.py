#!/usr/bin/env python3
"""tools/id_collision_sweep.py - find canon ids that name DIFFERENT things on different branches.

  python3 tools/id_collision_sweep.py                 # sweep every remote branch against HEAD
  python3 tools/id_collision_sweep.py --refs origin/main origin/claude/foo
  python3 tools/id_collision_sweep.py --json          # machine-readable

WHY THIS EXISTS. `wt.security.stranded_id.find_branch_id_collisions`
is the point-of-harm guard that refuses an apply whose new ids are already committed elsewhere. It
looks forward only: it judges the apply in front of it, and by design it degrades to a no-op
rather than a false STOP. This tool is the BACKWARD-looking half: it
asks whether any id space has already forked across the branches that exist.

WHAT COUNTS AS A COLLISION, and why the definition is narrow. Two branches carrying the same id
with different NOTES is an ordinary addendum stamp, not a fork. A fork is the same id naming a
DIFFERENT THING, so the comparison is on identity-bearing columns only: `name` for nodes,
documents and deals; (source, target, relationship_canonical) for both edge files. Everything else
is reported as an informational difference, never as a collision.

Pure-ish: read-only git plumbing, no canon write, no network beyond an optional fetch. ASCII-only.
"""
import argparse
import csv
import io
import json
import subprocess
import sys

FILES = ["nodes_v2.csv", "edges_v2.csv", "edges_v2_leaf.csv", "documents_v2.csv", "deals_v2.csv"]
# the columns that say WHAT a row is; a difference here is a fork, a difference elsewhere is a stamp
IDENTITY = {
    "nodes_v2.csv": ["name"],
    "documents_v2.csv": ["name"],
    "deals_v2.csv": ["name"],
    "edges_v2.csv": ["source", "target", "relationship_canonical"],
    "edges_v2_leaf.csv": ["source", "target", "relationship_canonical"],
}
ID_COL = {"edges_v2.csv": "edge_id", "edges_v2_leaf.csv": "edge_id"}


def git(*args, root="."):
    try:
        r = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True,
                           timeout=120)
    except Exception:
        return None
    return r.stdout if r.returncode == 0 else None


def repo_root(start="."):
    out = git("rev-parse", "--show-toplevel", root=start)
    return out.strip() if out else start


def blob_sha(ref, path, root):
    """The blob id of <ref>:<path>, or None when the ref does not carry that path."""
    out = git("ls-tree", ref, path, root=root)
    if not out or not out.strip():
        return None
    parts = out.split()
    return parts[2] if len(parts) >= 3 else None


def identity_map(text, fname):
    """{row id: tuple of identity-column values} for one canon CSV's text."""
    rows = csv.DictReader(io.StringIO(text))
    idc = ID_COL.get(fname, "id")
    cols = IDENTITY[fname]
    out = {}
    for r in rows:
        rid = (r.get(idc) or "").strip()
        if rid:
            out[rid] = tuple((r.get(c) or "").strip() for c in cols)
    return out


def ids_at_merge_base(ref, path, fname, root):
    """The id set this file already had at the merge base of HEAD and `ref`.

    THE DISCRIMINATOR.

    With no filter, a stale branch reports a row as differing from HEAD's when it only holds the
    state before a later, approved repair. That is not a fork.

    `rev-list --count HEAD..ref -- path`, to skip branches merely behind HEAD, does not help where
    the repo SQUASH-MERGES: a merged branch's own commits are never ancestors of main and the
    count is non-zero for every long-dead branch. Ancestry cannot answer this question here.

    What actually separates the two cases is WHEN the id was born. A row that already existed at
    the merge base and differs on the two sides is a divergent EDIT - one side repaired it, or
    stamped it. The class this sweep is for is different and worse: the same NEW id minted
    INDEPENDENTLY by two lanes, as when two jobs
    both claim one range of ids. So: flag only ids absent at the merge base."""
    base = git("merge-base", "HEAD", ref, root=root)
    if not base or not base.strip():
        return None  # unrelated histories (shallow clone boundary): cannot judge, so do not flag
    blob = git("show", "%s:%s" % (base.strip(), path), root=root)
    return set(identity_map(blob, fname)) if blob else set()


def sweep(refs, root):
    head = {}
    head_sha = {}
    for f in FILES:
        blob = git("show", "HEAD:data/" + f, root=root)
        head[f] = identity_map(blob, f) if blob else {}
        head_sha[f] = blob_sha("HEAD", "data/" + f, root=root)
    findings, skipped, behind = [], [], 0
    for ref in refs:
        for f in FILES:
            path = "data/" + f
            rsha = blob_sha(ref, path, root=root)
            if rsha is None or rsha == head_sha[f]:
                continue  # absent, or byte-identical: nothing to compare
            base_ids = ids_at_merge_base(ref, path, f, root)
            if base_ids is None:
                skipped.append((ref, f, "no merge base"))
                continue
            blob = git("show", "%s:%s" % (ref, path), root=root)
            if blob is None:
                skipped.append((ref, f, "unreadable blob"))
                continue
            other = identity_map(blob, f)
            for rid, ident in other.items():
                if rid not in head[f] or head[f][rid] == ident:
                    continue
                if rid in base_ids:
                    behind += 1   # pre-existing row edited on one side: a repair or a stamp
                    continue
                findings.append({"ref": ref, "file": f, "id": rid,
                                 "head": head[f][rid], "branch": ident})
    return findings, skipped, behind


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--refs", nargs="*", default=None,
                    help="refs to sweep (default: every refs/remotes/origin branch)")
    ap.add_argument("--fetch", action="store_true", help="git fetch origin --prune first")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = repo_root()
    if args.fetch:
        git("fetch", "origin", "--prune", "--quiet", root=root)
    refs = args.refs
    if not refs:
        out = git("for-each-ref", "--format=%(refname:short)", "refs/remotes/origin", root=root)
        refs = [r for r in (out or "").split() if not r.endswith("/HEAD")]
    findings, skipped, behind = sweep(refs, root)
    if args.json:
        print(json.dumps({"refs": len(refs), "findings": findings, "skipped": skipped,
                      "skipped_behind_head": behind}, indent=1))
        return 1 if findings else 0
    print("id-collision sweep: %d ref(s), identity columns only "
          "(a notes-only difference is a stamp, not a fork)" % len(refs))
    print("  %d divergent row(s) on ids that already existed at the merge base -- a repair or\n  a stamp, not an id-space fork" % behind)
    if skipped:
        print("  unreadable blob(s), reported not swallowed: %d e.g. %s" % (len(skipped), skipped[:3]))
    if not findings:
        print("  COLLISIONS: 0 -- no id names a different thing on any swept branch")
        return 0
    print("  COLLISIONS: %d" % len(findings))
    for f in findings[:60]:
        print("   %-42s %-18s %-8s HEAD=%r BRANCH=%r"
              % (f["ref"], f["file"], f["id"], f["head"], f["branch"]))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
