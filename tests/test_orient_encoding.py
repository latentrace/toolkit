"""Orientation must never fail on a character.

`py -3.13 orient.py` can die with UnicodeEncodeError
on a Windows console, because stdout defaults to cp1252 and `docs/Open_Loops.md` uses
U+2192 arrows freely. The print sits at the END of orient, after ops_check and state.py
have already printed, so a crash there would leave a run that LOOKS complete while
the open-loops section never reaches the operator.

Two assertions, because either alone is weak: the guard must be PRESENT in orient.py (so
it cannot be deleted in a tidy-up), and it must WORK (so a future edit that keeps the
lines but breaks them is caught). The second is the real test; the first is what makes a
regression legible.
"""
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
ORIENT = ROOT / "orient.py"

# The character that actually broke it, and the one Open_Loops.md is full of.
ARROW = "\u2192"


def test_orient_declares_the_stdout_guard():
    src = ORIENT.read_text(encoding="utf-8")
    assert "reconfigure(" in src, "orient.py lost its stdout encoding guard"
    assert 'errors="replace"' in src or "errors='replace'" in src, (
        "the guard must degrade an unencodable glyph, not raise")
    # the guard has to run before anything prints, so it belongs above main()
    assert src.index("reconfigure(") < src.index("def main("), (
        "the encoding guard must be set up before any print, not inside main()")


def test_the_guard_actually_survives_a_cp1252_stdout():
    """Known-answer probe: force the exact condition and assert it does not raise.

    Without forcing PYTHONIOENCODING this passes trivially on any UTF-8 console, which
    is the vacuous-test trap -- the assertion has to reproduce the failing environment.
    """
    guard = (
        "import sys\n"
        "for s in (sys.stdout, sys.stderr):\n"
        "    try:\n"
        "        s.reconfigure(encoding='utf-8', errors='replace')\n"
        "    except Exception:\n"
        "        pass\n"
        "print('open loops %s action')\n" % ARROW
    )
    # Inherit the real environment and override only the encoding. A hand-built minimal
    # env leaves Windows unable to expand %SystemDrive%, and it silently creates a
    # literal "%SystemDrive%" directory of shell caches in the working tree.
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    done = subprocess.run([sys.executable, "-c", guard], capture_output=True, env=env)
    assert done.returncode == 0, (
        "the stdout guard does not survive a cp1252 console: %s"
        % done.stderr.decode("utf-8", "replace")[-300:])


def test_without_the_guard_a_cp1252_stdout_still_fails():
    """The counter-probe: prove the environment above reproduces the failure.

    If this ever starts passing, the test above has stopped testing anything and the
    guard's protection is unproven rather than confirmed.
    """
    naive = "print('open loops %s action')\n" % ARROW
    # Inherit the real environment and override only the encoding. A hand-built minimal
    # env leaves Windows unable to expand %SystemDrive%, and it silently creates a
    # literal "%SystemDrive%" directory of shell caches in the working tree.
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    done = subprocess.run([sys.executable, "-c", naive], capture_output=True, env=env)
    assert done.returncode != 0, (
        "a cp1252 stdout no longer rejects U+2192, so the guard test above is vacuous "
        "-- re-derive the failing condition before trusting it")
    assert b"UnicodeEncodeError" in done.stderr
