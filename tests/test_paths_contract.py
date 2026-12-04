"""wt/paths.py's contract, one test per case. Standard library and pytest only, so it runs on a fresh clone.

Each test builds a throwaway tree around a copy of the real wt/paths.py and imports that copy in a new interpreter
with -P, so the checkout running the test never shadows it. The probe prints the file it imported and the test
compares it, since a green run on the wrong module proves nothing."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from wt import paths

SOURCE = Path(paths.__file__).resolve()
NAMES = ("ROOT", "DATA", "INPUTS", "WORK", "ARCHIVE", "NODES", "EDGES", "EDGES_LEAF", "DOCUMENTS", "DEALS")
CANON = {"NODES": "nodes_v2.csv", "EDGES": "edges_v2.csv", "EDGES_LEAF": "edges_v2_leaf.csv",
         "DOCUMENTS": "documents_v2.csv", "DEALS": "deals_v2.csv"}
PROBE = ("import json; from wt import paths; "
         "print(json.dumps(dict({n: str(getattr(paths, n)) for n in %r}, file=paths.__file__, case=paths.CASE)))"
         % (NAMES,))


def _tree(root, demo=True):
    """A checkout's or an install's bones at root: the package, and the demo graph unless told otherwise."""
    (root / "wt").mkdir(parents=True)
    (root / "wt" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copyfile(SOURCE, root / "wt" / "paths.py")
    if demo:
        (root / "demo" / "data").mkdir(parents=True)
        for name in CANON.values():
            (root / "demo" / "data" / name).write_text("id\n", encoding="utf-8")
    return root.resolve()


def _probe(root, **env):
    """wt.paths as a new interpreter resolves it from root. -B keeps the interpreter's own bytecode cache out of
    the tree, so a snapshot of the tree reads what the module writes."""
    clean = {k: v for k, v in os.environ.items() if k not in ("LT_HOME", "PYTHONPATH")}
    clean.update(env, PYTHONPATH=str(root))
    proc = subprocess.run([sys.executable, "-B", "-P", "-c", PROBE], env=clean, cwd=str(root.parent),
                          capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert Path(out["file"]).resolve() == root / "wt" / "paths.py"
    return out


def _snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
            for p in sorted(root.rglob("*"))}


def _assert_canon_under(out, data):
    assert out["DATA"] == str(data)
    for name, filename in CANON.items():
        assert out[name] == str(data / filename), name


def test_case_1_a_clone_holding_data_reads_it_and_ignores_lt_home(tmp_path):
    root = _tree(tmp_path / "clone")
    (root / "data").mkdir()
    elsewhere = tmp_path / "elsewhere"
    out = _probe(root, LT_HOME=str(elsewhere))
    assert out["case"] == "checkout"
    assert out["ROOT"] == str(root)
    _assert_canon_under(out, root / "data")
    assert out["WORK"] == str(root / "work") and (root / "work").is_dir()
    assert out["INPUTS"] == str(root / "inputs") and out["ARCHIVE"] == str(root / "archive")
    assert not elsewhere.exists()


def test_case_2_a_fresh_clone_reads_the_demo_until_data_arrives(tmp_path):
    root = _tree(tmp_path / "clone")
    out = _probe(root)
    assert out["case"] == "demo"
    assert out["ROOT"] == str(root)
    _assert_canon_under(out, root / "demo" / "data")
    assert out["WORK"] == str(root / "work") and (root / "work").is_dir()
    (root / "data").mkdir()
    out = _probe(root)
    assert out["case"] == "checkout"
    _assert_canon_under(out, root / "data")


def test_case_3_an_install_writes_nothing_beside_itself(tmp_path):
    site = _tree(tmp_path / "env" / "Lib" / "site-packages")
    home = tmp_path / "home"
    before = _snapshot(site)
    out = _probe(site, LT_HOME=str(home))
    assert out["case"] == "installed"
    assert out["ROOT"] == str(site)
    _assert_canon_under(out, site / "demo" / "data")
    assert out["WORK"] == str(home / "work") and (home / "work").is_dir()
    assert out["ARCHIVE"] == str(home / "archive")
    assert _snapshot(site) == before
    (home / "data").mkdir()
    out = _probe(site, LT_HOME=str(home))
    assert out["case"] == "installed"
    _assert_canon_under(out, home / "data")
    assert _snapshot(site) == before


def test_case_3_lt_home_defaults_to_a_folder_in_the_users_home(tmp_path):
    site = _tree(tmp_path / "env" / "Lib" / "site-packages")
    user = tmp_path / "user"
    user.mkdir()
    out = _probe(site, HOME=str(user), USERPROFILE=str(user))
    assert out["WORK"] == str(user.resolve() / ".latentrace" / "work")


@pytest.mark.parametrize("name", ["site-packages", "dist-packages", "Site-Packages"])
def test_an_environments_package_directory_is_what_marks_an_install(tmp_path, name):
    assert paths.layout(tmp_path / name, {"LT_HOME": str(tmp_path / "home")}).case == "installed"


def test_a_tree_with_no_graph_at_all_still_names_data(tmp_path):
    """No demo to fall back on, so the error a reader meets names data/, as it always has."""
    root = _tree(tmp_path / "bare", demo=False)
    out = _probe(root)
    assert out["case"] == "checkout"
    _assert_canon_under(out, root / "data")


def test_importing_the_module_writes_nothing_until_work_is_read(tmp_path):
    """An import alone creates no folder. Reading WORK creates it, once."""
    site = _tree(tmp_path / "env" / "Lib" / "site-packages")
    home = tmp_path / "home"
    clean = {k: v for k, v in os.environ.items() if k not in ("LT_HOME", "PYTHONPATH")}
    clean.update(LT_HOME=str(home), PYTHONPATH=str(site))
    probe = "from wt import paths; print(paths.CASE, paths.DATA, paths.ROOT)"
    proc = subprocess.run([sys.executable, "-B", "-P", "-c", probe], env=clean, cwd=str(site.parent),
                          capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    assert not home.exists()
    out = _probe(site, LT_HOME=str(home))
    assert (home / "work").is_dir() and out["WORK"] == str(home / "work")
