#!/usr/bin/env python3
"""prompt_hash -- the versioned-prompt stamp.

the near-miss pre-annotation clause 2 made ONE prompt a versioned, sha256-stamped artifact (the
doctrine-v2 annotator prompt: repo home, hash stamped into every output row, a
missing doctrine refuses the run). This module is that pattern generalized to any
prompt artifact that rides a run -- a tools/workflows/ shape, a paste-prompt
brief, a judge/doctrine file -- so a cycle_log row can carry WHICH prompt ran
beside model_id/tier: when a class regresses, the log answers model-vs-prompt-vs-
inputs instead of guessing.

Cell format: the first 12 hex chars of sha256 over the file's RAW BYTES (bytes,
not decoded text -- an encoding or CRLF change IS a prompt change). Full digests
live wherever the artifact's home records them (the near-miss pre-annotation style); the log cell
stays short. cycle_report._prompt_sha_ok mirrors prompt_sha_ok textually (one
format, two homes kept identical -- the divergent-copy lesson).

CLI: python3 tools/loops/prompt_hash.py <path> [...]
     prints '<sha12> <sha256> <path>' per file; a missing file fails the run
     (exit 2) -- a brief must never cite a hash nobody computed.
Pure stdlib; reads only the named files; writes nothing.
"""
import hashlib
import sys

SHA12_LEN = 12
_HEX = set("0123456789abcdef")


def sha256_file(path):
    """Full sha256 hex over the file's raw bytes. Fail-closed: a missing or
    unreadable file raises OSError (never a silent placeholder hash)."""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def sha256_text(text):
    """Full sha256 hex over text encoded UTF-8 (prompts held in memory)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def prompt_sha(path):
    """The cycle_log cell: first SHA12_LEN hex of sha256_file. Pure I/O-in."""
    return sha256_file(path)[:SHA12_LEN]


def prompt_sha_ok(val):
    """Blank (no versioned prompt rode the run) OR exactly SHA12_LEN lowercase
    hex. Strips like every cycle_report cell validator. Pure."""
    v = (val or "").strip()
    return v == "" or (len(v) == SHA12_LEN and all(c in _HEX for c in v))


def main(argv):
    if not argv:
        print("usage: prompt_hash.py <path> [...]", file=sys.stderr)
        return 2
    try:
        for p in argv:
            full = sha256_file(p)
            print(f"{full[:SHA12_LEN]} {full} {p}")
    except OSError as e:
        print(f"prompt_hash: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
