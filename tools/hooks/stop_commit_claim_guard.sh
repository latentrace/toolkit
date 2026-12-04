#!/bin/sh
# Portable, fail-open launcher for the Latent Trace Stop commit-claim guard.
#
# Picks the first available interpreter and execs the Python hook; if NONE is
# found, exits 0 silently so the hook never error-spams in a lane that lacks a
# Python. stdin (the Stop-hook JSON) passes straight through. Stdlib-only, so the
# `python` (3.x) fallback is fine. Wired into .claude/settings.json via
# tools/security/apply_stop_hook.py.
S="${CLAUDE_PROJECT_DIR:-.}/tools/hooks/stop_commit_claim_guard.py"
if command -v py >/dev/null 2>&1; then exec py -3.13 "$S"
elif command -v python3 >/dev/null 2>&1; then exec python3 "$S"
elif command -v python >/dev/null 2>&1; then exec python "$S"
else exit 0
fi
