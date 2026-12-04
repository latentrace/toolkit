"""Canaries for failure-first deltas acceptance (PHOENIX Stint B / P1).

The contract: every deltas row dated after the grandfather carries red_before
("RED <evidence>": the job's acceptance check OBSERVED failing before the work) and
green_after ("GREEN <evidence>"). Writer refuses to author a violating row
(receipt_writers.deltas_row); lint refuses to pass one (cycle_report validator via
deltas_lint). Frozen fixtures only.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "loops"))

import cycle_report  # noqa


def _load(name):
    here = Path(__file__).resolve().parents[1] / "tools" / "loops"
    spec = importlib.util.spec_from_file_location(name, here / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rw = _load("receipt_writers")
shard_logs = _load("shard_logs")

OLD, NEW = "2026-07-20", "2026-07-23"
PAIR = {"red_before": "RED exit 1 pre-run (pytest -q tests/test_x.py)",
        "green_after": "GREEN exit 0 post-run (same check)"}


# --- writer refuses at authoring time ---

def test_new_row_without_pair_refused():
    with pytest.raises(rw.ReceiptError, match="failure-first pair required"):
        rw.deltas_row("J", "other", "lesson", "src", NEW)


def test_new_row_with_pair_ok():
    r = rw.deltas_row("J", "other", "lesson", "src", NEW, **PAIR)
    assert r["red_before"].startswith("RED ") and r["green_after"].startswith("GREEN ")


def test_bad_prefixes_refused_even_when_present():
    with pytest.raises(rw.ReceiptError):
        rw.deltas_row("J", "other", "l", "s", NEW,
                      red_before="failed before", green_after="GREEN ok")


def test_old_row_without_pair_grandfathered():
    r = rw.deltas_row("J", "other", "lesson", "src", OLD)
    assert r["red_before"] == "" and r["green_after"] == ""


def test_old_row_with_malformed_pair_still_refused():
    with pytest.raises(rw.ReceiptError, match="malformed"):
        rw.deltas_row("J", "other", "l", "s", OLD, red_before="RED x",
                      green_after="never went green")


# --- width-aware appender ---

def test_new_file_gets_seven_col_header(tmp_path):
    p = tmp_path / "shard.csv"
    rw.append_deltas(p, rw.deltas_row("J", "other", "l", "s", NEW, **PAIR))
    header = p.read_text(encoding="utf-8").splitlines()[0]
    assert header == "date,job,lesson_type,delta,source,red_before,green_after"


def test_legacy_file_refuses_a_pair_carrying_row(tmp_path):
    p = tmp_path / "legacy.csv"
    p.write_text("date,job,lesson_type,delta,source\n", encoding="utf-8")
    with pytest.raises(rw.ReceiptError, match="widen the file first"):
        rw.append_deltas(p, rw.deltas_row("J", "other", "l", "s", NEW, **PAIR))


def test_legacy_file_still_takes_legacy_rows(tmp_path):
    p = tmp_path / "legacy.csv"
    p.write_text("date,job,lesson_type,delta,source\n", encoding="utf-8")
    rw.append_deltas(p, rw.deltas_row("J", "other", "l", "s", OLD))
    assert p.read_text(encoding="utf-8").splitlines()[1].startswith(OLD)


# --- the lint validator (what deltas_lint fails closed on) ---

def test_validator_flags_new_rows_only():
    rows = [
        {"date": OLD, "job": "A", "red_before": "", "green_after": ""},
        {"date": NEW, "job": "B", "red_before": "", "green_after": ""},
        {"date": NEW, "job": "C", **PAIR},
    ]
    viol = cycle_report.validate_deltas_acceptance(rows)
    assert {v[0] for v in viol} == {f"{NEW}/B"}
    assert {v[1] for v in viol} == {"red_before", "green_after"}


def test_validator_enforces_prefixes_not_just_presence():
    rows = [{"date": NEW, "job": "B", "red_before": "it failed",
             "green_after": "GREEN ok"}]
    assert [v[1] for v in cycle_report.validate_deltas_acceptance(rows)] == ["red_before"]


# --- shard round-trip: writer -> merged reader view ---

def test_shard_roundtrip_carries_the_pair(tmp_path):
    (tmp_path / "inputs").mkdir()
    shard_logs.append_deltas_shard("JOB-X", rw.deltas_row("JOB-X", "other", "l", "s",
                                                          NEW, **PAIR), tmp_path)
    rows = shard_logs.read_deltas_rows(tmp_path)
    assert rows and rows[0]["red_before"].startswith("RED ")
    assert cycle_report.validate_deltas_acceptance(rows) == []


# --- the append tool keeps the file's own bytes ---

def _run_tool(args, root):
    import subprocess
    tool = Path(__file__).resolve().parents[1] / "tools" / "deltas_add.py"
    return subprocess.run([sys.executable, str(tool)] + args + ["--root", str(root)],
                          capture_output=True, text=True, timeout=60)


def test_deltas_add_appends_one_crlf_line_and_leaves_prior_bytes_alone(tmp_path):
    """A DictWriter round trip would re-quote every row of a hand-kept CRLF shard and turn a
    one-line diff into a whole-file diff. The tool appends one line in the file's newline and
    quoting, adds the RED/GREEN prefixes when missing, and refuses a bad vocab word."""
    shard = tmp_path / "inputs" / "deltas"
    shard.mkdir(parents=True)
    p = shard / "JOB-X.csv"
    prior = ("date,job,lesson_type,delta,source,red_before,green_after\r\n"
             '2026-09-01,JOB-X,other,"a hand-quoted plain field",src,"RED x","GREEN y"\r\n').encode("utf-8")
    p.write_bytes(prior)
    r = _run_tool(["JOB-X-2", "--shard", "JOB-X", "--type", "other", "--delta", "[slug] a lesson, with a comma",
                   "--source", "the stanza", "--red", "exit 1 pre-run (pytest -q tests/t.py)",
                   "--green", "exit 0 post-run (same)", "--date", NEW], tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    after = p.read_bytes()
    assert after.startswith(prior) and after.count(b"\r\n") == 3, after
    added = after[len(prior):].decode("utf-8")
    assert added == ('%s,JOB-X-2,other,"[slug] a lesson, with a comma",the stanza,'
                     "RED exit 1 pre-run (pytest -q tests/t.py),GREEN exit 0 post-run (same)\r\n" % NEW), added
    assert "appended 1 row (CRLF)" in r.stdout and "prior bytes unchanged" in r.stdout
    bad = _run_tool(["JOB-X", "--type", "not-a-type", "--delta", "d", "--source", "s",
                     "--red", "RED x", "--green", "GREEN y", "--date", NEW], tmp_path)
    assert bad.returncode == 2 and "controlled vocab" in bad.stdout, bad.stdout
    assert p.read_bytes() == after
    missing = _run_tool(["JOB-X", "--type", "other", "--delta", "d", "--source", "s", "--date", NEW], tmp_path)
    assert missing.returncode == 2 and "failure-first pair required" in missing.stdout, missing.stdout

