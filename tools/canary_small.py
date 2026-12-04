#!/usr/bin/env python3
"""Print the small canary's three verdict lines; exit 1 on any RED.

    py -3.13 tools/canary_small.py            (container: python3)

A session reads these three lines, never the fixture rows. See wt/canary.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wt import canary  # noqa


def main() -> int:
    red = 0
    for line, ok in canary.all_verdicts():
        print(line)
        red += 0 if ok else 1
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
