"""Canaries for tools/gate_firings.py (job B11): a gate's refusals and warnings counted where they
fire, so an evaluation can say which gates catch faults and which only cost time. Everything runs
against tmp_path; the suite's conftest points WT_GATE_FIRINGS_ROOT at a scratch folder, so no test
here or elsewhere writes into the real work/ (no live data)."""
import csv
import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import gate_firings as gf  # noqa

UTC = timezone.utc
DAY1 = datetime(2026, 10, 4, 9, 5, 7, tzinfo=UTC)
DAY2 = datetime(2026, 10, 5, 12, 30, 15, tzinfo=UTC)


def _log(root, day):
    return Path(root) / "work" / "gate_firings" / f"{day}.jsonl"


def _shard(root, job):
    return Path(root) / "inputs" / "gate_firings" / f"{job}.csv"


# ---------- record and load ----------

def test_record_and_load_round_trip(tmp_path):
    assert gf.record("render_qa", "short_pages", "FAIL", "pages 3,5", root=tmp_path, now=DAY2) is True
    gf.record("ops_check", "work_size", "WARN", "1", root=tmp_path, now=DAY2)
    assert _log(tmp_path, "2026-10-05").is_file()
    rows, skipped = gf.load(root=tmp_path)
    assert skipped == 0
    assert rows == [
        {"ts": "2026-10-05T12:30:15Z", "gate": "render_qa", "rule": "short_pages",
         "level": "FAIL", "detail": "pages 3,5"},
        {"ts": "2026-10-05T12:30:15Z", "gate": "ops_check", "rule": "work_size",
         "level": "WARN", "detail": "1"},
    ]


def test_load_reads_every_day_and_filters_by_since_and_until(tmp_path):
    gf.record("g", "a", "FAIL", root=tmp_path, now=DAY1)
    gf.record("g", "b", "WARN", root=tmp_path, now=DAY2)
    assert [r["rule"] for r in gf.load(root=tmp_path)[0]] == ["a", "b"]
    assert [r["rule"] for r in gf.load(root=tmp_path, since="2026-10-05")[0]] == ["b"]
    assert [r["rule"] for r in gf.load(root=tmp_path, until="2026-10-04")[0]] == ["a"]
    assert gf.load(root=tmp_path, since="2026-10-06")[0] == []


def test_load_on_a_root_with_no_log_folder_is_empty(tmp_path):
    assert gf.load(root=tmp_path) == ([], 0)


def test_the_detail_is_cut_to_120_characters_and_stripped_to_ascii(tmp_path):
    gf.record("g", "r", "FAIL", "x" * 300, root=tmp_path, now=DAY2)
    gf.record("g", "r", "FAIL", "caf\u00e9 \u2014 ok\nnext\tline \u20ae", root=tmp_path, now=DAY2)
    rows, _ = gf.load(root=tmp_path)
    assert len(rows[0]["detail"]) == 120
    assert rows[1]["detail"] == "caf ok next line"
    assert rows[1]["detail"].isascii() and "\n" not in rows[1]["detail"]
    raw = _log(tmp_path, "2026-10-05").read_bytes()
    assert raw.isascii() and b"\r" not in raw


def test_gate_and_rule_are_kept_short_and_ascii_too(tmp_path):
    gf.record("g" * 200, "caf\u00e9", "WARN", root=tmp_path, now=DAY2)
    row = gf.load(root=tmp_path)[0][0]
    assert len(row["gate"]) <= 60 and row["rule"] == "caf" and row["rule"].isascii()


def test_a_write_error_is_swallowed_not_raised(tmp_path):
    # a file where the folder is needed: the folder cannot be made
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    (blocked / "work").write_text("a file, not a folder", encoding="utf-8")
    assert gf.record("render_qa", "short_pages", "FAIL", root=blocked, now=DAY2) is False
    # a folder where the day's file is needed: the file cannot be opened
    _log(tmp_path, "2026-10-05").mkdir(parents=True)
    assert gf.record("render_qa", "short_pages", "FAIL", root=tmp_path, now=DAY2) is False
    # a root that is not a path at all
    assert gf.record("render_qa", "short_pages", "FAIL", root=object(), now=DAY2) is False


def test_an_unknown_level_writes_nothing_and_does_not_raise(tmp_path):
    assert gf.record("g", "r", "INFO", root=tmp_path, now=DAY2) is False
    assert not (tmp_path / "work").exists()
    assert gf.record("g", "r", "warn", root=tmp_path, now=DAY2) is True      # the level is case-folded
    assert gf.load(root=tmp_path)[0][0]["level"] == "WARN"


def test_a_malformed_line_is_skipped_and_counted(tmp_path):
    gf.record("g", "ok", "FAIL", root=tmp_path, now=DAY2)
    with open(_log(tmp_path, "2026-10-05"), "a", encoding="utf-8", newline="\n") as f:
        f.write("not json at all\n")
        f.write("\n")                                                  # a blank line is not a record
        f.write('["a", "list"]\n')
        f.write('{"ts": "x", "gate": "g"}\n')                        # missing rule and level
        f.write('{"ts": "x", "gate": "g", "rule": "r", "level": "INFO"}\n')
    gf.record("g", "after", "WARN", root=tmp_path, now=DAY2)
    rows, skipped = gf.load(root=tmp_path)
    assert [r["rule"] for r in rows] == ["ok", "after"]
    assert skipped == 4


def test_a_log_file_not_named_for_a_day_is_ignored(tmp_path):
    folder = tmp_path / "work" / "gate_firings"
    folder.mkdir(parents=True)
    (folder / "notes.jsonl").write_text('{"gate": "g", "rule": "r", "level": "FAIL"}\n', encoding="utf-8")
    assert gf.load(root=tmp_path) == ([], 0)


def test_the_default_root_is_the_repository_unless_the_env_names_another(tmp_path, monkeypatch):
    monkeypatch.delenv(gf.ROOT_ENV, raising=False)
    assert gf.default_root() == ROOT
    monkeypatch.setenv(gf.ROOT_ENV, str(tmp_path))
    assert gf.default_root() == tmp_path
    assert gf.record("g", "r", "FAIL", now=DAY2) is True
    assert _log(tmp_path, "2026-10-05").is_file()


# ---------- summary and fold ----------

def _rows(*specs):
    return [{"ts": "t", "gate": g, "rule": r, "level": lv, "detail": ""} for g, r, lv in specs]


def test_summary_counts_by_gate_rule_and_level():
    rows = _rows(("render_qa", "short_pages", "FAIL"), ("render_qa", "short_pages", "FAIL"),
                 ("render_qa", "short_pages", "WARN"), ("ops_check", "work_size", "WARN"))
    assert gf.summary(rows) == {("ops_check", "work_size", "WARN"): 1,
                                ("render_qa", "short_pages", "FAIL"): 2,
                                ("render_qa", "short_pages", "WARN"): 1}
    assert list(gf.summary(rows)) == sorted(gf.summary(rows))      # printed in a fixed order
    assert gf.summary([]) == {}


def test_fold_writes_one_shard_per_job_with_the_header_and_sorted_rows(tmp_path):
    for gate, rule, lvl in (("render_qa", "short_pages", "FAIL"), ("ops_check", "work_size", "WARN"),
                            ("render_qa", "short_pages", "FAIL"), ("ops_check", "cycle_log", "FAIL")):
        gf.record(gate, rule, lvl, root=tmp_path, now=DAY2)
    path, n = gf.fold("B11-TEST", "2026-10-05", root=tmp_path)
    assert path == _shard(tmp_path, "B11-TEST") and n == 3
    raw = path.read_bytes()
    assert b"\r" not in raw and raw.isascii()
    lines = raw.decode("ascii").splitlines()
    assert lines[0] == "date,job,gate,rule,level,count"
    assert lines[1:] == ["2026-10-05,B11-TEST,ops_check,cycle_log,FAIL,1",
                         "2026-10-05,B11-TEST,ops_check,work_size,WARN,1",
                         "2026-10-05,B11-TEST,render_qa,short_pages,FAIL,2"]


def test_fold_replaces_its_own_date_on_a_rerun_and_leaves_other_dates_alone(tmp_path):
    gf.record("render_qa", "short_pages", "FAIL", root=tmp_path, now=DAY1)
    gf.record("render_qa", "short_pages", "FAIL", root=tmp_path, now=DAY2)
    gf.fold("J", "2026-10-04", root=tmp_path)
    gf.fold("J", "2026-10-05", root=tmp_path)
    gf.record("render_qa", "short_pages", "FAIL", root=tmp_path, now=DAY2)
    gf.record("ops_check", "work_size", "WARN", root=tmp_path, now=DAY2)
    gf.fold("J", "2026-10-05", root=tmp_path)
    with open(_shard(tmp_path, "J"), newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [(r["date"], r["gate"], r["rule"], r["level"], r["count"]) for r in rows] == [
        ("2026-10-04", "render_qa", "short_pages", "FAIL", "1"),
        ("2026-10-05", "ops_check", "work_size", "WARN", "1"),
        ("2026-10-05", "render_qa", "short_pages", "FAIL", "2")]
    # a second fold of the same day writes the same bytes
    before = _shard(tmp_path, "J").read_bytes()
    gf.fold("J", "2026-10-05", root=tmp_path)
    assert _shard(tmp_path, "J").read_bytes() == before


def test_fold_of_a_day_with_no_firings_writes_nothing_new_and_drops_that_days_old_rows(tmp_path):
    path, n = gf.fold("J", "2026-10-05", root=tmp_path)
    assert n == 0 and not path.exists()
    gf.record("g", "r", "FAIL", root=tmp_path, now=DAY1)
    gf.fold("J", "2026-10-04", root=tmp_path)
    gf.record("g", "r", "FAIL", root=tmp_path, now=DAY2)
    gf.fold("J", "2026-10-05", root=tmp_path)
    _log(tmp_path, "2026-10-05").unlink()
    gf.fold("J", "2026-10-05", root=tmp_path)
    dates = [r["date"] for r in csv.DictReader(open(_shard(tmp_path, "J"), newline="", encoding="utf-8"))]
    assert dates == ["2026-10-04"]


@pytest.mark.parametrize("job", ["", "../x", "a/b", "a\\b", ".hidden", "with space", "J\n"])
def test_fold_refuses_a_job_name_that_is_not_a_plain_file_stem(tmp_path, job):
    with pytest.raises(ValueError):
        gf.fold(job, "2026-10-05", root=tmp_path)


def test_fold_refuses_a_date_that_is_not_a_day(tmp_path):
    with pytest.raises(ValueError):
        gf.fold("J", "yesterday", root=tmp_path)


def test_all_shards_sum_the_counts_across_every_job_file(tmp_path):
    for job, now, n in (("A", DAY1, 2), ("B", DAY2, 1)):
        for _ in range(n):
            gf.record("render_qa", "short_pages", "FAIL", root=tmp_path, now=now)
        gf.fold(job, now.date().isoformat(), root=tmp_path)
    gf.record("ops_check", "work_size", "WARN", root=tmp_path, now=DAY2)
    gf.fold("B", "2026-10-05", root=tmp_path)
    rows = gf.load_shards(root=tmp_path)
    assert gf.shard_summary(rows) == {("ops_check", "work_size", "WARN"): 1,
                                      ("render_qa", "short_pages", "FAIL"): 3}


# ---------- the command line ----------

def _cli(args, root):
    env = dict(os.environ, **{gf.ROOT_ENV: str(root)})
    return subprocess.run([sys.executable, str(ROOT / "tools" / "gate_firings.py"), *args],
                          capture_output=True, text=True, env=env, timeout=60)


def test_the_cli_summary_fold_and_all_shards_print_ascii_only(tmp_path):
    gf.record("render_qa", "short_pages", "FAIL", "pages 3", root=tmp_path, now=DAY1)
    gf.record("render_qa", "short_pages", "FAIL", root=tmp_path, now=DAY2)
    gf.record("ops_check", "work_size", "WARN", "2", root=tmp_path, now=DAY2)
    r = _cli(["--summary"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.isascii() and "render_qa" in r.stdout and "short_pages" in r.stdout
    r = _cli(["--summary", "--since", "2026-10-05"], tmp_path)
    assert r.returncode == 0 and "ops_check" in r.stdout and "pages 3" not in r.stdout
    r = _cli(["--fold", "B11-TEST", "--date", "2026-10-05"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.isascii() and str(_shard(tmp_path, "B11-TEST")) in r.stdout
    assert _shard(tmp_path, "B11-TEST").is_file()
    # a shard edited by hand with a non-ASCII gate name still prints as ASCII
    shard = _shard(tmp_path, "HAND")
    shard.write_text("date,job,gate,rule,level,count\n2026-10-05,HAND,caf\u00e9,r,WARN,4\n", encoding="utf-8")
    r = _cli(["--all-shards"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.isascii() and "render_qa" in r.stdout and "caf" in r.stdout


def test_the_cli_refuses_a_bad_job_name_and_an_empty_command_line(tmp_path):
    r = _cli(["--fold", "../escape"], tmp_path)
    assert r.returncode != 0 and not (tmp_path / "inputs").exists()
    assert _cli([], tmp_path).returncode != 0


def test_the_cli_on_an_empty_root_says_so_and_exits_zero(tmp_path):
    for args in (["--summary"], ["--all-shards"]):
        r = _cli(args, tmp_path)
        assert r.returncode == 0 and "no firings" in r.stdout.lower() and r.stdout.isascii()


# ---------- the two hooks ----------

def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _spy(monkeypatch):
    calls = []
    monkeypatch.setattr(gf, "record", lambda gate, rule, level, detail="", root=None, now=None:
                        calls.append((gate, rule, level, detail)) or True)
    return calls


def _blank_pdf(path, pages=3):
    pypdf = pytest.importorskip("pypdf")
    from wt.pypdf_guard import import_pypdf
    w = import_pypdf().PdfWriter()
    for _ in range(pages):
        w.add_blank_page(612, 792)
    with open(path, "wb") as f:
        w.write(f)


def _qa_inputs(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text("<!-- meta: label=BRIEFING; series=Test; number=1; published=2026-10-05; "
                  "asof=2026-10-05; version=1.0 -->\n# Sample\n\nA plain paragraph.\n\n## Methodology\nx\n",
                  encoding="utf-8")
    pdf = tmp_path / "doc.pdf"
    _blank_pdf(pdf)
    return md, pdf


def test_firing_rows_name_the_results_own_checks_and_never_a_path():
    qa = _load("deliverable_qa_firings", "tools/deliverable_qa.py")
    res = {"lint_fails": ["tile_structure"], "lint_warns": {"figure_scope_words": 2},
           "prose_fails": {"no_dash": 3}, "codename": True, "dashes": 2, "glyph_gaps": ["x U+0001"],
           "hero_ok": False, "stamp_on_cover": False, "page_numbers_ok": False, "contents_ok": False,
           "dark_ok": False, "links_ok": False, "page_budget_ok": False,
           "short_pages": [3, 5], "widowed_headings": [4], "small_text": [(2, 6.8, "x")],
           "orphan_lines": [(1, "afterward.")], "footer_collisions": [(2, "a", "b")],
           "sparse_pages": [3], "broken_words": ["corr", "espondence"],
           "judge_receipt": ["judge_receipt_stale"], "killed": ["C:" "\\secret\\Email.md says x"],
           "locked": [], "quotes": ["quotes_unbound"], "judge_findings_open": ["a", "b"],
           "finding_memo": ["no memo beside D.md"]}
    rows = qa.firing_rows(res)
    got = {(rule, level): detail for rule, level, detail in rows}
    assert got[("tile_structure", "FAIL")] == ""
    assert got[("figure_scope_words", "WARN")] == "2"
    assert got[("no_dash", "FAIL")] == "3"
    assert got[("short_pages", "FAIL")] == "pages 3,5"
    assert got[("sparse_pages", "WARN")] == "pages 3"
    assert got[("judge_receipt", "FAIL")] == "judge_receipt_stale"
    assert got[("quotes", "FAIL")] == "quotes_unbound"
    assert got[("killed", "FAIL")] == "1"
    assert got[("judge_findings_open", "WARN")] == "2"
    assert got[("finding_memo", "WARN")] == "1"
    assert got[("broken_words", "WARN")] == "2"
    for rule in ("codename", "dashes", "glyph_gaps", "hero_ok", "stamp_on_cover", "page_numbers_ok",
                 "contents_ok", "dark_ok", "links_ok", "page_budget_ok", "widowed_headings",
                 "small_text", "orphan_lines", "footer_collisions"):
        assert (rule, "FAIL") in got, rule
    assert ("locked", "FAIL") not in got                               # an empty class is no firing
    assert all(level in ("FAIL", "WARN") for _, level, _ in rows)
    assert not any("secret" in d or "\\" in d or "/" in d for _, _, d in rows)   # counts and page lists only


def test_firing_rows_of_a_clean_result_are_empty():
    qa = _load("deliverable_qa_firings", "tools/deliverable_qa.py")
    clean = {"lint_fails": [], "lint_warns": {}, "prose_fails": {}, "codename": False, "dashes": 0,
             "glyph_gaps": [], "hero_ok": True, "stamp_on_cover": True, "page_numbers_ok": True,
             "contents_ok": None, "dark_ok": None, "links_ok": None, "page_budget_ok": None,
             "short_pages": [], "widowed_headings": [], "small_text": [], "orphan_lines": [],
             "footer_collisions": [], "sparse_pages": [], "broken_words": [], "judge_receipt": None,
             "killed": [], "locked": [], "quotes": None, "judge_findings_open": [], "finding_memo": []}
    assert qa.firing_rows(clean) == []


def test_the_qa_result_records_one_row_per_failing_check_under_the_render_qa_gate(tmp_path, monkeypatch):
    qa = _load("deliverable_qa_hook", "tools/deliverable_qa.py")
    md, pdf = _qa_inputs(tmp_path)
    calls = _spy(monkeypatch)
    res = qa.qa(md, pdf)
    assert res["ok"] is False
    assert calls and all(c[0] == "render_qa" for c in calls)
    seen = {(c[1], c[2]) for c in calls}
    assert ("page_numbers_ok", "FAIL") in seen
    assert ("judge_receipt", "FAIL") in seen
    assert ("sparse_pages", "WARN") in seen


def test_the_qa_hook_changes_neither_the_result_nor_the_printed_report_nor_the_exit_code(
        tmp_path, monkeypatch, capsys):
    qa = _load("deliverable_qa_hook", "tools/deliverable_qa.py")
    md, pdf = _qa_inputs(tmp_path)
    monkeypatch.setattr(gf, "record", lambda *a, **k: True)
    res_a = qa.qa(md, pdf)
    rc_a = qa.main([str(md), str(pdf)])
    out_a = capsys.readouterr().out

    def boom(*a, **k):
        raise RuntimeError("the counter is broken")
    monkeypatch.setattr(gf, "record", boom)
    res_b = qa.qa(md, pdf)
    rc_b = qa.main([str(md), str(pdf)])
    out_b = capsys.readouterr().out
    assert res_a == res_b and rc_a == rc_b == 1 and out_a == out_b and "RENDER QA - FAIL" in out_a


def _fake_checks(oc):
    def noisy():
        oc.warn("one")
        oc.warn("two")

    def broken():
        oc.fail("bad")
        oc.warn("and a warning")

    def quiet():
        oc.ok("fine")
    return [("noisy", noisy), ("quiet", quiet), ("broken", broken)]


def test_ops_check_counts_each_checks_own_warns_and_fails(monkeypatch):
    oc = _load("ops_check_firings", "ops_check.py")
    monkeypatch.setattr(oc, "warnings", [])
    monkeypatch.setattr(oc, "failures", [])
    oc.warn("leftover before any check runs")                 # not attributed to a check
    results = oc.run_checks(_fake_checks(oc))
    assert results == [("noisy", 2, 0), ("quiet", 0, 0), ("broken", 1, 1)]


def test_ops_check_records_one_row_per_check_and_level_with_the_count_as_detail(monkeypatch):
    oc = _load("ops_check_firings", "ops_check.py")
    calls = _spy(monkeypatch)
    oc.record_firings([("noisy", 2, 0), ("quiet", 0, 0), ("broken", 1, 1)])
    assert calls == [("ops_check", "noisy", "WARN", "2"),
                     ("ops_check", "broken", "WARN", "1"),
                     ("ops_check", "broken", "FAIL", "1")]


def test_the_ops_check_hook_changes_neither_the_exit_code_nor_the_printed_report(monkeypatch, capsys):
    oc = _load("ops_check_firings", "ops_check.py")

    def run():
        monkeypatch.setattr(oc, "warnings", [])
        monkeypatch.setattr(oc, "failures", [])
        monkeypatch.setattr(oc, "CHECKS", _fake_checks(oc))
        rc = oc.main([])
        return rc, capsys.readouterr().out

    monkeypatch.setattr(gf, "record", lambda *a, **k: True)
    rc_a, out_a = run()

    def boom(*a, **k):
        raise RuntimeError("the counter is broken")
    monkeypatch.setattr(gf, "record", boom)
    rc_b, out_b = run()
    assert rc_a == rc_b == 1 and out_a == out_b
    assert "1 FAIL: fix before session work." in out_a


def test_ops_check_main_records_through_the_counter_and_returns_zero_on_warns_only(monkeypatch, capsys):
    oc = _load("ops_check_firings", "ops_check.py")
    calls = _spy(monkeypatch)
    monkeypatch.setattr(oc, "warnings", [])
    monkeypatch.setattr(oc, "failures", [])
    monkeypatch.setattr(oc, "CHECKS", [c for c in _fake_checks(oc) if c[0] == "noisy"])
    assert oc.main([]) == 0
    assert "2 WARN: resolve before session end." in capsys.readouterr().out
    assert calls == [("ops_check", "noisy", "WARN", "2")]
    monkeypatch.setattr(oc, "warnings", [])
    monkeypatch.setattr(oc, "CHECKS", [c for c in _fake_checks(oc) if c[0] == "quiet"])
    calls.clear()
    assert oc.main([]) == 0 and calls == []                  # a quiet run records nothing
    assert "All green." in capsys.readouterr().out
