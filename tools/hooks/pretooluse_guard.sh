#!/bin/sh
# Portable, fail-open launcher for the Latent Trace PreToolUse guard.
#
# Picks the first available interpreter and execs the Python guard; if NONE is
# found, exits 0 silently so the hook never error-spams in a lane that lacks a
# Python. Works on the Windows terminal lane (git-bash: `py -3.13`) and any POSIX
# lane (`python3`). stdin (the hook JSON) is passed straight through to the guard.
# The guard is stdlib-only, so the `python` (3.x) fallback is fine too.
#
# Wired into .claude/settings.json via tools/security/apply_pretooluse_hook.py.
S="${CLAUDE_PROJECT_DIR:-.}/tools/hooks/pretooluse_guard.py"
if command -v py >/dev/null 2>&1; then exec py -3.13 "$S"
elif command -v python3 >/dev/null 2>&1; then exec python3 "$S"
elif command -v python >/dev/null 2>&1; then exec python "$S"
else exit 0
fi
