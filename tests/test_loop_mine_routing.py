"""The routing-bug trigger.

the model-routing rule said "a few of those move the assignment up" and set no number. Intelligent AI Delegation
(arXiv 2602.11865) proposes circuit breakers that revoke a delegate's latitude when its record drops.
Two `routing-bug` deltas rows whose jobs share a cycle-log capability print a WARN: route that class one
tier up until the maintainer resets it. A reset is a row the maintainer writes in inputs/routing_resets.csv (date, capability,
by, note); rows dated on or before the latest reset in a capability no longer count. A row whose job
logs no capability counts under `unclassed`, and the WARN says so. PROPOSE-only: the WARN
routes, and changes no tier and no skill. Frozen synthetic rows only.

tools/loops is not a package -> load by path (the established repo idiom).
"""
import importlib.util
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("loop_mine_routing", _ROOT / "tools" / "loops" / "loop_mine.py")
lm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lm)

CAP = "court-and-registry-retrieval"
CYCLE = [{"job": "LEG-A", "capability": CAP}, {"job": "LEG-B", "capability": CAP},
         {"job": "LEG-C", "capability": "evidence-package"}, {"job": "LEG-D", "capability": CAP}]


def _bug(job, date="2026-10-20", typ="routing-bug"):
    return {"date": date, "job": job, "lesson_type": typ, "delta": "a leg's result needed rework"}


def _reset(capability=CAP, date="2026-10-22"):
    return {"date": date, "capability": capability, "by": "the maintainer", "note": "reviewed the two legs"}


def test_two_routing_bugs_in_one_capability_warn():
    got = lm.routing_warnings([_bug("LEG-A"), _bug("LEG-B")], CYCLE, [])
    assert len(got) == 1
    w = got[0]
    assert w.startswith("WARN routing-bug x2 in %s: route it one tier up until the maintainer resets it" % CAP)
    assert "LEG-A, LEG-B" in w and "inputs/routing_resets.csv" in w


def test_one_bug_or_two_in_different_capabilities_or_other_lessons_stay_quiet():
    assert lm.routing_warnings([_bug("LEG-A")], CYCLE, []) == []
    assert lm.routing_warnings([_bug("LEG-A"), _bug("LEG-C")], CYCLE, []) == []
    assert lm.routing_warnings([_bug("LEG-A"), _bug("LEG-B", typ="premise-unverified")], CYCLE, []) == []


def test_two_bugs_from_one_job_count_twice():
    # a job that logged two rows in one class had two results reworked
    assert lm.routing_warnings([_bug("LEG-A"), _bug("LEG-A", "2026-10-21")], CYCLE, [])[0].startswith(
        "WARN routing-bug x2")


def test_a_reset_after_the_rows_silences_them_and_later_rows_count_afresh():
    rows = [_bug("LEG-A"), _bug("LEG-B")]
    assert lm.routing_warnings(rows, CYCLE, [_reset()]) == []
    rows.append(_bug("LEG-D", "2026-10-23"))
    assert lm.routing_warnings(rows, CYCLE, [_reset()]) == []
    rows.append(_bug("LEG-A", "2026-10-24"))
    got = lm.routing_warnings(rows, CYCLE, [_reset()])
    assert len(got) == 1 and "x2" in got[0] and "LEG-D, LEG-A" in got[0]


def test_a_row_on_the_reset_date_does_not_count_and_the_latest_reset_rules():
    rows = [_bug("LEG-A", "2026-10-22"), _bug("LEG-B", "2026-10-22")]
    assert lm.routing_warnings(rows, CYCLE, [_reset()]) == []
    # rows between an older reset and the latest one: the older alone would let them count
    rows = [_bug("LEG-A", "2026-10-23"), _bug("LEG-B", "2026-10-24")]
    assert len(lm.routing_warnings(rows, CYCLE, [_reset(date="2026-10-01")])) == 1
    # in either order: the file is the maintainer's and its rows need not be sorted
    assert lm.routing_warnings(rows, CYCLE, [_reset(date="2026-10-01"), _reset(date="2026-10-24")]) == []
    assert lm.routing_warnings(rows, CYCLE, [_reset(date="2026-10-24"), _reset(date="2026-10-01")]) == []


def test_a_reset_in_another_capability_silences_nothing():
    got = lm.routing_warnings([_bug("LEG-A"), _bug("LEG-B")], CYCLE, [_reset("evidence-package")])
    assert len(got) == 1


def test_rows_whose_jobs_log_no_capability_count_as_unclassed_and_the_warn_says_so():
    got = lm.routing_warnings([_bug("SAMPLE-ONE"), _bug("NO-SAMPLE-TWO")], CYCLE, [])
    assert len(got) == 1
    assert got[0].startswith("WARN routing-bug x2 in unclassed")
    assert "no capability in inputs/cycle_log.csv" in got[0]
    assert lm.routing_warnings([_bug("SAMPLE-ONE"), _bug("NO-SAMPLE-TWO")], CYCLE,
                               [_reset("unclassed")]) == []


def test_a_job_takes_its_latest_cycle_row_capability():
    cycle = [{"job": "LEG-X", "capability": "evidence-package"}, {"job": "LEG-X", "capability": CAP}]
    got = lm.routing_warnings([_bug("LEG-X"), _bug("LEG-A")], cycle + CYCLE, [])
    assert len(got) == 1 and CAP in got[0]


def test_main_prints_the_warn_and_writes_it_to_the_proposals(tmp_path, monkeypatch, capsys):
    deltas = tmp_path / "deltas"
    deltas.mkdir()
    (deltas / "J.csv").write_text(
        "date,job,lesson_type,delta,source,red_before,green_after\n"
        "2026-10-20,LEG-A,routing-bug,a leg result needed rework,s,RED x,GREEN y\n"
        "2026-10-21,LEG-B,routing-bug,a leg result needed rework,s,RED x,GREEN y\n", encoding="utf-8")
    cycle = tmp_path / "cycle_log.csv"
    cycle.write_text("run_id,job,capability\nR1,LEG-A,%s\nR2,LEG-B,%s\n" % (CAP, CAP), encoding="utf-8")
    monkeypatch.setattr(lm, "CYCLE", cycle)
    monkeypatch.setattr(lm, "DELTAS", tmp_path / "absent.csv")
    monkeypatch.setattr(lm, "DELTAS_SHARDS", deltas)
    monkeypatch.setattr(lm, "RESETS", tmp_path / "routing_resets.csv")   # the maintainer's file, absent
    monkeypatch.setattr(lm, "OUT", tmp_path / "out" / "proposals.md")
    monkeypatch.setattr(lm, "FINDINGS", tmp_path / "out" / "findings.json")
    monkeypatch.setattr(lm, "judge_finding_lines", lambda: [])
    lm.main()
    out = capsys.readouterr().out
    assert "WARN routing-bug x2 in %s" % CAP in out
    assert "WARN routing-bug x2" in (tmp_path / "out" / "proposals.md").read_text(encoding="utf-8")
    (tmp_path / "routing_resets.csv").write_text("date,capability,by,note\n2026-10-22,%s,the maintainer,read\n" % CAP,
                                                 encoding="utf-8")
    lm.main()
    assert "WARN routing-bug" not in capsys.readouterr().out


