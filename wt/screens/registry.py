"""The screens registry: `inputs/screens/screens.csv`, one row per registered screen.

card M3, built on the maintainer's "build these dont card them". The GAIN
newsroom kept its screens in a table with a name, a one-line baseline, a contrast type (six ways a
candidate can deviate from an expectation), a grain (actor or structure) and a status; the SQL
lived on disk beside it. "No baseline, not a screen." This module is that table as a committed
CSV, validated fail-closed.

    python3 -m wt.screens.registry          # validate; exit 1 on a rule breach

Rules the file holds rather than states: a closed contrast-type vocabulary; a grain of actor
(rows name someone who did something and surface as leads) or structure (rows are patterns and
drill to actors before they surface); a status of live (runnable now) or backlog (waiting on a
derived table named in `derived_table`); a baseline line; a `sql_path` that exists and holds one
read-only statement that matches no name in raw SQL (LIKE, =, lower() and MATCH on `name` or `alias`
fold ASCII only, so a screen reads a name through `name_keys` and `fold()` or `folds()`; B10, 2026-10-05); a
`catalogue_row` that is `canon` (the projection itself) or a Data
Catalogue id. Screens stay dumb and complete: the surfacing gates run on the shortlist, never
inside the SQL, so the run log stays a selection count the skeptic can use.
"""
from __future__ import annotations

import csv
import io
import re
import sys
from collections import OrderedDict
from pathlib import Path

from wt.paths import INPUTS, ROOT
from wt.sqlite_export.build import raw_name_match

SCREENS_DIR = INPUTS / "screens"
REGISTRY_PATH = SCREENS_DIR / "screens.csv"
RUNS_PATH = SCREENS_DIR / "runs.csv"

FIELDS = ["name", "contrast_type", "grain", "status", "baseline", "sql_path", "catalogue_row",
          "derived_table", "registered", "notes"]
RUN_FIELDS = ["run_id", "screen", "run_at", "canon_fingerprint", "n_candidates", "shortlist_path",
              "params", "note"]

CONTRAST_TYPES = OrderedDict([
    ("outlier-vs-peers", "an entity is extreme on a distribution its peers define"),
    ("self-over-time", "an entity changes against its own history"),
    ("source-vs-source", "two records disagree about the same fact"),
    ("absence", "something comparable entities show is missing"),
    ("data-vs-law", "a record breaks the regime's own rule, format or invariant"),
    ("population-structure", "a pattern across a whole class, against a null of no structure"),
])
GRAINS = ("actor", "structure")
STATUSES = ("live", "backlog")
_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CATALOGUE = re.compile(r"^(canon|[A-Z]+-\d{2})$")
_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)


def load(path=REGISTRY_PATH):
    p = Path(path)
    if not p.exists():
        return list(FIELDS), []
    with io.open(p, encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def strip_comments(sql: str) -> str:
    return _COMMENT.sub(" ", sql or "")


def is_read_only_select(sql: str) -> bool:
    """One statement, SELECT or WITH, no second statement after a semicolon. The projection's
    `mode=ro` handle is the guarantee; this is the cheap check that refuses before connecting."""
    body = strip_comments(sql).strip()
    if body.endswith(";"):
        body = body[:-1].rstrip()
    if not body or ";" in body:
        return False
    return body.split(None, 1)[0].upper() in ("SELECT", "WITH")


def sql_text(row, root=ROOT) -> str:
    return (Path(root) / row["sql_path"]).read_text(encoding="utf-8")


def validate(header, rows, root=ROOT):
    """Every rule breach as one line; [] means the registry is consistent."""
    problems = []
    if header != FIELDS:
        return [f"header: expected {FIELDS}, found {header}"]
    seen = set()
    for n, r in enumerate(rows, start=2):
        name = (r.get("name") or "").strip()
        tag = name or f"line {n}"
        if not _NAME.match(name):
            problems.append(f"{tag}: name must be a lowercase kebab slug")
        if name in seen:
            problems.append(f"{tag}: duplicate name")
        seen.add(name)
        if (r.get("contrast_type") or "") not in CONTRAST_TYPES:
            problems.append(f"{tag}: contrast_type {r.get('contrast_type')!r} not in {list(CONTRAST_TYPES)}")
        if (r.get("grain") or "") not in GRAINS:
            problems.append(f"{tag}: grain {r.get('grain')!r} not in {list(GRAINS)}")
        if (r.get("status") or "") not in STATUSES:
            problems.append(f"{tag}: status {r.get('status')!r} not in {list(STATUSES)}")
        if not (r.get("baseline") or "").strip():
            problems.append(f"{tag}: no baseline, not a screen")
        if not _CATALOGUE.match((r.get("catalogue_row") or "").strip()):
            problems.append(f"{tag}: catalogue_row is 'canon' or a Data Catalogue id like INFL-03")
        if not _DATE.match((r.get("registered") or "").strip()):
            problems.append(f"{tag}: registered must be YYYY-MM-DD")
        if r.get("status") == "backlog" and not (r.get("derived_table") or "").strip():
            problems.append(f"{tag}: a backlog screen names the derived_table it waits on")
        sp = (r.get("sql_path") or "").strip()
        if not sp or not (Path(root) / sp).is_file():
            problems.append(f"{tag}: sql_path {sp!r} is not a file in the repo")
        else:
            text = (Path(root) / sp).read_text(encoding="utf-8")
            if not is_read_only_select(text):
                problems.append(f"{tag}: {sp} is not one read-only SELECT or WITH statement")
            elif raw_name_match(text):
                problems.append(f"{tag}: {sp} matches a name in raw SQL, which folds ASCII only and misses a mark, a "
                                "dash, an apostrophe or another script; match through name_keys and fold(), as in "
                                "reading = fold(<term>), or through folds() for a term in another script, as in "
                                "reading IN (SELECT value FROM json_each(folds(<term>)))")
    return problems


def load_runs(path=RUNS_PATH):
    p = Path(path)
    if not p.exists():
        return []
    with io.open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def main(argv=None) -> int:
    header, rows = load()
    problems = validate(header, rows)
    for p in problems:
        print("RULE:", p)
    if problems:
        return 1
    live = sum(1 for r in rows if r["status"] == "live")
    runs = load_runs()
    print(f"{len(rows)} screen(s), {live} live, {len(runs)} run(s) logged")
    for r in rows:
        n = sum(1 for x in runs if x["screen"] == r["name"])
        print(f"  {r['name']} [{r['contrast_type']}, {r['grain']}, {r['status']}] {n} run(s): {r['baseline']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
