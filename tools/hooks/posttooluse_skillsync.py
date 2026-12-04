#!/usr/bin/env python3
"""PostToolUse skill-autosync guard (fail-open).

Fires after every Write/Edit (matcher set in .claude/settings.json). Reads the
hook JSON from stdin, and ONLY when the edited file is a repo skill
`skills/<name>/SKILL.md` does it run the existing tools/sync_skills.py to push the
change into the installed store mid-session -- closing the gap between an edit and
the next orient (when sync_skills already runs). For any other edit it exits 0
immediately, so the per-call cost on unrelated writes is one JSON parse + one
substring test.

ALWAYS exits 0: this is a convenience sync, never a gate. Any error fail-opens
(prints one ASCII line, returns 0) so a turn is never wedged. ASCII-only stdout
(Windows cp1252 lane).

Launched by tools/hooks/posttooluse_skillsync.sh.
"""
import json
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _edited_path(payload):
    ti = payload.get("tool_input") or {}
    return ti.get("file_path") or ti.get("path") or ""


def _is_skill(p):
    n = p.replace("\\", "/").lower()
    return "/skills/" in n and n.endswith("/skill.md")


def main():
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        return 0
    if not _is_skill(_edited_path(payload)):
        return 0
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import sync_skills
        sync_skills.main()
    except Exception as exc:
        print("skill-autosync: skipped (%s)" % type(exc).__name__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
