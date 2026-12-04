"""A tool states what IT did, never what the network can do.

`run_fara_doc_coverage` ended every run by printing
"this container's proxy refuses efile.fara.gov. Nothing was fetched" -- true when it was
written in the remote container, false on a local machine, and it went on printing
underneath a run that had just fetched 1,577 filings through that exact host. A reader
trusting the footer would have concluded the source was unreachable.

Egress is a property of the LANE, not of the source, so a driver's own output must not
assert it. The rule is narrow on purpose: a print may describe what this process did
("nothing was fetched here", "plan only"), and a comment or docstring may record a dated
measurement with its lane. What it may not do is state, unconditionally and in output the
operator reads, that a host is unreachable.
"""
import ast
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCES = ROOT / "wt" / "sources"

# Phrases that assert the WORLD's reachability rather than this run's behaviour.
FORBIDDEN = re.compile(
    r"(proxy\s+refuses|is\s+unreachable|cannot\s+be\s+reached|"
    r"egress\s+is\s+blocked|host\s+is\s+blocked)",
    re.I,
)
# A print may say what this process did, so long as it does not also assert the world.
ALLOWED_HINT = re.compile(r"lane-dependent|this run|plan only|never fetches", re.I)


def _string_constants_in_calls(tree):
    """Yield (lineno, text) for every string literal passed to a print() call."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = getattr(fn, "id", None) or getattr(fn, "attr", None)
        if name != "print":
            continue
        for arg in ast.walk(node):
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                yield node.lineno, arg.value


def _driver_files():
    if not SOURCES.exists():  # pragma: no cover - repo layout guard
        pytest.skip("wt/sources not present")
    return sorted(p for p in SOURCES.rglob("*.py") if "__pycache__" not in p.parts)


def test_no_driver_output_asserts_a_host_is_unreachable():
    offenders = []
    for path in _driver_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # pragma: no cover - a broken file is another test's problem
            continue
        for lineno, text in _string_constants_in_calls(tree):
            if FORBIDDEN.search(text) and not ALLOWED_HINT.search(text):
                offenders.append("%s:%d: %s" % (path.relative_to(ROOT), lineno, text.strip()))
    assert not offenders, (
        "driver output asserts network reachability, which is a property of the lane and "
        "goes stale the moment the lane changes -- say what the tool did instead:\n  "
        + "\n  ".join(offenders))


def test_the_lint_would_have_caught_the_original_defect():
    """Known-answer probe: the exact string this rule was written for must be caught.

    Without this, a regex that silently stopped matching would leave the test passing
    over a repo full of the defect -- the vacuous-fixture failure this session also hit.
    """
    original = "proxy refuses efile.fara.gov. Nothing was fetched and no canon was written."
    assert FORBIDDEN.search(original)
    assert not ALLOWED_HINT.search(original)
    # and the replacement must pass
    fixed = ("kickoff-gated (lt-hydration-kickoff) and egress is lane-dependent.")
    assert ALLOWED_HINT.search(fixed)
