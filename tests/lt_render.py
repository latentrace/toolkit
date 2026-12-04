"""Build a document with tools/lt_doc_pdf.py in the test's own process.

`build_pdf(md, pdf, ...)` calls the renderer's main() and hands back what `subprocess.run(...,
capture_output=True, text=True)` would: the exit code, stdout and stderr, with an uncaught error as
exit 1 and its traceback on stderr. main() runs each build in a fresh namespace, so no build sees
another's globals; the saving is the interpreter, reportlab's import and the font modules, paid once
a session instead of once a build. A test of the command line itself keeps its subprocess
(test_checkers_deliverable.py::test_renderer_builds_clean_and_refuses_dirty keeps one).

A build on a box that lacks a face of the print set skips, naming the faces.
The renderer registers every face before it reads the document, so no build runs without the whole set. The
skip sits here, in the one helper every in-process build calls, so a render test cannot reach the renderer
without it; under WT_REQUIRE_RENDER the missing face is a red (tests/test_render_prereqs.py).
"""
from __future__ import annotations

import importlib.util
import io
import subprocess
import traceback
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from wt import print_fonts as pf

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / "tools" / "lt_doc_pdf.py"
_MODULE = []


def _module():
    if not _MODULE:
        spec = importlib.util.spec_from_file_location("lt_doc_pdf", RENDER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MODULE.append(mod)
    return _MODULE[0]


def build_pdf(*args) -> subprocess.CompletedProcess:
    """One build, as the command line `python3 tools/lt_doc_pdf.py <args>` would run it."""
    absent = pf.missing()
    if absent:
        pytest.skip("print fonts absent: %s" % ", ".join(absent))
    argv = [str(a) for a in args]
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = _module().main(argv)
        except Exception:
            traceback.print_exc()
            code = 1
    return subprocess.CompletedProcess([str(RENDER), *argv], code, out.getvalue(), err.getvalue())
