"""Suite-wide fixtures. Three jobs.

1. Import pypdf through `wt.pypdf_guard` before collection, so that a container whose system
   `cryptography` wheel panics on import runs the render and QA
   canaries instead of erroring in `pytest.importorskip("pypdf")`, which catches ImportError only. A
   box without pypdf is left alone: those tests skip as before.
2. Point the gate-firing counter (tools/gate_firings.py, job B11) at a scratch folder for the whole
   run. The render QA and ops_check record into work/gate_firings/ whenever they run; without this a
   test that runs either would write into the real work/ and add rows nobody fired.
3. Take the keyed clients' settings out of the process environment for the run. A machine that carries the
   three grant hosts, TYPESAFE_API_URL or a provider key as environment variables would have the clients read
   them, so a test that builds a client with a made-up key could be refused by the key-host rule. The suite
   runs as a machine without them; a test that needs a setting sets it with monkeypatch.
4. Stop git's repository search at the run's temp root (register S34).
   A home folder can hold a git repository above the temp folder, and git started in a test folder whose
   own repository is gone would find that one and commit a fixture's files into it. GIT_CEILING_DIRECTORIES at the temp root, and at the system temp folder, keeps every
   test's git inside the test's own folder; a repository a test makes under tmp_path is still found.
"""
import os

import pytest

try:
    from wt.pypdf_guard import import_pypdf
    import_pypdf()
except ImportError:
    pass


def _git_ceilings(basetemp, previous=""):
    """The value GIT_CEILING_DIRECTORIES takes for the run: the folder above the run's temp root and the system
    temp folder, ahead of any value already set."""
    import tempfile
    from pathlib import Path
    roots = [str(Path(basetemp).resolve().parent), str(Path(tempfile.gettempdir()).resolve())]
    kept = [p for p in (previous or "").split(os.pathsep) if p]
    return os.pathsep.join(dict.fromkeys(roots + kept))


@pytest.fixture(scope="session", autouse=True)
def _git_ceiling_at_the_temp_root(tmp_path_factory):
    previous = os.environ.get("GIT_CEILING_DIRECTORIES")
    os.environ["GIT_CEILING_DIRECTORIES"] = _git_ceilings(tmp_path_factory.getbasetemp(), previous)
    yield
    if previous is None:
        os.environ.pop("GIT_CEILING_DIRECTORIES", None)
    else:
        os.environ["GIT_CEILING_DIRECTORIES"] = previous


@pytest.fixture(scope="session", autouse=True)
def _gate_firings_scratch_root(tmp_path_factory):
    previous = os.environ.get("WT_GATE_FIRINGS_ROOT")
    os.environ["WT_GATE_FIRINGS_ROOT"] = str(tmp_path_factory.mktemp("gate_firings_root"))
    yield
    if previous is None:
        os.environ.pop("WT_GATE_FIRINGS_ROOT", None)
    else:
        os.environ["WT_GATE_FIRINGS_ROOT"] = previous


KEYED_ENV_NAMES = ("TYPESAFE_API_URL", "ALEPH_HOST", "OPENSANCTIONS_BASE_URL", "OPENCORPORATES_BASE_URL",
                   "TYPESAFE_API_KEY", "ALEPH_API_KEY", "OPENSANCTIONS_API_KEY", "OPENCORPORATES_API_KEY")


@pytest.fixture(scope="session", autouse=True)
def _no_keyed_settings():
    saved = {name: os.environ.pop(name) for name in KEYED_ENV_NAMES if name in os.environ}
    yield
    os.environ.update(saved)
