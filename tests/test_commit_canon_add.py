"""commit_canon stages its ENUMERATED paths with a force-add, so a gitignored receipt
under work/ rides the canon commit instead of failing the wrapper. The scoped-add guard (no -A/./--all)
still runs on the caller's argv first; the force flag never widens the set.

no live data: a throwaway git repo under tmp_path; commit_canon loaded by path.
"""
import importlib.util
import pathlib
import subprocess

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("commit_canon_add", _ROOT / "tools" / "commit_canon.py")
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)


def test_add_argv_force_adds_the_enumerated_paths_only():
    assert cc._add_argv(["work/x/receipt_final.json", "data/nodes_v2.csv"]) == \
        ["add", "-f", "--", "work/x/receipt_final.json", "data/nodes_v2.csv"]


@pytest.mark.parametrize("broad", [".", "-A", "--all", ":/"])
def test_add_argv_refuses_a_broad_pathspec(broad):
    with pytest.raises(ValueError):
        cc._add_argv(["tools/x.py", broad])


def test_an_enumerated_gitignored_path_is_staged(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("work/\n", encoding="utf-8")
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "receipt_final.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cc, "ROOT", tmp_path)
    cc._git(cc._add_argv(["work/receipt_final.json"]))
    staged = subprocess.run(["git", "-C", str(tmp_path), "diff", "--cached", "--name-only"],
                            capture_output=True, text=True, check=True).stdout.split()
    assert staged == ["work/receipt_final.json"]
