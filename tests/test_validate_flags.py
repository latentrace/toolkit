"""The print-only `--validate` flags say so and exit 2.

`run_fara --validate` and `run_usa --validate` print the endpoints to check by hand and make no
request. A pasted `--validate` can be mistaken for a live probe. The flags open
on a line saying no request was made and exit 2, so a brief, a paste prompt or a chained command reads them as not
run. No network: each flag only imports its client's constants.
"""
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("module", ["wt.sources.fara.run_fara", "wt.sources.usa.run_usa"])
def test_a_print_only_validate_says_no_request_was_made_and_exits_2(module):
    r = subprocess.run([sys.executable, "-m", module, "--validate"], cwd=str(ROOT), capture_output=True,
                       text=True, timeout=120)
    assert r.returncode == 2, (r.returncode, r.stdout[-400:], r.stderr[-400:])
    first = r.stdout.strip().splitlines()[0]
    assert first.startswith("NO REQUEST MADE"), first
