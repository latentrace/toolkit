#!/usr/bin/env python3
"""pins -- are the installed packages the versions a requirements manifest pins?

    python3 tools/remote_setup/pins.py requirements-test.txt [requirements-render.txt ...]

Exit 0 when every `name==version` line of every manifest is installed at that version, 1 when any
is missing or at another version (one line each on stdout), 2 when a manifest cannot be read.

An import check is not a pin check: a cloud image can ship a newer pandas or numpy than
the manifest pins, both import, and a test can then fail on a dtype the newer version changed.
A cloud green and a keyboard green have to be the same suite, so setup_env.sh asks this script
and installs the manifest when it exits non-zero.

Only exact pins are read, the only form the house manifests use. A line with an environment
marker or another specifier is left to pip and never reported, because judging it needs the
`packaging` library and this script stays stdlib-only. An installed local label (2.3.3+cpu)
satisfies a pin without one, as pip's `==` does (PEP 440). Stdlib only; no network.
"""
import importlib.metadata
import re
import sys
from pathlib import Path

_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*==\s*([^\s;]+)\s*$")


def pins(text):
    """[(name, version)] for each exact pin in a manifest's text, in file order."""
    out = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-") or ";" in line:
            continue
        m = _PIN.match(line)
        if m:
            out.append((m.group(1), m.group(2)))
    return out


def _satisfies(installed, pinned):
    if "+" in pinned:
        return installed == pinned
    return installed.split("+", 1)[0] == pinned


def drift(pinned, version_of=importlib.metadata.version):
    """One line per pin the environment does not hold; empty when every pin holds."""
    lines = []
    for name, want in pinned:
        try:
            have = version_of(name)
        except importlib.metadata.PackageNotFoundError:
            lines.append("%s not installed, pinned %s" % (name, want))
            continue
        if not _satisfies(have, want):
            lines.append("%s %s installed, pinned %s" % (name, have, want))
    return lines


def main(argv=None, version_of=importlib.metadata.version, out=sys.stdout):
    manifests = sys.argv[1:] if argv is None else argv
    if not manifests:
        print("usage: pins.py <requirements file> [...]", file=out)
        return 2
    found = []
    for path in manifests:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            print("remote_setup: cannot read %s (%s)" % (path, type(exc).__name__), file=out)
            return 2
        found += ["remote_setup: %s (%s)" % (line, Path(path).name)
                  for line in drift(pins(text), version_of)]
    for line in found:
        print(line, file=out)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
