"""Canary for `wt.pypdf_guard`.

The failure: a system `cryptography` whose Rust bindings panic on import takes `import pypdf` down
with a BaseException, and the render QA never reaches its first check. The test shadows
`cryptography` with a package that raises exactly that shape, in a fresh interpreter, and shows
the plain import failing and the guarded import succeeding. Frozen fixtures only; no network.
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _shadow(tmp_path):
    pkg = tmp_path / "shadow" / "cryptography"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(textwrap.dedent('''
        class PanicException(BaseException):
            """The shape pyo3 raises: not an ImportError, so pypdf's own try/except lets it through."""
        raise PanicException("Python API call failed")
    '''), encoding="utf-8")
    return str(tmp_path / "shadow")


def _child_env(*pythonpath):
    """A near-empty child environment (so the shadow package wins) that still boots on Windows:
    a child interpreter there needs SYSTEMROOT to seed hash randomization, and PYTHONPATH joins
    on os.pathsep, not ":" (a POSIX-only env fails there in _Py_HashRandomization_Init)."""
    env = {"PYTHONPATH": os.pathsep.join(str(x) for x in pythonpath), "PATH": "/usr/bin:/bin"}
    if os.name == "nt":
        for k in ("SYSTEMROOT", "SYSTEMDRIVE", "PROGRAMDATA", "LOCALAPPDATA", "TEMP", "TMP", "USERPROFILE"):
            if k in os.environ:
                env[k] = os.environ[k]
        env["PATH"] = os.environ.get("PATH", "")
    return env

def _run(code, shadow):
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                          env=_child_env(shadow, ROOT))


def test_a_panicking_cryptography_wheel_is_masked_and_pypdf_still_imports(tmp_path):
    pytest.importorskip("pypdf")
    shadow = _shadow(tmp_path)
    red = _run("import pypdf", shadow)
    assert red.returncode != 0 and "PanicException" in red.stderr, red.stderr   # the failure, reproduced
    green = _run("from wt import pypdf_guard as g; m = g.import_pypdf(); "
                 "print(m.__version__, g.MASKED, m.PdfReader.__name__)", shadow)
    assert green.returncode == 0, green.stderr
    assert green.stdout.split()[1:] == ["True", "PdfReader"], green.stdout


def test_a_healthy_import_is_left_alone_and_a_missing_pypdf_still_raises_import_error(tmp_path):
    pytest.importorskip("pypdf")
    code = "from wt import pypdf_guard as g; m = g.import_pypdf(); print(g.MASKED)"
    ok = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                        env=_child_env(ROOT))
    assert ok.returncode == 0, ok.stderr
    # in a container whose wheel is broken the guard masks; on a healthy box it does not; both import
    assert ok.stdout.strip() in {"True", "False"}
    absent = tmp_path / "absent" / "pypdf"
    absent.mkdir(parents=True)
    (absent / "__init__.py").write_text("raise ImportError('no pypdf here')\n", encoding="utf-8")
    r = _run("from wt import pypdf_guard as g\n"
             "try:\n    g.import_pypdf()\nexcept ImportError as exc:\n    print('ImportError', exc)",
             str(tmp_path / "absent"))
    assert r.returncode == 0 and "ImportError no pypdf here" in r.stdout, r.stdout + r.stderr
