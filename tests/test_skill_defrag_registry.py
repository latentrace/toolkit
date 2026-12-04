"""Canaries for the assumption registry (PHOENIX Stint E): rule-class tags parsed
from skill prose, governance structurally unprunable, compensation ranked by
post-upgrade recurrence through loop_mine's ONE date splitter, ADD checklist present.
Frozen fixtures only; the one live-repo assertion reads committed skill prose.
"""
import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "tools" / "loops"))

import loop_mine  # noqa


def _load(name):
    spec = importlib.util.spec_from_file_location(
        name + "_t", _ROOT / "tools" / "loops" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sd = _load("skill_defrag")

FIXTURE = """# some skill
1. **Structured fields first** `[compensation:source-unstructured]` because models drift.
2. **Pathspec commits** `[governance]` shared index.
3. **Join keys normalized** `[domain]` craft.
4. **Probe the premise** `[compensation:premise-unverified]` one probe.
"""


def test_tags_parse_with_lesson_and_adr():
    tags = sd.parse_rule_tags(FIXTURE, "fixture-skill")
    by_class = {}
    for t in tags:
        by_class.setdefault(t["class"], []).append(t)
    assert len(by_class["compensation"]) == 2
    assert by_class["compensation"][0]["lesson"] == "source-unstructured"
    assert by_class["governance"][0]["adr"] == ""
    assert by_class["domain"][0]["lesson"] == ""


def test_a_governance_tag_names_no_number():
    tags = sd.parse_rule_tags(FIXTURE, "fixture-skill")
    assert sd.registry_findings(tags) == []


def test_prune_candidates_split_and_verdicts():
    tags = sd.parse_rule_tags(FIXTURE, "fixture-skill")
    deltas = [{"date": "2026-06-01", "lesson_type": "source-unstructured"},
              {"date": "2026-07-30", "lesson_type": "premise-unverified"},
              {"date": "2026-07-30", "lesson_type": "premise-unverified"}]
    out = sd.prune_candidates(tags, deltas, "2026-07-15", loop_mine.fix_binding)
    verdicts = {c["lesson"]: c["verdict"] for c in out}
    # gone quiet after the upgrade -> REMOVE candidate; still recurring -> keep
    assert verdicts == {"source-unstructured": "REMOVE-candidate",
                        "premise-unverified": "keep"}
    assert out[0]["verdict"] == "REMOVE-candidate"       # candidates sort first


def test_never_observed_lesson_is_no_evidence_not_remove():
    # x0/x0 is a lesson never measured (typo'd or never-logged), never a prune signal,
    # so it is no evidence and not a REMOVE-candidate.
    tags = sd.parse_rule_tags(FIXTURE, "fixture-skill")
    out = sd.prune_candidates(tags, [], "2026-07-15", loop_mine.fix_binding)
    assert out and all(c["verdict"] == "no-evidence" for c in out)
    # the commit-scope row opens the post-upgrade window (any lesson counts) so the
    # REMOVE verdict is evidence-backed, not a day-0 artifact (see the too-early canary)
    mixed = sd.prune_candidates(
        tags, [{"date": "2026-06-01", "lesson_type": "source-unstructured"},
               {"date": "2026-07-30", "lesson_type": "commit-scope"}],
        "2026-07-15", loop_mine.fix_binding)
    assert mixed[0]["verdict"] == "REMOVE-candidate"     # evidence-backed first
    assert mixed[-1]["verdict"] == "no-evidence"         # holes sink to the bottom


def test_day_zero_upgrade_window_yields_too_early_not_remove():
    # A same-day --upgrade-date run
    # would split every observed lesson as REMOVE-candidate because zero deltas rows
    # postdate the upgrade BY CONSTRUCTION. With the post-upgrade window empty, an
    # observed-but-quiet lesson is too-early, never REMOVE; the window opens on the
    # first post-upgrade row of ANY lesson (per-lesson emptiness stays meaningful).
    tags = sd.parse_rule_tags(FIXTURE, "fixture-skill")
    deltas = [{"date": "2026-06-01", "lesson_type": "source-unstructured"},
              {"date": "2026-07-10", "lesson_type": "premise-unverified"}]
    out = sd.prune_candidates(tags, deltas, "2026-07-15", loop_mine.fix_binding)
    assert out and all(c["verdict"] == "too-early" for c in out)
    assert not any(c["verdict"] == "REMOVE-candidate" for c in out)


def test_off_vocab_lesson_is_a_finding_and_never_pruned():
    text = "- **Rule** `[compensation:premise-unverfied]` typo'd link.\n"  # sic
    tags = sd.parse_rule_tags(text, "s")
    finds = sd.registry_findings(tags, lesson_vocab={"premise-unverified"})
    assert [f[0] for f in finds] == ["compensation-lesson-off-vocab"]
    out = sd.prune_candidates(tags, [], "2026-07-15", loop_mine.fix_binding,
                              lesson_vocab={"premise-unverified"})
    assert out == []                                     # excluded, not verdicted


def test_markdown_links_and_field_mismatches_are_not_tags():
    text = ("see [domain](https://x.example) and [compensation](notes.md)\n"
            "- **Rule** `[compensation ADR-3]` mismatched.\n"
            "- **Rule** `[governance:sneaky ADR-1]` mismatched.\n")
    tags = sd.parse_rule_tags(text, "s")
    assert all(t["malformed"] for t in tags)             # backtick-less links: no parse
    kinds = {f[0] for f in sd.registry_findings(tags)}
    assert kinds == {"adr-on-non-governance", "lesson-link-on-non-compensation"}
    assert sd.prune_candidates(tags, [], "2026-07-15", loop_mine.fix_binding) == []


def test_governance_and_domain_never_emitted_by_pruner():
    tags = sd.parse_rule_tags(FIXTURE, "fixture-skill")
    out = sd.prune_candidates(tags, [], "2026-07-15", loop_mine.fix_binding)
    assert all(c["lesson"] in ("source-unstructured", "premise-unverified") for c in out)


def test_add_checklist_names_the_guard_requirement():
    assert "fire-proof" in sd.ADD_CHECKLIST and "REMOVE/KEEP/ADD" in sd.ADD_CHECKLIST


def test_upgrade_pass_sends_a_remove_candidate_through_the_evals_first():
    # The upgrade diff names the eval run and the ledger before
    # a prune is adjudicated; recurrence alone never decides a cut in a skill with evals.
    line = sd.EVALS_BEFORE_PRUNE
    assert "skill_evals.py" in line and "--baseline" in line and "--record" in line
    assert "keeps the rule" in line


def test_live_terminal_jobs_sweep_is_tagged_and_clean():
    # The Stint E sweep target: terminal-jobs carries tags, all three classes present,
    # every tag well formed.
    # DELIBERATE COUPLING: the lesson-link superset below reds when a tagged rule is
    # PRUNED from the skill — a prune is a human decision and must edit this
    # pin in the same change; the registry proposes, it never deletes. Tag ADDITIONS
    # pass untouched (superset assert).
    text = (_ROOT / "skills" / "lt-terminal-jobs" / "SKILL.md").read_text(
        encoding="utf-8")
    tags = sd.parse_rule_tags(text, "lt-terminal-jobs")
    classes = {t["class"] for t in tags}
    assert classes == {"compensation", "governance", "domain"}
    assert sd.registry_findings(tags) == []
    linked = {t["lesson"] for t in tags if t["class"] == "compensation" and t["lesson"]}
    # source-unstructured and env-path-unpinned were pruned in the same change as this pin edit,
    # as the coupling above demands.
    assert {"encoding-incomplete", "precondition-unmet", "premise-unverified",
            "count-not-content"} <= linked


def test_a_rejected_cut_in_the_ledger_marks_the_candidate_tested_and_kept():
    # stop-not-required went quiet after a model cutover and read
    # REMOVE-candidate; its cut, run through the evals, was rejected (the model asked again without it). The
    # ledger's rejected row is the record, and the next upgrade pass reads it instead of re-proposing the cut.
    tags = sd.parse_rule_tags(FIXTURE, "fixture-skill")
    deltas = [{"date": "2026-06-01", "lesson_type": "source-unstructured"},
              {"date": "2026-07-30", "lesson_type": "premise-unverified"}]
    out = sd.prune_candidates(tags, deltas, "2026-07-15", loop_mine.fix_binding)
    assert {c["lesson"]: c["verdict"] for c in out}["source-unstructured"] == "REMOVE-candidate"
    noise = [{"skill": "fixture-skill", "decision": "accepted", "pattern": "source-unstructured", "note": "",
              "date": "2026-11-01", "skill_sha": "aaaaaaaaaaaa"},
             {"skill": "other-skill", "decision": "rejected", "pattern": "source-unstructured", "note": "",
              "date": "2026-11-01", "skill_sha": "bbbbbbbbbbbb"},
             {"skill": "fixture-skill", "decision": "rejected", "pattern": "premise-unverified: the cut",
              "note": "", "date": "2026-11-01", "skill_sha": "cccccccccccc"}]
    unchanged = sd.tested_and_kept([dict(c) for c in out], noise)
    assert {c["lesson"]: c["verdict"] for c in unchanged}["source-unstructured"] == "REMOVE-candidate"
    row = {"skill": "fixture-skill", "decision": "rejected", "pattern": "source-unstructured: the span",
           "note": "", "date": "2026-11-03", "skill_sha": "dddddddddddd"}
    marked = sd.tested_and_kept([dict(c) for c in out], noise + [row])
    c = next(c for c in marked if c["lesson"] == "source-unstructured")
    assert c["verdict"] == "tested-and-kept" and c["kept"] == ("2026-11-03", "dddddddddddd")
    assert sd.RANK["tested-and-kept"] > sd.RANK["REMOVE-candidate"]


