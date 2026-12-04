#!/usr/bin/env python3
"""gate_firings -- count a gate's refusals and warnings where they fire (job B11).

    py -3.13 tools/gate_firings.py --summary [--since YYYY-MM-DD]
    py -3.13 tools/gate_firings.py --fold JOB [--date YYYY-MM-DD]
    py -3.13 tools/gate_firings.py --all-shards

A gate that refuses or warns leaves no record, so nobody can say which gates catch faults and which
only cost time. `record` appends one JSON line per
firing to work/gate_firings/<YYYY-MM-DD>.jsonl, which is gitignored. `fold` writes one day's counts to
a tracked shard, inputs/gate_firings/<JOB>.csv, so the counts survive a clean checkout and reach the
evaluation that reads them; one file per job means parallel branches never touch the same file.

A row carries the time, the gate, the rule (the check's own name), the level (FAIL or WARN) and a
detail of at most 120 ASCII characters. The detail is a count or a page list. Callers never pass a
command line, a path outside the repository or anything that could be a secret, and `record` cuts and
strips what it is given so a careless caller cannot put more than that on disk. `record` never
raises into its caller: a gate must not fail because its counter could not write.

The log root is the repository, or the folder WT_GATE_FIRINGS_ROOT names. The test suite sets that
variable to a scratch folder, so no test writes into the real work/.
"""
import argparse
import csv
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROOT_ENV = "WT_GATE_FIRINGS_ROOT"
LEVELS = ("FAIL", "WARN")
DETAIL_MAX = 120
NAME_MAX = 60
SHARD_HEADER = ["date", "job", "gate", "rule", "level", "count"]
_DAY_FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.jsonl$")
_JOB = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def default_root():
    """The folder the log and the shards live under: WT_GATE_FIRINGS_ROOT when set, else the repository."""
    named = os.environ.get(ROOT_ENV, "").strip()
    if named:
        return Path(named)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from wt.paths import layout
    return layout(ROOT).work.parent         # the repository; on an installed tool, LT_HOME (wt/paths.py)


def _log_dir(root):
    return Path(root) / "work" / "gate_firings"


def _shard_dir(root):
    return Path(root) / "inputs" / "gate_firings"


def _clean(value, limit):
    """Printable ASCII only, whitespace runs folded to one space, cut to `limit` characters."""
    text = re.sub(r"\s+", " ", str(value if value is not None else ""))
    text = re.sub(r"[^\x20-\x7e]", "", text)
    return re.sub(r" {2,}", " ", text)[:limit].strip()


def _day(value):
    """A date from a date, a datetime or a YYYY-MM-DD string; None passes through."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        raise ValueError("not a YYYY-MM-DD date: %r" % (value,)) from None


def record(gate, rule, level, detail="", root=None, now=None):
    """Append one firing to the day's log; True when a row was written, False when it was not.
    Never raises: an unknown level, an unwritable folder or a bad argument all return False."""
    try:
        level = str(level).strip().upper()
        if level not in LEVELS:
            return False
        stamp = now if now is not None else datetime.now(timezone.utc)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        stamp = stamp.astimezone(timezone.utc)
        row = {"ts": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"), "gate": _clean(gate, NAME_MAX),
               "rule": _clean(rule, NAME_MAX), "level": level, "detail": _clean(detail, DETAIL_MAX)}
        folder = _log_dir(root if root is not None else default_root())
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / (stamp.strftime("%Y-%m-%d") + ".jsonl"), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
        return True
    except Exception:  # noqa: BLE001 - the counter must never stop the gate it counts
        return False


def _file_day(name):
    """The day a log file is named for, or None for any other file name."""
    m = _DAY_FILE.match(name)
    try:
        return date.fromisoformat(m.group(1)) if m else None
    except ValueError:
        return None


def _valid(row):
    return (isinstance(row, dict) and all(isinstance(row.get(k), str) and row.get(k) for k in ("gate", "rule"))
            and row.get("level") in LEVELS)


def load(root=None, since=None, until=None):
    """(rows, skipped): every logged row from `since` to `until` (inclusive days), oldest file first,
    and the count of lines that were not a valid row. A blank line is not a row and is not counted."""
    since, until = _day(since), _day(until)
    folder = _log_dir(root if root is not None else default_root())
    rows, skipped = [], 0
    if not folder.is_dir():
        return rows, skipped
    for path in sorted(folder.iterdir()):
        day = _file_day(path.name)
        if day is None or (since and day < since) or (until and day > until):
            continue
        with open(path, encoding="utf-8", errors="replace", newline="") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    skipped += 1
                    continue
                if _valid(row):
                    rows.append(row)
                else:
                    skipped += 1
    return rows, skipped


def summary(rows):
    """{(gate, rule, level): firings}, in key order."""
    counts = {}
    for r in rows:
        key = (r["gate"], r["rule"], r["level"])
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def _read_shard(path):
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != SHARD_HEADER:
            raise ValueError("%s: unexpected header %r" % (Path(path).name, reader.fieldnames))
        return list(reader)


def fold(job, day, root=None):
    """Write the counts for one day to inputs/gate_firings/<job>.csv and return (path, rows written for
    that day). The day's earlier rows in the shard are replaced, other days' rows are left as they are,
    and the file is rewritten sorted with LF line ends. A day with no firings writes no new file."""
    if not _JOB.fullmatch(str(job)):
        raise ValueError("job must be a plain file stem (letters, digits, dot, dash, underscore): %r" % (job,))
    day = _day(day)
    if day is None:
        raise ValueError("fold needs a day")
    root = root if root is not None else default_root()
    counts = summary(load(root=root, since=day, until=day)[0])
    path = _shard_dir(root) / (str(job) + ".csv")
    kept = [r for r in (_read_shard(path) if path.is_file() else []) if r["date"] != day.isoformat()]
    fresh = [{"date": day.isoformat(), "job": str(job), "gate": g, "rule": r, "level": lv, "count": str(n)}
             for (g, r, lv), n in counts.items()]
    merged = sorted(kept + fresh, key=lambda r: (r["date"], r["gate"], r["rule"], r["level"]))
    if not merged and not path.is_file():
        return path, 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SHARD_HEADER, lineterminator="\n")
        w.writeheader()
        w.writerows(merged)
    return path, len(fresh)


def load_shards(root=None):
    """Every row of every tracked shard under inputs/gate_firings/, file by file in name order."""
    folder = _shard_dir(root if root is not None else default_root())
    rows = []
    if folder.is_dir():
        for path in sorted(folder.glob("*.csv")):
            rows.extend(_read_shard(path))
    return rows


def shard_summary(rows):
    """{(gate, rule, level): firings} summed over the shard rows' count column, in key order."""
    counts = {}
    for r in rows:
        key = (r["gate"], r["rule"], r["level"])
        try:
            counts[key] = counts.get(key, 0) + int(r["count"])
        except (TypeError, ValueError):
            continue
    return dict(sorted(counts.items()))


def _ascii(text):
    return str(text).encode("ascii", "replace").decode("ascii")


def _print_counts(counts, heading):
    if not counts:
        print(heading + ": no firings recorded")
        return
    print(heading)
    for (gate, rule, level), n in counts.items():
        print(_ascii("  %5d  %-4s  %s / %s" % (n, level, gate, rule)))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Count a gate's refusals and warnings where they fire.")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--summary", action="store_true", help="print the counts from the local log")
    mode.add_argument("--fold", metavar="JOB", help="write one day's counts to inputs/gate_firings/<JOB>.csv")
    mode.add_argument("--all-shards", action="store_true", help="print the counts across every tracked shard")
    ap.add_argument("--since", metavar="YYYY-MM-DD", help="with --summary: count from this day on")
    ap.add_argument("--date", metavar="YYYY-MM-DD", help="with --fold: the day to fold (default: today, UTC)")
    a = ap.parse_args(argv)
    try:
        if a.summary:
            rows, skipped = load(since=a.since)
            heading = "gate firings%s (%d row(s), %d malformed line(s) skipped)" % (
                " since " + a.since if a.since else "", len(rows), skipped)
            _print_counts(summary(rows), heading)
        elif a.fold:
            day = a.date or datetime.now(timezone.utc).date().isoformat()
            path, n = fold(a.fold, day)
            print(_ascii(path))
            print("%d row(s) for %s" % (n, day) if n else "no firings on %s; nothing new written" % day)
        else:
            _print_counts(shard_summary(load_shards()), "gate firings across every tracked shard")
    except (OSError, ValueError) as exc:
        print(_ascii("gate_firings: %s" % exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
