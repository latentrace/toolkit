#!/usr/bin/env python3
"""Wire the PostToolUse skill-autosync hook into .claude/settings.json (run BY the maintainer).

Adds a hooks.PostToolUse entry (matcher Write|Edit) that runs the portable,
fail-open launcher tools/hooks/posttooluse_skillsync.sh. That launcher's guard
runs tools/sync_skills.py ONLY when the edited file is a repo skill SKILL.md, so a
mid-session skill edit reaches the installed store without waiting for the next
orient.

MERGES -- preserves hooks.PreToolUse, hooks.Stop (if any), permissions.deny
(Block-3 rules), and enabledPlugins; only hooks.PostToolUse is added/updated.
Dry-run by default; --apply writes (.bak first). Idempotent. Takes effect on the
NEXT session/restart.

  py -3.13 tools/security/apply_posttooluse_skillsync_hook.py            # preview
  py -3.13 tools/security/apply_posttooluse_skillsync_hook.py --apply    # write (.bak first)

Revert before commit: git checkout .claude/settings.json
"""
import json
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"

POST_HOOKS = [
    {
        "matcher": "Write|Edit",
        "hooks": [
            {"type": "command", "command": 'sh "${CLAUDE_PROJECT_DIR:-.}"/tools/hooks/posttooluse_skillsync.sh'}
        ],
    }
]


def main():
    apply = "--apply" in sys.argv[1:]
    data = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    hooks = data.get("hooks") or {}

    if hooks.get("PostToolUse") == POST_HOOKS:
        print("Already wired (hooks.PostToolUse present). No change.")
        return

    print("Target: %s" % SETTINGS)
    print("Will ADD hooks.PostToolUse:")
    print("  matcher: Write|Edit")
    print('  command: sh "${CLAUDE_PROJECT_DIR:-.}"/tools/hooks/posttooluse_skillsync.sh')
    print("Preserved: enabledPlugins; permissions.deny (%d rules); "
          "hooks.PreToolUse (%s); hooks.Stop (%s)."
          % (len(data.get("permissions", {}).get("deny", [])),
             "present" if hooks.get("PreToolUse") else "absent",
             "present" if hooks.get("Stop") else "absent"))
    if hooks.get("PostToolUse"):
        print("(replacing the existing hooks.PostToolUse entry)")

    if not apply:
        print("")
        print("DRY-RUN. Re-run with --apply to write (.bak first).")
        print("Takes effect on the NEXT session/restart.")
        return

    bak = SETTINGS.parent / (SETTINGS.name + ".bak.postskillsync")
    if SETTINGS.exists():
        bak.write_text(SETTINGS.read_text(encoding="utf-8"), encoding="utf-8")
    hooks["PostToolUse"] = POST_HOOKS
    data["hooks"] = hooks
    SETTINGS.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("")
    print("APPLIED. Backup: %s" % bak)
    print("RESTART the session for the hook to take effect.")


if __name__ == "__main__":
    main()
