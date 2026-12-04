"""Hardening pins for tools/lt_vault.py. Two routes:

1. names-online puts the names it is given on the bws command line, so a name has to be an
   environment-variable name.
2. Import surface. An untracked or modified .pyc, .pyd or .so can be imported as well as a .py, and an
   extension module shadows a .py of the same name, so import_surface_clean reads those suffixes too.

Fixtures only: the git rules run on a throwaway repo under tmp_path; nothing calls bws."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import lt_vault  # noqa

CURLY = chr(0x2019)      # a typographic quote; kept as an escape so this file stays ASCII


# --- 1. names-online ------------------------------------------------------------------------

@pytest.mark.parametrize("names", [["OK_NAME", "x'; calc"], ["OK_NAME", "a b"], ["1BAD"], ["OK" + CURLY + "NAME"]])
def test_names_online_refuses_a_name_that_is_not_an_environment_variable_name(monkeypatch, names):
    monkeypatch.setattr(lt_vault, "read_token", lambda: "t")

    def boom(*a, **k):
        raise AssertionError("bws must not be started for an invalid name")

    monkeypatch.setattr(lt_vault.subprocess, "run", boom)
    assert lt_vault.names_via_bws(names, bws="bws") is None


def test_names_online_still_builds_its_command_for_valid_names(monkeypatch):
    seen = {}
    monkeypatch.setattr(lt_vault, "read_token", lambda: "t")

    class P:
        returncode = 0
        stdout = '{"present": {"FEC_API_KEY": true}}\n'

    def run(cmd, **kw):
        seen["cmd"] = cmd
        return P()

    monkeypatch.setattr(lt_vault.subprocess, "run", run)
    assert lt_vault.names_via_bws(["FEC_API_KEY"], bws="bws") == {"FEC_API_KEY": True}
    assert "FEC_API_KEY" in seen["cmd"][-1] and "names-present" in seen["cmd"][-1]


# --- 2. every importable suffix --------------------------------------------------------------


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def _repo_template(tmp_path_factory):
    """The throwaway repo, built and committed once. Each test works in its own copy."""
    r = tmp_path_factory.mktemp("hardening_repo") / "r"
    (r / "wt" / "sources" / "fec").mkdir(parents=True)
    (r / "tools").mkdir()
    (r / "work" / "job").mkdir(parents=True)
    for p in ("wt/__init__.py", "wt/sources/__init__.py", "wt/sources/fec/__init__.py",
              "wt/sources/fec/run_fec.py", "tools/x.py", "work/job/leg.py", "ops_check.py"):
        (r / p).write_text("print('hi')\n", encoding="utf-8")
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    (r / ".gitignore").write_text("work/\n__pycache__/\n", encoding="utf-8")
    (r / "README.md").write_text("r\n", encoding="utf-8")
    _git(r, "add", "-f", ".")
    _git(r, "commit", "-q", "-m", "init")
    return r


@pytest.fixture
def repo(tmp_path, _repo_template):
    return Path(shutil.copytree(_repo_template, tmp_path / "r"))


@pytest.mark.parametrize("name", ["wt/graph.pyd", "wt/sources/fec/run_fec.so", "wt/sources/fec/run_fec.pyc",
                                  "tools/shadow.cpython-310-x86_64-linux-gnu.so", "wt/shadow.cp310-win_amd64.pyd",
                                  "wt/site.pth"])
def test_an_untracked_importable_file_of_any_suffix_refuses(repo, name):
    (repo / name).write_bytes(b"\x00not python\x00")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert not ok and Path(name).name in why and "untracked" in why


@pytest.mark.parametrize("name", ["work/job/helper.pyd", "work/job/helper.so", "work/job/helper.pyc"])
def test_an_ignored_importable_file_beside_a_work_script_refuses(repo, name):
    (repo / name).write_bytes(b"\x00not python\x00")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "work/job/leg.py"], repo)
    assert not ok and Path(name).name in why


def test_a_modified_tracked_extension_module_refuses(repo):
    (repo / "wt" / "ext.so").write_bytes(b"one")
    _git(repo, "add", "wt/ext.so")
    _git(repo, "commit", "-q", "-m", "ext")
    (repo / "wt" / "ext.so").write_bytes(b"two")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert not ok and "ext.so" in why and "modified or staged" in why


def test_python_own_bytecode_cache_does_not_block(repo):
    cache = repo / "tools" / "__pycache__"
    cache.mkdir()
    (cache / "x.cpython-310.pyc").write_bytes(b"\x00bytecode\x00")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert ok, why


@pytest.mark.parametrize("name", ["README.md", "notes.txt", "data.csv", "image.png"])
def test_an_untracked_non_code_file_does_not_block(repo, name):
    (repo / name).write_text("x\n", encoding="utf-8")
    ok, why = lt_vault.allowed_command(["py", "-3.13", "tools/x.py"], repo)
    assert ok, why


def test_the_code_suffixes_cover_the_loader_and_the_pth_hook():
    import importlib.machinery as im
    for s in im.all_suffixes():
        assert lt_vault._is_code("wt/m" + s), s
    for s in (".pth", ".pyd", ".so", ".pyc", ".py"):
        assert lt_vault._is_code("wt/m" + s), s
    assert not lt_vault._is_code("tools/__pycache__/x.cpython-310.pyc")
    assert not lt_vault._is_code("docs/readme.md")
