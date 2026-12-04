#!/usr/bin/env python3
"""loop_mine -- mine the deltas-log (and the judge's finding ledgers) to PROPOSE updates.

The log-mining idea (Tunguz). Surfaces:
  (1) health: a cycle log whose runs carry no start_ts/end_ts cannot rank slow jobs.
  (2) lessons: recurring lesson_types in the deltas-log (the per-job "what I'd do
      differently"), each mapped to the standing fix that should already cover it.
PROPOSE-only, human-gated: writes work/loop_mine/proposals.md, never edits a
skill or contract. Read-only over the logs.

the "recurring stall" proposals (from the cycle log's stall_reason,
retired as unfilled) and the "top kickout reason" proposal (the kickout log, retired as unread)
are gone; nothing here reads inputs/kickout_log.csv.

a lesson whose text describes getting past a gate is proposed to the maintainer
only, and its bullet says it never goes into a skill (GATE_BYPASS, JKR_ONLY).

two routing-bug rows whose jobs
share a cycle-log capability print a WARN that routes the class one tier up until the maintainer resets it
(routing_warnings, RESETS). The WARN routes; it changes no tier and no skill.
"""
import csv, json, re, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, ".")
from wt import paths

CYCLE = paths.ROOT / "inputs" / "cycle_log.csv"
_DEFAULT_CYCLE = CYCLE   # a test that points CYCLE at a fixture reads that file alone
DELTAS = paths.ROOT / "inputs" / "deltas_log.csv"
# per-job deltas shards: mined alongside the legacy file
DELTAS_SHARDS = paths.ROOT / "inputs" / "deltas"
OUT = paths.WORK / "loop_mine" / "proposals.md"
# Machine-readable sidecar for the >=2x findings, under the
# same gitignored work/loop_mine/ dir. Advisory output: the punchlist reads this,
# orient echoes the Markdown. Still PROPOSE-only / the autonomy boundary -- never an applied change.
FINDINGS = OUT.parent / "findings.json"
# the maintainer's record of a routing reset (date, capability, by, note): header only until his first reset. A
# missing file reads as no resets.
RESETS = paths.ROOT / "inputs" / "routing_resets.csv"

# lesson_type -> the standing fix that should already cover it (where it lives in the skill)
LESSON_FIX = {
    # The two pointers below name the skill's own tag, not a list number (a renumbered
    # list would leave a number pointing at nothing); tests/test_loop_mine_rates.py
    # holds each [compensation:<key>] pointer to a tag the terminal-jobs skill carries.
    "premise-unverified": "terminal-jobs pre-flight, the [compensation:premise-unverified] item "
                          "(verify the brief's asserted behavior with the one probe that proves it), and "
                          "since 2026-11-19 the brief's Premises table (a check per premise, run first)",
    "encoding-incomplete": "pre-flight #2 (enumerate every encoding first)",
    "source-unstructured": "pre-flight #1 (structured fields, never notes)",
    "handback-bundled": "enforce-vs-make (split the handback)",
    "commit-scope": "pre-flight #5 (commit via explicit pathspec)",
    "env-path-unpinned": "pre-flight #4 (pin the env/interpreter path)",
    "precondition-unmet": "pre-flight #6 (precondition is a gate)",
    "count-not-content": "terminal-jobs Goal and loop 2, the [compensation:count-not-content] line "
                         "(evaluation checks content, not only shape)",
    "connector-hazard": "research-triage 'a hang is a hazard' (bound + pre-probe every live fetch)",
    "stop-not-required": "the loop-to-completion rule stops budget, both halves (kickoff skill section 6: a goal-level "
                         "go IS the go, build rather than ask; wt/security/stops_budget.py is the "
                         "written half's predicate)",
    # five of the ten adopted classes map to a rule already held
    # in code or skill. gate-blind-spot, convention-not-mechanized, data-shape-mismatch,
    # runtime-behavior-assumed and instance-fixed-not-class had no standing fix on purpose:
    # the miner reported them as recurring with none, which was the prompt to build one.
    # gate-blind-spot got its fix (below); the other four map in the fourth pass, further down.
    "claim-contradicts-record": "the deliverable's recorded adversarial pass over its own bytes "
                                "(the hard rules) and the locked-fact check",
    "editorial-judgment-miss": "the editorial judge's reader's pass "
                               "(skills/lt-editorial-judge)",
    "layout-or-budget-fault": "the render QA",
    "qualifier-misapplied": "the scope strip and the voice rule (say what the "
                            "records show at the strength they support)",
    "concurrent-lane-collision": "terminal-jobs Parallel execution (git status on the target "
                                 "paths before a serial-only job's first edit) and "
                                 "the hard rules (unique ledger keys)",
    # the fix every one of the 20 relabelled
    # rows recorded in its own words, now held in code.
    "gate-blind-spot": "where the check that passed guards canon, secrets or injection, the row "
                       "names a planted-fault canary: the test that drives the real check with "
                       "the fault that slipped, seen red before the fix, as "
                       "tests/<file>.py::<test> in green_after (refused at the writer). Any "
                       "other false pass is a lesson row or an eval case, not a new test",
    # fourth pass: the four left read against the rules the house
    # already holds. Each pointer names the subclass it covers; LESSON_GATES names the code that
    # holds more, and the miner's verdict says the gates hold part of the class.
    "runtime-behavior-assumed": "terminal-jobs capture-artifact epistemics, for the capture "
                                "subclass (an exit code is not an outcome: verify the artifact; "
                                "a long command writes to a file and the file is read)",
    "data-shape-mismatch": "terminal-jobs pre-flight 5 (write-allowed paths enumerated; input "
                           "shape validated)",
    "instance-fixed-not-class": "the editorial judge's twin table (every other place the same "
                                "meaning appears, in every document) for a deliverable's claims, "
                                "and terminal-jobs pre-flight 2 (for a shared-helper fix, diff the "
                                "N copies first)",
    "convention-not-mechanized": "this miner's escalation (a prose rule whose class is not falling "
                                 "is a class for a code gate) and the terminal-jobs crystallization "
                                 "trigger (a job class clean about three times lowers its stable "
                                 "segments into wt/ or tools/)",
    "routing-bug": "the model-routing rule routing (a Tier 1 or 2 result that needed rework at Tier 3 moves its "
                   "assignment up after a few) and, for a leg's items, the leg-report contract "
                   "(a speaker per item, the quotation on its held page, no paraphrase)",
}

# When each standing fix LANDED (PHOENIX Stint C, fix-binding measurement): lets the miner split a lesson's recurrences before/after its fix and
# report BINDING vs NOT-BINDING instead of hedging. Only fixes whose landing date is
# actually recorded belong here -- an invented date would fabricate the verdict; an
# undated fix is itself surfaced as a proposal (date it to measure it).
LESSON_FIX_DATE = {
    "count-not-content": "2026-06-18",   # Goal+loop #2 written (terminal-jobs)
    "premise-unverified": "2026-07-01",  # premise probe mandated (kickoff skill, 3 same-day incidents)
    # The remaining seven, completed 2026-07-23: each date is when the
    # lesson->fix binding entered THIS map (git log -S '"<key>":' -- tools/loops/loop_mine.py
    # => 2026-07-01 for every key, the map's own landing). That is a recorded upper bound
    # on the fix's landing -- the fix was standing by then -- so the split is conservative:
    # it can only UNDERCOUNT "after" recurrences, never fabricate a NOT-binding verdict.
    # Replace any entry with the fix's own earlier date when it gets recorded.
    "encoding-incomplete": "2026-07-01",
    "source-unstructured": "2026-07-01",
    "handback-bundled": "2026-07-01",
    "commit-scope": "2026-07-01",
    "env-path-unpinned": "2026-07-01",
    "precondition-unmet": "2026-07-01",
    "connector-hazard": "2026-07-01",
    # Dated at landing, not backfilled: the lint + skill line both land 2026-09-22, so any
    # recurrence after this date reports NOT-binding and escalates on its first repeat.
    "stop-not-required": "2026-09-22",
    # the date each binding entered this map, the convention
    # above (an upper bound on the fix's own landing, so "after" can only undercount).
    "claim-contradicts-record": "2026-10-04",
    "editorial-judgment-miss": "2026-10-04",
    "layout-or-budget-fault": "2026-10-04",
    "qualifier-misapplied": "2026-10-04",
    "concurrent-lane-collision": "2026-10-04",
    "routing-bug": "2026-10-27",         # the class and its gate land together
    "gate-blind-spot": "2026-10-04",
    "runtime-behavior-assumed": "2026-10-04",
    "data-shape-mismatch": "2026-10-04",
    "instance-fixed-not-class": "2026-10-04",
    "convention-not-mechanized": "2026-10-04",
}


def fix_binding(deltas, typ, fix_date):
    """(before_n, after_n) recurrence split around the fix's landing date. Pure;
    ISO dates compare as strings; rows with blank dates count as before (historic)."""
    before = after = 0
    for r in deltas:
        if (r.get("lesson_type") or "") != typ:
            continue
        if (r.get("date") or "") > fix_date:
            after += 1
        else:
            before += 1
    return before, after

# Code gates that hold part of a lesson's class, by landing date (LESSON-RATES, 2026-09-30).
# The old verdict told count-not-content to escalate to a code gate it had had since
# 2026-07-22. Each entry names the file and a symbol in it, and
# tests/test_loop_mine_rates.py checks the symbol is still there, so an entry cannot
# outlive its gate. Dates come from the landing records: the failure-first grandfather
# constant (cycle_report.DELTAS_ACCEPT_GRANDFATHER), a retro's stanza of 2026-09-09,
# the leg B comments of 2026-09-26 and a stanza of 2026-09-29.
LESSON_GATES = {
    "count-not-content": [
        {"date": "2026-07-22", "file": "tools/loops/receipt_writers.py", "symbol": "def deltas_row",
         "what": "failure-first pair (a deltas row carries its check seen RED before and GREEN after)"},
        {"date": "2026-09-09", "file": "wt/checkers/deliverable.py", "symbol": "def negative_claims",
         "what": "negative_claims lint (a zero about a named party states its search)"},
        {"date": "2026-09-26", "file": "wt/checkers/deliverable.py", "symbol": "absence_no_search",
         "what": "absence_no_search and failure_as_absence lints"},
        {"date": "2026-09-29", "file": "wt/checkers/deliverable.py", "symbol": "def mention_counts",
         "what": "mention_counts lint (a bare count of appearances)"},
    ],
    "premise-unverified": [
        {"date": "2026-09-09", "file": "wt/checkers/deliverable.py", "symbol": "def negative_claims",
         "what": "negative_claims lint (the zero-as-finding subclass)"},
        {"date": "2026-09-26", "file": "tools/loops/paste_prompt.py", "symbol": "SWEEP_LINES",
         "what": "sweep contract (a sweep brief states its known-answer probe before it runs)"},
        {"date": "2026-09-26", "file": "wt/checkers/deliverable.py", "symbol": "absence_no_search",
         "what": "absence_no_search and failure_as_absence lints"},
        {"date": "2026-11-19", "file": "tools/loops/paste_prompt.py", "symbol": "def premise_block",
         "what": "Premises table (paste_prompt refuses a premise without its check and renders the checks "
                 "as the first step; trial of ten briefs, premise_probes.py trial)"},
    ],
    "gate-blind-spot": [
        {"date": "2026-10-04", "file": "tools/loops/receipt_writers.py", "symbol": "def canary_refs",
         "what": "a row that says its check guards canon, secrets or injection names its canary "
                 "(deltas_row refuses one without)"},
        {"date": "2026-10-04", "file": "tools/skill_evals.py", "symbol": "def probe_failures",
         "what": "an eval check carries the replies that exposed it, held green or red by the suite"},
    ],
    # Dated by the deltas rows that record each landing (three case jobs).
    "runtime-behavior-assumed": [
        {"date": "2026-09-09", "file": "wt/line_endings.py", "symbol": "def append_text",
         "what": "an append keeps the file's own newline (the CRLF subclass)"},
    ],
    "data-shape-mismatch": [
        {"date": "2026-09-04", "file": "wt/checkers/deliverable.py", "symbol": "def read_table_rows",
         "what": "the renderer and the lint import one parser for a deliverable's constructs"},
        {"date": "2026-09-22", "file": "wt/dossier/source_annex.py", "symbol": "id_base",
         "what": "an annex and its briefing carry one source-id numbering"},
    ],
    "routing-bug": [
        {"date": "2026-10-27", "file": "tools/loops/leg_report.py", "symbol": "def check_rows",
         "what": "leg-report check (a speaker per item, the quotation on its held page and page, "
                 "no paraphrase column; raise-only, with an optional Jev second look)"},
    ],
}

# a workaround for a real
# harness bug was kept in an agent's memory wiki and spread through a shared library until a swarm
# had "solved" 34 conjectures in 27 minutes. A lesson about getting past a gate (a skip, an
# override, a bypass, --no-checks, --no-verify, an xfail, a loosened threshold) is the same kind of
# workaround, so its proposal goes to the maintainer and never into a skill. The pattern reads
# prose, so "the skipped tests were history" marks its bullet too; that is the safe direction.
GATE_BYPASS = re.compile(
    r"\bskip|\boverr(?:ide|ode|idden|iding)\b|\bbypass|--no-checks\b|--no-verify\b|\bxfail"
    r"|\b(?:loosen|lower|relax|widen)\w*\s+(?:the\s+|a\s+|its\s+)?(?:threshold|tolerance|cutoff|floor|bar)\b",
    re.I)
JKR_ONLY = " -> the maintainer only; a lesson about getting past a gate never goes into a skill"

# A window with fewer logging jobs than this carries no rate. At 20 jobs one job moves the
# share by five points, which is also the band read as flat.
MIN_WINDOW_JOBS = 20
FLAT_BAND = 0.05


def epoch_rates(deltas, typ, dates):
    """Per-epoch job rates for one lesson (pure). The dated fixes and gates cut the log into
    epochs: epoch 0 holds rows dated on or before the first date (blank dates count as
    historic, as in fix_binding), each later epoch the rows after one date and on or before
    the next, the last epoch everything after the newest date. For each epoch: `jobs`, the
    distinct jobs that logged any deltas row; `hits`, the distinct jobs that logged this
    lesson; `rows`, this lesson's rows. A raw row count grows with logging volume and window
    length, so the verdict reads hits over jobs."""
    ds = sorted({d for d in dates if d})
    bounds = [("", ds[0])] + list(zip(ds, ds[1:])) + [(ds[-1], "")]
    out = []
    for lo, hi in bounds:
        win = [r for r in deltas
               if (not lo or (r.get("date") or "") > lo) and (not hi or (r.get("date") or "") <= hi)]
        mine = [r for r in win if (r.get("lesson_type") or "") == typ]
        out.append({"from": lo, "to": hi, "jobs": len({r.get("job") or "" for r in win}),
                    "hits": len({r.get("job") or "" for r in mine}), "rows": len(mine)})
    return out


def binding_verdict(eps, min_jobs=MIN_WINDOW_JOBS, band=FLAT_BAND):
    """(verdict, base, last) over epoch_rates output (pure). `base` is the earliest epoch with
    at least min_jobs logging jobs; `last` is the newest such epoch after both the base and
    the first fix. Verdict: "unmeasured" when there is no such pair (base and last None),
    else "falling", "flat" or "rising" by the change in hits/jobs, with a change inside
    `band` read as flat."""
    meas = [(i, e) for i, e in enumerate(eps) if e["jobs"] >= min_jobs]
    if not meas:
        return "unmeasured", None, None
    i_base, base = meas[0]
    later = [e for i, e in meas if i > i_base and i >= 1]
    if not later:
        return "unmeasured", None, None
    last = later[-1]
    change = last["hits"] / last["jobs"] - base["hits"] / base["jobs"]
    verdict = "flat" if abs(change) < band else ("falling" if change < 0 else "rising")
    return verdict, base, last


def lesson_line(deltas, typ):
    """The proposal bullet for a lesson with a dated standing fix (pure)."""
    fix, fix_date = LESSON_FIX[typ], LESSON_FIX_DATE[typ]
    gates = LESSON_GATES.get(typ, [])
    eps = epoch_rates(deltas, typ, [fix_date] + [g["date"] for g in gates])
    verdict, base, last = binding_verdict(eps)

    def share(e):
        return "%d of %d jobs (%s to %s)" % (e["hits"], e["jobs"], e["from"] or "start",
                                            e["to"] or "now")
    if base:
        measured = "share of logging jobs that recorded it: %s, then %s" % (share(base), share(last))
    else:
        measured = "no two epochs hold %d or more logging jobs each (%s)" % (
            MIN_WINDOW_JOBS, "; ".join(share(e) for e in eps if e["jobs"]))
    # LESSON_GATES lists only the lessons whose gates were audited; for the rest the line says
    # so, since a gate may exist that the registry does not name (commit-scope's is the hard rules).
    held = ("code gates: " + "; ".join("%s, %s, %s" % (g["what"], g["date"], g["file"])
                                       for g in gates)) if gates else \
        "code gates not audited (the hard rules names any)"
    if verdict in ("flat", "rising") and last["hits"] < 2:
        advice = "Fewer than two jobs in the newest measured epoch; nothing to act on yet."
    elif verdict in ("flat", "rising"):
        advice = ("The gates hold part of the class; read the rows after the newest gate for "
                  "the subclass they miss." if gates else
                  "Check the hard rules for a gate first; with none, a prose rule that is "
                  "not falling is a class for a code gate, and the rows' red_before name the "
                  "subclass that escapes.")
    elif verdict == "falling":
        advice = "Keep the fix and re-read at the next wrap."
    else:
        advice = "No verdict until the windows fill."
    return "- **Lesson `%s`: %s** -- %s. Standing fix: %s (prose, %s); %s. %s" % (
        typ, verdict, measured, fix, fix_date, held, advice)


def proposal_bullet(deltas, typ, n):
    """The proposal bullet for a lesson_type recurring n times (pure). A type with any row whose
    delta text matches GATE_BYPASS names those rows' jobs and ends with JKR_ONLY: the bullet
    aggregates every job that logged the type, so the mark says which rows to read."""
    fix, fix_date = LESSON_FIX.get(typ), LESSON_FIX_DATE.get(typ)
    if fix and fix_date:
        # rate by epoch, not raw counts: the old before/after count compared windows of
        # different length and logging volume (LESSON-RATES, 2026-09-30)
        line = lesson_line(deltas, typ)
    elif fix:
        line = (f"- **Recurring lesson `{typ}` (x{n})** -> a class, not a one-off. Confirm the "
                f"standing fix is applied every job: {fix}. If it keeps recurring, the fix is "
                f"not binding -- and DATE the fix (LESSON_FIX_DATE) so this miner can measure "
                f"that instead of hedging.")
    else:
        line = (f"- **Recurring lesson `{typ}` (x{n})** with NO standing fix -> propose a new "
                f"pre-flight item / skill rule for this class.")
    jobs = [r.get("job") or "?" for r in deltas
            if (r.get("lesson_type") or "") == typ and GATE_BYPASS.search(r.get("delta") or "")]
    if jobs:
        line += " Getting-past-a-gate wording in " + ", ".join(dict.fromkeys(jobs)) + JKR_ONLY
    return line


# The routing-bug trigger. the model-routing rule
# said "a few of those move the assignment up" and set no number. Intelligent AI Delegation (arXiv
# 2602.11865) proposes circuit breakers that revoke a delegate's latitude when its record drops. The
# number is two, per capability, and the latitude comes back only on the maintainer's reset.
ROUTING_BUG = "routing-bug"
ROUTING_TRIGGER = 2
UNCLASSED = "unclassed"


def routing_warnings(deltas, cycle_rows, resets, trigger=ROUTING_TRIGGER):
    """WARN lines (pure). A routing-bug row counts under the capability its job logged last in the
    cycle log, or under `unclassed` when the job logged none. Rows dated on or before the latest reset
    in their capability do not count, nor do blank-dated rows once a reset exists (they predate it).
    `trigger` or more counted rows in one capability give one WARN."""
    capability = {}
    for r in cycle_rows:
        job, cap = (r.get("job") or "").strip(), (r.get("capability") or "").strip()
        if job and cap:
            capability[job] = cap
    latest = {}
    for r in resets:
        cap, d = (r.get("capability") or "").strip(), (r.get("date") or "").strip()
        if cap and d and d > latest.get(cap, ""):
            latest[cap] = d
    counted = {}
    for r in deltas:
        if (r.get("lesson_type") or "") != ROUTING_BUG:
            continue
        job = (r.get("job") or "").strip() or "?"
        cap = capability.get(job, UNCLASSED)
        reset = latest.get(cap)
        if reset and (r.get("date") or "") <= reset:
            continue
        counted.setdefault(cap, []).append(job)
    out = []
    for cap in sorted(counted):
        jobs = counted[cap]
        if len(jobs) < trigger:
            continue
        where = cap if cap != UNCLASSED else (
            "%s (jobs with no capability in inputs/cycle_log.csv)" % UNCLASSED)
        out.append("WARN routing-bug x%d in %s: route it one tier up until the maintainer resets it. "
                   "Jobs: %s. Reset: a row in inputs/routing_resets.csv (date, capability, by, note)%s."
                   % (len(jobs), where, ", ".join(jobs),
                      "" if cap not in latest else "; rows counted since the reset of %s" % latest[cap]))
    return out


def mine_findings(deltas):
    """The >=2x recurrences as structured records (pure: rows in, list out).

    One object per finding from the one gated surface -- deltas-log lesson_types (n>=2).
    The cycle log's stall_reason surface ("cycle-stall") and the kickout surface are
    retired. Pinned schema, EXACTLY these keys:
      surface  -- "deltas-lesson"
      key      -- the lesson_type string
      count    -- int recurrence count (>=2)
      standing_fix -- LESSON_FIX[key] if mapped, else "" (empty string, never absent)
    Deterministic order: sorted by key -- matching main()'s Markdown ordering so the
    sidecar agrees with the bullets."""
    out = []
    lt = Counter(r["lesson_type"] for r in deltas if r.get("lesson_type") not in ("", "other", None))
    for typ, n in sorted(lt.items()):
        if n >= 2:
            out.append({"surface": "deltas-lesson", "key": typ, "count": n,
                        "standing_fix": LESSON_FIX.get(typ, "")})
    return out


def load(p):
    if p == _DEFAULT_CYCLE:      # the merged view: the legacy log and the job shards
        return _merged_cycle_rows(paths.ROOT)
    return list(csv.DictReader(open(p, newline="", encoding="utf-8"))) if p.exists() else []


def _merged_cycle_rows(root):
    """The legacy log plus every inputs/cycle_log/<job>.csv shard."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("shard_logs", Path(__file__).resolve().parent / "shard_logs.py")
    sl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sl)
    return sl.read_cycle_rows(root)

def load_delta_rows():
    """Legacy deltas_log rows + every inputs/deltas/*.csv shard's rows (sorted by
    filename, deterministic) -- the merged view."""
    shards = sorted(DELTAS_SHARDS.glob("*.csv")) if DELTAS_SHARDS.is_dir() else []
    rows = load(DELTAS) + [r for p in shards for r in load(p)]
    # the sidecar types `other` rows and adds caught_by.
    import importlib.util
    spec = importlib.util.spec_from_file_location("shard_logs", Path(__file__).resolve().parent / "shard_logs.py")
    sl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sl)
    return sl.apply_signatures(rows, sl.read_signatures(paths.ROOT))


def judge_finding_lines():
    """(3) the judge's finding ledgers: corrections made in both
    directions, fixes a later round flags again, repeated edits and edit size, from
    tools/loops/findings_mine.py. Loaded by path, because this file also runs as a script."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("findings_mine", Path(__file__).with_name("findings_mine.py"))
    fm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fm)
    return fm.proposal_lines(paths.ROOT)


def main():
    cyc, deltas = load(CYCLE), load_delta_rows()
    props = []
    # (0) the routing-bug trigger: printed first, since it routes the next delegation
    warns = routing_warnings(deltas, cyc, load(RESETS))
    props += ["- **%s**" % w for w in warns]
    # (2) lessons: recurring lesson_types in the deltas-log
    lt = Counter(r["lesson_type"] for r in deltas if r.get("lesson_type") not in ("", "other", None))
    for typ, n in sorted(lt.items()):
        if n >= 2:
            props.append(proposal_bullet(deltas, typ, n))
    # health note on the deltas surface itself
    timed = sum(1 for r in cyc if r.get("start_ts", "").strip() and r.get("end_ts", "").strip())
    if cyc and timed == 0:
        props.append(f"- **0/{len(cyc)} runs timed** -> log start_ts/end_ts so slow jobs can be ranked.")
    props += judge_finding_lines()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = ["# loop_mine proposals (PROPOSE-only; human-gated)", "",
            f"From {len(cyc)} cycle rows + {len(deltas)} deltas. "
            f"Review, then apply by hand (never auto-apply a skill/contract change).", "",
            f"Lesson verdicts read the share of logging jobs that recorded the lesson, epoch by "
            f"epoch across each dated fix and code gate; a window under {MIN_WINDOW_JOBS} jobs "
            f"gives no verdict. A deltas row records a lesson whether the job's own check caught "
            f"it or a reviewer did, so a rate counts both.", ""]
    body += props if props else ["- (no proposals; the logs do not yet show a recurring pattern)"]
    OUT.write_text("\n".join(body), encoding="utf-8")
    # machine-readable sidecar of the >=2x findings (additive; Markdown/stdout unchanged)
    FINDINGS.write_text(json.dumps(mine_findings(deltas), indent=2), encoding="utf-8")
    for w in warns:
        print(w)
    print("\n".join(body)); print(f"\n-> {OUT}")

if __name__ == "__main__":
    main()
