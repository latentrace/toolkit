#!/usr/bin/env python3
"""cycle_row -- a job's cycle-log row, derived from the session's own transcript and written to its
shard, inputs/cycle_log/<job>.csv.

Rows typed by hand leave `touches` and `rounds` blank,
and the time a job waits on the maintainer goes unmeasured. The transcript holds the clock and the usage, so this reads them (the model-routing rule Tier 0):

    python3 tools/loops/cycle_row.py --job <JOB> --capability <domain> --outcome <outcome>
        [--stage delivered] [--lane cloud] [--note "..."] [--success-signal N] [--failure-signal N]
        [--tier frontier] [--transcript <path.jsonl>] [--dry-run]

From the transcript (tools/context_cost.py's reader): start_ts and end_ts, date, requests, tokens
(the peak context, the figure past rows approximated), read_tokens, model_id, session_id, and the
split of the wall time into model_secs, tool_secs and wait_secs (the gaps between the end of an
assistant turn and the next message a person typed, plus time a question to the person sat open),
with human_turns. Typed, because no transcript holds them: capability, outcome, stage, the two
signals and the note. The tier follows the model family unless --tier names it.

The run id is <job>.<date>, the date the transcript ends; a re-run on the same day replaces the
job's row for that day, so the close-out may run this as often as it runs. A later close-out of the
same run, one whose session_id and start_ts equal a row's already in the shard, replaces that row
too, past midnight included, and keeps its first run id and date, so a session that closes out on
both sides of midnight UTC keeps one row (cycle_report.write_shard_row). A new transcript window of the same session starts later and is a run of its own.

With no --transcript it reads this session's transcript, the one CLAUDE_CODE_SESSION_ID names, and
falls back to the newest for this repository with a warning (context_cost.current_transcript).
Exit 0 written (or printed with --dry-run), 2 when no transcript is found or the row is refused.
Stdlib only.
"""
import argparse
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _context_cost():
    return _load("context_cost", ROOT / "tools" / "context_cost.py")


def _cycle_report():
    return _load("cycle_report", HERE / "cycle_report.py")


def tier_for(model_id):
    """frontier for Opus and Fable, mid for Sonnet, cheap for Haiku, "" otherwise. Pure."""
    m = (model_id or "").lower()
    if "opus" in m or "fable" in m:
        return "frontier"
    if "sonnet" in m:
        return "mid"
    if "haiku" in m:
        return "cheap"
    return ""


def model_of(rows):
    """The model that served most main-session assistant messages, or "". Pure."""
    seen, counts = set(), Counter()
    for r in rows:
        if r.get("type") != "assistant" or r.get("isSidechain"):
            continue
        msg = r.get("message") if isinstance(r.get("message"), dict) else {}
        mid, model = msg.get("id"), msg.get("model")
        if model and mid not in seen and not str(model).startswith("<"):
            seen.add(mid)
            counts[model] += 1
    return counts.most_common(1)[0][0] if counts else ""


def derive(rows, cc=None):
    """The transcript's half of a cycle row, as strings. Pure over parsed rows."""
    cc = cc or _context_cost()
    rep, clock = cc.measure(rows), cc.timing(rows)
    model = model_of(rows)
    return {
        "date": clock["end"][:10],
        "start_ts": clock["start"], "end_ts": clock["end"],
        "requests": str(rep["requests"]),
        "tokens": str(rep["peak_tokens"]), "read_tokens": str(rep["read_tokens"]),
        "model_id": model, "tier": tier_for(model),
        "session_id": clock["session_id"],
        "model_secs": str(int(round(clock["model_seconds"]))),
        "tool_secs": str(int(round(clock["tool_seconds"]))),
        "wait_secs": str(int(round(clock["wait_seconds"]))),
        "human_turns": str(clock["human_turns"]),
    }


def build(derived, *, job, capability, outcome, stage="", lane="cloud", note="",
          success_signal="NONE", failure_signal="NONE", tier=""):
    """The full row: the derived fields plus what the session types. Pure."""
    row = dict(derived)
    row.update({"job": job, "capability": capability, "outcome": outcome, "stage": stage,
                "lane": lane, "note": note, "success_signal": success_signal,
                "failure_signal": failure_signal})
    if tier:
        row["tier"] = tier
    return row


def find_transcript(cc=None):
    """This session's transcript, not the newest in the folder, which can be another session's
    (tools/context_cost.py::current_transcript)."""
    cc = cc or _context_cost()
    folder = cc.project_folder(cc.projects_dir(), ROOT)
    return cc.current_transcript(folder) if folder else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--job", required=True)
    ap.add_argument("--capability", required=True)
    ap.add_argument("--outcome", required=True, choices=["succeeded", "partial", "failed", "no-goal"])
    ap.add_argument("--stage", default="")
    ap.add_argument("--lane", default="cloud")
    ap.add_argument("--note", default="")
    ap.add_argument("--success-signal", default="NONE", choices=["NONE", "1", "2", "3", "4", "5"])
    ap.add_argument("--failure-signal", default="NONE", choices=["NONE", "1", "2", "3", "4", "5"])
    ap.add_argument("--tier", default="", choices=["", "script", "cheap", "mid", "frontier"])
    ap.add_argument("--transcript", default=None)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    cc = _context_cost()
    path = Path(a.transcript) if a.transcript else find_transcript(cc)
    if not path or not Path(path).exists():
        print("cycle_row: no transcript found; pass --transcript <path.jsonl>")
        return 2
    rows, _bad = cc.load(path)
    row = build(derive(rows, cc), job=a.job, capability=a.capability, outcome=a.outcome,
                stage=a.stage, lane=a.lane, note=a.note, success_signal=a.success_signal,
                failure_signal=a.failure_signal, tier=a.tier)
    if a.dry_run:
        print(json.dumps(row, indent=1, sort_keys=True))
        return 0
    try:
        p, written = _cycle_report().write_shard_row(row, root=Path(a.root))
    except ValueError as exc:
        print("cycle_row: refused: %s" % exc)
        return 2
    print("cycle_row: %s -> %s (wait %ss over %s turn(s), model %ss, tools %ss, %s requests)" % (
        written["run_id"], Path(p).relative_to(Path(a.root)).as_posix() if Path(p).is_relative_to(Path(a.root)) else p,
        written["wait_secs"], written["human_turns"], written["model_secs"], written["tool_secs"],
        written["requests"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
