#!/usr/bin/env python3
"""loop_check -- the standing critical-eye-on-loop-engineering pass.

Run every orchestrator session (session ritual; today wired via COWORK_INSTRUCTIONS). Reads the cycle-log
and prints the data plus an aggressive improvement checklist. The point
is to make "how do we go faster" a checker, not a vibe. It reads no kickout log and prints
nothing computed from the cycle log's retired columns.
Usage: py -3.13 tools/loops/loop_check.py
"""
import csv, sys
from pathlib import Path

# self-bootstrap: tools/loops is not a package, so add this script's dir to the
# path and import the shared outcome model from cycle_report (one pure function,
# no duplicated classification logic). Works under a bare `py -3.13 <path>`.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cycle_report  # noqa  (guard, compute_measures, classify_row)
from cycle_report import classify_subject  # noqa  (re-exported: the commit-subject classifier lives there now)
import verdict_log  # noqa  (the gate verdict ledger summary; read-only, opt-in)
import skill_mine  # noqa  (PROPOSE-only skill mint candidates; DISPLAY, never a gate)
import skill_defrag  # noqa  (PROPOSE-only library overlap/stale/bloat flags; DISPLAY)

ROOT = Path(__file__).resolve().parents[2]
CYCLE = ROOT / "inputs" / "cycle_log.csv"
_DEFAULT_CYCLE = CYCLE   # a test that points CYCLE at a fixture reads that file alone

# The standing improvement checklist, as a module constant so it is the single
# source of the prompt (main() prints it; tests assert its contents without
# running against the live log, no live data). Push hard on every one.
CRITICAL_EYE = [
    "1. Slowest/stalled spot above -> can a preflight (env_doctor), a cache, or parallelism kill it?",
    "2. Where a human had to correct the agent this session -> if the miss passed a check that guards canon, secrets or injection, which canary does that check get? Anywhere else: a lesson row, or a case in a reviewer's eval set, and no new check.",
    "3. What did an agent do this session that was actually mechanical -> crystallize it to a script.",
    "4. AGENTS: did we run serial where mechanical work could have fanned out in parallel? (A refuter is deliberate, never default -- self-verifying models over-verify; what a miss earns is #2.)",
    "5. Next deterministic step to remove an LLM call from the hot loop?",
    "6. Did anything self-heal vs hand back -- was the hand-back necessary, or a missing exit check?",
    "7. Velocity gate: did we touch canon for growth with no customer? If so, why?",
    "8. KILL A PROCESS: which standing loop is the noisiest/most-dreaded one here -- can we kill it, or cut its cadence? A loop you dread is a loop to retire or hand off.",
]

def load(p):
    if p == _DEFAULT_CYCLE:      # the merged view: the legacy log and the job shards
        return _merged_cycle_rows(ROOT)
    return list(csv.DictReader(open(p, newline="", encoding="utf-8"))) if p.exists() else []


def _merged_cycle_rows(root):
    """The legacy log plus every inputs/cycle_log/<job>.csv shard."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("shard_logs", Path(__file__).resolve().parent / "shard_logs.py")
    sl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sl)
    return sl.read_cycle_rows(root)

# The governance-vs-output ratio left this checklist on 2026-10-05: its alarm fired
# three times in five weeks and no stanza records acting on one. cycle_report.py prints the ratio by
# calendar month now and owns the classifier, which stays importable from here.

# ---- irrigation payoff (the governance data layer premise made falsifiable; audit item, 2026-08-05) ----
# The irrigation lane's sanctioning rationale -- "federal tie-ins surface against a
# pre-irrigated network" -- was asserted, never measured. This is the observable, derived
# from live canon (cumulative, not windowed: the first derive is the baseline, movement
# between sessions is the signal). A DERIVED line, not a checklist question -- prompt
# questions decay (signal decay R013-R031); data lines do not.
IRRIGATION_TIERS = frozenset({"tentative", "corroborated", "ground_truth"})

def irrigation_line(tagged_ids, edges):
    """The one derived line: above-lead CORE edges touching a topics-tagged node.
    `tagged_ids` = node ids with a non-empty topics cell; `edges` = core edge dicts
    (source/target/tier). Pure. A sustained zero while the lane keeps minting is the
    lane's premise failing -- surface it to the maintainer, not to a bigger batch."""
    tagged = set(tagged_ids)
    hits = sum(1 for e in edges
               if (e.get("tier") or "").strip() in IRRIGATION_TIERS
               and ((e.get("source") or "") in tagged or (e.get("target") or "") in tagged))
    return (f"irrigation payoff: {hits} above-lead core edge(s) touch a topics-tagged node"
            f" ({len(tagged)} tagged) -- premise 'tie-ins land on pre-irrigated substrate';"
            " movement between sessions is the signal, sustained zero surfaces the lane")

def _print_skill_mint():
    """DISPLAY-only: skill_mine mint candidates (an uncovered capability recurring >=3x).
    PROPOSE-only, never a gate; read-only + fail-soft so it cannot crash the session ritual
    or write skills/ (it calls the pure mint_candidates, not main())."""
    try:
        cands = skill_mine.mint_candidates(
            skill_mine.load_cycle(skill_mine.CYCLE),
            skill_mine.load_skills_meta(skill_mine.SKILLS_DIR))
        if not cands:
            print("  (no mint candidate: no uncovered capability recurs >=3x)")
            return
        for c in cands[:5]:
            print("  - %s (%s)" % (c["capability"], c["reason"]))
    except Exception as e:
        print("  (skill_mine summary unavailable: %s)" % e.__class__.__name__)

def _print_skill_health():
    """DISPLAY-only: skill_defrag library health (overlap / stale / bloat flags).
    PROPOSE-only, never a gate; read-only + fail-soft -- it calls summarize() (no work/
    write), never main()."""
    try:
        overlaps, rows = skill_defrag.summarize()
        flagged = [r for r in rows if r["stale"] != "keep" or r["bloat"] != "keep"]
        print("  %d skills; %d overlap pair(s); %d flagged (stale/bloat)"
              % (len(rows), len(overlaps), len(flagged)))
        for r in flagged[:5]:
            fl = "/".join(f for f in (r["stale"] if r["stale"] != "keep" else None,
                                      r["bloat"] if r["bloat"] != "keep" else None) if f)
            print("  - %s -> %s" % (r["name"], fl))
    except Exception as e:
        print("  (skill_defrag summary unavailable: %s)" % e.__class__.__name__)

def outcome_lines(cyc):
    """The outcome-quality lines over the cycle rows (pure). Verified success and hits trouble
    only: abandoned and clean handback read the retired touches and stall_reason columns."""
    m = cycle_report.compute_measures(cyc)
    return ["OUTCOME QUALITY (non-inferred; Loop-Honesty Part A):",
            f"  verified-success {m['verified_success']}/{m['n']} ({m['verified_success_rate']*100:.0f}%)"
            f"  hits-trouble {m['hits_trouble']}/{m['n']} ({m['hits_trouble_rate']*100:.0f}%)"]


def velocity_lines(cyc):
    """The run count, duration coverage and ramp-up lines over the cycle rows (pure). Nothing
    here reads a retired column (touches per run and the stall breakdown were two more lines)."""
    lines = [f"runs={len(cyc)}"]
    timed = sum(1 for r in cyc if r.get("start_ts", "").strip() and r.get("end_ts", "").strip())
    lines.append(f"  duration coverage: {timed}/{len(cyc)} runs timed" + ("  -> populate start_ts/end_ts to rank slow jobs" if timed < len(cyc) else ""))
    ramps = cycle_report.ramp_up_by_capability(cyc)
    if ramps:
        rs = ", ".join((f"{c}={d}d" if d is not None else f"{c}=ramping") for c, d in ramps.items())
        lines.append(f"  ramp-up (first row -> first Verified Success): {rs}")
    else:
        lines.append("  ramp-up: no capability tags yet -> tag a row's capability to time onboarding speed")
    return lines


def main():
    cyc = load(CYCLE)
    cycle_report.guard(cyc)  # fail-closed: bad outcome or signal -> exit 2
    print("== LOOP CHECK ==  (cycle-log; run every session)")
    print("\n".join(outcome_lines(cyc)))
    print("GATE VERDICTS (the ledger behind the digest; record-only, never a gate):")
    verdict_log.print_verdict_block(verdict_log.load())
    print("\n".join(velocity_lines(cyc)))
    try:  # fail-soft: the payoff line never blocks the ritual.
        # Canon reads go through the git OBJECT STORE, not the worktree mount --
        # this runs every Cowork session, and the sandbox's canon mounts are the
        # documented stale-mount hazard (COWORK_INSTRUCTIONS); the object store is
        # the reliable in-sandbox read. The HEAD stamp makes any two sessions'
        # numbers comparable, so staleness is self-exposing.
        import io, subprocess as _sp
        def _canon(rel):
            r = _sp.run(["git", "show", "HEAD:" + rel], cwd=ROOT,
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            if r.returncode != 0:
                raise RuntimeError("git show failed for " + rel)
            return list(csv.DictReader(io.StringIO(r.stdout)))
        head = _sp.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10).stdout.strip()
        tagged = [r.get("id", "") for r in _canon("data/nodes_v2.csv")
                  if (r.get("topics") or "").strip()]
        core = [{k: r.get(k, "") for k in ("source", "target", "tier")}
                for r in _canon("data/edges_v2.csv")]
        print(irrigation_line(tagged, core) + f"  @ canon {head or '?'}")
    except Exception as e:
        print(f"  (irrigation payoff line unavailable: {e.__class__.__name__})")
    print("SKILL MINT CANDIDATES (skill_mine; PROPOSE-only, never a gate):")
    _print_skill_mint()
    print("SKILL LIBRARY HEALTH (skill_defrag; overlap/stale/bloat FLAGS, PROPOSE-only):")
    _print_skill_health()
    print()
    print("CRITICAL EYE (answer these; push hard):")
    for q in CRITICAL_EYE:
        print("  " + q)
    print()
    print("(No verdict; this is the prompt to think against. Capture answers in the handoff's loop-delta line.)")

if __name__ == "__main__":
    main()
