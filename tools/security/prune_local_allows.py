#!/usr/bin/env python3
"""Prune over-broad / credential-adjacent allow rules from the PROJECT
.claude/settings.local.json (gitignored, machine-local). Safety hygiene.

Removes:
  - telegram-channel .env read grants (the sed / xxd / Read of channels/telegram/.env)
  - the blanket Read(//c/Users/user/.claude/**) (whole Claude config tree)
  - arbitrary-python-exec grants: Bash(python -) and Bash(python -c ' *)
Scopes:
  - PowerShell(git *)  ->  read-only git verbs, so push/reset/clean/commit prompt
    instead of auto-running (restores the "commits are the maintainer's" gate).

Leaves the benign telegram PLUGIN-cache reads and the bun/runtime entries alone.

Default is DRY-RUN (prints the plan). Pass --apply to write (a .bak is made first).
Idempotent: re-running after --apply is a no-op. ASCII-only output (Windows cp1252).
"""
import json
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.local.json"

GIT_READONLY = [
    "PowerShell(git status*)", "PowerShell(git log*)", "PowerShell(git diff*)",
    "PowerShell(git show*)", "PowerShell(git ls-files*)",
    "PowerShell(git check-ignore*)", "PowerShell(git rev-parse*)",
    "PowerShell(git branch*)",
]


def is_dangerous(entry):
    if "channels/telegram/.env" in entry or "channels/telegram/**" in entry:
        return True  # credential-file reads (sed / xxd / Read)
    if entry == "Read(//c/Users/user/.claude/**)":
        return True  # blanket whole-config-tree read
    if entry in ("Bash(python -)", "Bash(python -c ' *)"):
        return True  # arbitrary python execution
    return False


def main():
    apply = "--apply" in sys.argv[1:]
    if not SETTINGS.exists():
        print("No file at %s (nothing to do)." % SETTINGS)
        return

    data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    allow = list(data.get("permissions", {}).get("allow", []))

    removed = [e for e in allow if is_dangerous(e)]
    kept = [e for e in allow if not is_dangerous(e)]

    git_scoped = []
    if "PowerShell(git *)" in kept:
        kept = [e for e in kept if e != "PowerShell(git *)"]
        for g in GIT_READONLY:
            if g not in kept:
                kept.append(g)
                git_scoped.append(g)

    print("PROJECT settings.local.json: %s" % SETTINGS)
    print("")
    print("WILL REMOVE (%d):" % len(removed))
    for e in removed:
        print("  - %s" % e)
    if git_scoped:
        print("")
        print("WILL SCOPE PowerShell(git *) -> read-only verbs (%d added):" % len(git_scoped))
        for g in git_scoped:
            print("  + %s" % g)
    elif "PowerShell(git *)" not in allow:
        print("")
        print("PowerShell(git *): already absent (no scoping needed).")

    if not removed and not git_scoped:
        print("")
        print("Nothing to change (already clean).")
        return

    if not apply:
        print("")
        print("DRY-RUN. Re-run with --apply to write (a .bak is made first).")
        return

    bak = SETTINGS.parent / (SETTINGS.name + ".bak")
    bak.write_text(SETTINGS.read_text(encoding="utf-8"), encoding="utf-8")
    data.setdefault("permissions", {})["allow"] = kept
    SETTINGS.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("")
    print("APPLIED. Backup: %s" % bak)
    print("NOTE: permission changes take effect on the NEXT session/restart.")


if __name__ == "__main__":
    main()
