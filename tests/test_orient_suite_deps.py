"""Tests for orient.suite_deps_check / _suite_deps_report -- the remote-lane suite-deps
self-heal (Session_Handoff 2026-08-30 Addendum 4).

WHY THIS EXISTS. Cloud containers arrive without the pinned test manifest, so the frozen-fixture rule's
before-side gate cannot run at all: `python3 -m pytest` is ModuleNotFoundError, and so is
every driver that imports pandas. the maintainer's recorded decision was to fix it IN-REPO rather
than leave a the maintainer-side environment setup step (which would put a root-of-trust wiring
touch between a fresh container and a runnable suite), so orient -- the one call every
lane makes first -- installs the pinned manifest when any of it is missing.

The docs point at this mechanism as the answer for a container with no pandas and no
pytest, so these canaries pin it: deleted, reordered or broken, it goes red.

Pure core (verdict + report text) locked here; the import system and the shell are thin
injectable seams. Root script -> load by path (repo idiom)."""
import importlib.util
import pathlib
import re
import subprocess

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("orient", _ROOT / "orient.py")
orient = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(orient)

SETUP = ("tools", "remote_setup", "setup_env.sh")


def finder_missing(*absent):
    """Fake importlib.find_spec: every name imports except the ones named absent."""
    return lambda name: None if name in absent else object()


def make_runner(rc=0, calls=None, raises=None):
    def runner(cmd, cwd=None, timeout=None):
        if calls is not None:
            calls.append({"cmd": list(cmd), "cwd": cwd, "timeout": timeout})
        if raises is not None:
            raise raises
        return subprocess.CompletedProcess(cmd, rc)

    return runner


# --- verdicts ---------------------------------------------------------------

def test_all_deps_present_is_ok_and_never_shells_out():
    """The no-op path must not pay a subprocess: orient runs on every session."""
    calls = []
    assert orient.suite_deps_check(
        _ROOT, finder=finder_missing(), runner=make_runner(calls=calls), posix=True,
        drift=lambda root: ()) == ("ok", (), 0)
    assert calls == []


# --- versions, not only imports -----------------
# The cloud image ships pandas 3.0.5 and numpy 2.5.3. Both import, so an import-only check read
# "ok" and the pinned 2.3.3 and 2.2.6 never installed: five tests failed in every cloud session.

def test_a_drift_read_that_raises_reads_as_no_drift():
    def broken(root):
        raise OSError("manifest unreadable")
    calls = []
    assert orient.suite_deps_check(
        _ROOT, finder=finder_missing(), runner=make_runner(calls=calls), posix=True,
        drift=broken) == ("ok", (), 0)
    assert calls == []


def test_the_default_drift_read_names_a_pin_the_environment_does_not_hold(tmp_path):
    import importlib.metadata
    import shutil
    (tmp_path / "tools" / "remote_setup").mkdir(parents=True)
    shutil.copy(_ROOT / "tools" / "remote_setup" / "pins.py", tmp_path / "tools" / "remote_setup" / "pins.py")
    have = importlib.metadata.version("pytest")
    (tmp_path / "requirements-test.txt").write_text("pytest==%s\n" % have, encoding="utf-8")
    assert orient.pin_drift(tmp_path) == ()
    (tmp_path / "requirements-render.txt").write_text("pytest==0.0.1\n", encoding="utf-8")
    assert orient.pin_drift(tmp_path) == ("pytest",)


def test_a_repinned_report_names_the_drifted_packages():
    line = orient._suite_deps_report("repinned", ("pandas", "numpy"), 0)
    assert "off their pins" in line and "pandas" in line and "numpy" in line


# --- never blocks orientation ------------------------------------------------

def test_win32_is_skipped_without_touching_the_import_system():
    """The keyboard baseline manages its own environment."""
    def explode(_name):
        raise AssertionError("find_spec must not run on win32")

    assert orient.suite_deps_check(_ROOT, finder=explode, runner=make_runner(),
                                   posix=False) == ("skipped", (), 0)


def test_broken_import_system_is_skipped_not_raised():
    def boom(_name):
        raise RuntimeError("import system unavailable")

    assert orient.suite_deps_check(_ROOT, finder=boom, runner=make_runner(),
                                   posix=True) == ("skipped", (), 0)


# --- report text -------------------------------------------------------------

@pytest.mark.parametrize("status", ["ok", "skipped"])
def test_silent_verdicts_print_nothing(status):
    assert orient._suite_deps_report(status, (), 0) is None


def test_installed_report_names_what_was_missing():
    line = orient._suite_deps_report("installed", ("pytest", "pandas"), 0)
    assert "pytest" in line and "pandas" in line


def test_failed_report_warns_and_names_the_fix():
    """A container that cannot run the suite must not look like a green one."""
    line = orient._suite_deps_report("failed", ("pytest",), 3)
    assert line.strip().startswith("WARN")
    assert "sh tools/remote_setup/setup_env.sh" in line
    assert "rc=3" in line


# --- drift ------------------------------------------------------------------

def test_checked_deps_match_the_pinned_manifest():
    """A fifth pin added to requirements-test.txt that orient never checks would go
    unchecked: the container would come up missing it and the self-heal would
    report 'ok'. Keep SUITE_DEPS and the manifest in lockstep."""
    text = (_ROOT / "requirements-test.txt").read_text(encoding="utf-8")
    pinned = {m.group(1).lower() for m in
              re.finditer(r"(?m)^([A-Za-z0-9_.-]+)==", text)}
    assert pinned == {d.lower() for d in orient.SUITE_DEPS}
