#!/usr/bin/env python3
"""closeout.py -- deterministic session close-out assistant (Latent Trace).

Run TERMINAL-SIDE (`py -3.13 tools/closeout.py ...`), where git and the files are
reliable. Do NOT run it from the Cowork sandbox: that mount serves terminal-written
files stale/truncated, so ops_check/loop_check and git reads there are unreliable
(the very class of failure this script exists to route around).

What it removes (the slow, error-prone parts of close-out):
  * Hand-assembling the commit pathspec, then hitting "pathspec did not match"
    because a NEW file is untracked. It classifies each named path and emits
    `git add <untracked>; git commit -m "<msg>" -- <all named>` correctly.
  * Forgetting a changed file, or sweeping another lane's staged file. It lists
    every changed path NOT in your scope (the inverse-sweep check), so scope is
    explicit and a cross-lane file is never swept in silently.
  * Running ops_check / loop_check as separate manual steps. It runs both and
    summarises, and refuses --commit while ops_check FAILs.

Safety: PREPARES by default (prints, mutates nothing). Pass --commit to run the
scoped pathspec commit (commits are the maintainer's; this runs only when asked).
It never uses `git add -A`/`.`, never a bare `git commit`, never adds an
AI-attribution trailer (the -m message is passed through verbatim).

Usage:
  py -3.13 tools/closeout.py -m "message" <path> [<path> ...]      # dry run
  py -3.13 tools/closeout.py -m "message" --commit <path> ...      # execute
  py -3.13 tools/closeout.py                                       # checks + show changed paths
  py -3.13 tools/closeout.py --brief <brief> --stanza <shard> --body-out work/<job>/pr_body.md
                                                                   # the house PR body (after the commit)

--body-out renders the house PR body through the remote close-out's own
renderer (tools/remote_closeout.py::render_pr), so both lanes produce it by tool: Verification
carries this run's check verdicts, the scope verdict against the briefs' guardrails blocks, the
suite, and the claims step's lines (the stanza's suite counts and
gate words read against this run's suite line and the captures its "Captures:" line names). A RED
scope or suite writes no body; an unbacked claim does not stop it. Run it after the commit and
before every push.
"""
import argparse
import csv
import datetime as _dt
import importlib.util as _ilu
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CYCLE_LOG = ROOT / "inputs" / "cycle_log.csv"
BRIEF_RELPATH = "docs/context/Context_Brief_current.md"
_BRIEF_ANCHOR = "## Current system state (pointers, not numbers)\n"


def _load_tools_loops(name):
    """Load a tools/loops module by path (tools/loops is not a package). Stdlib-only."""
    spec = _ilu.spec_from_file_location(name, ROOT / "tools" / "loops" / (name + ".py"))
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cycle_report = _load_tools_loops("cycle_report")
receipt_writers = _load_tools_loops("receipt_writers")
shard_logs = _load_tools_loops("shard_logs")
board_lag = _load_tools_loops("board_lag")


def board_touch_violations(named, tasks_path=None):
    """Commit scope vs open-card path anchors: touching a
    card's anchored paths without touching docs/tasks.md returns [(card, hits)] --
    the prose 'update the card at close-out' rule made code-true, same fail-closed
    shape as the handoff refusal. Parser lives in tools/loops/board_lag.py
    (ONE home, never a divergent copy)."""
    p = Path(tasks_path) if tasks_path else (ROOT / "docs" / "tasks.md")
    if not p.exists():
        return []
    cards = board_lag.parse_cards(p.read_text(encoding="utf-8", errors="replace"))
    return board_lag.board_touch_violations(named, cards)


def _run(cmd, encoding=None):
    """`cmd` at the repo root, output captured as text. git writes UTF-8 whatever the locale
    (and `status -z` prints paths unquoted), so the git calls pass encoding="utf-8"; a Python
    child writes its piped stdout in the locale codec, so run_check keeps the default.
    errors="replace" either way: under cp1252 one undefined byte (0x81/0x8d/0x8f/0x90/0x9d) makes
    the reader thread drop the whole stream as None. Print captured text via
    _ascii(), since a cp1252 stdout cannot encode U+FFFD."""
    return subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                          encoding=encoding, errors="replace")


def _ascii(s):
    """`s` printable on a cp1252 stdout: non-ASCII as backslash escapes."""
    return s.encode("ascii", "backslashreplace").decode("ascii")


def git_status():
    """Return {path: XY} for every changed path (porcelain v1, NUL-delimited).
    --untracked-files=all: porcelain reports an untracked DIRECTORY as one `?? dir/`
    entry by default, so a new file inside it would classify [NO CHANGE] and
    drop from the commit scope (stanza shards live in new dirs)."""
    r = _run(["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
             encoding="utf-8")
    out = {}
    if r.returncode != 0:
        print("WARN: git status failed:", _ascii(r.stderr.strip()), file=sys.stderr)
        return out
    toks = r.stdout.split("\0")
    i = 0
    while i < len(toks):
        rec = toks[i]
        if not rec:
            i += 1
            continue
        xy, path = rec[:2], rec[3:]
        out[path] = xy
        # a rename/copy record is followed by its source path in the next token
        i += 2 if ("R" in xy or "C" in xy) else 1
    return out


def classify(named, status):
    untracked, tracked, missing = [], [], []
    for p in named:
        xy = status.get(p)
        if xy is None:
            missing.append(p)
        elif xy == "??":
            untracked.append(p)
        else:
            tracked.append(p)
    return untracked, tracked, missing


def handoff_in_scope(named):
    """True iff a session-handoff file is among the commit-scope paths. A terminal close-out
    MUST write a stanza to docs/session-handoffs/Session_Handoff_<date>.md so the Cowork lane
    sees the work: Cowork reads the handoff FIRST at orient and reads the working TREE (it does
    not pull), so chat / other artifacts do NOT reach it. This is the mechanical
    backstop for a close-out without a handoff stanza. A stanza SHARD
    (docs/session-handoffs/stanzas/<date>/<job>.md) satisfies it too:
    orient merges shards into the dated file the Cowork lane reads. Pure."""
    return any(("docs/session-handoffs/Session_Handoff_" in q
                or "docs/session-handoffs/stanzas/" in q)
               for q in (p.replace("\\", "/") for p in named))


def _read_cycle_rows(path=CYCLE_LOG):
    if not Path(path).exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def next_run_id(rows):
    """Next R### id: max existing R-number + 1, else R001. Pure."""
    nums = [int(r["run_id"][1:]) for r in rows
            if (r.get("run_id") or "").startswith("R") and r["run_id"][1:].isdigit()]
    return "R%03d" % ((max(nums) + 1) if nums else 1)


def build_cycle_row(*, run_id, job, capability, outcome, success_signal="NONE",
                    failure_signal="NONE", stage="", note="", lane="terminal-claude-code",
                    date=None, tokens="", wall_minutes="", model_id="", tier=""):
    """One cycle_log row (the close-out feed). `capability` + `outcome` are the
    deliberate honest calls; signals default to NONE (not-scored), the rest blank. Pure -- the
    actual write goes through cycle_report.append_row (validated + CRLF-safe).
    Harness economics (PHOENIX Stint C): `tokens` (approximate spend), `wall_minutes`
    (derives start_ts = now - minutes, end_ts = now, so the schema keeps timestamps, not
    a minutes column), `model_id` + `tier` (what changes when the model changes). New
    rows are held to these at the --commit append (cycle_econ_gate); a close-out that
    skips them is refused, not merely flagged. The retired columns (cycle_report.RETIRED_COLUMNS:
    touches, retries, stall_reason, brief_quality, prompt_sha) are written blank, and there is no
    flag that fills one (the old --prompt-sha is gone)."""
    start_ts = end_ts = ""
    if str(wall_minutes).strip():
        end = _dt.datetime.now().replace(microsecond=0)
        start = end - _dt.timedelta(minutes=int(wall_minutes))
        start_ts, end_ts = start.isoformat(timespec="minutes"), end.isoformat(timespec="minutes")
    return {
        "run_id": run_id, "job": job, "capability": capability, "lane": lane,
        "date": date or _dt.date.today().isoformat(), "start_ts": start_ts, "end_ts": end_ts,
        "touches": "", "retries": "", "stall_reason": "", "outcome": outcome, "stage": stage,
        "success_signal": success_signal, "failure_signal": failure_signal, "note": note,
        "brief_quality": "", "rounds": "", "tokens": str(tokens),
        "model_id": model_id, "tier": tier, "prompt_sha": "",
    }


def cycle_shard_rel(job):
    """The job's cycle shard, repository-relative."""
    return shard_logs.cycle_shard_path(job, ROOT).relative_to(ROOT).as_posix()


def with_transcript(row, typed_clock=False, transcript_rows=None):
    """The row with the session transcript's half filled in (tools/loops/cycle_row.py::derive):
    the derived columns always, and start_ts, end_ts, tokens, model_id and tier wherever the
    close-out left them blank. A typed --wall-minutes keeps its own clock. No transcript, or one
    that will not parse, returns the row unchanged; the economics gate then names what is
    missing."""
    try:
        cr = _load_by_path("cycle_row", ROOT / "tools" / "loops" / "cycle_row.py")
        if transcript_rows is None:
            cc = cr._context_cost()
            path = cr.find_transcript(cc)
            if not path:
                return row
            transcript_rows, _ = cc.load(path)
        derived = cr.derive(transcript_rows)
    except Exception:
        return row
    out = dict(row)
    for k, v in derived.items():
        if k == "date":
            continue
        if k in ("start_ts", "end_ts") and typed_clock:
            continue
        if k in cycle_report.DERIVED_COLUMNS or not str(out.get(k, "")).strip():
            out[k] = v
    return out


def _load_by_path(name, path):
    import importlib.util as _u
    spec = _u.spec_from_file_location(name, path)
    mod = _u.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def cycle_gate(capability, outcome, no_cycle):
    """Pure: (may_commit, wants_cycle, reason). A close-out --commit MUST log a work-cycle
    (`capability` + `outcome`) OR explicitly opt out (`--no-cycle`) -- so skill_mine + the ramp-up
    metric can't silently starve. Mirrors the the handoff rule --no-handoff backstop."""
    if no_cycle:
        return True, False, ""
    if capability and outcome:
        return True, True, ""
    if capability and not outcome:
        return False, False, "--capability given but --outcome missing"
    return False, False, "no cycle_log entry (--capability + --outcome) and no --no-cycle"


def cycle_econ_gate(cycle_row):
    """Pure: (may_commit, violations). The cycle-economics contract enforced at the
    append site (it folds the standalone cycle_lint CLI): only the row BEING
    APPENDED is validated, so historical rows stay grandfathered by construction and
    the gate literally bites only forward. An opt-in CLI can be
    skipped; the append site cannot."""
    if cycle_row is None:
        return True, []
    viol = cycle_report.validate_cycle_economics([cycle_row])
    return not viol, viol


def check_extra_args(skip_checks):
    """--skip-check names -> ops_check --skip argv pairs. Pure."""
    return [tok for name in skip_checks for tok in ("--skip", name)]


# The checks' own line markers: ops_check's fail()/warn() print "  FAIL  msg" / "  WARN  msg"
# at line start; ops_check's closing summary carries "WARN:" inline.
# The grade reads these markers, never a bare substring: prose inside a WARN ("Doing neither is the
# failure mode", governance_budget) is not a FAIL and does not refuse --commit on an exit-0 run.
_FAIL_LINE = re.compile(r"^\s*FAIL\b", re.MULTILINE)
_WARN_MARK = re.compile(r"^\s*WARN\b|\bWARN:", re.MULTILINE)


def grade_check(out, returncode):
    """Pure: 'FAIL' | 'warn' | 'ran' from a check's combined output and exit code.
    A nonzero exit with no FAIL line (a refused --skip name, a typo'd check name, an
    argparse error, a crash) is still a FAIL: grading it "ran" would sail past the
    commit refusal with ZERO checks executed -- worse than --no-checks, which at least
    warns loudly."""
    if returncode != 0 or _FAIL_LINE.search(out):
        return "FAIL"
    return "warn" if _WARN_MARK.search(out) else "ran"


def run_check(script_relpath, label, extra=()):
    f = ROOT / script_relpath
    if not f.exists():
        return f"  {label}: not found ({script_relpath})", None
    r = _run([sys.executable, str(f), *extra])
    out = (r.stdout or "") + (r.stderr or "")
    verdict = grade_check(out, r.returncode)
    tail = _ascii("\n".join("    " + ln for ln in out.strip().splitlines()[-3:]))
    return f"  {label}: {verdict}\n{tail}", verdict


def check_verdict(line):
    """A run_check line's first line: the label and its verdict ("ops_check: warn")."""
    return line.strip().split("\n", 1)[0].strip()


def _remote_closeout():
    spec = _ilu.spec_from_file_location("remote_closeout", ROOT / "tools" / "remote_closeout.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def body_out_step(repo, briefs, stanza, body_out, base="origin/main", head="HEAD", check_lines=(),
                  suite_cmd=None, out=print):
    """--body-out: the house PR body by the remote close-out's renderer. Verification is this run's
    check verdicts, then the scope verdict (SKIP when no brief, or a brief with no guardrails
    block, is named) and the suite, both run by the remote close-out's code, then the claims step's
    lines (``tools/remote_closeout.py::claims_step``; it reports and never blocks). Exit 0 with the body
    written; 1 on a RED scope or suite, 2 on a named brief that does not exist, with nothing written
    and any earlier body at the path removed first (a typo'd brief does not read as one
    without a block and pass SKIP, and a RED run leaves no earlier body for --body-file to upload)."""
    rc = _remote_closeout()
    repo = Path(repo)
    target = Path(body_out)
    target.unlink(missing_ok=True)
    missing = [b for b in briefs if not rc.brief_exists(repo, head, b)]
    if missing:
        out("PR BODY: not written (brief not found at %s or in the working tree: %s)" % (head, ", ".join(missing)))
        return 2
    parse = rc._paste().parse_guardrails
    blocks = [(b, parse(rc.brief_text(repo, head, b))) for b in briefs]
    bare = [b for b, block in blocks if not block]
    changed = None
    if not briefs:
        scope_line = "SCOPE: SKIP  no brief named"
    elif bare:
        scope_line = "SCOPE: SKIP  no guardrails block in %s" % ", ".join(bare)
    else:
        changed, bad, scope_line = rc.scope_verdict(repo, blocks, base, head)
        if bad:
            out(scope_line)
            for ln in bad:
                out("  " + ln)
            out("PR BODY: not written (scope RED)")
            return 1
    out(scope_line)
    ok, suite_line = rc.run_suite(repo, suite_cmd)
    out(suite_line)
    if not ok:
        out("PR BODY: not written (suite RED)")
        return 1
    claim_lines = rc.claims_step(repo, (repo / stanza).read_text(encoding="utf-8"), suite_line)
    for ln in claim_lines:
        out(ln)
    title, body = rc.render_pr(repo, briefs, stanza, [*check_lines, scope_line, suite_line, *claim_lines], base,
                               head, changed)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8", newline="\n")
    out("PR TITLE: " + title)
    out("PR BODY: written to %s (gh pr create ... --body-file, or gh pr edit <n> --body-file, on every push)"
        % body_out)
    return 0


def stanza_titles_for(handoff_relpath):
    """Terminal-stanza titles in a day handoff, for the skeleton pointer line. Read-only."""
    p = ROOT / handoff_relpath
    if not p.exists():
        return []
    txt = p.read_text(encoding="utf-8")
    return re.findall(r"^## Terminal session, (.+?)\s*$", txt, re.MULTILINE)


def build_brief_skeleton(prev_date, today, titles):
    """The derivable half of a context-brief fold-in: a dated pointer line. The
    narrative bullets remain the Cowork wrap ritual's judgment work (ask-first,
    COWORK_INSTRUCTIONS); this line keeps the currency check honest between
    Cowork passes without pretending a date bump is a fold-in. Pure."""
    joined = "; ".join(titles) if titles else "see the day's stanzas"
    return (f"- **Since {prev_date} (auto-skeleton {today}; narrative fold-in owed to the "
            f"Cowork wrap ritual; re-derive all counts via state.py).** Terminal close-outs "
            f"landed: {joined}. Detail: handoff {today}.\n")


def fold_brief_skeleton(text, today, titles):
    """Date-bump + skeleton insert on the brief text. Returns new text, or None if
    already current or no Last-updated line (idempotent: a second same-day
    close-out is a no-op). Pure."""
    m = re.search(r"\*\*Last updated:\*\* (\d{4}-\d{2}-\d{2})", text)
    if not m or m.group(1) >= today:
        return None
    prev = m.group(1)
    text = text.replace(m.group(0), f"**Last updated:** {today}", 1)
    skeleton = build_brief_skeleton(prev, today, titles)
    if _BRIEF_ANCHOR in text:
        return text.replace(_BRIEF_ANCHOR, _BRIEF_ANCHOR + "\n" + skeleton, 1)
    return text + "\n" + skeleton


def main():
    ap = argparse.ArgumentParser(description="Latent Trace session close-out assistant.")
    ap.add_argument("paths", nargs="*", help="files this session owns (the commit scope)")
    ap.add_argument("-m", "--message", help="commit message (passed through verbatim)")
    ap.add_argument("--commit", action="store_true", help="run the scoped pathspec commit")
    ap.add_argument("--no-checks", action="store_true",
                    help="skip ops_check/loop_check WHOLESALE (all guards dark) -- last "
                         "resort; prefer --skip-check <name> for one stale-doc check")
    ap.add_argument("--skip-check", action="append", default=[], metavar="CHECK",
                    help="granular: pass through to ops_check --skip (e.g. work_size). "
                         "Every other guard still runs. Canon-safety checks refuse to skip.")
    ap.add_argument("--no-brief-fold", action="store_true",
                    help="skip the context-brief auto-skeleton fold-in at --commit")
    ap.add_argument("--no-handoff", action="store_true",
                    help="acknowledge this is NOT a close-out (skip the handoff requirement)")
    ap.add_argument("--no-board", metavar="REASON",
                    help="override the board-touch refusal WITH a stated reason (logged in the "
                         "output): commit scope intersects an open tasks.md card's anchored paths "
                         "without touching docs/tasks.md")
    ap.add_argument("--capability",
                    help="reusable DOMAIN this cycle exercised (e.g. courtlistener-litigation); logs a "
                         "cycle_log row that feeds skill_mine + the ramp-up metric")
    ap.add_argument("--job", default="", help="job codename for the cycle_log row")
    ap.add_argument("--outcome", choices=["succeeded", "partial", "failed", "no-goal"],
                    help="cycle outcome vs the brief's Done (required WITH --capability)")
    ap.add_argument("--success-signal", dest="success_signal", default="NONE",
                    choices=["NONE", "1", "2", "3", "4", "5"],
                    help="hard-verification strength 1-5 or NONE (default NONE)")
    ap.add_argument("--failure-signal", dest="failure_signal", default="NONE",
                    choices=["NONE", "1", "2", "3", "4", "5"])
    ap.add_argument("--stage", default="", help="pipeline stage (staged / delivered / ...)")
    ap.add_argument("--cycle-note", dest="cycle_note", default="", help="one-line cycle note")
    ap.add_argument("--lane", default="terminal-claude-code")
    ap.add_argument("--no-cycle", action="store_true",
                    help="acknowledge this is NOT a work-cycle (skip the cycle_log requirement)")
    def _nonneg_int_or_blank(v):
        # validated at parse time so a typo refuses BEFORE any close-out work runs,
        # never as a raw traceback after it (B+C review finding)
        if v != "" and not str(v).isdigit():
            raise argparse.ArgumentTypeError("expected a non-negative integer, got %r" % v)
        return v
    ap.add_argument("--tokens", default="", type=_nonneg_int_or_blank,
                    help="approximate tokens spent this cycle "
                         "(harness economics; the --commit append refuses without it)")
    ap.add_argument("--wall-minutes", dest="wall_minutes", default="",
                    type=_nonneg_int_or_blank,
                    help="approximate wall minutes; derives start_ts/end_ts (end = now)")
    ap.add_argument("--model-id", dest="model_id", default="",
                    help="model that drove the cycle (exact model id, any family)")
    ap.add_argument("--tier", default="", choices=["", "script", "cheap", "mid", "frontier"],
                    help="tier of that model on the loop_runtime ladder")
    # --- D5: receipt-driven bookkeeping ------------------------------------------------
    # The safe_apply JOB RECEIPT drives generation of the pure-data close-out artifacts,
    # so hand-authored state claims (the #1 measured lesson class) are never typed again.
    # Judgment content (lesson prose, CHANGELOG narrative) is passed in; facts derive.
    ap.add_argument("--receipt", help="safe_apply job-receipt JSON (enables the writers below)")
    ap.add_argument("--changelog-title", help="CHANGELOG entry title (facts line auto-derived)")
    ap.add_argument("--changelog-note", default="", help="CHANGELOG narrative (authored)")
    ap.add_argument("--lesson-type", help="deltas_log lesson_type (controlled vocab, fail-closed)")
    ap.add_argument("--lesson", help="deltas_log lesson text (authored)")
    ap.add_argument("--lesson-source", default="", help="deltas_log source pointer")
    ap.add_argument("--deltas-shard", action="store_true",
                    help="write the lesson row to inputs/deltas/<job>.csv (the per-job shard: "
                         "zero contention, rides THIS job's pathspec) "
                         "instead of the shared inputs/deltas_log.csv")
    ap.add_argument("--running-status", help="flip THIS job's work/RUNNING.md status row to this "
                                             "text (own-block match on the receipt job_id)")
    ap.add_argument("--lock-note", help="append a CANON_WRITE_LOCK.md status-log line with this "
                                        "note (facts auto-derived from the receipt)")
    ap.add_argument("--stanza-skeleton", action="store_true",
                    help="print a handoff-stanza template with the receipt facts pre-filled")
    ap.add_argument("--body-out", dest="body_out", metavar="FILE",
                    help="render the house PR body here (tools/remote_closeout.py::render_pr); needs --stanza")
    ap.add_argument("--brief", action="append", default=[],
                    help="the job brief, for the body's Why and the scope verdict (repeat for several)")
    ap.add_argument("--stanza", help="the job's stanza shard, relative to the repository root")
    ap.add_argument("--base", default="origin/main", help="the diff base for the body's scope and canon")
    args = ap.parse_args()

    if args.body_out and not args.stanza:
        print("Refusing: --body-out needs --stanza <shard>; the body's What landed and Decisions "
              "come from the stanza.")
        return 2

    print("== Latent Trace close-out ==\n")

    # --- D5 receipt validation (cheap refusals first; nothing written here) ------------
    receipt = None
    wants_changelog = bool(args.changelog_title)
    wants_lesson = bool(args.lesson_type or args.lesson)
    if (wants_changelog or wants_lesson or args.running_status or args.lock_note
            or args.stanza_skeleton) and not args.receipt:
        print("Refusing: the receipt-driven writers (--changelog-title / --lesson-* / "
              "--running-status / --lock-note / --stanza-skeleton) need --receipt — the "
              "safe_apply job receipt is the source of every state fact (D5: hand-typed "
              "state claims are the failure class).")
        return 2
    if args.receipt:
        try:
            receipt = receipt_writers.load_receipt(args.receipt)
        except receipt_writers.ReceiptError as e:
            print("Refusing: %s" % e)
            return 2
        if wants_lesson and not (args.lesson_type and args.lesson):
            print("Refusing: --lesson-type and --lesson go together.")
            return 2
        if args.lesson_type and args.lesson_type not in receipt_writers.LESSON_TYPE_VOCAB:
            print("Refusing: lesson_type %r is off-vocab; allowed: %s"
                  % (args.lesson_type, ", ".join(sorted(receipt_writers.LESSON_TYPE_VOCAB))))
            return 2
        if args.stanza_skeleton:
            print("-- handoff stanza SKELETON (facts derived from the receipt; author the rest) --")
            print(receipt_writers.stanza_skeleton(receipt, _dt.date.today().isoformat()))

    oc_verdict = None
    if not args.no_checks:
        print("Checks:")
        oc_line, oc_verdict = run_check("ops_check.py", "ops_check",
                                        extra=check_extra_args(args.skip_check))
        print(oc_line)
        lc_line, _ = run_check("tools/loops/loop_check.py", "loop_check")
        print(lc_line)
        if oc_verdict == "FAIL":
            print("\n  ops_check FAILED -- resolve before committing (output above).")
        print()
    else:
        print("Checks: SKIPPED WHOLESALE (--no-checks). ops_check AND loop_check are dark,")
        print("  including the uncommitted-canon, commit-scope-sweep, and stranded-canon")
        print("  guards. For a single stale-doc check use --skip-check <name> instead.\n")

    if args.body_out:
        checks = ([check_verdict(oc_line), check_verdict(lc_line)] if not args.no_checks
                  else ["ops_check and loop_check: skipped (--no-checks)"])
        code = body_out_step(ROOT, [b.replace("\\", "/") for b in args.brief], args.stanza.replace("\\", "/"),
                             args.body_out, base=args.base, check_lines=checks,
                             out=lambda s: print(_ascii(s)))
        if code:
            return code
        print()

    status = git_status()
    named = args.paths

    if not named:
        print("No commit scope given. Changed paths git sees:")
        for p, xy in sorted(status.items()):
            print(_ascii(f"  [{xy}] {p}"))
        print('\nRe-run with the paths this session owns:'
              '  py -3.13 tools/closeout.py -m "msg" <paths...>')
        return 0

    untracked, tracked, missing = classify(named, status)

    print("Commit scope:")
    for p in untracked:
        print(_ascii(f"  [new]       {p}   (git add first)"))
    for p in tracked:
        print(_ascii(f"  [modified]  {p}"))
    for p in missing:
        print(_ascii(f"  [NO CHANGE] {p}   -- git sees no change; typo, or already committed?"))

    others = sorted(set(status) - set(named))
    if others:
        print("\nChanged but NOT in your scope (left out -- confirm none are yours):")
        for p in others:
            print(_ascii(f"  [{status[p]}] {p}"))

    handoff_ok = handoff_in_scope(named)
    if not handoff_ok:
        print("\n!!! the handoff rule: NO SESSION HANDOFF in this close-out scope.")
        print("    A terminal close-out MUST write a stanza to")
        print("    docs/session-handoffs/Session_Handoff_<date>.md so the Cowork lane sees this")
        print("    work (Cowork reads the handoff first at orient, off the working TREE, and does")
        print("    not pull; chat + other artifacts do NOT reach it). Add the handoff to the scope,")
        print("    or pass --no-handoff if this is a mid-session commit, not a close-out.")

    board_viol = board_touch_violations(named)
    if board_viol:
        print("\n!!! BOARD-TOUCH: this scope hits open tasks.md card(s) without touching the board.")
        for title, hits in board_viol:
            print(f"    card {title!r}: {', '.join(hits)}")
        print("    If this work advances/lands the card, update its STATE (or delete a done card)")
        print("    and add docs/tasks.md to the scope; else pass --no-board \"<reason>\".")
        if args.no_board:
            print(f"    override accepted --no-board: {args.no_board}")

    msg = args.message or "<EDIT ME>"
    commit_scope = [p for p in named if p not in missing]
    add_part = ("git add " + " ".join(untracked) + "; ") if untracked else ""
    commit_cmd = add_part + 'git commit -m "' + msg + '" -- ' + " ".join(commit_scope)
    print("\nScoped commit (pathspec; no -A, no bare commit, no AI trailer):")
    print("  " + commit_cmd)

    # Planned cycle_log row -- the feed for skill_mine + the ramp-up metric.
    may_cycle, wants_cycle, cycle_reason = cycle_gate(args.capability, args.outcome, args.no_cycle)
    if wants_cycle and not (args.job or "").strip():
        may_cycle, wants_cycle = False, False
        cycle_reason = "--job missing (the row goes to the job's shard, inputs/cycle_log/<job>.csv)"
    cycle_row = None
    if wants_cycle:
        today = _dt.date.today().isoformat()
        cycle_row = build_cycle_row(
            run_id=shard_logs.cycle_run_id(args.job, today), job=args.job,
            capability=args.capability,
            outcome=args.outcome, success_signal=args.success_signal,
            failure_signal=args.failure_signal, stage=args.stage, note=args.cycle_note, lane=args.lane,
            tokens=args.tokens, wall_minutes=args.wall_minutes,
            model_id=args.model_id, tier=args.tier, date=today)
        cycle_row = with_transcript(cycle_row, typed_clock=bool(str(args.wall_minutes).strip()))
        # The id the write will use: `.2` and up when another session's row of this job holds today's
        # so the dry run prints what --commit writes.
        cycle_row["run_id"] = cycle_report.shard_run_id(cycle_row, root=ROOT)
        print("\nCycle log (on --commit: written to %s + added to the commit):"
              % cycle_shard_rel(args.job))
        print("  %s  %s  outcome=%s  signal=%s/%s" % (
            cycle_row["run_id"], cycle_row["capability"], cycle_row["outcome"],
            cycle_row["success_signal"], cycle_row["failure_signal"]))
        # The dry run predicts the commit (the sibling cycle_gate contract): preview
        # the economics refusal here, not first at --commit after a full checks cycle.
        _eok, _eviol = cycle_econ_gate(cycle_row)
        if not _eok:
            print("  economics INCOMPLETE -> --commit will REFUSE: %s. Pass "
                  "--wall-minutes, --tokens, --model-id, --tier." % _eviol)
    elif not args.no_cycle:
        print("\nCycle log: NONE -> --commit will REFUSE (%s). Pass --capability <domain> --outcome "
              "<succeeded|partial|failed|no-goal> so skill_mine + the ramp-up metric stay fed (both go "
              "inert on a missing tag), or --no-cycle for a non-cycle commit." % cycle_reason)

    if not args.no_brief_fold:
        print("\nContext brief (on --commit): auto-skeleton fold-in if its 'Last updated' date is "
              "stale -- date-bump + dated pointer line naming the day's terminal stanzas; the "
              "narrative fold-in stays human (--no-brief-fold to skip).")

    if args.commit:
        if not args.message:
            print("\nRefusing to --commit without -m message.")
            return 2
        if not handoff_ok and not args.no_handoff:
            print("\nRefusing to --commit a close-out with no session handoff. Add the "
                  "day handoff to the scope, or pass --no-handoff for a non-close-out commit.")
            return 2
        if board_viol and not args.no_board:
            print("\nRefusing to --commit: scope touches open card path(s) without touching "
                  "docs/tasks.md (board-touch gate). Update the card(s) named above "
                  "and add docs/tasks.md to the scope, or pass --no-board \"<reason>\".")
            return 2
        # Cheap refusals BEFORE the fold-in writes anything (adversarial-review finding 2:
        # a refusal after the fold left a date-bumped brief orphaned in the tree).
        if not may_cycle:
            print("\nRefusing to --commit: %s. This keeps skill_mine + the ramp-up metric fed; "
                  "pass --no-cycle for a non-cycle commit." % cycle_reason)
            return 2
        econ_ok, econ_viol = cycle_econ_gate(cycle_row)
        if not econ_ok:
            print("\nRefusing to --commit: cycle-row economics incomplete (the cycle-lint "
                  "contract, enforced at the append since 2026-08-05): %s. Pass --wall-minutes, "
                  "--tokens, --model-id, --tier." % econ_viol)
            return 2
        if not commit_scope:
            print("\nNothing to commit.")
            return 1
        # Skeleton fold-in rides CLOSE-OUTS only (--no-handoff declared "not a close-out";
        # a mid-session fold would point at a handoff that may not exist yet and pre-clear
        # brief_currency for the day — adversarial-review finding 3).
        brief_folded = False
        if not args.no_brief_fold and not args.no_handoff:
            brief_path = ROOT / BRIEF_RELPATH
            if brief_path.exists():
                handoffs = [p for p in commit_scope
                            if "docs/session-handoffs/Session_Handoff_" in p.replace("\\", "/")]
                titles = stanza_titles_for(handoffs[0]) if handoffs else []
                with open(brief_path, encoding="utf-8", newline="") as fh:
                    brief_text = fh.read()      # newline="" so a CRLF brief round-trips
                new_text = fold_brief_skeleton(brief_text,
                                               _dt.date.today().isoformat(), titles)
                if new_text is not None:
                    with open(brief_path, "w", encoding="utf-8", newline="") as fh:
                        fh.write(new_text)
                    if BRIEF_RELPATH not in commit_scope:
                        commit_scope.append(BRIEF_RELPATH)
                    brief_folded = True
                    print("\ncontext brief: auto-skeleton fold-in applied + added to scope")
                    if oc_verdict == "FAIL":
                        oc_line, oc_verdict = run_check("ops_check.py", "ops_check",
                                                        extra=check_extra_args(args.skip_check))
                        print("re-ran ops_check after fold-in:")
                        print(oc_line)

        def _folded_note():
            if brief_folded:
                print("NOTE: the context brief WAS already folded -- include "
                      "docs/context/Context_Brief_current.md in the retry scope (the retry's "
                      "own fold-in will no-op and will NOT re-add the path).")

        if oc_verdict == "FAIL":
            print("\nRefusing to --commit while ops_check FAILs. If the FAIL is a doc-currency "
                  "check unrelated to this commit, re-run with --skip-check <name> (granular; "
                  "everything else stays live). --no-checks disables ALL guards -- last resort.")
            _folded_note()
            return 2
        if cycle_row is not None:
            try:
                cycle_report.write_shard_row(cycle_row, root=ROOT)
            except Exception as e:
                print("\nRefusing: cycle_log row rejected (%s): %s" % (e.__class__.__name__, e))
                _folded_note()
                return 2
            if cycle_shard_rel(args.job) not in commit_scope:
                commit_scope.append(cycle_shard_rel(args.job))
            print("cycle logged: %s (%s)" % (cycle_row["run_id"], cycle_row["capability"]))
        # --- D5 receipt-driven writers (facts derive from the receipt, never typed) ----
        if receipt is not None:
            today = _dt.date.today().isoformat()
            job_id = receipt.get("job_id") or args.job
            try:
                # fallible own-block match FIRST, so a refusal writes nothing else.
                # Shard-aware: the job's own running shard wins over the legacy
                # shared RUNNING.md.
                if args.running_status:
                    where = shard_logs.flip_running_any(job_id, args.running_status, ROOT)
                    print("RUNNING: %s" % (
                        "status flipped in the running shard (own block only)" if where == "shard"
                        else "status flipped in legacy RUNNING.md (own block only)" if where == "legacy"
                        else "no registry present; skipped"))
                if wants_changelog:
                    receipt_writers.append_changelog(
                        ROOT / "docs" / "CHANGELOG_v1_to_v2.md", receipt,
                        args.changelog_title, args.changelog_note, today)
                    if "docs/CHANGELOG_v1_to_v2.md" not in commit_scope:
                        commit_scope.append("docs/CHANGELOG_v1_to_v2.md")
                    print("CHANGELOG: entry appended (facts line derived from the receipt)")
                if args.lesson_type:
                    row = receipt_writers.deltas_row(job_id, args.lesson_type, args.lesson,
                                                     args.lesson_source, today)
                    if args.deltas_shard:
                        sp = shard_logs.append_deltas_shard(job_id, row, ROOT)
                        rel = sp.relative_to(ROOT).as_posix()
                        if rel not in commit_scope:
                            commit_scope.append(rel)
                        print("deltas shard: row appended to %s (%s, vocab-validated)"
                              % (rel, args.lesson_type))
                    else:
                        receipt_writers.append_deltas(ROOT / "inputs" / "deltas_log.csv", row)
                        if "inputs/deltas_log.csv" not in commit_scope:
                            commit_scope.append("inputs/deltas_log.csv")
                        print("deltas_log: row appended (%s, vocab-validated)" % args.lesson_type)
                if args.lock_note:
                    ln = receipt_writers.append_lock_log(
                        ROOT / "work" / "CANON_WRITE_LOCK.md", receipt, args.lock_note, today)
                    print("CANON_WRITE_LOCK.md: %s" % ("status-log line appended"
                                                       if ln else "not present; skipped"))
            except receipt_writers.ReceiptError as e:
                print("\nRefusing to --commit: %s" % e)
                _folded_note()
                return 2
        if untracked:
            r = _run(["git", "add", *untracked], encoding="utf-8")
            if r.returncode != 0:
                print("git add failed:", _ascii(r.stderr.strip()))
                _folded_note()
                return 1
        r = _run(["git", "commit", "-m", msg, "--", *commit_scope], encoding="utf-8")
        print(_ascii((r.stdout or r.stderr).strip()))
        if r.returncode != 0:
            _folded_note()
        return r.returncode

    print("\n(dry run -- nothing committed. add --commit to run it.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
