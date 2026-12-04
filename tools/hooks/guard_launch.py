#!/usr/bin/env python3
"""guard_launch -- the pinned guard's entry point.

tools/hooks/guard_sync.py installs this file as <home>/.latentrace/guard/launch.py, and every hook command it writes
into the user's Claude settings runs it:

    "<python>" -I -S "<home>/.latentrace/guard/launch.py" <event>

It runs only for a checkout the guard serves (projects.json: a registered root, a folder under one, or a git
worktree of one), since the user settings file applies to every project. It reads `current`, checks every file of
that version against MANIFEST.json and that the folder holds no other file, and runs the event's target from the version folder in this process, with
CLAUDE_PROJECT_DIR set so the target writes its state under the checkout and never under its own folder.

Fail table: when the copy is missing, unreadable or does not
match its manifest, a PreToolUse event refuses (exit 2) and every other event exits 0, each with one line naming
the repair. With projects.json gone the launcher cannot tell which checkouts it serves, so it refuses only in a
Latent Trace checkout (one holding tools/hooks/hook_block.json). There is no fallback to the working tree's
tools/hooks/, which a session may write. Stdlib only.
"""
import hashlib
import json
import os
import re
import sys

GUARD = os.path.dirname(os.path.abspath(__file__))
FAIL = {"pretooluse": 2}
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
BLOCK = "tools/hooks/hook_block.json"
REPAIR = "run the bootstrap"


def _fail(event, why):
    sys.stderr.write("Latent Trace pinned guard: %s; %s\n" % (why, REPAIR))
    sys.exit(FAIL.get(event, 0))


def _norm(path):
    return os.path.normcase(os.path.realpath(path))


def _gitdir_of(project):
    """The folder a worktree's .git file points at, or None when .git is a folder or absent."""
    dotgit = os.path.join(project, ".git")
    if not os.path.isfile(dotgit):
        return None
    try:
        with open(dotgit, encoding="utf-8", errors="replace") as fh:
            text = fh.read(4096).strip()
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    target = text[len("gitdir:"):].strip()
    return target if os.path.isabs(target) else os.path.join(project, target)


def in_scope(project, roots):
    """True when project is a registered root, a folder under one, or a git worktree whose .git file points into
    one's .git folder."""
    proj = _norm(project)
    gitdir = _gitdir_of(project)
    for root in roots:
        base = _norm(root)
        if proj == base or proj.startswith(base + os.sep):
            return True
        if gitdir and _norm(gitdir).startswith(_norm(os.path.join(root, ".git")) + os.sep):
            return True
    return False


def _read(path):
    with open(path, "rb") as fh:
        return fh.read()


def _walk_fault(folder, listed_files):
    """The first entry in the version folder its manifest does not account for: a file it does not list (a
    planted __pycache__/*.pyc would run in place of its source), a folder no listed file sits in, or a link or
    junction anywhere. None when the folder is exactly its manifest. Mirrors guard_sync.py::_walk_fault."""
    files = {os.path.normcase(os.path.join(folder, *p.split("/"))) for p in listed_files}
    files.add(os.path.normcase(os.path.join(folder, "MANIFEST.json")))
    dirs = {os.path.normcase(folder)}
    for f in files:
        d = os.path.dirname(f)
        while d.startswith(os.path.normcase(folder)) and d not in dirs:
            dirs.add(d)
            d = os.path.dirname(d)
    isjunction = getattr(os.path, "isjunction", lambda _p: False)
    for base, subdirs, names in os.walk(folder):
        for n in subdirs:
            p = os.path.join(base, n)
            if os.path.normcase(p) not in dirs or os.path.islink(p) or isjunction(p):
                return p
        for n in names:
            p = os.path.join(base, n)
            if os.path.normcase(p) not in files or os.path.islink(p):
                return p
    return None


def resolve(event, guard=GUARD):
    """(target path, args, the target's bytes, the block's WT_* variables) for event in the live version, after
    every check. The bytes are the ones hashed, so the target that runs is the one checked. Raises ValueError
    naming the fault."""
    try:
        with open(os.path.join(guard, "current"), encoding="ascii") as fh:
            sha = fh.read().strip()
    except OSError:
        raise ValueError("no current version") from None
    if not SHA_RE.match(sha):
        raise ValueError("current names no version")
    folder = os.path.join(guard, "versions", sha)
    try:
        with open(os.path.join(folder, "MANIFEST.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError):
        raise ValueError("version %s has no readable manifest" % sha[:12]) from None
    files = manifest.get("files", {})
    fault = _walk_fault(folder, files)
    if fault:
        raise ValueError("version %s holds an entry its manifest does not account for: %s"
                         % (sha[:12], os.path.relpath(fault, folder)))
    held = {}
    for path, digest in sorted(files.items()):
        try:
            data = _read(os.path.join(folder, *path.split("/")))
        except OSError:
            raise ValueError("%s is missing from version %s" % (path, sha[:12])) from None
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("%s does not match its manifest" % path)
        held[path] = data
    entry = manifest.get("events", {}).get(event)
    if not entry or entry.get("target") not in files:
        raise ValueError("version %s serves no event %s" % (sha[:12], event))
    target = os.path.join(folder, *entry["target"].split("/"))
    try:
        env = json.loads(held.get(BLOCK, b"{}").decode("utf-8")).get("env") or {}
    except ValueError:
        raise ValueError("version %s has an unreadable hook block" % sha[:12]) from None
    env = {k: v for k, v in env.items() if re.match(r"^WT_[A-Z0-9_]+$", k) and isinstance(v, str)}
    return target, [str(a) for a in entry.get("args", [])], held[entry["target"]], env


def _latentrace_checkout(project):
    return os.path.isfile(os.path.join(project, "tools", "hooks", "hook_block.json"))


def main(argv):
    event = argv[1] if len(argv) > 1 else ""
    project = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        with open(os.path.join(GUARD, "projects.json"), encoding="utf-8") as fh:
            roots = json.load(fh).get("roots", [])
    except (OSError, ValueError, AttributeError):
        # The user settings reach every project: with no list of served checkouts, refuse only in a Latent Trace
        # checkout, so a lost file cannot lock every project on the machine.
        if not _latentrace_checkout(project):
            sys.exit(0)
        _fail(event, "projects.json is missing or unreadable")
    if not in_scope(project, roots):
        sys.exit(0)
    try:
        target, args, code, env = resolve(event)
    except ValueError as exc:
        _fail(event, str(exc))
    # The pinned block's WT_* variables win over the session's, so the pinned guard runs with the settings it was
    # installed with whatever a project settings file sets.
    os.environ.update(env)
    os.environ["CLAUDE_PROJECT_DIR"] = project
    sys.dont_write_bytecode = True        # the version folder stays exactly its manifest
    sys.argv = [target, *args]
    exec(compile(code, target, "exec"), {"__name__": "__main__", "__file__": target, "__builtins__": __builtins__})
    sys.exit(0)


if __name__ == "__main__":
    main(sys.argv)
