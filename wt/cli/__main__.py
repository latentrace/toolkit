"""Entry point: py -3.13 -m wt.cli <verb> [args...]  (see wt/cli/__init__.py)."""
from wt.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
