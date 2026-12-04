#!/usr/bin/env python3
"""cycle_report -- read the cycle-log; surface velocity AND verified-outcome quality.

Velocity: duration where measured, lanes, ramp-up and cost per landed outcome. PLUS the
Loop-Honesty three-axis outcome model: a
fail-closed outcome/signal vocab guard and the derived measures (Verified Success / Hits Trouble),
computed from the hard gates we already run -- non-inferred.

Five columns are retired (RETIRED_COLUMNS): touches, retries,
stall_reason, brief_quality, prompt_sha were unfilled or unread. They stay in the file, legacy
rows keep parsing and passing the guard, new rows write them blank, and nothing here prints a
metric computed from them. That removed the Abandoned and Clean Handback measures (they read
touches and stall_reason) and the touches, retries and stalls lines.

The governance-vs-output ratio of commit subjects prints here by calendar month; it left orient, where it had been an alarm no stanza records acting on.

Read-only, deterministic, vocab-guarded (outcome + signals, fail-closed; legacy stall values too).
The classification logic lives in ONE importable pure function (compute_measures),
so loop_check.py reuses it and tests assert it without stdout.
Usage: py -3.13 tools/loops/cycle_report.py [optional_log_path]
"""
import sys, csv, statistics
from collections import Counter
from datetime import datetime, date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LOG = ROOT / "inputs" / "cycle_log.csv"

# The pinned cycle_log schema: Part A's 15 + the D3 loop-contract instrumentation trio
# (brief_quality / rounds / tokens) + the harness-economics pair (model_id / tier,
# PHOENIX Stint C 2026-07-22 -- what changes when the model changes must be visible in
# the log) + the versioned-prompt stamp (prompt_sha --
# the near-miss pre-annotation clause 2 generalized: sha12 of the exact prompt/workflow artifact that
# governed the run, via tools/loops/prompt_hash.py; blank = none rode it). append_row
# writes exactly these, in this order, and widens a legacy 18- or 20-col file in place
# (header swap + pad, atomic) before its first append.
CYCLE_HEADER = [
    "run_id", "job", "capability", "lane", "date", "start_ts", "end_ts", "touches",
    "retries", "stall_reason", "outcome", "stage", "success_signal", "failure_signal",
    "note", "brief_quality", "rounds", "tokens", "model_id", "tier", "prompt_sha",
]
# a shard row (inputs/cycle_log/<job>.csv) carries the 21 columns
# above plus what tools/loops/cycle_row.py reads from the session's transcript. session_id names
# the transcript; requests counts API requests; model_secs, tool_secs and wait_secs split the wall
# time (wait is the gaps between the end of an assistant turn and the next message a person typed,
# human_turns of them); read_tokens is every request's context summed. `tokens` stays the peak
# context, the figure past rows approximated by hand.
DERIVED_COLUMNS = ["session_id", "requests", "model_secs", "tool_secs", "wait_secs",
                   "human_turns", "read_tokens"]
SHARD_HEADER = CYCLE_HEADER + DERIVED_COLUMNS
_LEGACY_18_HEADER = ",".join(CYCLE_HEADER[:18])
_LEGACY_20_HEADER = ",".join(CYCLE_HEADER[:20])

# Columns no writer fills and no report reads any more (from the
# 0 of the last 12 rows carried touches, retries or a stall_reason; the brief-quality
# score and the prompt stamp were never read). They stay in the header so every legacy row still
# lines up, and append_row writes them blank.
RETIRED_COLUMNS = ("touches", "retries", "stall_reason", "brief_quality", "prompt_sha")

# Tier vocabulary mirrors tools/loops/loop_runtime.TIER_RANK (one ladder, two homes kept
# textually identical -- the divergent-copy lesson). Blank-tolerant here for historical
# rows; the fail-closed gate for NEW rows runs at the closeout --commit append
# (tools/closeout.py::cycle_econ_gate, which folds the retired cycle_lint CLI).
TIER_VOCAB = {"", "script", "cheap", "mid", "frontier"}

# Fail-closed controlled vocabularies (unknown value -> sys.exit(2), like STALL_VOCAB).
# The last three (Chrome-tool polling timeouts, a stale .git/index.lock, a hook firing from a
# drifted cwd) each name a real, recurring stall.
STALL_VOCAB = {"api-timeout", "env-preflight", "mount-staleness", "human-unavailable",
               "budget-exhausted", "gate-mismatch", "tool-timeout-polling", "git-index-lock",
               "hook-cwd-drift", "none", ""}
# outcome = goal attainment vs the brief's Done (NOT pipeline stage, which is its own column).
OUTCOME_VOCAB = {"succeeded", "partial", "failed", "no-goal"}
# success/failure signal = strength of hard verification, scored on independent axes. NONE is the
# not-scored value (closeout's default); a blank cell is a violation, never a second spelling of it.
SIGNAL_VOCAB = {"NONE", "1", "2", "3", "4", "5"}


# --- pure helpers (no I/O, no stdout) ---------------------------------------

def _sig(val):
    """Signal value -> int (NONE/blank -> 0). Caller guards membership first."""
    v = (val or "").strip()
    return 0 if v in ("", "NONE") else int(v)


_BRIEF_QUALITY_LEVELS = {"p", "w", "f"}


def _brief_quality_ok(val):
    """Blank (not scored) OR a Part-B triad: three of {p,w,f} joined by '/', with an
    optional trailing '+' (override-with-reason). Pure. (Encoder: loop_contract.brief_quality_cell.)"""
    v = (val or "").strip()
    if v == "":
        return True
    core = v[:-1] if v.endswith("+") else v
    parts = core.split("/")
    return len(parts) == 3 and all(p in _BRIEF_QUALITY_LEVELS for p in parts)


def _nonneg_int_ok(val):
    """Blank OR a non-negative integer string. Pure."""
    v = (val or "").strip()
    return v == "" or v.isdigit()


_PROMPT_SHA_HEX = set("0123456789abcdef")


def _prompt_sha_ok(val):
    """Blank OR exactly 12 lowercase hex (sha12 of the governing prompt artifact).
    Mirrors tools/loops/prompt_hash.prompt_sha_ok textually (one format, two homes
    kept identical -- the divergent-copy lesson). Pure."""
    v = (val or "").strip()
    return v == "" or (len(v) == 12 and all(c in _PROMPT_SHA_HEX for c in v))


def validate_rows(rows):
    """Return a list of (run_id, field, value) for every vocab violation.
    Pure: no print, no exit. Checks stall_reason, outcome, both signals, and the D3
    loop-contract instrumentation trio (brief_quality / rounds / tokens). All three D3
    columns are blank-tolerant (fail-OPEN on blank) so backfilled historical rows pass. The
    retired columns (RETIRED_COLUMNS) are still checked, as legacy values only: a blank passes,
    and a legacy row's old value must still be one the vocabulary knows, as it always had to be."""
    viol = []
    for r in rows:
        rid = r.get("run_id", "?")
        if (r.get("stall_reason") or "") not in STALL_VOCAB:
            viol.append((rid, "stall_reason", r.get("stall_reason", "")))
        if (r.get("outcome") or "") not in OUTCOME_VOCAB:
            viol.append((rid, "outcome", r.get("outcome", "")))
        if (r.get("success_signal") or "") not in SIGNAL_VOCAB:
            viol.append((rid, "success_signal", r.get("success_signal", "")))
        if (r.get("failure_signal") or "") not in SIGNAL_VOCAB:
            viol.append((rid, "failure_signal", r.get("failure_signal", "")))
        if not _brief_quality_ok(r.get("brief_quality")):
            viol.append((rid, "brief_quality", r.get("brief_quality", "")))
        if not _nonneg_int_ok(r.get("rounds")):
            viol.append((rid, "rounds", r.get("rounds", "")))
        if not _nonneg_int_ok(r.get("tokens")):
            viol.append((rid, "tokens", r.get("tokens", "")))
        if (r.get("tier") or "") not in TIER_VOCAB:
            viol.append((rid, "tier", r.get("tier", "")))
        if not _prompt_sha_ok(r.get("prompt_sha")):
            viol.append((rid, "prompt_sha", r.get("prompt_sha", "")))
        for col in DERIVED_COLUMNS[1:]:
            if not _nonneg_int_ok(r.get(col)):
                viol.append((rid, col, r.get(col, "")))
    return viol


def duplicate_run_ids(rows):
    """[(run_id, count)] for every run_id that appears more than once, in first-seen
    order. Pure. Two sessions appending on two branches each take the next id from the
    file they see; a merge keeps both rows unless something looks."""
    counts = {}
    for r in rows:
        rid = (r.get("run_id") or "").strip()
        counts[rid] = counts.get(rid, 0) + 1
    out, seen = [], set()
    for r in rows:
        rid = (r.get("run_id") or "").strip()
        if counts[rid] > 1 and rid not in seen:
            seen.add(rid)
            out.append((rid, counts[rid]))
    return out


def guard(rows):
    """Fail-closed gate: print the offending rows and sys.exit(2) on any violation
    (a vocab violation, or a run_id that appears twice)."""
    viol = validate_rows(rows)
    if viol:
        print("VOCAB FAIL:", viol)
        sys.exit(2)
    dups = duplicate_run_ids(rows)
    if dups:
        print("RUN_ID DUP FAIL:", dups)
        sys.exit(2)


# --- failure-first acceptance on deltas rows (PHOENIX Stint B, P1) -----------------
# The card's Given/When/Then: Given a job brief whose Expected line names a runnable
# content-validity check, When the job closes out, Then the deltas row carries the
# red_before/green_after pair -- and this lint fails closed on a NEW row missing it.
# Rows dated <= the grandfather predate the contract and pass untouched.

DELTAS_ACCEPT_GRANDFATHER = "2026-07-22"


def validate_deltas_acceptance(rows, grandfather=DELTAS_ACCEPT_GRANDFATHER):
    """(row_id, field, value) per violation on post-grandfather rows: red_before must
    start 'RED ' (the check observed failing BEFORE the work) and green_after must
    start 'GREEN ' (the same check passing after). Pure; ISO dates compare as strings."""
    viol = []
    for r in rows:
        is_new, malformed = _date_gate(r.get("date"), grandfather)
        rid = "%s/%s" % (r.get("date", "?"), r.get("job", "?"))
        if malformed:
            viol.append((rid, "date", r.get("date", "")))
            continue
        if not is_new:
            continue
        rb, ga = (r.get("red_before") or ""), (r.get("green_after") or "")
        if not rb.startswith("RED "):
            viol.append((rid, "red_before", rb))
        if not ga.startswith("GREEN "):
            viol.append((rid, "green_after", ga))
    return viol


def _ends_with_newline(p):
    """True iff the file's last byte is \\n. Caller guarantees the file exists non-empty."""
    with open(p, "rb") as f:
        f.seek(-1, 2)
        return f.read(1) == b"\n"


def append_row(fields, path=DEFAULT_LOG):
    """Append ONE cycle_log row (validate-then-write; refuse-closed: an off-vocab row raises
    ValueError and writes nothing). Writes the current 21-col CYCLE_HEADER on first use and
    widens a legacy 18- or 20-col file in place first (_widen_legacy, csv-safe + atomic). The single
    writer for contract-driven runs (retires the hand-append). The RETIRED_COLUMNS are always
    written blank: a value passed for one is dropped, never stored. newline='' + lineterminator='\\n'
    (the CRLF lesson). Heals a missing trailing newline before appending, else the new row
    glues onto the last line.
    Mirrors verdict_log.append_row."""
    row = {c: ("" if c in RETIRED_COLUMNS else str(fields.get(c, ""))) for c in CYCLE_HEADER}
    viol = validate_rows([row])
    if viol:
        raise ValueError("cycle_log: refusing off-vocab row: %s" % viol)
    p = Path(path)
    new = not p.exists() or p.stat().st_size == 0
    p.parent.mkdir(parents=True, exist_ok=True)
    if not new:
        _widen_legacy(p)
    if not new and not _ends_with_newline(p):
        with open(p, "ab") as f:
            f.write(b"\n")
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CYCLE_HEADER, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow(row)


def _shard_logs():
    import importlib.util
    spec = importlib.util.spec_from_file_location("shard_logs", Path(__file__).with_name("shard_logs.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_rows(root=ROOT, report=None):
    """The merged cycle view every reader takes: the legacy log, then each job's shard
    (tools/loops/shard_logs.py::read_cycle_rows)."""
    return _shard_logs().read_cycle_rows(root, report=report)


def _same_run(existing, fields):
    """The existing row of the same run as ``fields`` (equal non-blank session_id and start_ts), or
    None. Two rows of one session with different starts are two transcript windows, each its own
    run. Pure."""
    sid = (fields.get("session_id") or "").strip()
    start = (fields.get("start_ts") or "").strip()
    if not (sid and start):
        return None
    return next((r for r in existing if (r.get("session_id") or "").strip() == sid
                 and (r.get("start_ts") or "").strip() == start), None)


def _resolve_run_id(sl, existing, fields, job):
    """(run id, same-run row or None) for ``fields`` against the shard's ``existing`` rows. Pure.
    The same run keeps its row's id. Otherwise the caller's id, or ``<job>.<date>``, unless a row of
    ANOTHER SESSION holds it (both rows name a session, and they differ): then the id steps to
    ``.2`` and up past every id in the shard, so a second session closing out the same job the same
    day keeps the first session's row. A row of the same
    session is replaced as before: a typed --wall-minutes moves start_ts on every retry, so the
    start cannot tell a retry from a new run. A row that names no session is
    replaced as before too."""
    same_run = _same_run(existing, fields)
    rid = (fields.get("run_id") or "").strip() or sl.cycle_run_id(job, fields.get("date") or "")
    if same_run is not None:
        return same_run.get("run_id") or rid, same_run
    mine = (fields.get("session_id") or "").strip()
    holder = next((r for r in existing if (r.get("run_id") or "") == rid), None)
    theirs = (holder.get("session_id") or "").strip() if holder is not None else ""
    if mine and theirs and theirs != mine:
        taken = {(r.get("run_id") or "") for r in existing}
        base, n = rid, 1
        while rid in taken:
            n += 1
            rid = "%s.%d" % (base, n)
    return rid, None


def shard_run_id(fields, root=ROOT):
    """The run id write_shard_row would give ``fields`` now, for a close-out's dry run to print."""
    sl = _shard_logs()
    job = (fields.get("job") or "").strip()
    if not job:
        raise ValueError("cycle_log: a shard row needs a job")
    return _resolve_run_id(sl, sl._read_csv_rows(sl.cycle_shard_path(job, root)), fields, job)[0]


def write_shard_row(fields, root=ROOT):
    """Write ONE row to its job's shard, inputs/cycle_log/<job>.csv, and return (path, row).
    The run id is ``<job>.<date>`` (shard_logs.cycle_run_id) unless ``fields`` names one. A row
    whose run id the shard already holds replaces it, so a close-out re-run refreshes its own row
    instead of adding a second; other rows in the shard are kept. A row with the same non-blank
    session_id and start_ts as a row already there is the same run closing out again (a transcript's
    figures run from its first timestamp), so it replaces that row and keeps its run id and date,
    whatever date or run id the caller gives: a run that closes out on both sides of midnight keeps
    one row. An id held by a row of another session steps to ``.2``
    and up instead (_resolve_run_id). Validate-then-write, the retired columns blank, SHARD_HEADER order,
    LF endings. Refuses a blank job."""
    sl = _shard_logs()
    job = (fields.get("job") or "").strip()
    if not job:
        raise ValueError("cycle_log: a shard row needs a job")
    p = sl.cycle_shard_path(job, root)
    existing = sl._read_csv_rows(p)
    rid, same_run = _resolve_run_id(sl, existing, fields, job)
    row = {c: ("" if c in RETIRED_COLUMNS else str(fields.get(c, "") or "")) for c in SHARD_HEADER}
    if same_run is not None:
        row["date"] = same_run.get("date") or row["date"]
    row["run_id"] = rid
    viol = validate_rows([row])
    if viol:
        raise ValueError("cycle_log: refusing off-vocab row: %s" % viol)
    kept = [r for r in existing if (r.get("run_id") or "") != rid]
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(p) + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SHARD_HEADER, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        for r in kept + [row]:
            w.writerow({c: r.get(c, "") or "" for c in SHARD_HEADER})
    import os
    os.replace(tmp, p)
    return p, row


def _widen_legacy(p):
    """One-time in-place widening of a legacy cycle log to the current CYCLE_HEADER:
    an 18-col (pre model_id/tier) or 20-col (pre prompt_sha) header is swapped and
    every RECORD padded with the missing empty cells. csv-module based, NOT
    line-based -- a quoted cell containing an embedded newline is one record across
    several physical lines, and a line-based pad would inject ',,' inside the cell
    (the B+C review reproduced exactly that). Atomic (tmp + os.replace); a no-op on
    an already-current file; refuses closed on an unrecognized header (never
    guesses a schema)."""
    import os
    with open(p, newline="", encoding="utf-8") as f:
        first = f.readline().rstrip("\r\n")
        if first == ",".join(CYCLE_HEADER):
            return
        if first == _LEGACY_18_HEADER:
            pad = len(CYCLE_HEADER) - 18
        elif first == _LEGACY_20_HEADER:
            pad = len(CYCLE_HEADER) - 20
        else:
            raise ValueError("cycle_log: unrecognized header, refusing to widen: %r"
                             % first[:120])
        records = list(csv.reader(f))
    tmp = str(p) + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(CYCLE_HEADER)
        for rec in records:
            if rec:
                w.writerow(rec + [""] * pad)
    os.replace(tmp, p)


# --- harness economics (PHOENIX Stint C, the maintainer cost additions 2026-07-22) -------------
# Cost per successfully LANDED outcome, review debt priced in. The metric the whole
# plan ranks against: a harness change is good iff it lowers this number.

CYCLE_ECON_GRANDFATHER = "2026-07-22"


def _date_gate(datestr, grandfather):
    """(is_new, is_malformed): a well-formed ISO date after the grandfather is 'new'
    (gated); before/on it is grandfathered; a BLANK or non-ISO date is MALFORMED and
    fails closed -- the B+C review showed '' <= grandfather quietly classifying an
    undatable row as historic, which turns every date-gated contract fail-open."""
    import re as _re
    v = (datestr or "").strip()
    if not _re.match(r"^\d{4}-\d{2}-\d{2}$", v):
        return False, True
    return v > grandfather, False


def validate_cycle_economics(rows, grandfather=CYCLE_ECON_GRANDFATHER):
    """(run_id, field, value) per violation on post-grandfather rows: start_ts/end_ts
    must PARSE (via _minutes_between -- present-but-unparseable would silently drop
    the row from the very metric the columns exist for), tokens must be digits,
    model_id/tier non-blank. A blank/non-ISO date is itself a violation (undatable
    rows cannot claim the grandfather). Pure; the fail-closed call site is the closeout
    --commit append (tools/closeout.py::cycle_econ_gate), one row at a time."""
    viol = []
    for r in rows:
        is_new, malformed = _date_gate(r.get("date"), grandfather)
        rid = r.get("run_id", "?")
        if malformed:
            viol.append((rid, "date", r.get("date", "")))
            continue
        if not is_new:
            continue
        for field in ("start_ts", "end_ts", "model_id", "tier"):
            if not (r.get(field) or "").strip():
                viol.append((rid, field, r.get(field, "")))
        if not (r.get("tokens") or "").strip().isdigit():
            viol.append((rid, "tokens", r.get("tokens", "")))
        if ((r.get("start_ts") or "").strip() and (r.get("end_ts") or "").strip()
                and _minutes_between(r.get("start_ts"), r.get("end_ts")) is None):
            viol.append((rid, "start_ts/end_ts", "present but unparseable/negative"))
    return viol


def _minutes_between(start_ts, end_ts):
    """Wall minutes between two ISO-ish timestamps (YYYY-MM-DDTHH:MM[:SS][Z]); None if
    either side is blank/unparseable (the row drops out of the minutes metric, never
    crashes the report)."""
    out = []
    for v in (start_ts, end_ts):
        v = (v or "").strip().rstrip("Z")
        try:
            out.append(datetime.fromisoformat(v))
        except ValueError:
            return None
    mins = (out[1] - out[0]).total_seconds() / 60.0
    return mins if mins >= 0 else None


def cost_per_landed_outcome(rows):
    """The Stint C metric, per capability. Pure.

    landed      = outcome 'succeeded' AND stage 'delivered' (an outcome that merely
                  ran is an attempt, not a landing).
    tokens      = sum of the tokens column (blank/non-digit = 0; the closeout append
                  gate is what forces new rows to carry real digits).
    minutes     = sum of parseable end_ts - start_ts.
    attention   = the review-debt term, the maintainer's addition: the rounds column summed over
                  the capability's rows. It once added the retries column and each
                  job's kickouts; both are retired, so
                  the unmatched-kickouts bucket went with them.
    Ratios are None when landed == 0 -- cost with nothing landed is unbounded, and
    printing a number there would be the count-not-content mistake in a new costume."""
    by_cap = {}
    for r in rows:
        cap = (r.get("capability") or "?").strip() or "?"
        c = by_cap.setdefault(cap, {"rows": 0, "landed": 0, "tokens": 0,
                                    "minutes": 0.0, "attention": 0})
        c["rows"] += 1
        if (r.get("outcome") or "") == "succeeded" and (r.get("stage") or "") == "delivered":
            c["landed"] += 1
        tok = (r.get("tokens") or "").strip()
        c["tokens"] += int(tok) if tok.isdigit() else 0
        mins = _minutes_between(r.get("start_ts"), r.get("end_ts"))
        if mins is not None:
            c["minutes"] += mins
        v = (r.get("rounds") or "").strip()
        c["attention"] += int(v) if v.isdigit() else 0
    for c in by_cap.values():
        n = c["landed"]
        c["tokens_per_landed"] = round(c["tokens"] / n) if n else None
        c["minutes_per_landed"] = round(c["minutes"] / n, 1) if n else None
        c["attention_per_landed"] = round(c["attention"] / n, 2) if n else None
    return by_cap


# --- deltas-log lesson_type vocab ------------------------
# A CLOSED controlled vocabulary for inputs/deltas_log.csv's lesson_type column, so
# recurrence-by-lesson_type aggregates (loop_mine's >=2x surface) instead of
# fragmenting across free-text strings. Members: every loop_mine LESSON_FIX key
# (so each controlled type lines up with its standing fix) PLUS `other` as the
# explicit escape hatch. The commit-scope family REUSES the existing `commit-scope`
# token (no new token, so loop_mine's LESSON_FIX stays byte-stable).
#
# These functions are NEW and separately named (validate_deltas_rows / guard_deltas):
# the existing validate_rows / guard above are byte-identical and never call them.
# guard_deltas is fail-closed but runs ONLY from the opt-in tools/loops/deltas_lint.py
# CLI -- NEVER auto-invoked at orient / loop_check / cycle_report, so the still-off-vocab
# historical log cannot brick session start before the controlled set is backfilled.
LESSON_TYPE_VOCAB = {
    "premise-unverified", "encoding-incomplete", "source-unstructured",
    "handback-bundled", "commit-scope", "env-path-unpinned",
    "precondition-unmet", "count-not-content", "connector-hazard",
    "stop-not-required", "other",
    # ten classes from the Tier 2 relabel of the 199 `other`
    # rows (probe 8 of 8, verbatim evidence), adopted on the maintainer's delegation where a class had at
    # least five rows and a fix of its own; stale-state-relied-on folded into
    # premise-unverified and fixture-misleads-test into gate-blind-spot. The relabels ride in
    # inputs/deltas_signature.csv (tools/loops/shard_logs.py::apply_signatures).
    "claim-contradicts-record", "editorial-judgment-miss", "gate-blind-spot",
    "layout-or-budget-fault", "qualifier-misapplied", "convention-not-mechanized",
    "data-shape-mismatch", "runtime-behavior-assumed", "concurrent-lane-collision",
    "instance-fixed-not-class",
    # a Tier 1 or 2 result that needed
    # rework at Tier 3. the model-routing rule moves an assignment up after "a few"; logged only in stanza prose,
    # nothing counted them, so a second case could not be seen.
    "routing-bug",
}


def validate_deltas_rows(rows):
    """Return (row_id, "lesson_type", value) for every deltas-log row whose
    lesson_type is not in LESSON_TYPE_VOCAB. Pure: no print, no exit. The row_id is
    the row's `job`. Checks ONLY lesson_type -- never the cycle-log fields."""
    viol = []
    for r in rows:
        rid = r.get("job", "?")
        if (r.get("lesson_type") or "") not in LESSON_TYPE_VOCAB:
            viol.append((rid, "lesson_type", r.get("lesson_type", "")))
    return viol


def guard_deltas(rows):
    """Fail-closed gate for the deltas-log lesson_type vocab: print + sys.exit(2) on
    any violation. Opt-in only (tools/loops/deltas_lint.py); not auto-run anywhere."""
    viol = validate_deltas_rows(rows)
    if viol:
        print("LESSON_TYPE VOCAB FAIL:", viol)
        sys.exit(2)


def classify_row(row):
    """The Loop-Honesty derived measures for one row (spec 5.3), as booleans.

    Verified Success = outcome succeeded AND success_signal >= 4.
    Hits Trouble     = failure_signal >= 3.
    Spec 5.3's Abandoned and Clean Handback read touches and stall_reason, both retired
    (RETIRED_COLUMNS), so on a new row one would count every failure and the other never;
    they were dropped rather than left to read as a wrong number."""
    outcome = (row.get("outcome") or "").strip()
    succ = _sig(row.get("success_signal"))
    fail = _sig(row.get("failure_signal"))
    return {
        "verified_success": outcome == "succeeded" and succ >= 4,
        "hits_trouble": fail >= 3,
    }


def _parse_date(val):
    """The cycle-log `date` column (ISO YYYY-MM-DD) -> a date, or None if blank/unparseable.
    No I/O; tolerant by design so a malformed date drops the row from the metric rather
    than crashing the report."""
    v = (val or "").strip()
    if not v:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        return None


def ramp_up_days(rows, capability):
    """Ramp-up time for one capability (the solo-founder onboarding
    metric -- how fast a new source/domain goes from first touch to a hard-verified win).

    Definition (brief Job 3 §4): calendar days from the capability's FIRST cycle-log row
    to its FIRST row marked Verified Success, where Verified Success reuses classify_row
    (outcome succeeded AND success_signal >= 4 -- the same non-inferred gate as everywhere
    else, never re-derived here).

    Returns None when the capability has no dated row, or no Verified-Success row yet
    (still ramping -- an honest 'not onboarded' rather than a fabricated 0). Returns 0
    when the first row is itself a Verified Success. Pure."""
    cap = (capability or "").strip()
    if not cap:
        return None
    cap_rows = [r for r in rows if (r.get("capability") or "").strip() == cap]
    dates = [d for d in (_parse_date(r.get("date")) for r in cap_rows) if d]
    if not dates:
        return None
    vs_dates = [d for d in (_parse_date(r.get("date")) for r in cap_rows
                            if classify_row(r)["verified_success"]) if d]
    if not vs_dates:
        return None
    return (min(vs_dates) - min(dates)).days


def ramp_up_by_capability(rows):
    """ramp_up_days for every tagged capability, in first-seen order. Untagged rows
    (blank capability) are not a capability and are skipped. Pure."""
    caps, seen = [], set()
    for r in rows:
        c = (r.get("capability") or "").strip()
        if c and c not in seen:
            seen.add(c)
            caps.append(c)
    return {c: ramp_up_days(rows, c) for c in caps}


def compute_measures(rows):
    """Aggregate the derived measures over a list of cycle-log rows. Pure."""
    n = len(rows)
    cls = [classify_row(r) for r in rows]
    vs = sum(c["verified_success"] for c in cls)
    ht = sum(c["hits_trouble"] for c in cls)
    return {
        "n": n,
        "verified_success": vs,
        "hits_trouble": ht,
        "verified_success_rate": (vs / n) if n else 0.0,
        "hits_trouble_rate": (ht / n) if n else 0.0,
    }


def print_outcome_block(rows):
    """Print the Loop-Honesty derived measures (spec 5.3)."""
    m = compute_measures(rows)
    print(f"  verified-success: {m['verified_success']}/{m['n']} "
          f"({m['verified_success_rate']*100:.0f}%)  [succeeded AND success_signal>=4]")
    print(f"  hits-trouble:     {m['hits_trouble']}/{m['n']} "
          f"({m['hits_trouble_rate']*100:.0f}%)  [failure_signal>=3]")
    print("  outcomes:", dict(Counter(r["outcome"] for r in rows)))
    print("  stages:  ", dict(Counter(r.get("stage", "") for r in rows)))


def print_velocity_block(rows):
    """Print the velocity lines: lanes and duration where measured. Nothing here reads the retired
    columns (touches per run, retries and stalls were the other three lines of this block)."""
    n = len(rows)
    print("  lanes:   ", dict(Counter(r["lane"] for r in rows)))
    durs = []
    for r in rows:
        m = _minutes_between(r.get("start_ts"), r.get("end_ts"))  # ONE parser everywhere
        if m is not None:
            durs.append(m)
    if durs:
        print(f"  duration(min): measured {len(durs)}/{n} median={statistics.median(durs):.1f} mean={statistics.mean(durs):.1f}")
    else:
        print(f"  duration: 0/{n} runs carry start_ts+end_ts -> populate going forward to rank slow jobs")


def print_wait_block(rows):
    """Wait on a person, from the rows cycle_row.py derived from transcripts (blank elsewhere)."""
    timed = [r for r in rows if (r.get("wait_secs") or "").strip().isdigit()
             and (r.get("start_ts") or "").strip() and (r.get("end_ts") or "").strip()]
    if not timed:
        print("  wait on a person: no derived row yet (tools/loops/cycle_row.py writes them)")
        return
    wait = sum(int(r["wait_secs"]) for r in timed)
    model = sum(int(r.get("model_secs") or 0) for r in timed)
    tool = sum(int(r.get("tool_secs") or 0) for r in timed)
    print(f"  derived rows {len(timed)}: wait on a person {wait // 60}m, model {model // 60}m, "
          f"tools {tool // 60}m")


# The judge's two error rates, per period (recon 2.3):
# escaped errors are verdict rows whose note opens with "escaped:" (a claim
# that reached a shipped document and was killed after); overruled holds are rows the maintainer
# overruled as wrong (`overruled == yes`). Read from inputs/verdict_log.csv; the period is
# the month of `ts`. Nothing here judges; it counts what the ledger already says.
ESCAPED_TAG = "escaped:"


def judge_counts(verdict_rows):
    """{YYYY-MM: {escaped_errors, overruled_holds}} from verdict-ledger rows. Pure."""
    out = {}
    for r in verdict_rows:
        period = (r.get("ts") or "")[:7]
        if len(period) != 7:
            continue
        c = out.setdefault(period, {"escaped_errors": 0, "overruled_holds": 0})
        if (r.get("note") or "").strip().lower().startswith(ESCAPED_TAG):
            c["escaped_errors"] += 1
        if (r.get("overruled") or "").strip().lower() == "yes":
            c["overruled_holds"] += 1
    return dict(sorted(out.items()))


def finding_counts(finding_rows):
    """{YYYY-MM: {overruled, decided}} from the judge's finding ledgers. The verdict ledger has no judge rows, so the overruled-hold count above stayed at
    zero; the ledgers record each finding's outcome and the day it was decided. Decided is applied
    plus overruled, the study's denominator (not-acted and open excluded), so overruled over
    decided is the judge's false-hold rate for the month. Pure."""
    out = {}
    for r in finding_rows:
        outcome, period = (r.get("outcome") or ""), (r.get("outcome_on") or "")[:7]
        if outcome not in ("applied", "overruled") or len(period) != 7:
            continue
        c = out.setdefault(period, {"overruled": 0, "decided": 0, "by_text": 0})
        c["decided"] += 1
        c["overruled"] += outcome == "overruled"
        c["by_text"] += (r.get("outcome_by") or "") == "auto"
    return dict(sorted(out.items()))


def print_judge_block(counts, findings=None):
    print("JUDGE (escaped errors beside overruled holds, per month; both from the verdict ledger):")
    if not counts:
        print("  none recorded yet -> tag an escaped claim's verdict row 'escaped: ...' and an overruled hold 'overruled=yes'")
    for period, c in counts.items():
        print(f"  {period}: escaped errors {c['escaped_errors']}  overruled holds {c['overruled_holds']}")
    if findings:
        print("JUDGE FINDINGS (overruled over decided, per month; from the <stem>.findings.csv ledgers):")
        for period, c in findings.items():
            rate = 100 * c["overruled"] // c["decided"] if c["decided"] else 0
            print(f"  {period}: findings overruled {c['overruled']} of {c['decided']} decided ({rate}%); "
                  f"{c['by_text']} applied by the text alone, which no person ruled on")


# Governance commits against output commits, by calendar month. The
# ratio began as an alarm at every orient in the session (context-governance eval 2026-07-23,
# rec 4): it fired three times in five weeks and no stanza records acting on one, so it became a count
# a reader can read once a report. It measures process weight against graph and deliverable work; it
# gates nothing and asks for nothing. The classifier is pure and importable (loop_check re-exports it).
GOV_MARKERS = ("eval", "gate", "guard", "hook", "harness", "skill", "loop",
               "retro", "adr", "close-out", "closeout", "handoff", "governance",
               "enforcement", "lint", "canary", "patch", "plugin", "workflow",
               "brief", "instrument", "sweep", "wire", "trim")
OUT_MARKERS = ("hydrate", "ingest", "mint", "dossier", "edge", "node", "canon",
               "tier", "dedup", "lead", "irrigation", "graph", "source", "filing",
               "docket", "pardon", "gleif", "fec", "fara", "scotus", "recon",
               "enrich",
               # Founder-track deliverables (2026-08-05): the ratified strategy makes
               # outreach/pitch/partner/brand work the priority OUTPUT lane, but the
               # markers were all graph words, so those commits classified unknown or
               # governance. Substring-safe tokens picked from real subjects ("vision"
               # and "call" rejected: revision/recall). Recorded at the time: this
               # recalibration did not change the August ratio, because that month's
               # commits were process-heavy with or without these markers.
               "outreach", "pitch", "funder", "partner", "one-pager", "nudge",
               "masthead", "brand")
GOV_MONTHS = 3          # calendar months shown: this one and the two before it


def classify_subject(subject):
    """'governance' | 'output' | 'unknown' for one commit subject. Output markers
    win ties: a commit that touches the graph AND its process is graph work paid
    for; the ratio is meant to show process-ONLY stretches."""
    s = subject.lower()
    if any(m in s for m in OUT_MARKERS):
        return "output"
    if any(m in s for m in GOV_MARKERS):
        return "governance"
    return "unknown"


def _window_months(today, months):
    """[(year, month)] for the `months` calendar months ending with today's, oldest first."""
    out = []
    for back in range(months - 1, -1, -1):
        year, month = today.year, today.month - back
        while month < 1:
            month, year = month + 12, year - 1
        out.append((year, month))
    return out


def governance_months(commits, today=None, months=GOV_MONTHS):
    """One row per calendar month for the last `months` months, oldest first, from `commits`, a list
    of (date, subject) pairs: month ('YYYY-MM'), governance, output, unclassified, and ratio (governance
    over governance plus output; None when none of the month's commits classify). The date is a date or
    a 'YYYY-MM-DD' string; a pair with no readable date, or outside the window, is left out. Pure."""
    today = today or date.today()
    rows = {"%04d-%02d" % ym: {"month": "%04d-%02d" % ym, "governance": 0, "output": 0, "unclassified": 0}
            for ym in _window_months(today, months)}
    for when, subject in commits:
        d = when if isinstance(when, date) else _parse_date(when)
        row = rows.get("%04d-%02d" % (d.year, d.month)) if d else None
        if row is None:
            continue
        kind = classify_subject(subject or "")
        row[kind if kind != "unknown" else "unclassified"] += 1
    for row in rows.values():
        classified = row["governance"] + row["output"]
        row["ratio"] = (row["governance"] / classified) if classified else None
    return list(rows.values())


def print_governance_block(rows):
    """Print the monthly ratio rows `governance_months` returns."""
    print("GOVERNANCE VS OUTPUT (commit subjects by calendar month; a count to read, not a gate):")
    for r in rows:
        tail = "no classified commits" if r["ratio"] is None else "ratio %.0f%%" % (r["ratio"] * 100)
        print("  %s: %d governance / %d output (%d unclassified)  %s"
              % (r["month"], r["governance"], r["output"], r["unclassified"], tail))


def recent_commits(since, root=None):
    """(date, subject) for every commit on HEAD since `since`, newest first. Raises when git cannot
    answer (the caller turns that into one line, as the ratio line always did)."""
    import subprocess
    r = subprocess.run(["git", "log", "--since=" + since, "--date=short", "--pretty=%ad%x09%s"],
                       cwd=root or ROOT, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=10)
    if r.returncode != 0:
        raise RuntimeError("git log exited %d" % r.returncode)
    out = []
    for line in r.stdout.splitlines():
        when, tab, subject = line.partition("\t")
        if tab:
            out.append((when, subject))
    return out


def governance_block(today=None, root=None):
    """Print the monthly governance ratio from `git log`; fail-soft: no git, no block, one line saying so.
    Git reads a bare date at the current time of day, so the query opens a day before the window and
    `governance_months` makes the exact cut by month."""
    today = today or date.today()
    try:
        year, month = _window_months(today, GOV_MONTHS)[0]
        since = (date(year, month, 1) - timedelta(days=1)).isoformat()
        print_governance_block(governance_months(recent_commits(since, root), today))
    except Exception as e:
        print(f"  (governance by month unavailable: {e.__class__.__name__})")


def print_lead_block(rates):
    """The lead desk's the autonomy boundary instrument: agent actions by class and how many the editor overturned. `rates` is wt.leads.ledger.rates(rows)."""
    print("LEAD DESK (the autonomy boundary instrument: actions by actor and class, and how many were overturned; "
          "from inputs/leads/lead_ledger.csv):")
    if not rates:
        print("  no rows yet -> the first surfaced lead starts the measurement")
        return
    for (actor, action), c in rates.items():
        print(f"  {actor} {action}: {c['n']} row(s), {c['acknowledged']} acknowledged, "
              f"{c['overturned']} overturned")


def lead_ledger_rates(path=None):
    """Load and validate the lead ledger and return its rates, or {} with the problems printed."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from wt.leads import ledger as L  # noqa
    header, rows = L.load(path or (ROOT / "inputs" / "leads" / "lead_ledger.csv"))
    problems = L.validate(header, rows)
    for p in problems:
        print("  lead ledger RULE:", p)
    return {} if problems else L.rates(rows)


def main(argv=None):
    argv = sys.argv if argv is None else argv
    if len(argv) > 1:
        log = Path(argv[1]).resolve()
        rows = list(csv.DictReader(open(log, newline="", encoding="utf-8")))
        label = log.name
    else:
        rep = {}
        rows = load_rows(ROOT, report=rep)
        label = "cycle_log.csv + %d shard(s) in inputs/cycle_log/" % rep["shards"]
    guard(rows)  # fail-closed: outcome + signal vocab (and any legacy value in a retired column)
    n = len(rows)
    print(f"cycle-log: {n} runs  ({label})")
    print_wait_block(rows)
    print("OUTCOME QUALITY (non-inferred; from the hard gates we already run):")
    print_outcome_block(rows)
    print("VELOCITY:")
    print_velocity_block(rows)
    print("RAMP-UP (calendar days, first row -> first Verified Success; the onboarding metric):")
    ramps = ramp_up_by_capability(rows)
    if ramps:
        for c, d in ramps.items():
            print(f"  {c}: " + (f"{d}d" if d is not None else "still ramping (no Verified Success yet)"))
    else:
        print("  no capability tags yet -> set a row's `capability` to time a new source/domain onboarding")
    econ = cost_per_landed_outcome(rows)
    print("COST PER LANDED OUTCOME (PHOENIX Stint C; review debt in the numerator):")
    for cap, c in sorted(econ.items()):
        ratios = ("tokens/landed=%s min/landed=%s attention/landed=%s"
                  % (c["tokens_per_landed"], c["minutes_per_landed"],
                     c["attention_per_landed"])
                  if c["landed"] else "NOTHING LANDED -- cost unbounded, rows=%d" % c["rows"])
        print(f"  {cap}: landed {c['landed']}/{c['rows']}  {ratios}")
    governance_block()
    verdict_path = ROOT / "inputs" / "verdict_log.csv"
    verdicts = (list(csv.DictReader(open(verdict_path, newline="", encoding="utf-8")))
                if verdict_path.exists() else [])
    import importlib.util
    spec = importlib.util.spec_from_file_location("findings_mine", Path(__file__).with_name("findings_mine.py"))
    fm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fm)
    print_judge_block(judge_counts(verdicts), finding_counts(fm.load_rows(ROOT)))
    print_lead_block(lead_ledger_rates())


if __name__ == "__main__":
    main()
