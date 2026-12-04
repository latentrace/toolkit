#!/usr/bin/env python3
"""loop_runtime -- code-true run-half loop/fan-out primitives.

loop_contract.py is the FRONT of a loop (agent drafts the goal-spec, Part-B scores it, the
human ratifies exit criteria before spend); this module is the RUN half: the three
the adoptions of an earlier job the maintainer authorized 2026-07-20 that turn standing prose rules into
properties. Whatever wrapper drives a looped or fanned-out job (a dynamic-workflow script,
a brief's loop mechanics) routes through these:

  1. Budget-pressure observation tags (adoption 2, plus the code-true half of adoption 5):
     every tool observation is stamped step k/N + context-remaining, escalating at 50%
     remaining (FOCUS) and 25% (WRITE THE DELIVERABLE NOW -- partial beats none), so the
     stops-budget is ambient and a loop lands its output before dying instead of
     discovering exhaustion at the end. RepeatBlocker refuses the third identical run of a
     command that has failed twice -- the terminal-jobs capture-artifact standing rule,
     enforced by the runtime so the norm cannot drift.
  2. Downward-only model-tier delegation (adoption 3): a spawned subagent runs at an
     equal-or-cheaper tier than its spawner; delegation UP is hard-blocked with a named
     error; and adjudication-class work is unspawnable at ANY tier, in either direction
     (the line, unchanged by this module).
  3. Write-claim groups (adoption 4): the first writer claims a resolved scratch path for
     its owner; a sibling touching the same path gets a hard named conflict error instead
     of silent last-write-wins -- the disjoint-scratch-paths convention as a property.

House delta from the reviewed repo, deliberate: everything here FAILS CLOSED (a bad input
raises, never a silent pass -- their judge failed open; ours must not). Pure stdlib, no
filesystem writes; the only I/O-adjacent call is path normalization for claim keys.
"""
import os

# --- 1. budget-pressure observation tags -------------------------------------------

FOCUS_AT = 0.50
DELIVER_AT = 0.25
FOCUS_MSG = "BUDGET 50%: FOCUS -- drop side quests, drive the exit criteria"
DELIVER_MSG = ("BUDGET 25%: WRITE THE DELIVERABLE NOW -- partial beats none; "
               "land the output, then continue only if budget remains")


def observation_tag(step, total, remaining):
    """The stamp a wrapper prepends to every tool observation: step k/N + context
    remaining, with the two escalations at <=50% (focus) and <=25% (deliver now).
    `remaining` is the fraction of context budget left, 0.0..1.0. Fail-closed: a step
    outside 1..total or a remaining outside 0..1 raises ValueError. Pure."""
    s, t = int(step), int(total)
    r = float(remaining)
    if t < 1 or not (1 <= s <= t):
        raise ValueError(f"loop_runtime: step {step!r} outside 1..{total!r}")
    if not (0.0 <= r <= 1.0):
        raise ValueError(f"loop_runtime: remaining {remaining!r} outside 0.0..1.0")
    tag = f"[step {s}/{t} | context {round(r * 100)}% remaining]"
    if r <= DELIVER_AT:
        return f"{tag} {DELIVER_MSG}"
    if r <= FOCUS_AT:
        return f"{tag} {FOCUS_MSG}"
    return tag


class RepeatBlockedError(RuntimeError):
    """A command that has failed twice consecutively was attempted a third identical time."""


class RepeatBlocker:
    """Per-command consecutive-failure counter. Call check(cmd) BEFORE each run: once cmd
    has failed `limit` (default 2) times with no intervening success, check raises
    RepeatBlockedError -- the third identical run never happens; change strategy (redirect
    output to a file and read that, vary the approach, or stop and report). record(cmd, ok)
    after each run; a success resets that command's counter. Commands are counted
    independently -- an unrelated command in between does not reset the failed one."""

    def __init__(self, limit=2):
        self._limit = int(limit)
        if self._limit < 1:
            raise ValueError("loop_runtime: RepeatBlocker limit must be >= 1")
        self._fails = {}

    def check(self, command):
        n = self._fails.get(command, 0)
        if n >= self._limit:
            raise RepeatBlockedError(
                f"loop_runtime: command has failed {n}x consecutively -- no third "
                f"identical run; change strategy (capture to a file and read it, vary "
                f"the approach, or stop and report): {command!r}")

    def record(self, command, ok):
        if ok:
            self._fails.pop(command, None)
        else:
            self._fails[command] = self._fails.get(command, 0) + 1


# --- 2. downward-only model-tier delegation ----------------------------------------

# The tier ladder, cheap-to-frontier. Deterministic work is a script; mechanical reading
# rides cheap; retrieval/synthesis-support rides mid; synthesis, verification, and
# anything the autonomy ladder keeps in-session stay frontier (terminal-jobs skill,
# model-tier assignment bullet).
TIER_RANK = {"script": 0, "cheap": 1, "mid": 2, "frontier": 3}

# Harness model-override aliases -> tier, so check_spawn accepts the strings a
# dynamic-workflow script actually passes. Bare aliases are the claude family
# (legacy form, still accepted); family-qualified "family:alias" is the
# model-agnostic form (PHOENIX Stint C, P8). Only families that actually run here
# are listed -- an unknown family fails CLOSED with a pointer, never a guessed tier,
# so a future Codex/OpenRouter layer arrives as a deliberate one-line add whose cost
# then shows up in cost-per-landed-outcome instead of being taken on faith.
MODEL_TIER = {"haiku": "cheap", "sonnet": "mid", "opus": "frontier", "fable": "frontier"}
MODEL_FAMILIES = {"claude": MODEL_TIER}

# Autonomy-ladder job classes a fan-out may carry, and the two that may NEVER be spawned
# at any tier (adjudication is in-session-orchestrator-only; canonical write /
# commit never opens to automation).
SPAWNABLE_CLASSES = {"mechanical", "evidence-assembly", "repo-native-code",
                     "bulk-export-residue"}
UNSPAWNABLE_CLASSES = {"adjudication", "canonical-write"}


class TierEscalationError(RuntimeError):
    """A spawn requested a tier above its spawner's -- delegation up is hard-blocked."""


class UnspawnableClassError(RuntimeError):
    """Adjudication-class or canonical-write work was handed to a fan-out at any tier."""


def tier_of(name):
    """Resolve a tier name, a bare claude alias, or a family-qualified
    "family:alias" to its rank key. Fail-closed: an unknown tier, family, or alias
    raises ValueError (never a silent default tier). Pure."""
    key = str(name).strip().lower()
    if key in TIER_RANK:
        return key
    if ":" in key:
        family, _, alias = key.partition(":")
        aliases = MODEL_FAMILIES.get(family)
        if aliases is None:
            raise ValueError(f"loop_runtime: unknown model family {family!r} "
                             f"(known: {sorted(MODEL_FAMILIES)}); add the family to "
                             f"MODEL_FAMILIES when that provider actually lands")
        if alias not in aliases:
            raise ValueError(f"loop_runtime: unknown alias {alias!r} in family "
                             f"{family!r} (known: {sorted(aliases)})")
        return aliases[alias]
    if key in MODEL_TIER:
        return MODEL_TIER[key]
    raise ValueError(f"loop_runtime: unknown tier/model {name!r} "
                     f"(tiers: {sorted(TIER_RANK)}; models: {sorted(MODEL_TIER)}; "
                     f"family-qualified 'family:alias' also accepted)")


def family_of(name):
    """The model family of a (family-qualified or bare) alias -- the value
    preannotate agreement rows record so cross-family judging is measurable
    (P8; completed 2026-07-23). Same resolution as tier_of: "family:alias"
    validates both halves; a bare alias is the claude legacy form; a tier name
    has no family and is refused, as is anything unknown. Pure, fail-closed."""
    key = str(name).strip().lower()
    if key in TIER_RANK:
        raise ValueError(f"loop_runtime: {name!r} is a tier, not a model -- no family")
    if ":" in key:
        family, _, alias = key.partition(":")
        aliases = MODEL_FAMILIES.get(family)
        if aliases is None or alias not in aliases:
            raise ValueError(f"loop_runtime: unknown family-qualified model {name!r} "
                             f"(families: {sorted(MODEL_FAMILIES)})")
        return family
    if key in MODEL_TIER:
        return "claude"
    raise ValueError(f"loop_runtime: unknown model {name!r} -- no family "
                     f"(models: {sorted(MODEL_TIER)}; 'family:alias' also accepted)")


def check_spawn(spawner, child, job_class=None):
    """The two-line tier check, fail-closed. Raises UnspawnableClassError if job_class is
    adjudication/canonical-write (any tier, either direction -- the line);
    ValueError if job_class is stated but not a known ladder class; TierEscalationError if
    the child's tier outranks the spawner's. Returns the resolved (spawner, child) tier
    pair on a permitted spawn. Pure."""
    if job_class is not None:
        cls = str(job_class).strip().lower()
        if cls in UNSPAWNABLE_CLASSES:
            raise UnspawnableClassError(
                f"loop_runtime: {cls} never enters a fan-out at any tier "
                f"(the autonomy boundary; in-session orchestrator only)")
        if cls not in SPAWNABLE_CLASSES:
            raise ValueError(f"loop_runtime: unknown job class {job_class!r} "
                             f"(known: {sorted(SPAWNABLE_CLASSES | UNSPAWNABLE_CLASSES)})")
    s, c = tier_of(spawner), tier_of(child)
    if TIER_RANK[c] > TIER_RANK[s]:
        raise TierEscalationError(
            f"loop_runtime: delegation UP is blocked -- spawner tier {s!r} may not "
            f"spawn {c!r}; route the work to the orchestrator instead")
    return s, c


# --- 3. write-claim groups for parallel scratch writes ------------------------------

class WriteClaimConflict(RuntimeError):
    """A second owner attempted to write a path already claimed by a sibling."""


class WriteClaimRegistry:
    """First-writer-claims registry for parallel staged writes. claim(path, owner)
    normalizes the path (absolute + case-folded, so aliased spellings of one file
    collide) and registers it to owner; the same owner may re-claim idempotently; a
    DIFFERENT owner raises WriteClaimConflict naming both -- the job surfaces that as a
    hazard stop, never a silent last-write-wins. No filesystem writes; the registry only
    tracks intent."""

    def __init__(self):
        self._claims = {}

    @staticmethod
    def _key(path):
        p = str(path).strip()
        if not p:
            raise ValueError("loop_runtime: empty path cannot be claimed")
        # realpath, not abspath: resolves symlinks so two spellings of one physical
        # file collide; abspath's lexical '..' collapse misses symlinked aliases.
        # Still one normalizer, here only.
        return os.path.normcase(os.path.realpath(p))

    def claim(self, path, owner):
        if not str(owner).strip():
            raise ValueError("loop_runtime: empty owner cannot claim a path")
        key = self._key(path)
        held = self._claims.get(key)
        if held is None:
            self._claims[key] = owner
        elif held != owner:
            raise WriteClaimConflict(
                f"loop_runtime: write-claim conflict on {path!r} -- held by {held!r}, "
                f"requested by {owner!r}; parallel siblings write DISJOINT paths "
                f"(surface as a hazard stop)")
        return key

    def claims(self):
        return dict(self._claims)
