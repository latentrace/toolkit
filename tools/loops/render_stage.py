#!/usr/bin/env python3
"""render_stage -- render the generic staging + gated-apply script for a canon run.

The template (tools/loops/stage_run.py.tmpl) is the 2026-09-09 stage.py shape: staged
ADD CSVs and addendum stamps, prerequisite runs in the id union and the merged preview,
`check` (validate-only) and `apply --kickoff <signed doc>` through wt.security.safe_apply,
the CHANGELOG entry appended in the file's own newline, a COMPLETION_BLOCK.md draft.
Here it has tests
(tests/test_stage_run_template.py) and one home, so a fix lands once.

Usage:
  python3 tools/loops/render_stage.py --job CASE-REPORT2 --jobdir case_report2 \\
      --kickoff Kickoff_CASE-REPORT2_2026-09-09.md --after work/case_refs --baktag caser2
Writes work/<jobdir>/stage.py (refuses to overwrite without --force). `--after` is a
comma-separated list of prerequisite run dirs, in apply order; `--date` defaults to today.
No canon read or write: rendering is text only.
"""
import argparse
import datetime
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TEMPLATE = HERE / "stage_run.py.tmpl"
PLACEHOLDERS = ("__JOB__", "__JOBDIR__", "__KICKOFF__", "__AFTER__", "__BAKTAG__", "__DATE__")


def render(job, jobdir, kickoff, after, baktag, date):
    """The rendered script text. Pure over the template file."""
    text = TEMPLATE.read_text(encoding="utf-8")
    subs = {"__JOB__": job, "__JOBDIR__": jobdir, "__KICKOFF__": kickoff,
            "__AFTER__": ", ".join('"%s"' % a for a in after), "__BAKTAG__": baktag,
            "__DATE__": date}
    for key, val in subs.items():
        text = text.replace(key, val)
    left = [p for p in PLACEHOLDERS if p in text]
    if left:
        raise ValueError("unrendered placeholder(s): %s" % left)
    return text


def main(argv=None):
    ap = argparse.ArgumentParser(description="render work/<jobdir>/stage.py from the template")
    ap.add_argument("--job", required=True, help="job id, e.g. CASE-REPORT2 (the stamp tag and receipts carry it)")
    ap.add_argument("--jobdir", required=True, help="directory under work/ holding the *_ADD.csv and stamps.csv")
    ap.add_argument("--kickoff", required=True, help="the kickoff file name under docs/kickoffs/")
    ap.add_argument("--after", default="", help="comma-separated prerequisite run dirs (work/...), apply order")
    ap.add_argument("--baktag", required=True, help="the .bak suffix tag, e.g. caser2")
    ap.add_argument("--date", default=datetime.date.today().isoformat(), help="the run date stamped in notes")
    ap.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    ap.add_argument("--force", action="store_true", help="overwrite an existing stage.py")
    a = ap.parse_args(argv)
    after = [s.strip() for s in a.after.split(",") if s.strip()]
    out = pathlib.Path(a.root) / "work" / a.jobdir / "stage.py"
    if out.exists() and not a.force:
        raise SystemExit("refuse: %s exists (pass --force to overwrite)" % out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(a.job, a.jobdir, a.kickoff, after, a.baktag, a.date), encoding="utf-8")
    print("rendered %s" % out)


if __name__ == "__main__":
    main(sys.argv[1:])
