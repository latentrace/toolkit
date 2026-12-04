"""the skill evals become a gate with a memory.

the job's brief, adoptions 1, 2, 3 and 6:
  - repeats: `<id>.<n>.md` replies are scored together and a scenario that passes some runs and
    fails others is UNSTABLE, never a pass;
  - the gate: an edited skill's replies against the HEAD skill's, Self-Harness's acceptance rule
    (held-in rises, nothing drops) with SkillOpt-Sleep's per-scenario no-regression;
  - the ledger: one append-only row per recorded run in inputs/skill_impact.csv, vocab-guarded;
  - clean-room staging: the skill, the fixtures and one prompt per scenario in a directory the run
    reads instead of the repository;
  - ops_check WARNs when a skill with evals has text no recorded run measured.
no live data: every file under tmp_path; the live ledger and skills are never written.
"""
import csv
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


se = _load("tools/skill_evals.py", "skill_evals_gate")
oc = _load("ops_check.py", "ops_check_skill_evals")

EVALS = {"skill": "x", "scenarios": [
    {"id": "a", "source": "t", "prompt": "p", "assertions": [{"kind": "contains", "value": "yes"}]},
    {"id": "b", "source": "t", "prompt": "p", "assertions": [{"kind": "contains", "value": "yes"}]},
    {"id": "c", "source": "t", "prompt": "p", "files": ["fx/one.txt"],
     "assertions": [{"kind": "contains", "value": "yes"}]},
]}


def _evals(tmp_path):
    p = tmp_path / "evals.json"
    p.write_text(json.dumps(EVALS), encoding="utf-8")
    return p


def _replies(tmp_path, name, spec):
    """spec: {scenario id: list of reply texts}; one text writes <id>.md, more write <id>.<n>.md, each
    repeat closed by its own run line so the repeats are independent replies, as a real room's are
    (`["yes"] * 3` written as three copies reads IDENTICAL). `_copies` writes copies."""
    d = tmp_path / name
    d.mkdir()
    for sid, texts in spec.items():
        if len(texts) == 1:
            (d / (sid + ".md")).write_text(texts[0], encoding="utf-8")
        else:
            for n, t in enumerate(texts, 1):
                (d / ("%s.%d.md" % (sid, n))).write_text("%s\n(run %d)\n" % (t, n), encoding="utf-8")
    return d


# ---------------------------------------------------------------- repeats

def test_the_module_doc_states_the_current_scenario_cap():
    # the cap is thirty-four
    doc = " ".join(se.__doc__.split())
    assert "five to thirty-four scenarios" in doc
    assert "five to twelve" not in doc and "eight until" not in doc and "five to twenty-four" not in doc
    assert "five to thirty-two" not in doc


def test_repeats_score_together_and_a_split_scenario_is_unstable(tmp_path):
    ep = _evals(tmp_path)
    rd = _replies(tmp_path, "r", {"a": ["yes", "yes", "yes"], "b": ["yes", "no", "yes"],
                                  "c": ["no", "no", "no"]})
    rep = se.run(ep, rd)
    assert rep["results"]["a"]["passes"] == 3 and rep["results"]["a"]["k"] == 3
    assert rep["results"]["a"]["ok"] is True
    assert rep["results"]["b"]["passes"] == 2 and rep["results"]["b"]["ok"] is False
    assert rep["unstable"] == ["b"]
    assert rep["passed"] == 1 and rep["failed"] == 2


def test_a_reply_named_like_another_scenario_is_not_counted(tmp_path):
    ep = _evals(tmp_path)
    rd = _replies(tmp_path, "r", {"a": ["yes"], "ab": ["no"], "b": ["yes"], "c": ["yes"]})
    rep = se.run(ep, rd)
    assert rep["results"]["a"]["k"] == 1 and rep["passed"] == 3


# ---------------------------------------------------------------- identical repeats (2026-11-22)
# the first HEAD room copied one answer
# into every repeat (34 of 34 scenarios identical) and read 99/99 with nothing unstable; independent repeats
# of the same skill read 84/99 with 12 unstable. A copy, a cached response or a stub repeats one draw, so it
# says nothing about run-to-run variance: such a scenario is flagged IDENTICAL, never a stable pass.

def _copies(tmp_path, name, spec):
    """spec: {scenario id: (text, k)}; writes k byte-identical repeats per scenario, the F1 room's shape."""
    d = tmp_path / name
    d.mkdir()
    for sid, (text, k) in spec.items():
        for n in range(1, k + 1):
            (d / ("%s.%d.md" % (sid, n))).write_bytes(text.encode("utf-8"))
    return d


def _independent(tmp_path, name, spec):
    """spec: {scenario id: list of reply texts}, written byte for byte as <id>.<n>.md."""
    d = tmp_path / name
    d.mkdir()
    for sid, texts in spec.items():
        for n, t in enumerate(texts, 1):
            (d / ("%s.%d.md" % (sid, n))).write_bytes(t.encode("utf-8"))
    return d


def test_a_copied_room_hides_the_split_an_independent_room_shows(tmp_path):
    """The known answer: three independent repeats of b split 2/3; the room that copied repeat 1 into
    every file read 3/3 ok on HEAD's scorer. The copied room is flagged on every scenario."""
    ev = _evals(tmp_path)
    draws = {"a": ["yes, one", "yes, two", "yes, three"], "b": ["yes, one", "no, two", "yes, three"],
             "c": ["no, one", "no, two", "no, three"]}
    independent = se.run(ev, _independent(tmp_path, "independent", draws))
    assert independent["unstable"] == ["b"] and independent["identical"] == []
    assert independent["results"]["a"]["ok"] is True and independent["results"]["a"]["distinct"] == 3
    copied = se.run(ev, _copies(tmp_path, "copied", {sid: (t[0], 3) for sid, t in draws.items()}))
    assert copied["identical"] == ["a", "b", "c"]
    for sid in "abc":
        r = copied["results"][sid]
        assert (r["ok"], r["identical"], r["distinct"], r["k"]) == (False, True, 1, 3), (sid, r)
    assert copied["passed"] == 0 and copied["failed"] == 3


def test_one_repeat_copied_is_flagged_and_a_line_ending_is_no_difference(tmp_path):
    rd = _independent(tmp_path, "r", {"a": ["yes, one", "yes, one", "yes, two"],
                                      "b": ["yes\r\nthree\r\n", "yes\nthree", "yes, four"],
                                      "c": ["yes, five", "yes, six", "yes, seven"]})
    rep = se.run(_evals(tmp_path), rd)
    assert rep["identical"] == ["a", "b"]
    assert rep["results"]["a"]["distinct"] == 2 and rep["results"]["a"]["ok"] is False
    assert rep["results"]["b"]["distinct"] == 2 and rep["results"]["b"]["ok"] is False
    assert rep["results"]["c"]["ok"] is True and rep["results"]["c"]["identical"] is False


def test_a_single_reply_makes_no_repeat_claim_and_is_not_flagged(tmp_path):
    rep = se.run(_evals(tmp_path), _replies(tmp_path, "r", {"a": ["yes"], "b": ["yes"], "c": ["no"]}))
    assert rep["identical"] == [] and rep["passed"] == 2
    assert rep["results"]["a"]["identical"] is False and rep["results"]["a"]["distinct"] == 1


def test_gate_is_incomplete_when_either_side_holds_identical_repeats(tmp_path):
    """On HEAD's scorer a copied 0/3 read as a clean HEAD failure, so the edit's rise read ACCEPT."""
    ev = _evals(tmp_path)
    copied = se.run(ev, _copies(tmp_path, "copied", {"a": ("no", 3), "b": ("yes", 3), "c": ("yes", 3)}))
    fresh = se.run(ev, _independent(tmp_path, "fresh", {sid: ["yes, one", "yes, two", "yes, three"]
                                                       for sid in "abc"}))
    for base, new in ((copied, fresh), (fresh, copied)):
        g = se.gate(base, new)
        assert g["verdict"] == "INCOMPLETE", g
        assert any("identical repeats" in r and "a, b, c" in r for r in g["reasons"]), g["reasons"]
    assert se.gate(copied, fresh, held_in=["a"])["verdict"] == "INCOMPLETE"


def test_effect_reads_identical_repeats_as_incomplete_never_as_measuring_nothing(tmp_path):
    """Stub copies scored as repeats are identical, so the run is incomplete; it is not an effect and not a
    scenario measuring nothing."""
    ev = _evals(tmp_path)
    on = se.run(ev, _independent(tmp_path, "on", {sid: ["yes, one", "yes, two", "yes, three"] for sid in "abc"}))
    off = se.run(ev, _copies(tmp_path, "off", {"a": ("yes", 3), "b": ("no", 3), "c": ("no", 3)}))
    e = se.effect(on, off)
    assert {r["id"]: r["class"] for r in e["rows"]} == {"a": "incomplete", "b": "incomplete", "c": "incomplete"}
    assert e["measuring"] == 0
    assert [n for n in e["notes"] if "identical repeats" in n and "without the skill" in n], e["notes"]
    e2 = se.effect(off, on)
    assert all(r["class"] == "incomplete" for r in e2["rows"])


def test_record_refuses_identical_repeats_on_either_side_and_leaves_the_ledger_byte_identical(
        tmp_path, monkeypatch, capsys):
    impact, _ = _main_env(tmp_path, monkeypatch)
    before = impact.read_bytes()
    copied = _copies(tmp_path, "copied", {"a": ("yes", 3), "b": ("yes", 3), "c": ("yes", 3)})
    fresh = _independent(tmp_path, "fresh", {sid: ["yes, one", "yes, two", "yes, three"] for sid in "abc"})
    rc = se.main(["--skill", "x", "--replies", str(copied), "--record", "--decision", "baseline",
                  "--ledger", str(impact)])
    out = capsys.readouterr().out
    assert rc == 2 and "REFUSED" in out and "identical repeats" in out, out
    assert "SKILL EVALS x: 0 passed, 3 failed (0 unstable, 3 identical), 0 missing" in out
    assert "[IDENTICAL 3/3, 1 distinct] a" in out
    rc = se.main(["--skill", "x", "--replies", str(fresh), "--baseline", str(copied), "--record",
                  "--decision", "rejected", "--by", "the maintainer", "--pattern", "p", "--ledger", str(impact)])
    out = capsys.readouterr().out
    assert rc == 2 and "REFUSED" in out and "GATE INCOMPLETE" in out, out
    assert impact.read_bytes() == before
    assert se.main(["--skill", "x", "--replies", str(copied)]) == 1


def test_the_staged_readmes_and_the_module_doc_state_the_independent_repeat_rule():
    for readme in (se.STAGE_README, se.NO_SKILL_README):
        flat = " ".join(readme.split())
        assert "never copy" in flat and "identical" in flat, flat
    doc = " ".join(se.__doc__.split())
    assert "IDENTICAL" in doc and "repeats one draw" in doc


# ---------------------------------------------------------------- the gate

def _rep(tmp_path, name, spec):
    return se.run(_evals(tmp_path), _replies(tmp_path, name, spec))


def test_gate_accepts_a_held_in_rise_with_nothing_dropped(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["no"] * 3})
    new = _rep(tmp_path, "new", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3})
    g = se.gate(base, new, held_in=["c"])
    assert g["verdict"] == "ACCEPT", g
    assert g["held_in_before"] == (0, 3) and g["held_in_after"] == (3, 3)
    assert g["held_out_before"] == (6, 6) and g["held_out_after"] == (6, 6)


def test_gate_rejects_a_trade_off_even_when_the_total_rises(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["yes"] * 3, "b": ["no"] * 3, "c": ["no"] * 3})
    new = _rep(tmp_path, "new", {"a": ["yes", "no", "yes"], "b": ["yes"] * 3, "c": ["yes"] * 3})
    g = se.gate(base, new, held_in=["c"])
    assert g["verdict"] == "REJECT"
    assert any("a" in r and "dropped" in r for r in g["reasons"]), g["reasons"]


def test_gate_rejects_when_the_held_in_scenario_does_not_rise(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["no"] * 3})
    new = _rep(tmp_path, "new", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["no"] * 3})
    g = se.gate(base, new, held_in=["c"])
    assert g["verdict"] == "REJECT"
    assert any("held-in" in r for r in g["reasons"])


def test_gate_with_nothing_held_in_and_nothing_moved_holds_without_claiming_a_gain(tmp_path):
    spec = {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3}
    g = se.gate(_rep(tmp_path, "base", spec), _rep(tmp_path, "new", spec))
    assert g["verdict"] == "HOLDS"


def test_gate_notes_a_held_in_scenario_already_green_on_head(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["yes"] * 3, "b": ["no"] * 3, "c": ["yes"] * 3})
    new = _rep(tmp_path, "new", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3})
    g = se.gate(base, new, held_in=["b", "c"])
    assert g["verdict"] == "ACCEPT"
    assert any("c" in n and "HEAD" in n for n in g["notes"]), g["notes"]


def test_gate_is_incomplete_when_a_reply_is_missing(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["yes"], "b": ["yes"], "c": ["no"]})
    new = _rep(tmp_path, "new", {"a": ["yes"], "c": ["yes"]})
    assert se.gate(base, new, held_in=["c"])["verdict"] == "INCOMPLETE"


def test_gate_refuses_an_unknown_held_in_id(tmp_path):
    spec = {"a": ["yes"], "b": ["yes"], "c": ["yes"]}
    with pytest.raises(ValueError):
        se.gate(_rep(tmp_path, "base", spec), _rep(tmp_path, "new", spec), held_in=["zzz"])


# A held-out rise
# from a scenario UNSTABLE on the HEAD skill (0 < passes < k) is HEAD variance, not a gain, and such
# rises alone do not read ACCEPT.

def _variance_notes(g, sid):
    return [n for n in g["notes"] if n.startswith(sid + " rose from ") and "HEAD variance" in n]


def test_gate_holds_when_the_only_rise_is_head_variance(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["yes", "no", "yes"], "b": ["yes"] * 3, "c": ["yes"] * 3})
    new = _rep(tmp_path, "new", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3})
    g = se.gate(base, new)
    assert g["verdict"] == "HOLDS", g
    assert g["variance"] == ["a"]
    assert _variance_notes(g, "a"), g["notes"]
    assert "2/3 to 3/3" in _variance_notes(g, "a")[0]


def test_gate_accepts_a_rise_from_a_clean_head_failure_with_nothing_held_in(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["no"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3})
    new = _rep(tmp_path, "new", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3})
    g = se.gate(base, new)
    assert g["verdict"] == "ACCEPT", g
    assert g.get("variance", []) == []
    assert not any("HEAD variance" in n for n in g["notes"]), g["notes"]


def test_gate_accepts_a_clean_rise_and_names_the_variance_rise_beside_it(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["no"] * 3, "b": ["no", "yes", "yes"], "c": ["yes"] * 3})
    new = _rep(tmp_path, "new", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3})
    g = se.gate(base, new)
    assert g["verdict"] == "ACCEPT", g
    assert g["variance"] == ["b"]
    assert _variance_notes(g, "b"), g["notes"]
    assert not _variance_notes(g, "a"), g["notes"]


def test_gate_with_a_held_in_rise_accepts_and_notes_held_out_variance(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["yes"] * 3, "b": ["yes", "yes", "no"], "c": ["no"] * 3})
    new = _rep(tmp_path, "new", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3})
    g = se.gate(base, new, held_in=["c"])
    assert g["verdict"] == "ACCEPT", g
    assert g["variance"] == ["b"]
    assert _variance_notes(g, "b"), g["notes"]


def test_gate_rejects_a_drop_even_when_head_was_unstable_on_that_scenario(tmp_path):
    base = _rep(tmp_path, "base", {"a": ["yes", "no", "yes"], "b": ["yes"] * 3, "c": ["yes"] * 3})
    new = _rep(tmp_path, "new", {"a": ["no", "no", "yes"], "b": ["yes"] * 3, "c": ["yes"] * 3})
    g = se.gate(base, new)
    assert g["verdict"] == "REJECT", g
    assert any("dropped" in r and "a" in r for r in g["reasons"]), g["reasons"]


def test_both_docstrings_state_the_head_variance_rule():
    module = " ".join(se.__doc__.split())
    function = " ".join(se.gate.__doc__.split())
    for doc in (module, function):
        assert "HEAD variance" in doc and "clean HEAD failure" in doc, doc
    # the module doc read as if ACCEPT always needs a held-in rise, which the code never required
    assert "ACCEPT needs the held-in passes to rise and no scenario's pass rate to fall" not in module


# ---------------------------------------------------------------- the ledger

def test_skill_sha_ignores_line_endings():
    assert se.skill_sha("a\r\nb\r\n") == se.skill_sha("a\nb\n")
    assert len(se.skill_sha("a\n")) == 12


def test_impact_row_refuses_off_vocab_and_unattributed_decisions():
    with pytest.raises(ValueError):
        se.impact_row(skill="x", skill_sha="s", decision="shipped", verdict="BASELINE")
    with pytest.raises(ValueError):   # a decision other than baseline names who made it and why
        se.impact_row(skill="x", skill_sha="s", decision="accepted", verdict="ACCEPT",
                      baseline_sha="b", pattern="")
    with pytest.raises(ValueError):   # overruling the gate carries a note
        se.impact_row(skill="x", skill_sha="s", decision="accepted", verdict="REJECT",
                      baseline_sha="b", pattern="KO-009", decided_by="the maintainer")
    row = se.impact_row(skill="x", skill_sha="s", decision="baseline", verdict="BASELINE",
                        k=3, scenarios=3, held_out_after=(9, 9))
    assert row["held_out_after"] == "9/9" and row["held_in"] == ""


def test_append_impact_writes_the_header_once_and_never_rewrites(tmp_path):
    led = tmp_path / "skill_impact.csv"
    r1 = se.impact_row(skill="x", skill_sha="s1", decision="baseline", verdict="BASELINE",
                       k=3, scenarios=3, held_out_after=(9, 9), date="2026-10-04")
    se.append_impact(r1, led)
    before = led.read_bytes()
    r2 = se.impact_row(skill="x", skill_sha="s2", baseline_sha="s1", decision="rejected",
                       verdict="REJECT", pattern="premise-unverified", decided_by="the maintainer",
                       k=3, scenarios=3, date="2026-10-04")
    se.append_impact(r2, led)
    after = led.read_bytes()
    assert after.startswith(before)
    rows = list(csv.DictReader(after.decode("utf-8").splitlines()))
    assert [r["skill_sha"] for r in rows] == ["s1", "s2"]
    assert list(rows[0].keys()) == se.IMPACT_HEADER


def test_measured_shas_count_baselines_accepts_and_the_baseline_of_any_comparison():
    rows = [{"skill": "x", "skill_sha": "s1", "baseline_sha": "", "decision": "baseline"},
            {"skill": "x", "skill_sha": "s2", "baseline_sha": "s1", "decision": "rejected"},
            {"skill": "x", "skill_sha": "s3", "baseline_sha": "s1", "decision": "accepted"},
            {"skill": "y", "skill_sha": "s9", "baseline_sha": "", "decision": "baseline"}]
    assert se.measured_shas(rows, "x") == {"s1", "s3"}


# ---------------------------------------------------------------- clean-room staging

def test_stage_writes_the_skill_fixtures_and_one_prompt_per_scenario(tmp_path):
    root = tmp_path / "repo"
    (root / "fx").mkdir(parents=True)
    (root / "fx" / "one.txt").write_text("fixture body", encoding="utf-8")
    out = tmp_path / "stage"
    staged = se.stage(EVALS, "# Skill\nrule one\n", out, root=root, k=2)
    assert (out / "SKILL.md").read_text(encoding="utf-8") == "# Skill\nrule one\n"
    assert (out / "files" / "fx" / "one.txt").read_text(encoding="utf-8") == "fixture body"
    prompt = (out / "c.prompt.md").read_text(encoding="utf-8")
    assert "files/fx/one.txt" in prompt and "c.1.md" in prompt and "c.2.md" in prompt
    meta = json.loads((out / "STAGED.json").read_text(encoding="utf-8"))
    assert meta["skill_sha"] == se.skill_sha("# Skill\nrule one\n") == staged["skill_sha"]
    assert meta["scenarios"] == ["a", "b", "c"] and meta["k"] == 2
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert "only" in readme.lower() and "repository" in readme.lower()


# ---------------------------------------------------------------- the orient WARN

def test_skill_eval_drift_warns_on_unmeasured_text_and_on_a_skill_never_run():
    rows = [{"skill": "x", "skill_sha": "s1", "baseline_sha": "", "decision": "baseline"}]
    assert oc.skill_eval_drift([("x", "s1")], rows) == []
    w = oc.skill_eval_drift([("x", "s2"), ("y", "s9")], rows)
    assert len(w) == 2
    assert any("x" in m and "changed" in m for m in w)
    assert any("y" in m and "no recorded" in m for m in w)


def test_stage_carries_the_skills_reference_files_and_says_so(tmp_path):
    """A skill split into a core and `references/` is measured whole: the clean room holds the files the core links."""
    data = {"skill": "x", "scenarios": [{"id": "a", "prompt": "p", "assertions": []}]}
    out = tmp_path / "stage"
    se.stage(data, "# Skill\nsee references/a.md\n", out, root=tmp_path, k=1, refs={"a.md": "rule two\n"})
    assert (out / "references" / "a.md").read_text(encoding="utf-8") == "rule two\n"
    assert "references/" in (out / "README.md").read_text(encoding="utf-8")
    bare = tmp_path / "bare"
    se.stage(data, "# Skill\n", bare, root=tmp_path, k=1)
    assert not (bare / "references").exists()
    assert "references/" not in (bare / "README.md").read_text(encoding="utf-8")


def test_the_judges_reference_files_are_what_a_stage_of_it_carries():
    refs = se.reference_texts("lt-editorial-judge")
    assert "numbers.md" in refs and "readers-pass.md" in refs and all(t.strip() for t in refs.values())
    assert se.reference_texts("lt-invisible-writing") == {}


# ---------------------------------------------------------------- the text sha (2026-11-11)
# An earlier job edited only references/readers-pass.md: both sides of its run staged as e167521362ba,
# the row's skill_sha equalled its baseline_sha, and any new row for the judge cleared the receipt gate.

def test_text_sha_of_a_skill_without_reference_files_is_its_skill_sha():
    assert se.text_sha("# Skill\nrule\n") == se.text_sha("# Skill\nrule\n", {}) == se.skill_sha("# Skill\nrule\n")


def test_text_sha_moves_when_only_a_reference_file_changes():
    core = "# Skill\nsee references/a.md\n"
    one = se.text_sha(core, {"a.md": "rule one\n", "b.md": "rule two\n"})
    assert one.split("+")[0] == se.skill_sha(core) and len(one.split("+")[1]) == 12
    assert se.text_sha(core, {"a.md": "rule one, edited\n", "b.md": "rule two\n"}) != one
    assert se.text_sha(core, {"a.md": "rule one\n"}) != one                    # a file dropped
    assert se.text_sha(core, {"a.md": "rule one\n", "c.md": "rule two\n"}) != one   # a file renamed
    assert se.text_sha(core, {"b.md": "rule two\r\n", "a.md": "rule one\r\n"}) == one  # order and CRLF


def test_is_measured_is_exact_with_a_bridge_for_rows_recorded_before_the_text_sha():
    plus = se.text_sha("core\n", {"a.md": "x\n"})
    legacy = se.skill_sha("core\n")
    assert se.is_measured(plus, {plus})
    assert se.is_measured(plus, {legacy})                     # every row predates text_sha: the bridge holds
    assert not se.is_measured(plus, {legacy, legacy + "+000000000000"})   # one row in the + form ends it
    assert not se.is_measured(legacy, {"aaaaaaaaaaaa"})
    assert not se.is_measured(se.text_sha("core, edited\n", {"a.md": "x\n"}), {legacy})


def test_stage_records_the_text_sha_with_the_reference_files(tmp_path):
    data = {"skill": "x", "scenarios": [{"id": "a", "prompt": "p", "assertions": []}]}
    meta = se.stage(data, "# Skill\n", tmp_path / "s", root=tmp_path, k=1, refs={"a.md": "rule\n"})
    assert meta["skill_sha"] == se.text_sha("# Skill\n", {"a.md": "rule\n"}) != se.skill_sha("# Skill\n")
    assert json.loads((tmp_path / "s" / "STAGED.json").read_text(encoding="utf-8"))["skill_sha"] == meta["skill_sha"]


def test_text_sha_at_reads_skill_md_and_the_reference_blobs_at_a_revision():
    files = {"skills/x/SKILL.md": "core\n", "skills/x/references/a.md": "rule\n", "skills/x/references/n.txt": "no"}
    tree = ("100644 blob 1111111111111111111111111111111111111111\tskills/x/references/a.md\n"
            "100644 blob 2222222222222222222222222222222222222222\tskills/x/references/n.txt\n"
            "040000 tree 3333333333333333333333333333333333333333\tskills/x/references/sub.md\n")
    got = se.text_sha_at("HEAD", "x", show=lambda r, p: files.get(p), ls_tree=lambda r, d: tree)
    assert got == se.text_sha("core\n", {"a.md": "rule\n"})
    assert se.text_sha_at("HEAD", "x", show=lambda r, p: files.get(p), ls_tree=lambda r, d: "") == se.skill_sha("core\n")


def test_skill_eval_drift_sees_a_reference_edit_once_the_skill_has_a_text_sha_row():
    legacy = se.skill_sha("core\n")
    now = se.text_sha("core\n", {"a.md": "rule\n"})
    old_rows = [{"skill": "x", "skill_sha": legacy, "baseline_sha": "", "decision": "baseline"}]
    assert oc.skill_eval_drift([("x", now)], old_rows) == []                  # the bridge
    measured = old_rows + [{"skill": "x", "skill_sha": now, "baseline_sha": legacy, "decision": "accepted"}]
    assert oc.skill_eval_drift([("x", now)], measured) == []
    edited = se.text_sha("core\n", {"a.md": "rule, edited\n"})
    w = oc.skill_eval_drift([("x", edited)], measured)
    assert len(w) == 1 and "changed" in w[0] and "references/" in w[0]


# ---------------------------------------------------------------- the --no-skill arm

def test_no_skill_stage_holds_the_scenarios_and_none_of_the_skills_text(tmp_path):
    """The with-and-without test: the same scenarios and fixtures, with no SKILL.md, no references/ and no
    line in the README that sends the runner to a skill. The skill's text appears nowhere in the stage."""
    root = tmp_path / "repo"
    (root / "fx").mkdir(parents=True)
    (root / "fx" / "one.txt").write_text("fixture body", encoding="utf-8")
    out = tmp_path / "noskill"
    meta = se.stage(EVALS, "# Skill\nUNIQUE-RULE-7731\n", out, root=root, k=2,
                    refs={"a.md": "UNIQUE-REF-7731\n"}, no_skill=True)
    assert not (out / "SKILL.md").exists() and not (out / "references").exists()
    assert (out / "files" / "fx" / "one.txt").read_text(encoding="utf-8") == "fixture body"
    assert (out / "c.prompt.md").is_file()
    for p in out.rglob("*"):
        if p.is_file():
            text = p.read_text(encoding="utf-8")
            assert "UNIQUE-RULE-7731" not in text and "UNIQUE-REF-7731" not in text, p.name
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert "SKILL.md" not in readme and "no skill" in readme.lower()
    assert meta["arm"] == "no-skill" and meta["skill_sha"] == se.NO_SKILL
    assert json.loads((out / "STAGED.json").read_text(encoding="utf-8"))["arm"] == "no-skill"


def test_a_with_skill_stage_records_its_arm(tmp_path):
    data = {"skill": "x", "scenarios": [{"id": "a", "prompt": "p", "assertions": []}]}
    meta = se.stage(data, "# Skill\n", tmp_path / "s", root=tmp_path, k=1)
    assert meta["arm"] == "with-skill" and meta["skill_sha"] != se.NO_SKILL


def test_no_skill_replies_cannot_be_recorded_as_the_skills_own_run(tmp_path):
    """A no-skill run is a baseline for the gate (`--baseline <its dir>`), never a row for the skill's text."""
    data_dir = tmp_path / "replies"
    data_dir.mkdir()
    (data_dir / "STAGED.json").write_text(json.dumps({"skill_sha": se.NO_SKILL, "arm": "no-skill"}),
                                          encoding="utf-8")
    assert se.staged_sha(data_dir) == se.NO_SKILL
    assert se.staged_sha(data_dir) != se.current_text_sha("lt-editorial-judge")


# ---------------------------------------------------------------- the skill's effect: --off (2026-11-19)
# The arm staged with --no-skill, scored beside the arm with the skill. A scenario the arm without the
# skill passes on every repeat measures nothing; the row goes to its own ledger, inputs/skill_effect.csv,
# and inputs/skill_impact.csv is never written by it.

KEYBOARD_USAGE = ("<usage><subagent_tokens>22078</subagent_tokens><tool_uses>3</tool_uses>"
                  "<duration_ms>13788</duration_ms></usage>")


def _arm(tmp_path, name, spec, arm, usage=None, sha="abc123def456"):
    d = _replies(tmp_path, name, spec)
    staged = {"skill": "x", "skill_sha": se.NO_SKILL if arm == "no-skill" else sha, "arm": arm, "k": 3,
              "scenarios": ["a", "b", "c"]}
    (d / "STAGED.json").write_text(json.dumps(staged), encoding="utf-8")
    if usage is not None:
        (d / "USAGE.txt").write_text(usage, encoding="utf-8")
    return d


def _main_env(tmp_path, monkeypatch, sha="abc123def456"):
    ev = _evals(tmp_path)
    monkeypatch.setattr(se, "evals_path", lambda skill: ev)
    monkeypatch.setattr(se, "current_text_sha", lambda skill: sha)
    impact = tmp_path / "skill_impact.csv"
    impact.write_text(",".join(se.IMPACT_HEADER) + "\nprior,row\n", encoding="utf-8")
    return impact, tmp_path / "skill_effect.csv"


def test_off_marks_a_scenario_the_arm_without_the_skill_always_passes_as_measuring_nothing(tmp_path):
    ev = _evals(tmp_path)
    on = se.run(ev, _replies(tmp_path, "on", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3}))
    off = se.run(ev, _replies(tmp_path, "off", {"a": ["yes"] * 3, "b": ["no"] * 3, "c": ["yes", "no", "no"]}))
    e = se.effect(on, off)
    cls = {r["id"]: r["class"] for r in e["rows"]}
    assert cls == {"a": "measures nothing", "b": "effect", "c": "effect"}
    assert e["measuring"] == 2 and e["scenarios"] == 3
    assert e["counts"]["measures nothing"] == 1 and e["counts"]["effect"] == 2
    row_a = next(r for r in e["rows"] if r["id"] == "a")
    assert row_a["with"] == (3, 3) and row_a["off"] == (3, 3)


def test_off_reads_no_effect_worse_and_incomplete(tmp_path):
    ev = _evals(tmp_path)
    on = se.run(ev, _replies(tmp_path, "on", {"a": ["yes", "no", "no"], "b": ["no"] * 3}))
    off = se.run(ev, _replies(tmp_path, "off", {"a": ["yes", "no", "no"], "b": ["yes", "no", "no"],
                                                "c": ["no"] * 3}))
    cls = {r["id"]: r["class"] for r in se.effect(on, off)["rows"]}
    assert cls == {"a": "no effect", "b": "worse with the skill", "c": "incomplete"}


def test_a_scenario_that_measures_nothing_and_fails_with_the_skill_is_noted(tmp_path):
    ev = _evals(tmp_path)
    on = se.run(ev, _replies(tmp_path, "on", {"a": ["no"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3}))
    off = se.run(ev, _replies(tmp_path, "off", {"a": ["yes"] * 3, "b": ["no"] * 3, "c": ["no"] * 3}))
    e = se.effect(on, off)
    assert {r["id"]: r["class"] for r in e["rows"]}["a"] == "measures nothing"
    assert any(n.startswith("a:") and "the skill's arm passes 0/3" in n for n in e["notes"])


def test_usage_reads_the_task_notifications_blocks_in_either_form_and_sums_them(tmp_path):
    d = tmp_path / "arm"
    d.mkdir()
    assert se.read_usage(d) is None
    remote = "<usage>total_tokens: 1000\ntool_uses: 2\nduration_ms: 5\n</usage>"
    (d / "USAGE.txt").write_text("agent one\n" + KEYBOARD_USAGE + "\nagent two\n" + remote + "\n", encoding="utf-8")
    assert se.read_usage(d) == {"agents": 2, "tokens": 23078, "tool_uses": 5}
    (d / "USAGE.txt").write_text("<usage><tool_uses>3</tool_uses></usage>", encoding="utf-8")
    with pytest.raises(ValueError, match="token"):
        se.read_usage(d)
    (d / "USAGE.txt").write_text("no block here", encoding="utf-8")
    with pytest.raises(ValueError, match="no <usage> block"):
        se.read_usage(d)


def test_off_with_record_writes_the_effect_ledger_and_leaves_the_impact_ledger_byte_identical(tmp_path, monkeypatch, capsys):
    """The known answer: the arm without the skill passing 3 of 3 reads as measuring nothing, with both
    arms' tokens; 0 of 3 against the skill's 3 of 3 reads as an effect; the impact ledger is untouched."""
    impact, effect_ledger = _main_env(tmp_path, monkeypatch)
    before = impact.read_bytes()
    on = _arm(tmp_path, "on", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3}, "with-skill",
              usage=KEYBOARD_USAGE + "\n" + KEYBOARD_USAGE)
    off = _arm(tmp_path, "off", {"a": ["yes"] * 3, "b": ["no"] * 3, "c": ["no"] * 3}, "no-skill",
               usage=KEYBOARD_USAGE)
    rc = se.main(["--skill", "x", "--replies", str(on), "--off", str(off), "--record",
                  "--ledger", str(impact), "--effect-ledger", str(effect_ledger)])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "EFFECT x: 2 of 3 scenarios measure the skill" in out
    assert "[measures nothing] a  with 3/3  without 3/3" in out
    assert "[effect] b  with 3/3  without 0/3" in out
    assert "with the skill: 2 agents, 44156 tokens, 6 tool uses" in out
    assert "without it: 1 agent, 22078 tokens, 3 tool uses" in out
    assert impact.read_bytes() == before
    rows = list(csv.DictReader(effect_ledger.open(encoding="utf-8", newline="")))
    assert len(rows) == 1 and list(rows[0]) == se.EFFECT_HEADER
    r = rows[0]
    assert (r["skill"], r["skill_sha"], r["k"], r["scenarios"], r["measuring"]) == ("x", "abc123def456", "3", "3", "2")
    assert (r["effect"], r["measures_nothing"], r["nothing_ids"]) == ("2", "1", "a")
    assert (r["with_passes"], r["off_passes"]) == ("9/9", "3/9")
    assert (r["with_agents"], r["with_tokens"], r["with_tool_uses"]) == ("2", "44156", "6")
    assert (r["off_agents"], r["off_tokens"], r["off_tool_uses"]) == ("1", "22078", "3")
    assert r["per_scenario"] == "a 3/3 3/3; b 3/3 0/3; c 3/3 0/3"


def test_off_records_nothing_without_both_arms_usage_or_with_a_missing_reply(tmp_path, monkeypatch, capsys):
    impact, effect_ledger = _main_env(tmp_path, monkeypatch)
    on = _arm(tmp_path, "on", {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3}, "with-skill",
              usage=KEYBOARD_USAGE)
    off = _arm(tmp_path, "off", {"a": ["yes"] * 3, "b": ["no"] * 3, "c": ["no"] * 3}, "no-skill")
    args = ["--skill", "x", "--replies", str(on), "--off", str(off), "--record",
            "--ledger", str(impact), "--effect-ledger", str(effect_ledger)]
    assert se.main(args) == 2
    assert "USAGE.txt" in capsys.readouterr().out and not effect_ledger.exists()
    (off / "USAGE.txt").write_text(KEYBOARD_USAGE, encoding="utf-8")
    (off / "c.3.md").unlink()
    (off / "c.1.md").unlink()
    (off / "c.2.md").unlink()
    assert se.main(args) == 2
    assert "every scenario in both arms" in capsys.readouterr().out and not effect_ledger.exists()


def test_off_refuses_arms_staged_the_wrong_way_round_and_a_skill_that_moved(tmp_path, monkeypatch, capsys):
    impact, effect_ledger = _main_env(tmp_path, monkeypatch)
    spec = {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3}
    with_dir = _arm(tmp_path, "with", spec, "with-skill", usage=KEYBOARD_USAGE)
    with_too = _arm(tmp_path, "with2", spec, "with-skill", usage=KEYBOARD_USAGE)
    off_dir = _arm(tmp_path, "off", spec, "no-skill", usage=KEYBOARD_USAGE)
    tail = ["--record", "--ledger", str(impact), "--effect-ledger", str(effect_ledger)]
    assert se.main(["--skill", "x", "--replies", str(with_dir), "--off", str(with_too)] + tail) == 2
    assert "staged with --no-skill" in capsys.readouterr().out
    assert se.main(["--skill", "x", "--replies", str(off_dir), "--off", str(off_dir)] + tail) == 2
    assert "the skill's arm" in capsys.readouterr().out
    monkeypatch.setattr(se, "current_text_sha", lambda skill: "fedcba654321")
    assert se.main(["--skill", "x", "--replies", str(with_dir), "--off", str(off_dir)] + tail) == 2
    assert "REFUSED" in capsys.readouterr().out
    assert not effect_ledger.exists()


def test_off_is_its_own_run_never_beside_the_gate(tmp_path, monkeypatch, capsys):
    impact, _ = _main_env(tmp_path, monkeypatch)
    spec = {"a": ["yes"], "b": ["yes"], "c": ["yes"]}
    on, off = _replies(tmp_path, "on", spec), _replies(tmp_path, "off", spec)
    for extra in (["--baseline", str(on)], ["--decision", "baseline"], ["--held-in", "a"]):
        with pytest.raises(SystemExit):
            se.main(["--skill", "x", "--replies", str(on), "--off", str(off)] + extra)
        assert "the gate is its own run" in capsys.readouterr().err
    assert impact.read_text(encoding="utf-8").endswith("prior,row\n")


def test_off_scores_without_recording_and_needs_no_usage_to_print(tmp_path, monkeypatch, capsys):
    _main_env(tmp_path, monkeypatch)
    spec = {"a": ["yes"] * 3, "b": ["yes"] * 3, "c": ["yes"] * 3}
    on, off = _arm(tmp_path, "on", spec, "with-skill"), _arm(tmp_path, "off", spec, "no-skill")
    assert se.main(["--skill", "x", "--replies", str(on), "--off", str(off)]) == 0
    out = capsys.readouterr().out
    assert "0 of 3 scenarios measure the skill" in out and "usage not recorded" in out
