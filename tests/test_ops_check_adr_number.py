"""The ADR numbering check reads the "Next ADR number" pointer from the ADR file itself.

COWORK_INSTRUCTIONS.md, which used to carry the pointer, was retired; the line
now sits near the top of docs/adr/Architecture_Decisions.md as `**Next ADR number:** N`. A missing
pointer is a WARN that names the ADR file. Every file here is a tmp_path tree (no live docs)."""
import importlib.util
import pathlib

_OC = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check_adr_number", _OC)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)


def _tree(root, adr_text, instructions=None):
    (root / "docs" / "adr").mkdir(parents=True)
    (root / "docs" / "adr" / "Architecture_Decisions.md").write_text(adr_text, encoding="utf-8")
    if instructions is not None:
        (root / "COWORK_INSTRUCTIONS.md").write_text(instructions, encoding="utf-8")


def _run(monkeypatch, root, capsys):
    monkeypatch.setattr(oc, "ROOT", root)
    monkeypatch.setattr(oc, "warnings", [])
    oc.check_adr_number()
    return oc.warnings, capsys.readouterr().out


def test_the_pointer_is_read_from_the_bold_line_or_a_plain_one():
    assert oc.next_adr_pointer("# T\n\n**Next ADR number:** 36 (007 is reserved.)\n") == 36
    assert oc.next_adr_pointer("Next ADR number: 036\n") == 36
    assert oc.next_adr_pointer("  **Next ADR number**: 7\n") == 7
    assert oc.next_adr_pointer("# T\n\nno pointer here\n") is None


def test_prose_that_says_the_next_number_is_not_the_pointer():
    # the ADR file's own history says "The next ADR number is 032." inside a Consequences paragraph
    text = "**Consequences.** Supersedes no ADR. The next ADR number is 032.\n"
    assert oc.next_adr_pointer(text) is None
    assert oc.next_adr_pointer("**Next ADR number:** 36\n" + text) == 36     # the pointer line wins


def test_a_pointer_one_past_the_highest_adr_is_ok(tmp_path, monkeypatch, capsys):
    _tree(tmp_path, "**Next ADR number:** 36\n\n## ADR-034\nx\n## ADR-035\ny\n")
    warns, out = _run(monkeypatch, tmp_path, capsys)
    assert warns == [] and "Highest ADR-035; next = 36" in out


def test_a_stale_pointer_warns_and_names_the_adr_file(tmp_path, monkeypatch, capsys):
    _tree(tmp_path, "**Next ADR number:** 35\n\n## ADR-034\nx\n## ADR-035\ny\n")
    warns, _ = _run(monkeypatch, tmp_path, capsys)
    assert len(warns) == 1
    assert "Architecture_Decisions.md" in warns[0] and "35" in warns[0] and "ADR-035" in warns[0]


def test_a_missing_pointer_warns_that_it_is_missing_from_the_adr_file(tmp_path, monkeypatch, capsys):
    _tree(tmp_path, "# Decisions\n\n## ADR-034\nx\n")
    warns, _ = _run(monkeypatch, tmp_path, capsys)
    assert len(warns) == 1
    assert "pointer is missing from" in warns[0] and "Architecture_Decisions.md" in warns[0]


def test_the_retired_instructions_file_is_not_consulted(tmp_path, monkeypatch, capsys):
    # a wrong pointer in COWORK_INSTRUCTIONS.md neither warns nor stands in for a missing one
    _tree(tmp_path, "**Next ADR number:** 36\n\n## ADR-035\nx\n",
          instructions="**Next ADR number:** 99\n")
    warns, _ = _run(monkeypatch, tmp_path, capsys)
    assert warns == []
    _tree_missing = tmp_path / "docs" / "adr" / "Architecture_Decisions.md"
    _tree_missing.write_text("## ADR-035\nx\n", encoding="utf-8")
    warns, _ = _run(monkeypatch, tmp_path, capsys)
    assert len(warns) == 1 and "pointer is missing from" in warns[0]


def test_no_adr_file_and_an_unnumbered_one_are_ok_lines(tmp_path, monkeypatch, capsys):
    warns, out = _run(monkeypatch, tmp_path, capsys)
    assert warns == [] and "No ADR file yet" in out
    _tree(tmp_path, "# Decisions\n\nNothing numbered yet.\n")
    warns, out = _run(monkeypatch, tmp_path, capsys)
    assert warns == [] and "none numbered yet" in out
