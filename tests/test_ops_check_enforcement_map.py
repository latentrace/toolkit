"""Tests for ops_check's enforcement-map anchor lint: the pure anchor extraction and the pure failure derivation.

Pure logic only: loading the module executes no checks, and no test here invokes
check_enforcement_map — the checks read the live repo, which tests never do. Loaded by path (root-level script), mirroring tests/test_ops_check_select.py."""
import importlib.util
import pathlib

_OC = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OC)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)


# --- enforcement_map_anchors: the anchor contract --------------------------------

def test_extracts_path_symbol_anchor():
    assert oc.enforcement_map_anchors("see `tools/hooks/pretooluse_guard.py::TRAILER_RE`") == [
        ("tools/hooks/pretooluse_guard.py", "TRAILER_RE")]


def test_extracts_rootlevel_symbol_anchor_without_slash():
    # ops_check.py::name is a valid :: anchor even though the path has no '/'
    assert oc.enforcement_map_anchors("`ops_check.py::check_uncommitted_canon`") == [
        ("ops_check.py", "check_uncommitted_canon")]


def test_extracts_bare_path_and_directory_anchor():
    text = "the map `docs/PROJECT_INSTRUCTIONS.md` and the dir `tools/hooks/`"
    assert oc.enforcement_map_anchors(text) == [
        ("docs/PROJECT_INSTRUCTIONS.md", None), ("tools/hooks/", None)]


def test_ignores_globs_slashless_and_prose_tokens():
    text = ("`data/*.csv` `.env*` `ops_check.py` `git commit -F` `py -3.13` "
            "`claude/*` `open(..., \"w\")` plain prose")
    assert oc.enforcement_map_anchors(text) == []


def test_normalizes_backslashes_and_dedupes():
    text = "`wt\\paths.py::ROOT` twice: `wt/paths.py::ROOT`"
    assert oc.enforcement_map_anchors(text) == [("wt/paths.py", "ROOT")]


# --- anchor_failures: resolution against a fake tree -----------------------------

_TREE = {
    "wt/paths.py": "ROOT = 1\nDATA = 2\n",
    "tools/hooks/": "",           # directory anchor: existence-only (empty text)
    "docs/PROJECT_INSTRUCTIONS.md": "mission\n",
}


def _read(path):
    return _TREE.get(path)


def test_all_anchors_resolve():
    anchors = [("wt/paths.py", "ROOT"), ("tools/hooks/", None),
               ("docs/PROJECT_INSTRUCTIONS.md", None)]
    assert oc.anchor_failures(anchors, _read) == []


def test_missing_path_reported():
    assert oc.anchor_failures([("gone/away.py", "X")], _read) == [
        "gone/away.py (path missing)"]


def test_missing_symbol_reported():
    assert oc.anchor_failures([("wt/paths.py", "VANISHED")], _read) == [
        "wt/paths.py::VANISHED (symbol not found)"]


def test_symbol_match_is_word_bounded():
    # a symbol that is a prefix of a real name (ROO vs ROOT) must not resolve
    assert oc.anchor_failures([("wt/paths.py", "ROO")], _read) == [
        "wt/paths.py::ROO (symbol not found)"]


def test_registry_contains_enforcement_map_and_it_is_skippable():
    names = {n for n, _ in oc.CHECKS}
    assert "enforcement_map" in names
    assert "enforcement_map" not in oc.NEVER_SKIP  # doc-currency class, WARN-only (D4)


def test_anchor_parser_sorts_bare_and_symbol_anchors_for_same_path():
    # A path anchored BOTH bare and as path::symbol is legal under the anchor
    # contract (gate.py appears bare in row 1 and with symbols in row 16); the
    # parser must sort, not raise str-vs-None.
    text = "`wt/security/gate.py` and `wt/security/gate.py::TIER_VOCAB`"
    assert oc.enforcement_map_anchors(text) == [
        ("wt/security/gate.py", None),
        ("wt/security/gate.py", "TIER_VOCAB"),
    ]
