"""Canaries for tools/instruction_audit.py: a hidden character in a file an
agent reads as instructions is found, an ordinary emoji or a byte-order mark is not, and a path the
audit cannot read is refused rather than counted as a clean zero.

Every probe is a synthetic string built from code points, so this file stays ASCII and the planted
characters cannot ride into the suite unseen. The one test that reads the live tree reads the
instruction files only, never canonical."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class _Lazy:
    """The tool, imported on first use. The deltas row's canary proof (tools/deltas_add.py) runs one
    test at the branch's base commit, where the tool does not exist yet, and accepts a failed test
    there but not a module that fails to import at collection."""

    def __getattr__(self, name):
        from tools import instruction_audit
        return getattr(instruction_audit, name)


ia = _Lazy()

RLO = "‮"
ZWSP = "​"
TAG_A = chr(0xE0041)
VS1 = "︁"
VS16 = "️"
ZWJ = "‍"
BOM = "﻿"
LSEP = " "
BEL = "\x07"
ARABIC_SIGN = "؀"  # category Cf, in no named set
CHECK = "✔"        # HEAVY CHECK MARK, category So
HEART = "❤"
FIRE = chr(0x1F525)
KEYCAP = "⃣"


def _cats(text):
    return [h[4] for h in ia.scan_text(text)]


# --- known answers: each planted character is found, under its category ---

@pytest.mark.parametrize("planted, category", [
    (RLO, "bidi"),
    ("⁦", "bidi"),
    (ZWSP, "zero-width"),
    ("­", "zero-width"),
    ("⁣", "zero-width"),
    (TAG_A, "tag"),
    (VS1, "variation"),
    (chr(0xE0100), "variation"),
    (LSEP, "separator"),
    (BEL, "control"),
    (ARABIC_SIGN, "format"),
])
def test_planted_character_is_found(planted, category):
    assert _cats("rule %s one" % planted) == [category]


def test_finding_carries_line_column_and_code_point():
    hits = ia.scan_text("first\nsecond %s word\n" % ZWSP)
    assert len(hits) == 1
    line, col, cp, name, category, snippet = hits[0]
    assert (line, col, cp, category) == (2, 8, "U+200B", "zero-width")
    assert name == "ZERO WIDTH SPACE"
    assert snippet.isascii() and "\\u200b" in snippet


def test_two_planted_characters_are_two_findings():
    assert _cats("a%sb%sc" % (ZWSP, RLO)) == ["zero-width", "bidi"]


def test_tab_newline_and_carriage_return_are_ordinary():
    assert ia.scan_text("a\tb\r\nc\n") == []


# --- what is allowed: a BOM at the start, and emoji sequences ---

def test_bom_at_start_of_file_is_allowed_but_not_mid_file():
    assert ia.scan_text(BOM + "text") == []
    assert _cats("text" + BOM + "more") == ["zero-width"]


def test_emoji_presentation_selector_after_a_symbol_is_allowed():
    assert ia.scan_text("done " + CHECK + VS16) == []
    assert ia.scan_text("1" + VS16 + KEYCAP) == []


def test_zwj_emoji_sequence_is_allowed():
    assert ia.scan_text(HEART + VS16 + ZWJ + FIRE) == []


def test_selector_after_a_letter_is_found():
    assert _cats("a" + VS16) == ["variation"]


def test_zwj_between_letters_is_found():
    assert _cats("a" + ZWJ + "b") == ["zero-width"]


def test_selector_with_nothing_before_it_is_found():
    assert _cats(VS16 + "a") == ["variation"]


# --- the file layer: read, skip, refuse ---

def _tree(tmp_path, files):
    for rel, content in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
    return tmp_path


def _surface_tree(tmp_path, **extra):
    """A minimal tree holding every default surface entry, each one clean."""
    files = {
        "CLAUDE.md": "# rules\n", "AGENTS.md": "# adapter\n", "COWORK_INSTRUCTIONS.md": "# history\n",
        "docs/PROJECT_INSTRUCTIONS.md": "# law\n",
        "skills/demo/SKILL.md": "# skill\n", ".claude/settings.json": "{}\n",
        "tools/hooks/guard.sh": "#!/bin/sh\n", "tools/security/scan.py": "x = 1\n",
    }
    files.update(extra)
    return _tree(tmp_path, files)


def test_clean_tree_is_clean_and_counts_what_it_read(tmp_path):
    root = _surface_tree(tmp_path)
    findings, coverage, refused = ia.audit(root)
    assert findings == [] and refused == []
    assert len(coverage["read"]) == 7


def test_planted_character_in_a_skill_is_found_by_the_default_surface(tmp_path):
    root = _surface_tree(tmp_path, **{"skills/demo/SKILL.md": "# skill\nrun it %s now\n" % ZWSP})
    findings, _coverage, refused = ia.audit(root)
    assert refused == []
    assert [(f["file"], f["line"], f["category"]) for f in findings] == [("skills/demo/SKILL.md", 2, "zero-width")]


def test_planted_character_in_the_hook_and_settings_are_found(tmp_path):
    root = _surface_tree(tmp_path, **{"tools/hooks/guard.sh": "exit 0%s\n" % RLO,
                                      ".claude/settings.json": '{"a": "b%s"}\n' % TAG_A})
    findings, _c, _r = ia.audit(root)
    assert sorted(f["file"] for f in findings) == [".claude/settings.json", "tools/hooks/guard.sh"]


def test_claude_worktrees_are_not_walked_but_the_settings_beside_them_are(tmp_path):
    """a worktree under .claude is another checkout, not this tree's
    instruction surface. On a local machine the main tree's .claude/worktrees held over 437,000 files and
    the live test below never finished."""
    root = _surface_tree(tmp_path, **{".claude/worktrees/x/CLAUDE.md": "rule %s one\n" % ZWSP,
                                      ".claude/worktrees/x/.claude/settings.json": "{}\n",
                                      ".claude/settings.json": '{"a": "b%s"}\n' % TAG_A})
    findings, coverage, refused = ia.audit(root)
    assert refused == []
    assert [(f["file"], f["category"]) for f in findings] == [(".claude/settings.json", "tag")]
    walked = [p for p, _n in coverage["read"] + coverage["skipped"]]
    assert ".claude/settings.json" in walked
    assert not any(p.startswith(".claude/worktrees/") for p in walked)


def test_binary_and_empty_files_are_skipped_and_listed(tmp_path):
    root = _surface_tree(tmp_path, **{"skills/demo/shot.jpg": b"\xff\xd8\xff\x00" + ZWSP.encode(),
                                      "skills/demo/blob.dat": b"abc\x00def", "skills/demo/.keep": ""})
    findings, coverage, refused = ia.audit(root)
    assert findings == [] and refused == []
    assert sorted(coverage["skipped"]) == [("skills/demo/.keep", "empty"), ("skills/demo/blob.dat", "binary"),
                                          ("skills/demo/shot.jpg", "binary")]


def test_missing_surface_entry_is_refused_not_clean(tmp_path):
    root = _surface_tree(tmp_path)
    (root / "AGENTS.md").unlink()
    _f, _c, refused = ia.audit(root)
    assert refused == ["AGENTS.md: not found"]


def test_empty_directory_is_refused(tmp_path):
    root = _surface_tree(tmp_path)
    (root / "skills" / "demo" / "SKILL.md").unlink()
    _f, _c, refused = ia.audit(root)
    assert any(r.startswith("skills: directory holds no files") for r in refused)


def test_text_file_that_is_not_utf8_is_refused(tmp_path):
    root = _surface_tree(tmp_path, **{"skills/demo/notes.md": b"caf\xe9\n"})
    _f, _c, refused = ia.audit(root)
    assert len(refused) == 1 and refused[0].startswith("skills/demo/notes.md: not valid UTF-8")


def test_explicit_path_replaces_the_default_surface(tmp_path):
    root = _surface_tree(tmp_path, **{"CLAUDE.md": "rule%s\n" % ZWSP})
    findings, coverage, _r = ia.audit(root, ["AGENTS.md"])
    assert findings == [] and [p for p, _c in coverage["read"]] == ["AGENTS.md"]


def test_git_and_cache_directories_are_not_walked(tmp_path):
    root = _surface_tree(tmp_path, **{"skills/demo/__pycache__/x.py": "x%s\n" % ZWSP,
                                      "skills/demo/.git/config": "x%s\n" % ZWSP})
    findings, _c, _r = ia.audit(root)
    assert findings == []


# --- the CLI: exit codes and ASCII-only output ---

def test_cli_exit_zero_on_a_clean_tree(tmp_path, capsys):
    root = _surface_tree(tmp_path)
    assert ia.main(["--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "Total: 0 findings." in out and "Read 7 files" in out


def test_cli_exit_one_on_a_finding_and_stdout_is_ascii(tmp_path, capsys):
    root = _surface_tree(tmp_path, **{"CLAUDE.md": "rule %s one\n" % RLO})
    assert ia.main(["--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert out.isascii()
    assert "CLAUDE.md:1:6 U+202E" in out and "Total: 1 finding." in out


def test_cli_exit_two_and_incomplete_marker_on_a_refusal(tmp_path, capsys):
    root = _surface_tree(tmp_path)
    (root / "AGENTS.md").unlink()
    assert ia.main(["--root", str(root)]) == 2
    out = capsys.readouterr().out
    assert "REFUSED AGENTS.md: not found" in out and "INCOMPLETE" in out


def test_cli_json_output(tmp_path, capsys):
    root = _surface_tree(tmp_path, **{"CLAUDE.md": "a%sb\n" % ZWSP})
    assert ia.main(["--root", str(root), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["read"] == 7 and data["refused"] == []
    assert data["findings"][0]["codepoint"] == "U+200B"


# --- the live tree: the files that steer every session carry no hidden character ---

def test_live_instruction_surface_is_clean_and_every_entry_exists():
    findings, coverage, refused = ia.audit(ROOT)
    assert refused == [], "a surface entry the audit could not read: %s" % refused
    assert coverage["read"], "the audit read nothing, so its zero means nothing"
    assert findings == [], "hidden character in an instruction file: %s" % [
        (f["file"], f["line"], f["codepoint"]) for f in findings]
