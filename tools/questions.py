#!/usr/bin/env python3
"""Run an investigation's questions over canon and print one verdict line per question (wt/questions).

    python3 tools/questions.py run --investigation <investigation>              (keyboard: py -3.13)
    python3 tools/questions.py run --investigation <investigation> --format md  (the table a stanza carries)

Options: --canon DIR (default data/), --vocab PATH, --catalogue PATH, --questions-dir DIR. Canon is read, never
written. The exit code is 0 whatever the verdicts are; a malformed question file exits 2.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wt import questions  # noqa


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run every active question and print its verdict")
    r.add_argument("--investigation", required=True, help="the question file's stem, e.g. harbor-street")
    r.add_argument("--canon", help="directory holding the canonical CSVs (default: data/)")
    r.add_argument("--vocab", help="relationship vocabulary CSV (default: inputs/vocab/relationship_canonical.csv)")
    r.add_argument("--catalogue", help="data catalogue CSV (default: docs/sources/data_catalogue.csv)")
    r.add_argument("--questions-dir", help="directory holding the question files (default: inputs/questions/)")
    r.add_argument("--format", choices=("text", "md"), default="text")
    a = ap.parse_args(argv)
    try:
        verdicts = questions.run(a.investigation, canon_dir=a.canon, vocab=a.vocab, catalogue=a.catalogue,
                                 questions_dir=a.questions_dir)
    except ValueError as exc:
        print(f"questions: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(questions.render(verdicts, fmt=a.format))
    return 0


if __name__ == "__main__":
    sys.exit(main())
