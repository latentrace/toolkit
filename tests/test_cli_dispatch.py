"""wt.cli dispatcher routing - no subprocess, no live canon.

Routing is verified through an injected fake runner that records the argv tail
instead of subprocessing it, so these never touch data/ or spawn a child. Also
runnable standalone (`py -3.13 tests/test_cli_dispatch.py`) where pytest is absent
- the sys.path bootstrap below makes that invocation resolve `wt` from repo root.
"""
from __future__ import annotations

import contextlib
import io
import os
import sys

# Bootstrap: running this file as a script puts tests/ on sys.path, not repo root,
# so `from wt.cli` would fail. pytest handles this via pytest.ini (pythonpath=.);
# this keeps the documented standalone invocation working too.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wt.cli import GRAPHDB, ROOT, VERBS, _source_list, build_help, dispatch  # noqa


class _Rec:
    """A fake runner: records the tail it was handed, returns a fixed code."""
    def __init__(self, code=0):
        self.calls = []
        self.code = code

    def __call__(self, tail):
        self.calls.append(list(tail))
        return self.code


def test_flat_verb_forwards_spec_and_args():
    r = _Rec()
    assert dispatch(["dossier", "--anchor", "P90001", "--out", "work/d"], r) == 0
    assert r.calls == [["-m", "wt.dossier", "--anchor", "P90001", "--out", "work/d"]]


def test_root_script_verb_forwards_bare():
    r = _Rec(code=1)  # gate RED-style code must pass straight through
    assert dispatch(["gate"], r) == 1
    assert r.calls == [["gate.py"]]


def test_exit_code_is_passed_through_unchanged():
    r = _Rec(code=4)
    assert dispatch(["ftm", "--anchor", "P90001"], r) == 4


def test_graphdb_unknown_sub_is_usage_error_not_run():
    r = _Rec()
    assert dispatch(["graphdb", "bogus"], r) == 2
    assert r.calls == []


def test_help_and_empty_do_not_run():
    r = _Rec()
    assert dispatch([], r) == 0
    assert dispatch(["--help"], r) == 0
    assert r.calls == []


def test_unknown_verb_is_usage_error_not_run():
    r = _Rec()
    assert dispatch(["frobnicate"], r) == 2
    assert r.calls == []


def test_source_list_introspects_without_running():
    r = _Rec()
    assert dispatch(["source", "list"], r) == 0
    assert r.calls == []  # in-process, never subprocessed


def test_source_run_is_deferred_not_guessed():
    r = _Rec()
    assert dispatch(["source", "fec", "run"], r) == 2
    assert r.calls == []  # must NOT silently invoke a driver


def test_no_write_verb_is_wired():
    # the inclusion predicate: nothing that writes canon / merges / commits is here
    forbidden = ("apply", "merge", "commit", "mint", "adjudicat", "load")
    specs = [" ".join(v.spec) for v in VERBS.values()]
    specs += [" ".join(s) for s, _ in GRAPHDB.values()]
    for s in specs:
        assert not any(f in s for f in forbidden), s


def test_help_lists_every_verb_and_the_exit_legend():
    h = build_help()
    for name in VERBS:
        assert name in h
    assert "graphdb" in h and "source list" in h
    for code in ("0", "2", "3", "4", "5"):
        assert code in h


def test_help_does_not_oversell_a_uniform_contract():
    # the exit codes are documented + passed through, not normalized; the help
    # text must not claim otherwise (the framing fix from the critical review).
    h = build_help().lower()
    assert "standardized" not in h
    assert "uniform" not in h
    assert "passes its own" in h


def test_every_verb_spec_resolves_on_disk():
    # guard against a renamed/moved target silently routing to a dead path.
    # Filesystem-only (no import, no canon read -> no live data).
    def resolves(tail):
        if tail[0] == "-m":
            parts = tail[1].split(".")
            return (ROOT.joinpath(*parts).with_suffix(".py").exists()
                    or ROOT.joinpath(*parts, "__init__.py").exists()
                    or ROOT.joinpath(*parts, "__main__.py").exists())
        return (ROOT / tail[0]).exists()

    tails = [v.spec for v in VERBS.values()]
    for tail in tails:
        assert resolves(tail), tail


def test_source_list_omits_the_false_safety_tag():
    # `source list` must NOT classify drivers read-vs-write by filename (a default
    # canon-writer was being mislabeled [stage]); it must still list them and warn.
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = _source_list()
    out = buf.getvalue()
    assert rc == 0
    assert "[stage" not in out and "[write" not in out
    assert "run_fec_aggregate" in out          # the default canon-writer still listed
    assert "canonical" in out.lower()           # with the write caveat present


def _run_standalone():
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    passed = 0
    for fn in fns:
        fn()
        print(f"ok  {fn.__name__}")
        passed += 1
    print(f"\n{passed}/{len(fns)} passed")


if __name__ == "__main__":
    _run_standalone()
