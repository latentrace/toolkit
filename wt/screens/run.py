"""Run one registered screen against the canon projection, read-only, and log the run.

    python3 -m wt.screens.run <name> [--db work/canon.db] [--top 15] [--no-log] [--shortlists DIR]

The screen's SQL returns one row per candidate with a numeric `score` column (the deviation
from the baseline, ranked); the first text column labels the row. The runner executes it
through the projection's read-only handle under `PRAGMA query_only`, writes the whole shortlist
to `work/screens/<name>/<run_id>/shortlist.csv` (or under `--shortlists DIR`, repo-relative unless
absolute, for a job whose brief names its own work directory), appends one row to `inputs/screens/runs.csv`
(the multiple-comparisons ledger: how many runs, of how many screens, a lead surfaced out of),
and prints the top rows with the count of earlier runs of the same screen.

The run row carries a canon fingerprint, the SHA-256 of the five CSV hashes in the projection's
`build_log`, so a shortlist can be tied to the exact canon it was drawn from. The desk ledgers the
projection also loads are left out: rows logged before 2026-10-05 hashed them too, so their
fingerprints moved with every logged run and do not compare with later ones. Exit 0 on a run;
2 when the SQL returns no `score` column; 3 when the screen is unknown or still in backlog.
The surfacing gates (template collapse, actor test, boring explanation first, a bounded
prior-coverage search) run on the printed rows, by a person or a Tier 2 agent, never here.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePath

from wt.paths import ROOT, WORK
from wt.screens import registry
from wt.sqlite_export.build import DEFAULT_OUT, LIVE, connect_ro

SHORTLISTS = WORK / "screens"


def canon_fingerprint(con) -> str:
    """The five canon CSVs only. `build_log` also carries the desk ledgers (runs.csv among them),
    and a fingerprint over those changed whenever a run was logged."""
    rows = con.execute('SELECT "table", sha256 FROM build_log ORDER BY "table"').fetchall()
    return hashlib.sha256("".join(sha for table, sha in rows if table in LIVE).encode("ascii")).hexdigest()[:12]


def execute(con, sql):
    """(columns, rows) for one read-only screen. The handle is mode=ro; query_only is the belt."""
    con.execute("PRAGMA query_only = 1")
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return cols, cur.fetchall()


def label_column(cols, rows):
    for i, c in enumerate(cols):
        if c == "score":
            continue
        if any(isinstance(r[i], str) for r in rows) or not rows:
            return i
    return 0


def write_shortlist(path, cols, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        w.writerows(rows)


def shortlist_rel(shortlist, root) -> str:
    """The run row's shortlist_path: relative to the repo root when the shortlist sits under it,
    and in POSIX form on every OS, so a row logged at a Windows keyboard reads the same as one
    logged in a POSIX container."""
    # a PurePath keeps its own flavour (a Windows path read on POSIX stays a Windows path); a str is native
    shortlist = shortlist if isinstance(shortlist, PurePath) else Path(shortlist)
    root = root if isinstance(root, PurePath) else Path(root)
    try:
        return shortlist.relative_to(root).as_posix()
    except ValueError:
        return shortlist.as_posix()


def append_run(row, path=registry.RUNS_PATH):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists() or p.stat().st_size == 0
    with io.open(p, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=registry.RUN_FIELDS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow(row)


def run(name, db=DEFAULT_OUT, top=15, log=True, root=ROOT, registry_path=None, runs_path=None,
        shortlists=SHORTLISTS, out=print):
    registry_path = registry_path or (Path(root) / "inputs" / "screens" / "screens.csv")
    runs_path = runs_path or (Path(root) / "inputs" / "screens" / "runs.csv")
    header, rows = registry.load(registry_path)
    problems = registry.validate(header, rows, root=root)
    if problems:
        out("RULE: " + "; ".join(problems))
        return 3
    screen = next((r for r in rows if r["name"] == name), None)
    if screen is None:
        out(f"screen {name!r} is not registered in {registry_path}")
        return 3
    if screen["status"] != "live":
        out(f"screen {name!r} is in backlog, waiting on {screen['derived_table']}")
        return 3
    sql = registry.sql_text(screen, root=root)
    con = connect_ro(db)
    try:
        cols, result = execute(con, sql)
        fingerprint = canon_fingerprint(con)
    finally:
        con.close()
    if "score" not in cols:
        out("the screen's SQL must return a numeric `score` column")
        return 2
    run_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    run_id = f"{name}-{run_at.replace('-', '').replace(':', '')}"
    shortlist = Path(shortlists) / name / run_id / "shortlist.csv"
    write_shortlist(shortlist, cols, result)
    earlier = [r for r in registry.load_runs(runs_path) if r["screen"] == name]
    if log:
        append_run({"run_id": run_id, "screen": name, "run_at": run_at,
                    "canon_fingerprint": fingerprint, "n_candidates": len(result),
                    "shortlist_path": shortlist_rel(shortlist, root),
                    "params": json.dumps({"top": top}), "note": ""}, runs_path)
    si, li = cols.index("score"), label_column(cols, result)
    out(f"screen {name}: {len(result)} candidate(s); run {run_id}; canon {fingerprint}; "
        f"{len(earlier)} earlier run(s) of this screen, {len(registry.load_runs(runs_path))} run(s) logged in all")
    out(f"  baseline: {screen['baseline']}")
    out(f"  shortlist: {shortlist}")
    for r in result[:top]:
        out(f"  {str(r[si]):>8}  {r[li]}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("name")
    ap.add_argument("--db", default=str(DEFAULT_OUT))
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--no-log", action="store_true", help="do not append a run row (a dry run)")
    ap.add_argument("--shortlists", default=str(SHORTLISTS),
                    help="directory the shortlist is written under (default work/screens); "
                         "repo-relative unless absolute")
    a = ap.parse_args(argv)
    if not Path(a.db).exists():
        print(f"{a.db} is missing; build it first: python3 -m wt.sqlite_export.build")
        return 3
    shortlists = Path(a.shortlists)
    if not shortlists.is_absolute():
        shortlists = ROOT / shortlists
    return run(a.name, db=a.db, top=a.top, log=not a.no_log, shortlists=shortlists)


if __name__ == "__main__":
    sys.exit(main())
