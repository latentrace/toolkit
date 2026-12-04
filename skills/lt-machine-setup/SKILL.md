---
disable-model-invocation: true
name: lt-machine-setup
description: "Use when setting up, checking or repairing a machine for Latent Trace work: onboarding an investigator, a new laptop, 'is my setup ready', moving keys into the vault, or running a keyed driver. Start with `py -3.13 tools/lt.py doctor --json` and follow its next actions; run keyed drivers only through `tools/lt.py run`. Triggered by: 'set up my machine', 'onboard', 'doctor', 'setup check', 'vault', 'bws', 'run a keyed driver', 'rebuild check'. Not for hydration runs themselves (lt-hydration-kickoff) or source choice (lt-research-triage)."
---

# Latent Trace machine setup: start with doctor

`tools/lt.py` is the setup surface. The tool knows the gates; this skill only teaches the path.

## The loop

1. `py -3.13 tools/lt.py doctor --json`. Exit 0 means nothing failed. Read `next_actions`: each has an `id`, an `owner` and the exact command.
2. Do the `agent` items. Hand the `human` items to the person one at a time, quoting the command. Account sign-ups, 2FA, pasting values into Bitwarden, `token set`, installs and `.claude/settings.json` are always theirs.
3. Run doctor again. Stop when the person's goal is met, not when every warn is gone.

Run it as written, never with `py -3.13 -I`: the Store Python loses its user site-packages and `setup.pins` then lies.

## Keyed drivers

- `py -3.13 tools/lt.py run -- py -3.13 -m wt.<module> [args]`, or a committed `tools/` or `work/` script. The vault's keys reach that one process.
- Only committed code runs. Commit the script first. `run --check -- <command>` says ALLOW or REFUSE and runs nothing.
- Exit 3 means refused (read the reason). Exit 4 means bws or the token is missing (a human item). Any other code is the command's own.
- Never call `bws` yourself, never read `~/.lt`, never print a value.

## The Data gate

`py -3.13 tools/lt.py doctor` prints the canon fingerprint. The same fingerprint on two machines means the same canon.

## What this misses

Doctor checks what one machine can show about itself. It cannot see:
- branch protection, which needs GitHub Team
- provider dashboards and grant terms
- whether a key in the vault is still current

A green doctor on one
machine says nothing about the other: compare the `data.canon_fingerprint` lines.
