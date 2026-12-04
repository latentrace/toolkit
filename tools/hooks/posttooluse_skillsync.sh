#!/bin/sh
# Portable, fail-open launcher for the Latent Trace PostToolUse skill-autosync guard.
#
# Mirrors tools/hooks/pretooluse_guard.sh: picks the first available interpreter,
# execs the Python guard, and passes stdin (the hook JSON) straight through. If NO
# interpreter is found, exits 0 silently so the hook never error-spams in a lane
# that lacks a Python (terminal git-bash `py -3.13`, POSIX `python3`, or neither).
#
# Wired into .claude/settings.json via
# tools/security/apply_posttooluse_skillsync_hook.py.
S="${CLAUDE_PROJECT_DIR:-.}/tools/hooks/posttooluse_skillsync.py"
if command -v py >/dev/null 2>&1; then exec py -3.13 "$S"
elif command -v python3 >/dev/null 2>&1; then exec python3 "$S"
elif command -v python >/dev/null 2>&1; then exec python "$S"
else exit 0
fi
