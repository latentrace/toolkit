#!/usr/bin/env python3
"""Render the repository's .claude/settings.json as a user-level ~/.claude/settings.json.

    python3 tools/remote_setup/user_settings.py --repo <clone> --print
    python3 tools/remote_setup/user_settings.py --repo <clone> --write [--home <dir>]

A Projects cloud thread and a cloud
session over several repositories read none of a repository's .claude/settings.json: no deny rules,
no hooks, no env (the vendor's "Settings in cloud sessions"). The environment's setup script runs
before Claude starts and outside the PreToolUse guard, which refuses a session's own write to a
settings file, so it is the one place this file can be written. `setup_env.sh` calls
`--write` only when the cloud environment sets WT_USER_SETTINGS=1.

What the render keeps, and how:
- every deny rule. Read, Edit and Write rules (and the other path tools) become absolute `//` paths
  under the clone, because in user settings a bare `data/*.csv` resolves from the current directory
  and `/data/*.csv` from ~/.claude. Rules already `**/`, `~/` or `//` and command rules are copied.
- every hook, with its event and matcher. Each command becomes
  `CLAUDE_PROJECT_DIR=<clone> sh <clone>/tools/hooks/<x>.sh`: the launchers find their Python by
  CLAUDE_PROJECT_DIR, and a path that does not resolve makes python3 exit 2, which a PreToolUse hook
  reads as a refusal of every tool call. A command naming no hook script is refused at render time.
- the env block (WT_ADR018_ENFORCE turns on the guard's enforce-gated checks).
Allow rules are left out: the rendered file only restricts.

`--write` keeps a sidecar (~/.claude/.wt_user_settings.sha256) of what it wrote and refuses to
replace a settings file it did not write. Stdlib only; ASCII stdout.
"""
import argparse
import hashlib
import json
import re
import shlex
import sys
from pathlib import Path, PurePosixPath

PATH_TOOLS = ("Read", "Edit", "Write", "NotebookEdit", "Glob", "Grep")
RULE_RE = re.compile(r"^(?P<tool>[A-Za-z]+)\((?P<spec>.*)\)$", re.S)
SCRIPT_RE = re.compile(r"tools/hooks/[A-Za-z0-9_.-]+\.sh")
SIDECAR = ".wt_user_settings.sha256"


class Refused(Exception):
    """The target exists and this tool did not write it."""


def _clone(repo):
    # Read as POSIX on every host: on Windows Path("/r/wt") has no drive, so it is not absolute.
    repo = PurePosixPath(Path(repo).as_posix())
    if not repo.is_absolute():
        raise ValueError(f"the clone path must be an absolute POSIX path, got {repo}")
    return repo


def anchor_rule(rule, repo):
    """A deny rule as it must read in user settings for the clone at `repo`."""
    m = RULE_RE.match(rule)
    if not m or m.group("tool") not in PATH_TOOLS:
        return rule
    spec = m.group("spec")
    if spec.startswith(("**/", "~/", "//")):
        return rule
    while spec.startswith("./"):
        spec = spec[2:]
    return "%s(/%s/%s)" % (m.group("tool"), _clone(repo).as_posix(), spec.lstrip("/"))


def anchor_command(command, repo):
    """A hook command run from the clone at `repo`, whatever the session's working directory."""
    m = SCRIPT_RE.search(command)
    if not m:
        raise ValueError(f"hook command names no tools/hooks/*.sh script: {command!r}")
    repo = _clone(repo)
    return "CLAUDE_PROJECT_DIR=%s sh %s" % (shlex.quote(repo.as_posix()),
                                             shlex.quote((repo / m.group(0)).as_posix()))


def render(project, repo):
    """The user-level settings for the clone at `repo`, from its parsed .claude/settings.json."""
    repo = _clone(repo)
    deny = []
    for rule in (project.get("permissions") or {}).get("deny") or []:
        anchored = anchor_rule(rule, repo)
        if anchored not in deny:
            deny.append(anchored)
    hooks = {}
    for event, entries in (project.get("hooks") or {}).items():
        out = []
        for entry in entries:
            new = {k: v for k, v in entry.items() if k != "hooks"}
            new["hooks"] = [dict(h, command=anchor_command(h["command"], repo))
                            if h.get("type", "command") == "command" else dict(h)
                            for h in entry.get("hooks") or []]
            out.append(new)
        hooks[event] = out
    rendered = {"permissions": {"deny": deny}, "hooks": hooks}
    if project.get("env"):
        rendered["env"] = dict(project["env"])
    return rendered


def dumps(rendered):
    return json.dumps(rendered, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def write(rendered, home):
    """Write ~/.claude/settings.json under `home`. Returns "written" or "unchanged"; raises Refused."""
    folder = Path(home) / ".claude"
    target, side = folder / "settings.json", folder / SIDECAR
    data = dumps(rendered).encode("utf-8")
    if target.exists():
        current = _sha(target.read_bytes())
        recorded = side.read_text(encoding="utf-8").strip() if side.exists() else None
        if current == _sha(data):
            side.write_text(current + "\n", encoding="utf-8")
            return "unchanged"
        if recorded != current:
            raise Refused(f"{target} exists and this tool did not write it; left as it is")
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "settings.json.wt-tmp"
    tmp.write_bytes(data)
    tmp.replace(target)
    side.write_text(_sha(data) + "\n", encoding="utf-8")
    return "written"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="the clone whose .claude/settings.json is rendered")
    ap.add_argument("--home", default=str(Path.home()), help="where ~/.claude lives (default: $HOME)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--print", action="store_true", help="print the render to stdout")
    mode.add_argument("--write", action="store_true", help="write <home>/.claude/settings.json")
    args = ap.parse_args(argv)
    repo = Path(args.repo).resolve()
    try:
        project = json.loads((repo / ".claude" / "settings.json").read_text(encoding="utf-8"))
        rendered = render(project, repo)
        if args.print:
            sys.stdout.write(dumps(rendered))
            return 0
        verdict = write(rendered, args.home)
    except (OSError, ValueError, Refused) as exc:
        print(f"user_settings: {exc}".encode("ascii", "backslashreplace").decode("ascii"), file=sys.stderr)
        return 1
    print(f"user_settings: {verdict} {Path(args.home) / '.claude' / 'settings.json'} "
          f"({len(rendered['permissions']['deny'])} deny rules, {len(rendered['hooks'])} hook events)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
