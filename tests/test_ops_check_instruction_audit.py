"""Canaries for ops_check.check_instruction_audit and instruction_audit_problems: a hidden character in the instruction files becomes one WARN
line, a refusal becomes its own line, a clean read yields none, and the orient check runs the tool
against a tree and reports what it finds. Pure function inline; the orient check runs on tmp_path
copies of the surface (no live canonical)."""
import importlib.util
import pathlib

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check_ia", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)

ZWSP = "​"


def _finding(n=1):
    return {"file": "skills/demo/SKILL.md", "line": n, "col": 5, "codepoint": "U+200B",
            "name": "ZERO WIDTH SPACE", "category": "zero-width", "snippet": "x"}


def test_a_clean_read_yields_no_problems():
    assert oc.instruction_audit_problems([], []) == []


def test_findings_become_one_line_naming_each_place():
    problems = oc.instruction_audit_problems([_finding(1), _finding(2)], [])
    assert len(problems) == 1
    assert problems[0].startswith("2 hidden character(s) in the instruction files")
    assert "skills/demo/SKILL.md:1:5 U+200B ZERO WIDTH SPACE (zero-width)" in problems[0]
    assert "skills/demo/SKILL.md:2:5" in problems[0]


def test_findings_past_the_limit_are_counted_not_listed():
    problems = oc.instruction_audit_problems([_finding(n) for n in range(1, 10)], [], limit=3)
    assert "skills/demo/SKILL.md:3:5" in problems[0] and "skills/demo/SKILL.md:4:5" not in problems[0]
    assert problems[0].endswith("... +6 more")


def test_a_refusal_is_a_problem_of_its_own_not_a_clean_zero():
    problems = oc.instruction_audit_problems([], ["AGENTS.md: not found"])
    assert problems == ["instruction audit could not read: AGENTS.md: not found"]


def test_the_check_is_registered_and_skippable():
    assert ("instruction_audit", oc.check_instruction_audit) in oc.CHECKS
    assert "instruction_audit" not in oc.NEVER_SKIP   # doc-currency class, WARN-only


def _run_check(monkeypatch, tmp_path, files):
    for rel, content in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    # the check loads the tool from ROOT/tools; point ROOT at a tree that holds the real tool and
    # the planted surface
    tools = tmp_path / "tools"
    tools.mkdir(exist_ok=True)
    real = pathlib.Path(__file__).resolve().parents[1] / "tools" / "instruction_audit.py"
    (tools / "instruction_audit.py").write_text(real.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(oc, "ROOT", tmp_path)
    before = list(oc.warnings)
    monkeypatch.setattr(oc, "warnings", before)
    oc.check_instruction_audit()
    return before


_SURFACE = {
    "CLAUDE.md": "# rules\n", "AGENTS.md": "# adapter\n", "COWORK_INSTRUCTIONS.md": "# history\n",
    "docs/PROJECT_INSTRUCTIONS.md": "# law\n", "docs/Rule_Map.md": "# map\n",
    "skills/demo/SKILL.md": "# skill\n", ".claude/settings.json": "{}\n",
    "tools/hooks/guard.sh": "#!/bin/sh\n", "tools/security/scan.py": "x = 1\n",
}


def test_the_orient_check_is_quiet_on_a_clean_tree(monkeypatch, tmp_path, capsys):
    warns = _run_check(monkeypatch, tmp_path, _SURFACE)
    assert warns == []
    assert "no hidden characters" in capsys.readouterr().out


def test_the_orient_check_warns_on_a_planted_character(monkeypatch, tmp_path):
    files = dict(_SURFACE, **{"skills/demo/SKILL.md": "# skill\nrun it %s now\n" % ZWSP})
    warns = _run_check(monkeypatch, tmp_path, files)
    assert len(warns) == 1
    assert "skills/demo/SKILL.md:2:8 U+200B" in warns[0]


def test_the_orient_check_warns_when_the_surface_is_missing(monkeypatch, tmp_path):
    files = {k: v for k, v in _SURFACE.items() if k != "AGENTS.md"}
    warns = _run_check(monkeypatch, tmp_path, files)
    assert warns == ["instruction audit could not read: AGENTS.md: not found"]


def test_the_orient_check_warns_when_the_tool_is_absent(monkeypatch, tmp_path):
    monkeypatch.setattr(oc, "ROOT", tmp_path)
    monkeypatch.setattr(oc, "warnings", [])
    oc.check_instruction_audit()
    assert len(oc.warnings) == 1 and oc.warnings[0].startswith("instruction audit could not run:")
