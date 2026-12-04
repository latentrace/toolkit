#!/usr/bin/env python3
"""gate.py - the machine-readable structural gate verdict.

Peer to state.py, but where state.py REPORTS (prints, never exits non-zero, and crashes on a
mid-migration column), this EXITS with a code and prints `GATE: GREEN|RED`. Tier-A and the
canon-commit boundary key on this exit code, never on prose.

    py -3.13 gate.py            # verdict over data/ ; exit 0 GREEN, non-zero RED
    py -3.13 gate.py --dir DIR  # verdict over a staged throwaway dir (stage-then-gate)

Logic lives in wt.security.gate (importable + unit-tested in tests/test_adr018_invariant.py).
"""
from wt.security.gate import main

if __name__ == "__main__":
    main()
