"""A brief's Premises table, each premise with its check and expected result.

tools/loops/premise_probes.py parses and lints the table;
tools/loops/paste_prompt.py refuses a brief whose table has a premise without its check, and renders the checks as
the job's first step.
"""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / "loops" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pp = _load("premise_probes")
paste = _load("paste_prompt")

GOOD = """# J (2026-11-20)

## 1. Goal

Copy the archive.

## 2. Premises

| # | Premise | Check | Expected |
|---|---------|-------|----------|
| P1 | Windows 11 Home turns BitLocker To Go on | `manage-bde -status` | the drive listed, protection available |
| P2 | The registry prints dates day first | read the list page, quote a date with a day over 12 | 25/03/2024 shape |
| P3 | the filter keeps pipes | `grep -c 'a|b' x.csv` | 4 |

## 3. Scope
"""

UNCHECKED = GOOD.replace("| `manage-bde -status` |", "|  |").replace("| 25/03/2024 shape |", "| TBD |")


def test_parse_reads_rows_ids_and_a_pipe_inside_backticks():
    rows = pp.parse(GOOD)
    assert [r["id"] for r in rows] == ["P1", "P2", "P3"]
    assert rows[0]["check"] == "`manage-bde -status`"
    assert rows[2]["check"] == "`grep -c 'a|b' x.csv`" and rows[2]["expected"] == "4"
    assert pp.findings(GOOD) == []


def test_findings_name_the_row_without_a_check_and_the_placeholder_expected():
    bad = pp.findings(UNCHECKED)
    assert any(b.startswith("P1: no check") for b in bad)
    assert any(b.startswith("P2: no expected") for b in bad)
    assert len(bad) == 2


def test_no_section_none_and_no_table_or_missing_column_is_a_finding():
    assert pp.parse("# J\n\n## Goal\n\nx\n") is None
    assert pp.findings("# J\n\n## Goal\n\nx\n") == []
    assert "no table" in pp.findings("# J\n\n## Premises\n\nThe box runs Linux.\n\n## Scope\n")[0]
    assert "no check column" in pp.findings("## Premises\n\n| Premise | Expected |\n|---|---|\n| a | b |\n")[0]
    assert "no rows" in pp.findings("## Premises\n\n| Premise | Check | Expected |\n|---|---|---|\n")[0]


def test_ids_default_when_the_table_has_no_id_column():
    rows = pp.parse("## Premises\n\n| Premise | Check | Expected |\n|---|---|---|\n| a | `x` | y |\n| b | read z | w |\n")
    assert [r["id"] for r in rows] == ["P1", "P2"]


def test_required_from_the_trial_date_by_file_name():
    assert pp.required("docs/claude-code/X_2026-11-20.md")
    assert not pp.required("docs/claude-code/X_2026-11-19.md")
    assert not pp.required("docs/claude-code/no_date.md")


def test_render_step_runs_commands_reads_reads_and_stops_on_a_difference():
    step = pp.render_step(pp.parse(GOOD))
    assert "Before any edit" in step and "STOPS the job" in step
    assert "> P1. Windows 11 Home turns BitLocker To Go on -- run: `manage-bde -status`" in step
    assert "> P2. The registry prints dates day first -- read: read the list page" in step


def _brief(tmp_path, name, text):
    d = tmp_path / "docs" / "claude-code"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text, encoding="utf-8")
    return "docs/claude-code/" + name


def _run(capsys, argv):
    with pytest.raises(SystemExit) as e:
        paste.main(argv)
    return e.value.code, capsys.readouterr()


def test_paste_prompt_refuses_a_brief_with_an_unchecked_premise(tmp_path, capsys):
    rel = _brief(tmp_path, "J_2026-11-20.md", UNCHECKED)
    code, out = _run(capsys, ["--job", "J", "--brief", rel, "--root", str(tmp_path)])
    assert code == 2
    assert "REFUSED" in out.err and "P1: no check" in out.err
    assert out.out == ""


def test_paste_prompt_passes_a_brief_with_checks_and_renders_the_step_first(tmp_path, capsys):
    rel = _brief(tmp_path, "J_2026-11-20.md", GOOD)
    paste.main(["--job", "J", "--brief", rel, "--root", str(tmp_path)])
    out = capsys.readouterr().out
    step = out.index("> Premise step")
    assert out.index("> Stop-line:") < step < out.index("> Connections pass")
    assert "`manage-bde -status`" in out


def test_paste_prompt_refuses_a_dated_brief_with_no_table_unless_told_why(tmp_path, capsys):
    rel = _brief(tmp_path, "J_2026-11-20.md", "# J\n\n## Goal\n\nRename a test.\n")
    code, out = _run(capsys, ["--job", "J", "--brief", rel, "--root", str(tmp_path)])
    assert code == 2 and "no Premises table" in out.err
    paste.main(["--job", "J", "--brief", rel, "--root", str(tmp_path), "--no-premises", "a rename, no outside facts"])
    assert "--no-premises: a rename, no outside facts" in capsys.readouterr().out


def test_paste_prompt_leaves_frozen_and_absent_briefs_as_they_were(tmp_path, capsys):
    old = _brief(tmp_path, "J_2026-11-19.md", "# J\n\n## Goal\n\nx\n")
    paste.main(["--job", "J", "--brief", old, "--root", str(tmp_path)])
    assert "Premise step" not in capsys.readouterr().out
    paste.main(["--job", "J", "--brief", "docs/claude-code/missing_2026-12-01.md", "--root", str(tmp_path)])
    assert "Premise step" not in capsys.readouterr().out


def test_trial_lists_briefs_with_a_table_and_counts_their_lesson_rows(tmp_path):
    _brief(tmp_path, "A-JOB_2026-11-21.md", GOOD)
    _brief(tmp_path, "OLD_2026-11-01.md", "# old\n\n## Goal\n")
    (tmp_path / "inputs" / "deltas").mkdir(parents=True)
    (tmp_path / "inputs" / "deltas" / "A-JOB.csv").write_text(
        "date,job,lesson_type,note\n2026-11-21,A-JOB,premise-unverified,x\n2026-11-21,A-JOB,commit-scope,y\n",
        encoding="utf-8")
    rows = pp.trial_rows(tmp_path)
    assert [(r["job"], r["premises"], r["premise-unverified"]) for r in rows] == [("A-JOB", 3, 1)]
    assert "1 of 10 trial briefs teed up; 1 of them logged" in pp.render_trial(rows)


def test_a_brief_dated_before_the_trial_is_not_refused():
    rel = "docs/claude-code/J_2026-11-19.md"
    assert paste.premise_block(rel) == (None, None)


def test_a_prose_heading_that_starts_with_premises_is_not_the_table(tmp_path, capsys):
    # a prose heading such as "## 3. Premises probed in the remote lane" is not the table and is not refused
    legacy = "# L\n\n## 3. Premises probed in the remote lane\n\nProse.\n\n## 4. Do\n"
    assert pp.parse(legacy) is None and pp.findings(legacy) == []
    rel = _brief(tmp_path, "L_2026-11-12.md", legacy)
    paste.main(["--job", "L", "--brief", rel, "--root", str(tmp_path)])
    assert "Premise step" not in capsys.readouterr().out


def test_trial_counts_signature_typed_rows_and_skips_briefs_before_it(tmp_path):
    # a row logged `other` and typed premise-unverified by the sidecar counts, as loop_mine counts it
    _brief(tmp_path, "B-JOB_2026-11-22.md", GOOD)
    _brief(tmp_path, "EARLY_2026-11-18.md", GOOD)
    sl = _load("shard_logs")
    (tmp_path / "inputs" / "deltas").mkdir(parents=True)
    row = {"date": "2026-11-22", "job": "B-JOB", "lesson_type": "other", "delta": "[x] a brief asserted a fact",
           "source": "s", "red_before": "", "green_after": ""}
    (tmp_path / "inputs" / "deltas" / "B-JOB.csv").write_text(
        ",".join(row) + "\n" + ",".join(row.values()) + "\n", encoding="utf-8")
    sha = sl.signature_key(row)[2]
    (tmp_path / "inputs" / "deltas_signature.csv").write_text(
        "date,job,delta_sha12,lesson_type\n2026-11-22,B-JOB,%s,premise-unverified\n" % sha, encoding="utf-8")
    rows = pp.trial_rows(tmp_path)
    assert [(r["job"], r["premise-unverified"]) for r in rows] == [("B-JOB", 1)]
