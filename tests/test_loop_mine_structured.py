"""Tests for loop_mine's machine-readable >=2x findings.

loop_mine mines the deltas log PROPOSE-only. This adds a structured surface
-- a pure `mine_findings(deltas)` returning one record per >=2x recurrence --
so the punchlist can ingest the findings without scraping the Markdown bullets.
The Markdown/stdout emission and the LESSON_FIX map stay byte-stable (asserted in
the live smoke, not here); this file pins the pure mining logic.

tools/loops is not a package -> load the module by path, the established repo idiom
(cf. test_cycle_outcome / test_pretooluse_guard). The pure function takes rows in
and returns findings out, so it never reads inputs/ or writes work/.

The one gated surface is deltas-log lesson_types (n>=2). An earlier job retired the
other two: the cycle log's stall_reason (unfilled in 0 of the last 12 rows, so a "recurring stall"
could only be history) and the kickout log's top reason. Both stay out of the pipe -- asserted below.
"""
import importlib.util
import json
import pathlib
import types

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_TOOL = _ROOT / "tools" / "loops" / "loop_mine.py"

_spec = importlib.util.spec_from_file_location("loop_mine", _TOOL)
lm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lm)


def _delta(lt):
    return {"lesson_type": lt}


# A fixture set with a known >=2x recurrence, plus singletons and sentinels
# that must be excluded.
DELTAS = [
    _delta("commit-scope"), _delta("commit-scope"),               # >=2, in LESSON_FIX
    _delta("newfangled-thing"), _delta("newfangled-thing"),
    _delta("newfangled-thing"),                                   # >=2, NOT in LESSON_FIX
    _delta("precondition-unmet"),                                 # singleton -> excluded
    _delta("other"), _delta("other"),                             # sentinel -> excluded
    _delta(""),                                                   # blank -> excluded
]


def test_mine_findings_schema_and_gating():
    findings = lm.mine_findings(DELTAS)
    # exactly the four pinned keys, nothing else
    for f in findings:
        assert set(f.keys()) == {"surface", "key", "count", "standing_fix"}
        assert f["surface"] == "deltas-lesson"
        assert isinstance(f["count"], int) and f["count"] >= 2
    expected = [
        {"surface": "deltas-lesson", "key": "commit-scope", "count": 2,
         "standing_fix": lm.LESSON_FIX["commit-scope"]},
        {"surface": "deltas-lesson", "key": "newfangled-thing", "count": 3,
         "standing_fix": ""},
    ]
    assert findings == expected


def test_standing_fix_empty_when_off_map():
    findings = lm.mine_findings(DELTAS)
    off = next(f for f in findings if f["key"] == "newfangled-thing")
    assert off["standing_fix"] == ""  # not in LESSON_FIX -> empty string, never absent


def test_in_map_finding_carries_its_standing_fix():
    findings = lm.mine_findings(DELTAS)
    on = next(f for f in findings if f["key"] == "commit-scope")
    assert on["standing_fix"] == lm.LESSON_FIX["commit-scope"]
    assert on["standing_fix"]  # non-empty


def test_singletons_and_sentinels_excluded():
    findings = lm.mine_findings(DELTAS)
    keys = {f["key"] for f in findings}
    assert "precondition-unmet" not in keys  # count 1
    assert "other" not in keys               # sentinel
    assert "" not in keys


def test_cycle_stalls_and_kickouts_are_not_in_the_2x_pipe():
    # mine_findings takes the deltas rows only: a stall that recurs in the cycle log is not a
    # finding any more, and the kickout surface never was one.
    import inspect
    assert list(inspect.signature(lm.mine_findings).parameters) == ["deltas"]
    assert all(f["surface"] == "deltas-lesson" for f in lm.mine_findings(DELTAS))


def test_empty_logs_yield_no_findings():
    assert lm.mine_findings([]) == []


def test_main_proposes_no_recurring_stall_and_reads_no_kickout_log(tmp_path, monkeypatch, capsys):
    # Three api-timeout rows would have read "Recurring stall `api-timeout` (x3)", and one kickout
    # row "Top kickout reason ...". The lesson surface still mines.
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "cycle_log.csv").write_text(
        "run_id,stall_reason,start_ts,end_ts\nA,api-timeout,,\nB,api-timeout,,\nC,api-timeout,,\n",
        encoding="utf-8")
    (inputs / "deltas_log.csv").write_text(
        "date,job,lesson_type\n2026-09-01,J1,commit-scope\n2026-09-02,J2,commit-scope\n",
        encoding="utf-8")
    (inputs / "kickout_log.csv").write_text("trace_id,reason\nKO-001,name-only-match\n",
                                            encoding="utf-8")
    out_dir = tmp_path / "work" / "loop_mine"
    monkeypatch.setattr(lm, "paths", types.SimpleNamespace(ROOT=tmp_path, WORK=tmp_path / "work"))
    monkeypatch.setattr(lm, "CYCLE", inputs / "cycle_log.csv")
    monkeypatch.setattr(lm, "DELTAS", inputs / "deltas_log.csv")
    monkeypatch.setattr(lm, "DELTAS_SHARDS", inputs / "deltas")
    monkeypatch.setattr(lm, "OUT", out_dir / "proposals.md")
    monkeypatch.setattr(lm, "FINDINGS", out_dir / "findings.json")
    lm.main()
    out = capsys.readouterr().out
    assert "Recurring stall" not in out and "kickout" not in out.lower()
    assert "From 3 cycle rows + 2 deltas." in out
    assert "Lesson `commit-scope`" in out                       # the lesson surface still mines
    findings = json.loads((out_dir / "findings.json").read_text(encoding="utf-8"))
    assert [f["surface"] for f in findings] == ["deltas-lesson"]


# --- fix-binding date split (PHOENIX Stint C machinery; dates completed 2026-07-23,
# --- every LESSON_FIX binding now carries its recorded landed date) ---

def _dated(lt, d):
    return {"lesson_type": lt, "date": d}


def test_lesson_fix_date_covers_the_whole_fix_map():
    # every standing fix is dated, so no >=2x lesson with a mapped fix falls to the
    # undated hedge branch
    assert set(lm.LESSON_FIX_DATE) == set(lm.LESSON_FIX)
    for d in lm.LESSON_FIX_DATE.values():
        assert len(d) == 10 and d[4] == "-" and d[7] == "-"   # ISO dates only


def test_fix_binding_buckets_strictly_after():
    rows = [_dated("commit-scope", "2026-06-18"), _dated("commit-scope", "2026-06-25"),
            _dated("commit-scope", "2026-07-01"),   # ON the date -> before (strict >)
            _dated("commit-scope", "2026-07-14"),
            _dated("commit-scope", ""),             # undated -> historic (before)
            _dated("premise-unverified", "2026-07-14")]  # other type ignored
    assert lm.fix_binding(rows, "commit-scope", "2026-07-01") == (4, 1)


def test_fix_binding_empty_rows():
    assert lm.fix_binding([], "commit-scope", "2026-07-01") == (0, 0)
