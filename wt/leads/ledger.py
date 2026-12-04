"""The lead ledger: an append-only event log of leads and the decisions taken on them.

cards M2 and M5, built on the maintainer's "build these dont card them".
The GAIN newsroom's editor's taste accumulated as data: every surfaced or suppressed lead carried
a disposition and a one-line reason, and the next run read the last fifteen before surfacing
anything. Its actions journal carried, for every state change, an actor and a review state, and
the editor's overturns were the measurement of how far the agent could be trusted. This file is
both, as one CSV the house can diff in a pull request.

    inputs/leads/lead_ledger.csv        one row per event, never edited after it is written

    python3 -m wt.leads.ledger            # validate; exit 1 on a rule breach
    python3 -m wt.leads.ledger --state    # the current disposition of every lead
    python3 -m wt.leads.ledger --rates    # actions by actor, and how many were overturned
    python3 -m wt.leads.ledger --add surface --lead-id <slug> --screen <name> --run-id <run> \
        --story "..." --claim "..." --probe "..." --scout-number "..." --boring-explanation "..."
    python3 -m wt.leads.ledger --add suppress-boring --lead-id <slug> --reason "..."
    python3 -m wt.leads.ledger --add promote --lead-id <slug> --case <job> --reason "..." \
        --actor editor --reviewed-by jkr

`--add` appends one row through `append`, so the same rules hold from the shell as from Python:
the timestamp is now (UTC) unless `--ts` says otherwise, an editor row is born acknowledged with
`--reviewed-by` as its signer and now as `reviewed_at`, and a rule breach prints the RULE lines,
writes nothing and exits 1.

Rows and what they mean. The first row for a lead_id is a `surface` and carries the story (two
or three plain sentences), the falsifiable claim, the probe that produced it (a SQL text, a
screen run id or a search_log row), the scout number flagged unverified, and the boring
explanation, which is written before the story (the newsroom's third gate). Every later row is
a decision on that lead and carries its reason. An `overturn` row points at the row_id it
reverses; the reversed row is never edited, its effective review state becomes `overturned`.

What an agent may do here is narrower than in the newsroom that invented the journal, by
the autonomy boundary clause 2: an `agent-live` or `agent-auto` actor may `surface` a lead and `suppress`
one with a reason, and nothing else. `promote`, `pass-*`, `duplicate-of`, `artifact` and
`overturn` are the editor's, and an editor row is born acknowledged with `reviewed_by`
set. `validate` refuses a row that breaks this, which is the code-true half of "a lead is not a
finding" on this ledger.

Review on an append-only file. An agent row is born `unreviewed` and is never edited, so the
editor's review is read from the rows that follow it: a later editor row on the same lead
acknowledges every earlier agent row it does not reverse, and an `overturn` marks the one row it
names as overturned. `effective_review` computes this; `rates` and `posture` read it. The editor
who agrees with an agent's `suppress-boring` writes a `pass-boring` with the reason, and that row
is the acknowledgement.

The ledger is loaded into `work/canon.db` as the table `lead_ledger` by `wt.sqlite_export`, so
the last fifteen dispositions and the per-actor overturn rate are one query away.
Stdlib only.
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from wt.paths import INPUTS

LEDGER_PATH = INPUTS / "leads" / "lead_ledger.csv"

FIELDS = ["row_id", "ts", "lead_id", "action", "actor", "review_state", "reviewed_by",
          "reviewed_at", "overturns", "screen", "run_id", "story", "claim", "probe",
          "scout_number", "boring_explanation", "reason", "case", "notes"]

ACTIONS = OrderedDict([
    ("surface", "a candidate passed the surfacing gates and is on the desk, awaiting triage"),
    ("suppress-boring", "the boring explanation beat the story at surfacing time"),
    ("suppress-covered", "a bounded prior-coverage search found a dated report of the same finding"),
    ("suppress-below-cut", "an unattended run passed the gates but held the lead under its cap"),
    ("pass-boring", "the editor: the innocent account wins, or there is no story"),
    ("pass-covered", "the editor: already reported; the citation is the reason"),
    ("duplicate-of", "the editor: the same candidate as an earlier lead, named in the reason"),
    ("artifact", "the editor: a data-quality mirage, not a pattern in the world"),
    ("promote", "the editor opened a case or a job on it; `case` names it"),
    ("overturn", "the editor reversed an earlier row; `overturns` names it, `reason` says what replaces it"),
])
AGENT_ACTIONS = ("surface", "suppress-boring", "suppress-covered", "suppress-below-cut")
ACTORS = OrderedDict([
    ("editor", "a person made the call (the maintainer); born acknowledged"),
    ("agent-live", "an agent acted with a person present in the session"),
    ("agent-auto", "an unattended run"),
])
REVIEW_STATES = ("unreviewed", "acknowledged")
SURFACE_FIELDS = ("story", "claim", "probe", "boring_explanation")

_LEAD_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?)?$")


def load(path=LEDGER_PATH):
    """(header, rows). A missing file reads as the header and no rows."""
    p = Path(path)
    if not p.exists():
        return list(FIELDS), []
    with io.open(p, encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def validate(header, rows):
    """Every rule breach as one line; [] means the ledger is consistent. Pure."""
    problems = []
    if header != FIELDS:
        return [f"header: expected {FIELDS}, found {header}"]
    seen_rows, surfaced, by_row = set(), set(), {}
    last_id = 0
    for n, r in enumerate(rows, start=2):
        rid = (r.get("row_id") or "").strip()
        tag = f"row {rid or n}"
        if not rid.isdigit():
            problems.append(f"{tag}: row_id must be a positive integer")
        else:
            if int(rid) <= last_id:
                problems.append(f"{tag}: row_id must increase down the file (append-only)")
            last_id = max(last_id, int(rid))
            if rid in seen_rows:
                problems.append(f"{tag}: duplicate row_id")
            seen_rows.add(rid)
            by_row[rid] = r
        if not _TS.match((r.get("ts") or "").strip()):
            problems.append(f"{tag}: ts must be YYYY-MM-DD or an ISO timestamp")
        lead = (r.get("lead_id") or "").strip()
        if not _LEAD_ID.match(lead):
            problems.append(f"{tag}: lead_id must be a lowercase kebab slug")
        action, actor = (r.get("action") or "").strip(), (r.get("actor") or "").strip()
        state = (r.get("review_state") or "").strip()
        if action not in ACTIONS:
            problems.append(f"{tag}: action {action!r} not in {list(ACTIONS)}")
        if actor not in ACTORS:
            problems.append(f"{tag}: actor {actor!r} not in {list(ACTORS)}")
        if state not in REVIEW_STATES:
            problems.append(f"{tag}: review_state {state!r} not in {list(REVIEW_STATES)}")
        if action == "surface":
            if lead in surfaced:
                problems.append(f"{tag}: lead {lead} surfaced twice; a second candidate is a new lead_id")
            for f in SURFACE_FIELDS:
                if not (r.get(f) or "").strip():
                    problems.append(f"{tag}: a surface row carries {f}")
            surfaced.add(lead)
        else:
            if lead not in surfaced:
                problems.append(f"{tag}: {action} on {lead}, which no earlier row surfaced")
            if not (r.get("reason") or "").strip():
                problems.append(f"{tag}: {action} carries a reason")
        if actor.startswith("agent") and action not in AGENT_ACTIONS and action in ACTIONS:
            problems.append(f"{tag}: an agent may surface or suppress; {action} is the editor's "
                            f"(the autonomy boundary clause 2)")
        if actor == "editor" and state != "acknowledged":
            problems.append(f"{tag}: an editor row is born acknowledged")
        if state == "acknowledged":
            for f in ("reviewed_by", "reviewed_at"):
                if not (r.get(f) or "").strip():
                    problems.append(f"{tag}: an acknowledged row carries {f}")
        else:
            for f in ("reviewed_by", "reviewed_at"):
                if (r.get(f) or "").strip():
                    problems.append(f"{tag}: {f} set on an unreviewed row")
        target = (r.get("overturns") or "").strip()
        if action == "overturn":
            t = by_row.get(target)
            if not target or t is None or t is r:
                problems.append(f"{tag}: overturn names the row_id of an earlier row")
            elif (t.get("lead_id") or "").strip() != lead:
                problems.append(f"{tag}: overturn targets row {target}, which is on a different lead")
            elif (t.get("action") or "").strip() == "overturn":
                problems.append(f"{tag}: an overturn is not itself overturned; append a new decision")
        elif target:
            problems.append(f"{tag}: overturns is set on a {action} row")
        if action == "promote" and not (r.get("case") or "").strip():
            problems.append(f"{tag}: a promote names its case")
    return problems


def overturned_rows(rows):
    """The set of row_ids some later overturn row reverses. Pure."""
    return {(r.get("overturns") or "").strip() for r in rows
            if (r.get("action") or "").strip() == "overturn"}


def state(rows):
    """lead_id -> the current disposition (None while awaiting triage), who set it, when, and
    the surface row's story. Overturned rows are skipped; an overturn row itself sets nothing.
    Pure."""
    gone = overturned_rows(rows)
    out = OrderedDict()
    for r in rows:
        lead = r["lead_id"]
        if r["action"] == "surface":
            out[lead] = {"disposition": None, "actor": r["actor"], "since": r["ts"],
                         "story": r.get("story", ""), "case": ""}
            continue
        if r["action"] == "overturn" or r["row_id"] in gone or lead not in out:
            continue
        out[lead].update({"disposition": r["action"], "actor": r["actor"], "since": r["ts"],
                          "case": r.get("case", "")})
    return out


def effective_review(rows):
    """row_id -> 'acknowledged' | 'unreviewed' | 'overturned'. An editor row is acknowledged as
    written. An agent row is overturned when a later overturn names it, acknowledged when a later
    editor row on the same lead follows it (the editor read the lead to decide), else unreviewed.
    Pure."""
    gone = overturned_rows(rows)
    editor_rows = [(i, r["lead_id"]) for i, r in enumerate(rows) if r["actor"] == "editor"]
    out = {}
    for i, r in enumerate(rows):
        rid = r["row_id"]
        if rid in gone:
            out[rid] = "overturned"
        elif r["review_state"] == "acknowledged":
            out[rid] = "acknowledged"
        elif any(j > i and lead == r["lead_id"] for j, lead in editor_rows):
            out[rid] = "acknowledged"
        else:
            out[rid] = "unreviewed"
    return out


def rates(rows):
    """(actor, action) -> {n, acknowledged, overturned}. The instrument: an agent class
    whose rows are rarely overturned has earned its rung; one that is often overturned has not.
    Pure."""
    review = effective_review(rows)
    out = OrderedDict()
    for r in rows:
        key = (r["actor"], r["action"])
        c = out.setdefault(key, {"n": 0, "acknowledged": 0, "overturned": 0})
        c["n"] += 1
        if review[r["row_id"]] == "acknowledged":
            c["acknowledged"] += 1
        if review[r["row_id"]] == "overturned":
            c["overturned"] += 1
    return out


def posture(rows):
    """One line for orient: leads on the desk, unreviewed agent actions, dispositions. Pure."""
    st = state(rows)
    review = effective_review(rows)
    awaiting = sum(1 for v in st.values() if v["disposition"] is None)
    unreviewed = sum(1 for r in rows if r["actor"].startswith("agent")
                     and review[r["row_id"]] == "unreviewed")
    return (f"{len(st)} lead(s), {awaiting} awaiting triage, {unreviewed} unreviewed agent "
            f"action(s), {len(rows)} row(s)")


def next_row_id(rows):
    return max((int(r["row_id"]) for r in rows if (r.get("row_id") or "").isdigit()), default=0) + 1


def append(row, path=LEDGER_PATH):
    """Validate the ledger with `row` appended, then write it (header on a new file). Returns the
    row as written. Refuses, and writes nothing, on any rule breach."""
    header, rows = load(path)
    full = {f: "" for f in FIELDS}
    full.update({k: ("" if v is None else str(v)) for k, v in row.items()})
    if not full["row_id"]:
        full["row_id"] = str(next_row_id(rows))
    problems = validate(FIELDS if not rows and header != FIELDS and not Path(path).exists() else header,
                        rows + [full])
    if problems:
        raise ValueError("lead ledger: " + "; ".join(problems))
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists() or p.stat().st_size == 0
    with io.open(p, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow(full)
    return full


ADD_FIELDS = ("lead_id", "screen", "run_id", "story", "claim", "probe", "scout_number",
              "boring_explanation", "reason", "case", "notes", "overturns", "reviewed_by")


def _utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def add_from_args(a) -> int:
    """One row from the parsed `--add` arguments, through `append`. Exit 0 with the row written and
    the posture; exit 1 with the RULE lines and nothing written."""
    now = _utcnow()
    row = {f: getattr(a, f) or "" for f in ADD_FIELDS}
    row.update({"action": a.add, "actor": a.actor, "ts": a.ts or now})
    if a.actor == "editor":
        row["review_state"] = "acknowledged"
        row["reviewed_at"] = now if row["reviewed_by"] else ""
    else:
        row["review_state"] = "unreviewed"
    try:
        written = append(row, a.path)
    except ValueError as e:
        for p in str(e).split("lead ledger: ", 1)[-1].split("; "):
            print("RULE:", p)
        return 1
    _, rows = load(a.path)
    print(f"WROTE row {written['row_id']}: {written['action']} on {written['lead_id']} by "
          f"{written['actor']} ({written['review_state']}) -> {a.path}")
    print(posture(rows))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Validate, read and append to the lead ledger.")
    ap.add_argument("--path", default=str(LEDGER_PATH))
    ap.add_argument("--state", action="store_true", help="print each lead's current disposition")
    ap.add_argument("--rates", action="store_true", help="print actions by actor and overturns")
    ap.add_argument("--add", metavar="ACTION", choices=list(ACTIONS),
                    help="append one row with this action; the field flags below fill it")
    ap.add_argument("--actor", default="agent-live", choices=list(ACTORS))
    ap.add_argument("--ts", default="", help="ISO timestamp; now (UTC) when omitted")
    for f in ADD_FIELDS:
        ap.add_argument("--" + f.replace("_", "-"), dest=f, default="")
    a = ap.parse_args(argv)
    if a.add:
        return add_from_args(a)
    header, rows = load(a.path)
    problems = validate(header, rows)
    for p in problems:
        print("RULE:", p)
    if problems:
        return 1
    print(posture(rows))
    if a.state:
        for lead, v in state(rows).items():
            print(f"  {lead}: {v['disposition'] or 'awaiting triage'} ({v['actor']}, {v['since']})"
                  + (f" -> {v['case']}" if v["case"] else ""))
    if a.rates:
        for (actor, action), c in rates(rows).items():
            print(f"  {actor} {action}: {c['n']} row(s), {c['acknowledged']} acknowledged, "
                  f"{c['overturned']} overturned")
    return 0


if __name__ == "__main__":
    sys.exit(main())
