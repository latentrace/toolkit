"""Canaries for the run-half loop/fan-out primitives (adoptions 2/3/4 +
the code-true half of 5). Pure functions and in-memory registries only;
no live canonical, no filesystem writes. Each card's DONE-WHEN proof lives here:
the repeat block, the tier up-block, adjudication unspawnable, the two-sibling collision,
and one recorded run finalizing its deliverable under the 25% warning.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "loops"))

import loop_runtime as lr  # noqa


# --- budget-pressure observation tags ---

def test_tag_plain_above_focus_threshold():
    tag = lr.observation_tag(1, 10, 0.80)
    assert tag == "[step 1/10 | context 80% remaining]"


def test_tag_escalates_focus_at_50pct_inclusive():
    assert lr.FOCUS_MSG in lr.observation_tag(3, 13, 0.50)
    assert lr.FOCUS_MSG not in lr.observation_tag(3, 13, 0.51)


def test_tag_escalates_deliver_at_25pct_inclusive():
    assert lr.DELIVER_MSG in lr.observation_tag(8, 10, 0.25)
    assert lr.DELIVER_MSG in lr.observation_tag(9, 10, 0.05)
    # deliver-now replaces focus, not stacks -- one escalation per tag
    assert lr.FOCUS_MSG not in lr.observation_tag(8, 10, 0.25)


def test_tag_fail_closed_on_bad_inputs():
    with pytest.raises(ValueError):
        lr.observation_tag(0, 10, 0.9)          # step below range
    with pytest.raises(ValueError):
        lr.observation_tag(11, 10, 0.9)         # step above total
    with pytest.raises(ValueError):
        lr.observation_tag(1, 0, 0.9)           # empty loop
    with pytest.raises(ValueError):
        lr.observation_tag(1, 10, 1.2)          # remaining above 1
    with pytest.raises(ValueError):
        lr.observation_tag(1, 10, -0.1)         # remaining below 0


def test_recorded_run_finalizes_deliverable_under_25pct_warning():
    # The budget-tags card's DONE-WHEN recording, frozen: a loop budgeted for 12 steps
    # burns ~11% context per step, sees FOCUS mid-run, and on the first DELIVER-NOW tag
    # lands its partial deliverable THEN -- before budget death, not at step 12.
    deliverable = []
    tags = []
    remaining = 1.0
    finalized_at = None
    for step in range(1, 13):
        tag = lr.observation_tag(step, 12, max(remaining, 0.0))
        tags.append(tag)
        if lr.DELIVER_MSG in tag:
            deliverable.append(f"partial result landed at step {step}")
            finalized_at = step
            break
        remaining -= 0.11
    assert finalized_at is not None and finalized_at < 12
    assert deliverable == [f"partial result landed at step {finalized_at}"]
    assert any(lr.FOCUS_MSG in t for t in tags[:finalized_at - 1])  # focus preceded it


# --- repeat blocker (the capture-artifact standing rule, code-true) ---

def test_third_identical_failed_run_is_refused():
    rb = lr.RepeatBlocker()
    cmd = "py -3.13 fetch.py --page 3"
    for _ in range(2):
        rb.check(cmd)
        rb.record(cmd, ok=False)
    with pytest.raises(lr.RepeatBlockedError, match="change strategy"):
        rb.check(cmd)


def test_success_resets_the_counter():
    rb = lr.RepeatBlocker()
    cmd = "py -3.13 fetch.py"
    rb.record(cmd, ok=False)
    rb.record(cmd, ok=False)
    rb.record(cmd, ok=True)
    rb.check(cmd)  # no raise: the streak broke


def test_commands_are_counted_independently():
    rb = lr.RepeatBlocker()
    rb.record("cmd-a", ok=False)
    rb.record("cmd-b", ok=False)  # unrelated command between the a-failures
    rb.record("cmd-a", ok=False)
    with pytest.raises(lr.RepeatBlockedError):
        rb.check("cmd-a")
    rb.check("cmd-b")  # b failed once; still runnable


def test_repeat_blocker_limit_fail_closed():
    with pytest.raises(ValueError):
        lr.RepeatBlocker(limit=0)


# --- downward-only tier delegation ---

def test_equal_and_downward_spawn_permitted():
    assert lr.check_spawn("frontier", "cheap") == ("frontier", "cheap")
    assert lr.check_spawn("mid", "mid") == ("mid", "mid")
    assert lr.check_spawn("cheap", "script") == ("cheap", "script")


def test_upward_spawn_hard_blocked():
    with pytest.raises(lr.TierEscalationError, match="delegation UP"):
        lr.check_spawn("cheap", "frontier")
    with pytest.raises(lr.TierEscalationError):
        lr.check_spawn("mid", "frontier")


def test_model_aliases_resolve_to_tiers():
    # a workflow script passes harness model strings, not tier names
    assert lr.check_spawn("opus", "haiku") == ("frontier", "cheap")
    with pytest.raises(lr.TierEscalationError):
        lr.check_spawn("haiku", "sonnet")


def test_unknown_tier_fail_closed():
    with pytest.raises(ValueError):
        lr.check_spawn("frontier", "gpt-9")
    with pytest.raises(ValueError):
        lr.check_spawn("supreme", "cheap")


def test_adjudication_unspawnable_at_any_tier_either_direction():
    # the autonomy boundary: never fanned out -- not even downward, not even at the spawner's own tier
    for spawner, child in (("frontier", "cheap"), ("frontier", "frontier"),
                           ("cheap", "script")):
        with pytest.raises(lr.UnspawnableClassError, match="the autonomy boundary"):
            lr.check_spawn(spawner, child, job_class="adjudication")
        with pytest.raises(lr.UnspawnableClassError):
            lr.check_spawn(spawner, child, job_class="canonical-write")


def test_unknown_job_class_fail_closed():
    with pytest.raises(ValueError):
        lr.check_spawn("frontier", "cheap", job_class="vibes")


def test_spawnable_class_passes_with_tier_check():
    assert lr.check_spawn("frontier", "cheap", job_class="evidence-assembly") == (
        "frontier", "cheap")


# --- write-claim registry ---

def test_two_sibling_collision_errors_loudly():
    reg = lr.WriteClaimRegistry()
    reg.claim("work/leads/findings_a.md", "sibling-a")
    with pytest.raises(lr.WriteClaimConflict, match="hazard stop"):
        reg.claim("work/leads/findings_a.md", "sibling-b")


def test_same_owner_reclaim_is_idempotent():
    reg = lr.WriteClaimRegistry()
    k1 = reg.claim("work/leads/findings_a.md", "sibling-a")
    k2 = reg.claim("work/leads/findings_a.md", "sibling-a")
    assert k1 == k2
    assert list(reg.claims().values()) == ["sibling-a"]


def test_aliased_spellings_of_one_path_collide():
    reg = lr.WriteClaimRegistry()
    reg.claim("work/leads/findings_a.md", "sibling-a")
    with pytest.raises(lr.WriteClaimConflict):
        reg.claim("work/leads/../leads/findings_a.md", "sibling-b")


def test_disjoint_paths_do_not_conflict():
    reg = lr.WriteClaimRegistry()
    reg.claim("work/leads/findings_a.md", "sibling-a")
    reg.claim("work/leads/findings_b.md", "sibling-b")
    assert len(reg.claims()) == 2


def test_empty_owner_or_path_fail_closed():
    reg = lr.WriteClaimRegistry()
    with pytest.raises(ValueError):
        reg.claim("", "sibling-a")
    with pytest.raises(ValueError):
        reg.claim("work/x.md", "  ")


# --- Rider P8 (model-agnostic seams, 2026-07-23): family-qualified model aliases.
# --- Bare aliases keep resolving while unique across families; a cross-family
# --- collision demands qualification; unknown anything stays fail-closed. ---

def test_qualified_alias_resolves_family_and_tier():
    assert lr.tier_of("claude:haiku") == "cheap"
    assert lr.tier_of("claude:fable") == "frontier"
    assert lr.family_of("claude:opus") == "claude"


def test_bare_alias_still_resolves_while_unique():
    assert lr.tier_of("haiku") == "cheap"       # legacy spelling keeps working
    assert lr.family_of("sonnet") == "claude"


def test_unknown_family_or_alias_fail_closed():
    with pytest.raises(ValueError):
        lr.tier_of("acme:haiku")
    with pytest.raises(ValueError):
        lr.tier_of("claude:gpt5")
    with pytest.raises(ValueError):
        lr.family_of("gpt5")
    with pytest.raises(ValueError):
        lr.family_of("frontier")   # a tier name has no family


def test_second_family_resolves_qualified_without_disturbing_bare_legacy(monkeypatch):
    families = {"claude": dict(lr.MODEL_FAMILIES["claude"]),
                "acme": {"haiku": "mid"}}
    monkeypatch.setattr(lr, "MODEL_FAMILIES", families)
    assert lr.tier_of("acme:haiku") == "mid"       # new family via qualification
    assert lr.tier_of("claude:haiku") == "cheap"
    assert lr.tier_of("haiku") == "cheap"          # bare stays the claude legacy form
    assert lr.family_of("claude:haiku") == "claude"
