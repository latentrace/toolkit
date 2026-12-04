#!/usr/bin/env python3
"""Wire the Stop commit-claim guard into the tracked .claude/settings.json (run BY the maintainer).

Adds a hooks.Stop entry that runs the portable, fail-open launcher
tools/hooks/stop_commit_claim_guard.sh. **MERGES** -- preserves the existing
hooks.PreToolUse, permissions.deny (Block-3 rules), and enabledPlugins; only the
hooks.Stop key is added/updated. Dry-run by default; --apply writes (.bak first).
Idempotent. Takes effect on the NEXT session/restart.

The launcher fail-opens where no Python exists, and the hook itself fail-opens on
any error, so this never wedges a turn. The guard blocks a reply that asserts
commit/working-tree state without a `git status|log|diff` that turn (the
Approval-Message-Standard rule a behavioral note alone failed to hold).

  py -3.13 tools/security/apply_stop_hook.py            # preview
  py -3.13 tools/security/apply_stop_hook.py --apply    # write (.bak first)

Revert before commit: git checkout .claude/settings.json
"""
import json
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"

STOP_HOOKS = [
    {"hooks": [{"type": "command", "command": 'sh "${CLAUDE_PROJECT_DIR:-.}"/tools/hooks/stop_commit_claim_guard.sh'}]}
]


def main():
    apply = "--apply" in sys.argv[1:]
    data = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    hooks = data.get("hooks") or {}

    if hooks.get("Stop") == STOP_HOOKS:
        print("Already wired (hooks.Stop present). No change.")
        return

    print("Target: %s" % SETTINGS)
    print("Will ADD hooks.Stop:")
    print('  command: sh "${CLAUDE_PROJECT_DIR:-.}"/tools/hooks/stop_commit_claim_guard.sh')
    print("Preserved: enabledPlugins; permissions.deny (%d rules); hooks.PreToolUse (%s)."
          % (len(data.get("permissions", {}).get("deny", [])),
             "present" if hooks.get("PreToolUse") else "absent"))
    if hooks.get("Stop"):
        print("(replacing the existing hooks.Stop entry)")

    if not apply:
        print("")
        print("DRY-RUN. Re-run with --apply to write (.bak first).")
        print("Takes effect on the NEXT session/restart.")
        return

    bak = SETTINGS.parent / (SETTINGS.name + ".bak.stophook")
    if SETTINGS.exists():
        bak.write_text(SETTINGS.read_text(encoding="utf-8"), encoding="utf-8")
    hooks["Stop"] = STOP_HOOKS
    data["hooks"] = hooks
    SETTINGS.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("")
    print("APPLIED. Backup: %s" % bak)
    print("RESTART the session for the hook to take effect.")


if __name__ == "__main__":
    main()
