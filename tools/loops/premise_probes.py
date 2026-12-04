#!/usr/bin/env python3
"""premise_probes -- a brief's Premises table: each factual premise, the check that tests it, the result expected.

    python3 tools/loops/premise_probes.py check <brief>     # exit 0 clean, 2 on a row with no check
    python3 tools/loops/premise_probes.py trial [--root .]  # the trial set and its premise-unverified rows

`premise-unverified` is the largest
lesson class in the deltas rows, and the prose rule (the terminal-jobs Premise probe, 2026-07-01) left it flat: in
most of the newest rows a brief asserted a fact about the world that nobody had checked. A brief now states each
such fact as a row of a table under a `## Premises` heading (a numbered heading such as `## 2. Premises` counts):

    | # | Premise | Check | Expected |
    |---|---------|-------|----------|
    | P1 | Windows 11 Home can turn BitLocker To Go on | `manage-bde -status` | a volume listed with protection on |

`paste_prompt.py` refuses a brief with a row missing its check or its expected result, and renders a first step
that runs the checks and pastes their output before any edit. A check in backticks is a command; any other check
is a read (a file, a page, a row) whose words are quoted. A premise whose result differs from the expected stops
the job for a revised brief.

The trial is the first ten briefs that carry the table (`trial`). Briefs dated before REQUIRED_FROM are frozen
and are never refused for lacking one. Pure functions apart from `main` and `trial_rows`.
"""
import argparse
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REQUIRED_FROM = "2026-11-20"   # briefs dated on or after this day carry a Premises table or a stated reason
TRIAL_FROM = "2026-11-19"      # the trial counts briefs from the day the table landed, never an earlier one
TRIAL_SIZE = 10
LESSON = "premise-unverified"

# The heading is exactly "Premises", numbered or not: a prose section such as "## 3. Premises probed in the remote
# lane" is a frozen brief's narrative, never the table.
_HEADING = re.compile(r"^#{2,4}[ \t]+(?:[0-9]+[a-z]?\.[ \t]+)?Premises[ \t]*$", re.M | re.I)
_NEXT_HEADING = re.compile(r"^#{1,4}\s", re.M)
_DATE_IN_NAME = re.compile(r"_(\d{4}-\d{2}-\d{2})\.md$")
_PLACEHOLDER = re.compile(r"^(?:|-+|n/?a|none|tbd|todo|\?+|<[^>]*>|\.\.\.|…)$", re.I)
_COMMAND = re.compile(r"`([^`]+)`")
COLUMNS = ("premise", "check", "expected")


def section(text):
    """The text under the brief's Premises heading, up to the next heading, or None when it has none."""
    m = _HEADING.search(text)
    if not m:
        return None
    rest = text[m.end():]
    nxt = _NEXT_HEADING.search(rest)
    return rest[:nxt.start()] if nxt else rest


def _cells(line):
    inner = line.strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|"):
        inner = inner[:-1]
    # a pipe inside backticks belongs to the command, not the table
    out, buf, tick = [], [], False
    for ch in inner:
        if ch == "`":
            tick = not tick
        if ch == "|" and not tick:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf).strip())
    return out


def parse(text):
    """The Premises table as a list of dicts (id, premise, check, expected), or None when the brief has no Premises
    section. A section with no table parses to []. The header row names the columns, in any order; `#` or `id` names
    the id column, and a row without one is numbered P1, P2 and on. Pure."""
    body = section(text)
    if body is None:
        return None
    lines = [ln for ln in body.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 2:
        return []
    header = [c.casefold() for c in _cells(lines[0])]
    index = {}
    for i, name in enumerate(header):
        for col in COLUMNS:
            if name.startswith(col) and col not in index:
                index[col] = i
        if name in ("#", "id") and "id" not in index:
            index["id"] = i
    rows = []
    for n, line in enumerate(lines[1:], 1):
        cells = _cells(line)
        if all(c and re.fullmatch(r":?-+:?", c) for c in cells):
            continue   # the separator row
        get = lambda col: cells[index[col]] if col in index and index[col] < len(cells) else ""  # noqa
        rows.append({"id": get("id") or "P%d" % (len(rows) + 1), "premise": get("premise"),
                     "check": get("check"), "expected": get("expected")})
    return rows


def findings(text):
    """One line per defect in the brief's Premises table: a missing column, no rows, or a row whose premise, check or
    expected result is blank or a placeholder. [] for a clean table and for a brief with no Premises section (whether
    one is required is `required`'s question). Pure."""
    body = section(text)
    if body is None:
        return []
    header_line = next((ln for ln in body.splitlines() if ln.strip().startswith("|")), "")
    header = [c.casefold() for c in _cells(header_line)] if header_line else []
    missing_cols = [c for c in COLUMNS if not any(h.startswith(c) for h in header)]
    if not header_line:
        return ["the Premises section holds no table: one row per premise, with columns Premise, Check, Expected"]
    if missing_cols:
        return ["the Premises table has no %s column (columns: Premise, Check, Expected)" % " or ".join(missing_cols)]
    rows = parse(text)
    if not rows:
        return ["the Premises table has no rows: list each factual premise the job depends on, or drop the section "
                "and pass --no-premises with the reason"]
    out = []
    for r in rows:
        for col in COLUMNS:
            if _PLACEHOLDER.match(r[col].strip()):
                out.append("%s: no %s%s" % (r["id"], col, {
                    "check": " (the command or read that tests the premise)",
                    "expected": " (the result the brief expects the check to show)",
                    "premise": ""}[col]))
    return out


def brief_date(path):
    """The date in a brief's file name (`<JOB>_<YYYY-MM-DD>.md`), or '' when it carries none. Pure."""
    m = _DATE_IN_NAME.search(str(path).replace("\\", "/"))
    return m.group(1) if m else ""


def required(path):
    """True when a brief must carry a Premises table: its file name is dated on or after REQUIRED_FROM. A brief with
    no date in its name is not required (the frozen briefs, and plans kept outside docs/claude-code). Pure."""
    d = brief_date(path)
    return bool(d) and d >= REQUIRED_FROM


def is_command(check):
    return bool(_COMMAND.search(check))


def render_step(rows):
    """The paste prompt's premise step: the checks to run before any edit, each with the premise and the expected
    result, and the stop rule. Pure."""
    out = ["> Premise step. Before any edit, run each check below and paste its",
           "> output into the brief's Premises section beside its row: a command's output as printed, a read's",
           "> words quoted with their place. A result that differs from the expected one STOPS the job: report",
           "> the row, the output and the difference, and wait for a revised brief. Never edit around it."]
    for r in rows:
        kind = "run" if is_command(r["check"]) else "read"
        out.append("> %s. %s -- %s: %s -- expected: %s" % (r["id"], r["premise"], kind, r["check"], r["expected"]))
    return "\n".join(out)


def render_none(reason):
    return ("> Premise step: the brief lists no factual premises (--no-premises: %s). A fact about the world\n"
            "> found while working is checked before it is relied on, and written into FINDINGS." % reason.strip())


# --- the trial ----------------------------------------------------------------------------------------------
def _job_of(path):
    name = Path(path).name
    m = _DATE_IN_NAME.search(name)
    return name[:m.start()] if m else Path(path).stem


def _deltas_rows(root):
    """Every deltas row (the legacy log and the shards) with the signature sidecar applied, through
    tools/loops/shard_logs.py::read_deltas_rows, the reader loop_mine counts with: a row logged as `other` and typed
    premise-unverified by inputs/deltas_signature.csv counts here too."""
    spec = importlib.util.spec_from_file_location("shard_logs", Path(__file__).with_name("shard_logs.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.read_deltas_rows(root)


def trial_rows(root=ROOT):
    """The briefs under docs/claude-code dated from TRIAL_FROM that carry a Premises table with rows, in date then name order, each with its row
    count, its defects and the premise-unverified deltas rows its job logged. I/O."""
    root = Path(root)
    lesson = {}
    for r in _deltas_rows(root):
        if (r.get("lesson_type") or "").strip() == LESSON:
            k = (r.get("job") or "").strip().upper()
            lesson[k] = lesson.get(k, 0) + 1
    out = []
    for p in sorted((root / "docs" / "claude-code").glob("*.md"), key=lambda p: (brief_date(p), p.name)):
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        rows = parse(text)
        if not rows or brief_date(p) < TRIAL_FROM:
            continue
        job = _job_of(p)
        out.append({"brief": p.relative_to(root).as_posix(), "date": brief_date(p), "job": job,
                    "premises": len(rows), "defects": len(findings(text)), LESSON: lesson.get(job.upper(), 0)})
    return out


def render_trial(rows):
    lines = ["%-3s %-10s %-44s %8s %7s %s" % ("n", "date", "brief", "premises", "defects", LESSON)]
    for n, r in enumerate(rows[:TRIAL_SIZE], 1):
        lines.append("%-3d %-10s %-44s %8d %7d %d" % (n, r["date"], r["job"][:44], r["premises"], r["defects"],
                                                     r[LESSON]))
    done = min(len(rows), TRIAL_SIZE)
    hit = sum(1 for r in rows[:TRIAL_SIZE] if r[LESSON])
    lines.append("%d of %d trial briefs teed up; %d of them logged a %s row. The rate before: 147 of 356 jobs "
                 "(2026-09-26 to 2026-11-19, loop_mine). Read the after-rate once all %d have closed."
                 % (done, TRIAL_SIZE, hit, LESSON, TRIAL_SIZE))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="lint one brief's Premises table")
    c.add_argument("brief")
    t = sub.add_parser("trial", help="list the trial briefs and their premise-unverified rows")
    t.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    if a.cmd == "trial":
        print(render_trial(trial_rows(a.root)))
        return 0
    text = Path(a.brief).read_text(encoding="utf-8")
    rows = parse(text)
    if rows is None:
        if required(a.brief):
            print("%s: no Premises section; a brief dated %s or later carries one" % (a.brief, REQUIRED_FROM))
            return 2
        print("%s: no Premises section (not required: dated before %s)" % (a.brief, REQUIRED_FROM))
        return 0
    bad = findings(text)
    for line in bad:
        print("%s: %s" % (a.brief, line))
    if bad:
        return 2
    print("%s: %d premise(s), each with a check" % (a.brief, len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
