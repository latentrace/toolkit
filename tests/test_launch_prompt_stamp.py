"""The launch-prompt stamp in tools/loops/paste_prompt.py (eval
recommendation 6 of the job brief).

The eval could not relate prompt size to rework: cycle_log's prompt_sha was retired unfilled, and a brief gains
its findings after the run, so its length overstates the prompt that launched it. The render now ends with a
stamp (words and sha12 of the prompt above it), --record keeps the stamp in inputs/launch_prompts.csv beside the
brief's own sha12, and --report joins the ledger to cycle_log's rounds and the deltas rows per job. Loaded by
path (tools/loops is not a package)."""
import csv
import hashlib
import importlib.util
from pathlib import Path

import pytest

_PP = Path(__file__).resolve().parents[1] / "tools" / "loops" / "paste_prompt.py"
_spec = importlib.util.spec_from_file_location("paste_prompt_stamp", _PP)
pp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pp)
ROOT = Path(__file__).resolve().parents[1]


def _last_line(out):
    return out.rstrip("\n").rsplit("\n", 1)


def test_the_rendered_prompt_ends_with_a_stamp_whose_hash_covers_the_text_above(capsys):
    pp.main(["--job", "J-1", "--brief", "docs/claude-code/J_2026-11-03.md"])
    body, last = _last_line(capsys.readouterr().out)
    m = pp.STAMP_RE.match(last)
    assert m, last
    assert int(m.group(1)) == len(body.split())
    assert m.group(2) == hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def test_record_appends_one_row_per_prompt_and_pins_the_brief(tmp_path, capsys):
    brief = tmp_path / "docs" / "B.md"
    brief.parent.mkdir()
    brief.write_text("# brief v1\n", encoding="utf-8")
    ledger = tmp_path / "inputs" / "launch_prompts.csv"
    args = ["--job", "J-1", "--brief", "docs/B.md", "--record", "--ledger", str(ledger), "--root", str(tmp_path)]
    pp.main(args)
    _, last = _last_line(capsys.readouterr().out)
    pp.main(args)
    capsys.readouterr()
    with open(ledger, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1 and list(rows[0]) == pp.LEDGER_HEADER
    m = pp.STAMP_RE.match(last)
    assert rows[0]["prompt_sha12"] == m.group(2) and rows[0]["prompt_words"] == m.group(1)
    assert rows[0]["brief_sha12"] == hashlib.sha256(brief.read_bytes()).hexdigest()[:12]
    assert rows[0]["brief"] == "docs/B.md" and rows[0]["job"] == "J-1"
    brief.write_text("# brief v2\n", encoding="utf-8")
    pp.main(args)
    capsys.readouterr()
    with open(ledger, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2
    assert rows[1]["prompt_sha12"] == rows[0]["prompt_sha12"]   # the prompt names the brief, not its text
    assert rows[1]["brief_sha12"] != rows[0]["brief_sha12"]


def test_record_refuses_a_brief_that_is_not_on_disk(tmp_path):
    with pytest.raises(SystemExit):
        pp.main(["--job", "J", "--brief", "docs/missing.md", "--record",
                 "--ledger", str(tmp_path / "l.csv"), "--root", str(tmp_path)])
    assert not (tmp_path / "l.csv").exists()


def test_report_joins_launch_rows_to_rounds_and_deltas_by_job():
    launch = [{"date": "2026-11-03", "job": "J-1", "brief": "b", "brief_sha12": "a" * 12,
               "prompt_words": "900", "prompt_sha12": "b" * 12},
              {"date": "2026-11-03", "job": "J-2", "brief": "c", "brief_sha12": "c" * 12,
               "prompt_words": "1200", "prompt_sha12": "d" * 12}]
    cycle = [{"job": "j-1", "rounds": "3", "outcome": "succeeded"},
             {"job": "J-1", "rounds": "", "outcome": "partial"},
             {"job": "OTHER", "rounds": "9", "outcome": "failed"}]
    deltas = [{"job": "J-1"}, {"job": "j-1"}, {"job": "OTHER"}]
    rows = pp.join_report(launch, cycle, deltas)
    assert rows[0]["rounds"] == "3" and rows[0]["outcome"] == "succeeded;partial"
    assert rows[0]["deltas"] == 2 and rows[0]["cycle_rows"] == 2
    assert rows[1]["rounds"] == "" and rows[1]["deltas"] == 0 and rows[1]["cycle_rows"] == 0
    text = pp.render_report(rows)
    assert "2 launch stamp(s); 1 with a rounds figure" in text
    assert "J-2" in text and "1200" in text


def test_cli_report_runs_on_the_repository_without_job_or_brief(capsys):
    pp.main(["--report"])
    assert "launch stamp(s)" in capsys.readouterr().out
