"""the trigger eval for five Latent Trace skills.

`tools/skill_triggers.py` stages the committed prompts (five that should load each skill, three near misses that
should not, and a known-answer probe first), builds each headless run's command with every write, shell and web tool
denied, and scores the stream-json logs: hit rate, false-trigger rate, and the skill that loaded instead on each miss.
A probe that missed voids the scores, and a run that never reached the model is an error, never a miss.
no live data: the committed prompts file and logs built under tmp_path; no session runs here.
"""
import importlib.util
import json
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]
PROMPTS = _ROOT / "tests" / "fixtures" / "skill_triggers" / "prompts.json"

_spec = importlib.util.spec_from_file_location("skill_triggers", _ROOT / "tools" / "skill_triggers.py")
st = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(st)

FIVE = ["lt-terminal-jobs", "lt-entity-resolution", "lt-editorial-judge",
        "lt-graph-mutation", "lt-research-triage"]


def _log(path, skills=(), error=None):
    """A stream-json log: init, one assistant message per Skill call, then the result."""
    lines = [{"type": "system", "subtype": "init", "model": "test-model", "skills": []}]
    for s in skills:
        lines.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Skill", "input": {"skill": "vendor-skills:" + s}}]}})
    lines.append({"type": "result", "subtype": "success", "is_error": bool(error), "result": error or "done"})
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")


def _two_skill_prompts():
    return {"probe": {"skill": "a", "prompt": "use a"},
            "skills": {"a": {"should": ["a1", "a2"], "near": ["an1"]},
                       "b": {"should": ["b1"], "near": ["bn1", "bn2"]}}}


# ---------------------------------------------------------------- the committed prompts

def test_the_committed_prompts_cover_five_skills_five_should_and_three_near_misses():
    prompts = st.load_prompts(PROMPTS)
    assert st.problems(prompts) == []
    assert sorted(prompts["skills"]) == sorted(FIVE)
    assert sum(len(v["should"]) + len(v["near"]) for v in prompts["skills"].values()) == 40


def test_problems_names_a_short_list_and_a_repeated_prompt():
    prompts = {"probe": {"skill": "lt-terminal-jobs", "prompt": "p"},
               "skills": {s: {"should": ["x %s %d" % (s, i) for i in range(5)],
                              "near": ["y %s %d" % (s, i) for i in range(3)]} for s in FIVE}}
    prompts["skills"][FIVE[0]]["near"] = ["only one"]
    prompts["skills"][FIVE[1]]["should"][1] = prompts["skills"][FIVE[1]]["should"][0]
    found = " ".join(st.problems(prompts))
    assert FIVE[0] in found and "near" in found
    assert "repeated" in found


# ---------------------------------------------------------------- the plan and the command

def test_the_plan_puts_the_probe_first_then_every_prompt_once():
    plan = st.plan(st.load_prompts(PROMPTS))
    assert plan[0]["kind"] == "probe" and plan[0]["skill"] == "lt-terminal-jobs"
    rest = plan[1:]
    assert len(rest) == 40 and len({r["id"] for r in plan}) == 41
    assert {r["kind"] for r in rest} == {"should", "near"}


def test_the_command_denies_writes_shells_and_the_web_and_saves_no_session():
    cmd = st.command({"id": "x", "prompt": "hello"}, store_dir="C:" "/store/plugin")
    assert cmd[:3] == ["claude", "-p", "hello"]
    for flag in ("--no-session-persistence", "--strict-mcp-config", "--verbose"):
        assert flag in cmd
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert cmd[cmd.index("--plugin-dir") + 1] == "C:" "/store/plugin"
    denied = cmd[cmd.index("--disallowedTools") + 1:]
    for tool in ("Bash", "PowerShell", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch", "Agent"):
        assert tool in denied
    assert not any("dangerously" in c or "bypass" in c for c in cmd)


# ---------------------------------------------------------------- reading and scoring the logs

def test_skills_loaded_reads_the_skill_calls_without_their_plugin_prefix(tmp_path):
    _log(tmp_path / "r.jsonl", skills=["lt-graph-mutation", "lt-entity-resolution"])
    lines = (tmp_path / "r.jsonl").read_text(encoding="utf-8").splitlines()
    assert st.skills_loaded(lines) == ["lt-graph-mutation", "lt-entity-resolution"]


def test_score_counts_hits_false_triggers_and_what_loaded_instead(tmp_path):
    plan = st.plan(_two_skill_prompts())
    ids = {r["prompt"]: r["id"] for r in plan}
    logs = tmp_path / "logs"
    logs.mkdir()
    _log(logs / ("%s.jsonl" % st.safe(ids["use a"])), skills=["a"])
    _log(logs / ("%s.jsonl" % st.safe(ids["a1"])), skills=["a"])
    _log(logs / ("%s.jsonl" % st.safe(ids["a2"])), skills=["b"])          # a miss: b loaded instead
    _log(logs / ("%s.jsonl" % st.safe(ids["an1"])), skills=["a"])         # a false trigger
    _log(logs / ("%s.jsonl" % st.safe(ids["b1"])), skills=[])             # a miss: nothing loaded
    _log(logs / ("%s.jsonl" % st.safe(ids["bn1"])), skills=[])
    _log(logs / ("%s.jsonl" % st.safe(ids["bn2"])), skills=["a"])
    s = st.score(plan, logs)
    assert s["probe"] == "hit" and not s["void"]
    assert (s["skills"]["a"]["hits"], s["skills"]["a"]["should"]) == (1, 2)
    assert (s["skills"]["a"]["false_triggers"], s["skills"]["a"]["near"]) == (1, 1)
    assert s["skills"]["a"]["misses"] == [(ids["a2"], ["b"])]
    assert s["skills"]["b"]["misses"] == [(ids["b1"], [])]
    assert s["skills"]["b"]["false_triggers"] == 0


def test_a_run_that_used_up_its_turns_is_scored_and_an_empty_log_is_an_error(tmp_path):
    p = tmp_path / "r.jsonl"
    _log(p, skills=["lt-graph-mutation"])
    lines = [ln.replace('"is_error": false', '"is_error": true').replace('"subtype": "success"',
                                                                           '"subtype": "error_max_turns"')
             for ln in p.read_text(encoding="utf-8").splitlines()]
    assert st.run_error(lines) is None                          # the skill loaded, then the turns ran out
    assert st.skills_loaded(lines) == ["lt-graph-mutation"]
    assert st.run_error([]) is not None                         # the session never started


def test_a_cached_probe_that_missed_stops_a_rerun_before_any_paid_prompt(tmp_path, monkeypatch):
    out = tmp_path / "out"
    (out / "logs").mkdir(parents=True)
    _log(out / "logs" / "probe.jsonl", skills=[])       # a finished run that loaded nothing
    monkeypatch.setattr(st, "store_plugin_dir", lambda: "C:" "/store/plugin")
    calls = []
    monkeypatch.setattr(st.subprocess, "run", lambda *a, **k: calls.append(a))
    assert st.main(["run", "--out", str(out)]) == 1
    assert calls == []


def test_a_missed_probe_voids_the_scores_and_a_failed_run_is_an_error(tmp_path):
    plan = st.plan(_two_skill_prompts())
    logs = tmp_path / "logs"
    logs.mkdir()
    _log(logs / ("%s.jsonl" % st.safe(plan[0]["id"])), skills=[])
    _log(logs / ("%s.jsonl" % st.safe(plan[1]["id"])), error="Failed to authenticate: OAuth session expired")
    s = st.score(plan, logs)
    assert s["probe"] == "miss" and s["void"]
    assert plan[1]["id"] in s["errors"]
    assert s["skills"]["a"]["should"] == 0          # an error is not scored as a miss
    assert any(r["id"] in s["unrun"] for r in plan[2:])
    text = "\n".join(st.report(s))
    assert "VOID" in text
