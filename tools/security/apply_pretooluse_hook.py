#!/usr/bin/env python3
"""Wire the PreToolUse guard into the tracked .claude/settings.json (run BY the maintainer).

Adds a hooks.PreToolUse entry that runs the portable, fail-open launcher
tools/hooks/pretooluse_guard.sh (picks py -3.13 / python3 / python; silent no-op if
none). Preserves enabledPlugins and permissions (the Block-3 deny rules). Dry-run by
default; --apply writes (.bak first). Idempotent. Takes effect on the NEXT restart.

The launcher fail-opens where no Python exists, so this is safe across lanes
(terminal py -3.13 / POSIX python3 / neither = silent no-op, never an error storm).
The guard catches the shell-string vectors a path-based deny rule cannot see
(cat/sed/xxd of secrets, pipe-to-shell, destructive git in either Bash or PowerShell).

  py -3.13 tools/security/apply_pretooluse_hook.py            # preview
  py -3.13 tools/security/apply_pretooluse_hook.py --apply    # write (.bak first)

Revert before commit: git checkout .claude/settings.json
"""
import json
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"

HOOKS = {
    "PreToolUse": [
        {
            "matcher": "Read|Edit|Write|Bash|PowerShell",
            "hooks": [
                {"type": "command", "command": 'sh "${CLAUDE_PROJECT_DIR:-.}"/tools/hooks/pretooluse_guard.sh'}
            ],
        }
    ]
}


def main():
    apply = "--apply" in sys.argv[1:]
    data = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}

    if data.get("hooks") == HOOKS:
        print("Already wired (hooks.PreToolUse present). No change.")
        return

    print("Target: %s" % SETTINGS)
    print("Will set hooks.PreToolUse:")
    print("  matcher: Read|Edit|Write|Bash|PowerShell")
    print('  command: sh "${CLAUDE_PROJECT_DIR:-.}"/tools/hooks/pretooluse_guard.sh')
    if "hooks" in data:
        print("(replacing the existing hooks block)")
    print("Preserved: enabledPlugins + permissions.deny (%d rules)."
          % len(data.get("permissions", {}).get("deny", [])))

    if not apply:
        print("")
        print("DRY-RUN. Re-run with --apply to write (.bak first).")
        print("Takes effect on the NEXT session/restart.")
        return

    bak = SETTINGS.parent / (SETTINGS.name + ".bak")
    if SETTINGS.exists():
        bak.write_text(SETTINGS.read_text(encoding="utf-8"), encoding="utf-8")
    data["hooks"] = HOOKS
    SETTINGS.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("")
    print("APPLIED. Backup: %s" % bak)
    print("RESTART the session for the hook to take effect.")


if __name__ == "__main__":
    main()
