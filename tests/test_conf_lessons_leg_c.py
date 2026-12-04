"""skills as artifacts.

C.1 every skills/*/SKILL.md carries a `## What this misses` section; `tools/sync_skills.py`
    WARNs on one without it (pure predicate, tested on fixtures);
C.2 `skills/<name>/evals/evals.json` for the editorial judge and entity resolution, and the
    runner `tools/skill_evals.py` that checks a set of model replies against each scenario's
    assertions (the assertions are the oracle; the replies come from a Tier 2 run);
C.3 `tools/judge_checker_contract.py` proves the judge skill names every chip, status lead-in
    and section the deliverable checker keys on, and the reverse for chips.
no live data: fixtures inline or under tmp_path; the live skills are read, never written.
"""
import importlib.util
import json
import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(rel, name):
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ss = _load("tools/sync_skills.py", "sync_skills_c")
jc = _load("tools/judge_checker_contract.py", "judge_checker_contract")
se = _load("tools/skill_evals.py", "skill_evals")

SKILLS = sorted(p.parent.name for p in (_ROOT / "skills").glob("*/SKILL.md"))


# ---------------------------------------------------------------- C.1 the section and the WARN

def test_missing_misses_section_is_a_pure_predicate(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    (tmp_path / "a" / "SKILL.md").write_text("# A\n\n## Steps\n\n- one\n\n## What this misses\n\n- x\n", encoding="utf-8")
    (tmp_path / "b" / "SKILL.md").write_text("# B\n\n## Steps\n\n- one\n", encoding="utf-8")
    assert ss.missing_misses_section([tmp_path / "a", tmp_path / "b"]) == ["b"]
    assert ss.missing_misses_section([tmp_path / "a"]) == []


def test_misses_section_must_be_the_last_h2_with_lines(tmp_path):
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "SKILL.md").write_text("# C\n\n## What this misses\n\n- x\n\n## Later\n\ntext\n", encoding="utf-8")
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "SKILL.md").write_text("# D\n\n## What this misses\n\n", encoding="utf-8")
    assert ss.missing_misses_section([tmp_path / "c", tmp_path / "d"]) == ["c", "d"]


def test_every_live_skill_carries_the_section():
    dirs = [_ROOT / "skills" / s for s in SKILLS]
    assert ss.missing_misses_section(dirs) == []


# ---------------------------------------------------------------- C.3 the contract check

def test_contract_is_clean_on_the_live_pair():
    drift = jc.check(_ROOT / "skills" / "lt-editorial-judge" / "SKILL.md")
    assert drift == [], drift


def test_contract_names_a_chip_the_skill_drops(tmp_path):
    live = (_ROOT / "skills" / "lt-editorial-judge" / "SKILL.md").read_text(encoding="utf-8")
    broken = live.replace("**Summary**", "**Digest**")
    p = tmp_path / "SKILL.md"
    p.write_text(broken, encoding="utf-8")
    drift = jc.check(p)
    assert any("Summary" in d for d in drift), drift


def test_contract_names_a_section_the_skill_drops(tmp_path):
    live = (_ROOT / "skills" / "lt-editorial-judge" / "SKILL.md").read_text(encoding="utf-8")
    broken = live.replace("Previously reported", "Prior coverage")
    p = tmp_path / "SKILL.md"
    p.write_text(broken, encoding="utf-8")
    drift = jc.check(p)
    assert any("Previously reported" in d for d in drift), drift


def test_contract_vocabulary_is_read_from_the_checker_not_typed():
    vocab = jc.checker_vocabulary()
    assert "Summary" in vocab["chips"] and "Primary" in vocab["chips"]
    assert "Not established" in vocab["status_leadins"]
    assert any("previously reported" in s.lower() for s in vocab["sections"])
    assert "judge_skill_blob" in vocab["receipt_fields"]


# ---------------------------------------------------------------- C.2 the evals and the runner

EVAL_SKILLS = sorted(p.parent.parent.name for p in (_ROOT / "skills").glob("*/evals/evals.json"))


def test_the_three_eval_sets_are_found():
    # Globbed since an earlier job added terminal-jobs, so a new set is held
    # to the same shape without anyone remembering to list it here.
    assert {"lt-editorial-judge", "lt-entity-resolution",
            "lt-terminal-jobs"} <= set(EVAL_SKILLS)


@pytest.mark.parametrize("skill", EVAL_SKILLS)
def test_evals_file_has_five_to_forty_well_formed_scenarios(skill):
    # A set holds five to forty scenarios. The ceiling leaves room for a new standing rule to get
    # its scenario without retiring one that still guards an older failure, and for a fault the
    # judge could have caught from the text to become a scenario.
    path = _ROOT / "skills" / skill / "evals" / "evals.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["skill"] == skill
    scen = data["scenarios"]
    assert 5 <= len(scen) <= 40
    ids = [s["id"] for s in scen]
    assert len(ids) == len(set(ids))
    for s in scen:
        assert s["prompt"].strip() and s["assertions"]
        for f in s.get("files", []):
            assert (_ROOT / f).is_file(), f
        for a in s["assertions"]:
            assert a["kind"] in se.ASSERTION_KINDS, a
        assert s["source"]                       # the real past call it was drawn from


def test_runner_checks_replies_against_assertions(tmp_path):
    evals = {"skill": "x", "scenarios": [
        {"id": "s1", "source": "test", "prompt": "p", "assertions": [
            {"kind": "contains", "value": "hold"},
            {"kind": "not_contains", "value": "ship it"},
            {"kind": "regex", "value": "L\\d+"},
            {"kind": "tally", "value": {"hold": 1}}]},
        {"id": "s2", "source": "test", "prompt": "p", "assertions": [
            {"kind": "verdict", "value": "DISTINCT"}]},
    ]}
    ep = tmp_path / "evals.json"
    ep.write_text(json.dumps(evals), encoding="utf-8")
    rd = tmp_path / "replies"; rd.mkdir()
    (rd / "s1.md").write_text("FINDINGS: 1. doc L12. hold. bad.\nTALLY: verdicts=1 publish=0 revise=0 hold=1\n", encoding="utf-8")
    (rd / "s2.md").write_text("VERDICT: DISTINCT\nrationale: two PFIDs\n", encoding="utf-8")
    report = se.run(ep, rd)
    assert report["passed"] == 2 and report["failed"] == 0 and report["missing"] == []
    (rd / "s2.md").write_text("VERDICT: SAME\n", encoding="utf-8")
    report = se.run(ep, rd)
    assert report["failed"] == 1 and report["results"]["s2"]["ok"] is False
    assert "DISTINCT" in report["results"]["s2"]["failures"][0]


def test_runner_reports_a_missing_reply_as_missing_never_as_pass(tmp_path):
    evals = {"skill": "x", "scenarios": [{"id": "only", "source": "t", "prompt": "p",
                                          "assertions": [{"kind": "contains", "value": "x"}]}]}
    ep = tmp_path / "evals.json"
    ep.write_text(json.dumps(evals), encoding="utf-8")
    (tmp_path / "replies").mkdir()
    report = se.run(ep, tmp_path / "replies")
    assert report["missing"] == ["only"] and report["passed"] == 0


def test_runner_prints_prompts_for_the_tier2_run(capsys):
    se.main(["--skill", "lt-entity-resolution", "--print-prompts"])
    out = capsys.readouterr().out
    assert "### " in out
