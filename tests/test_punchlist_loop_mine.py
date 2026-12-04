"""Tests for the loop_mine wire-in to the punch-list.

A >=2x loop_mine recurrence renders as a yellow flag in the Red/Yellow flags
section, with its standing-fix mapping in the text and a `loop_mine | <surface>:<key>
(xN)` source pointer. The ingest reads loop_mine's findings.json sidecar.

This test builds a SEPARATE inline `sources` dict (NOT the shared
tests/fixtures/punchlist/ golden dir) reading the committed frozen fixture
tests/fixtures/loop_mine/findings.json, so the existing punchlist byte-goldens
(tests/fixtures/punchlist/expected.md + expected.json) stay untouched -- the shared
golden dir has no loop_mine sidecar, so parse_loop_mine("") degrades to empty there.
(That byte-identity is asserted by the existing test_punchlist.py golden tests; a
guard for the degrade-to-empty path is included below.)

tools/ is not a package -> load by path (the established repo idiom).
"""
import importlib.util
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_TOOL = _ROOT / "tools" / "punchlist.py"
_LMFIX = _ROOT / "tests" / "fixtures" / "loop_mine" / "findings.json"

_spec = importlib.util.spec_from_file_location("punchlist", _TOOL)
pl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pl)

_FLAGS = "Red/Yellow flags"


def _flags(sources):
    pljson = pl.build_punchlist(sources)
    for sec in pljson["sections"]:
        if sec["title"] == _FLAGS:
            return sec["items"]
    raise AssertionError("flags section missing")


def test_loop_mine_recurrence_is_a_yellow_flag():
    sources = {"loop_mine": _LMFIX.read_text(encoding="utf-8")}
    items = _flags(sources)
    cs = next(i for i in items if "commit-scope" in i["text"])
    assert cs["tag"] == "Y"
    assert "(x7)" in cs["text"]
    # the standing fix maps into the line
    assert "pre-flight #5" in cs["text"]
    # the mandatory source pointer is the file + which finding it came from
    assert cs["source"] == "loop_mine | deltas-lesson:commit-scope (x7)"


def test_off_map_finding_renders_without_a_fix():
    sources = {"loop_mine": _LMFIX.read_text(encoding="utf-8")}
    items = _flags(sources)
    stall = next(i for i in items if "api-timeout" in i["text"])
    assert stall["tag"] == "Y"
    assert "(x3)" in stall["text"]
    assert "NO standing fix" in stall["text"]
    assert stall["source"] == "loop_mine | cycle-stall:api-timeout (x3)"


def test_both_findings_present_and_only_in_flags():
    sources = {"loop_mine": _LMFIX.read_text(encoding="utf-8")}
    pljson = pl.build_punchlist(sources)
    for sec in pljson["sections"]:
        texts = " || ".join(i["text"] for i in sec["items"])
        if sec["title"] == _FLAGS:
            assert "commit-scope" in texts and "api-timeout" in texts
        else:
            # loop_mine items never leak into the other three sections
            assert "commit-scope" not in texts and "api-timeout" not in texts


def test_every_loop_mine_item_carries_tag_and_source():
    sources = {"loop_mine": _LMFIX.read_text(encoding="utf-8")}
    for it in _flags(sources):
        assert it["tag"] in {"R", "Y", "G"}
        assert it["text"]
        assert it["source"].startswith("loop_mine | ")


def test_empty_or_absent_sidecar_degrades_to_no_items():
    # missing source key, empty string, and malformed JSON all -> no items (no crash),
    # so the shared golden dir (no sidecar) keeps expected.md/expected.json byte-stable.
    assert _flags({}) == []
    assert _flags({"loop_mine": ""}) == []
    assert _flags({"loop_mine": "   "}) == []
    assert _flags({"loop_mine": "{not json"}) == []


def test_loop_mine_is_a_registered_source():
    assert "loop_mine" in pl.SOURCE_FILES
    assert pl.SOURCE_FILES["loop_mine"] == "work/loop_mine/findings.json"
