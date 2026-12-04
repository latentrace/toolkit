"""Trace quality: how far a held aircraft trace can be trusted, as numbers that travel with it.

Catalogue ASSET-04 (the ADS-B archives) and the Flightradar24 README's reading rules: a movement is
cited with this block. Built after flight-tracer's ``quality.py`` and
``core.py`` (github.com/stiles/flight-tracer at d59114a, read as data, not run or installed).

The readsb trace format the archives publish carries a per-point flag field. Bit 1 marks a stale
position (no update for some seconds before it), bit 2 the start of a new leg by the aggregator's
own takeoff and landing detector, bit 4 a geometric vertical rate, bit 8 a geometric altitude.
Legs come from bit 2 or not at all: a time gap is never read as a landing, and the time between
two legs is never counted as a gap.

    python3 -m wt.sources.adsb.trace_quality <trace.csv> [--gap-minutes 5] [--ts-col timestamp]
        [--source-col source] [--flags-col flags] [--json]

The column defaults are the Flightradar24 export's. Exit 0 with the block printed; 2 when the file
holds no point with a readable timestamp. Standard library only.
"""
import argparse
import csv
import json
import sys
from datetime import datetime, timezone

FLAG_BITS = (("stale", 1), ("new_leg", 2), ("geometric_vrate", 4), ("geometric_alt", 8))
DEFAULT_GAP_MINUTES = 5


def decode_flags(value):
    """The readsb flag bits as booleans; an unreadable value decodes to all False."""
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        n = 0
    return {name: bool(n & bit) for name, bit in FLAG_BITS}


def _seconds(value):
    """Epoch seconds from epoch seconds (number or numeric text) or ISO 8601; None if unreadable.
    A naive ISO time is read as UTC."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _pct(count, total):
    return round(100.0 * count / total, 1) if total else 0.0


def quality(points, gap_minutes=DEFAULT_GAP_MINUTES, ts_key="timestamp", source_key="source",
            flags_key="flags"):
    """The quality block for a list of point dicts; {} for a trace with no readable point."""
    timed, unparsed = [], 0
    for p in points:
        t = _seconds(p.get(ts_key))
        if t is None:
            unparsed += 1
        else:
            timed.append((t, p))
    if not timed:
        return {} if not unparsed else {"points": 0, "unparsed": unparsed}
    timed.sort(key=lambda tp: tp[0])
    has_flags = any(str(p.get(flags_key) or "").strip() for _, p in timed)
    flags = [decode_flags(p.get(flags_key)) for _, p in timed]
    legs, tracked, gap_total, longest, gaps = 1, 0.0, 0.0, 0.0, 0
    limit = gap_minutes * 60
    for i in range(1, len(timed)):
        if flags[i]["new_leg"]:
            legs += 1
            continue
        step = timed[i][0] - timed[i - 1][0]
        tracked += step
        if step > limit:
            gaps += 1
            gap_total += step
            longest = max(longest, step)
    n = len(timed)
    stale = sum(f["stale"] for f in flags)
    mlat = sum("mlat" in str(p.get(source_key) or "").lower() for _, p in timed)
    return {
        "points": n,
        "unparsed": unparsed,
        "legs": legs,
        "leg_source": "aggregator bit" if has_flags and legs > 1 else "none in this trace",
        "tracked_minutes": round(tracked / 60, 1),
        "gap_threshold_minutes": gap_minutes,
        "gap_count": gaps,
        "gap_minutes_total": round(gap_total / 60, 1),
        "longest_gap_minutes": round(longest / 60, 1),
        "coverage_pct": round(100.0 * (1 - gap_total / tracked), 1) if tracked else 100.0,
        "stale_pct": _pct(stale, n),
        "mlat_pct": _pct(mlat, n),
    }


def notes(q):
    """The lines a reader sees before trusting the trace. They say what was not tracked and
    never say an aircraft landed or stopped."""
    if not q or not q.get("points"):
        return []
    out = []
    if q["gap_count"]:
        out.append("%d tracking gap%s over %g min (longest %g min); %g%% of tracked time covered. "
                   "A gap is missing coverage, not a landing."
                   % (q["gap_count"], "" if q["gap_count"] == 1 else "s", q["gap_threshold_minutes"],
                      q["longest_gap_minutes"], q["coverage_pct"]))
    else:
        out.append("No tracking gap over %g min." % q["gap_threshold_minutes"])
    if q["stale_pct"]:
        out.append("%g%% of positions flagged stale." % q["stale_pct"])
    if q["mlat_pct"]:
        out.append("%g%% of positions multilaterated; speeds there are inferred, so no peak speed "
                   "is quoted from them." % q["mlat_pct"])
    if q["leg_source"] == "aggregator bit":
        out.append("%d legs, split at the aggregator's new-leg bit." % q["legs"])
    else:
        out.append("No new-leg bit in this trace; no leg was inferred.")
    if q["unparsed"]:
        out.append("%d row(s) had no readable timestamp and were left out." % q["unparsed"])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="The quality block for a held aircraft trace.")
    ap.add_argument("csv")
    ap.add_argument("--gap-minutes", type=float, default=DEFAULT_GAP_MINUTES)
    ap.add_argument("--ts-col", default="timestamp")
    ap.add_argument("--source-col", default="source")
    ap.add_argument("--flags-col", default="flags")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    with open(args.csv, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    q = quality(rows, args.gap_minutes, args.ts_col, args.source_col, args.flags_col)
    if not q.get("points"):
        print("NO-POINTS STOP: %s holds no row with a readable %r" % (args.csv, args.ts_col))
        return 2
    lines = notes(q)
    if args.json:
        print(json.dumps({"quality": q, "notes": lines}, indent=1, sort_keys=True))
    else:
        print("%s: %d points, %g tracked minutes" % (args.csv, q["points"], q["tracked_minutes"]))
        for line in lines:
            print("- " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
