#!/usr/bin/env python3
"""skill_eval_receipt -- a branch that changes a skill with evals carries the eval run's ledger row.

    py -3.13 tools/skill_eval_receipt.py [--base origin/main] [--head HEAD] [--repo .] [--summary PATH]

a hard rule's orient WARN names an unmeasured SKILL.md after the merge; nothing stopped one landing. The
playbook's Test stage runs evals on every skill change and gates the merge on the result. CI holds no model key,
so this gate checks the receipt, never runs the evals: for each `skills/<name>/SKILL.md` the branch changes (merge
base to head) whose skill has `evals/evals.json` at head, `inputs/skill_impact.csv` at head must hold a row for that
skill that

  (a) the branch added: the row is absent from the merge base's ledger, and
  (b) measured the text the branch carries: the head's text sha (`tools/skill_evals.py::text_sha`, SKILL.md with
      its `references/*.md`) is the skill_sha of a baseline or accepted row, or a comparison's baseline_sha
      (`tools/skill_evals.py::measured_shas`). A rejected candidate's sha never became the skill and does not
      count. The match is exact: the bridge `tools/skill_evals.py::is_measured` gives rows recorded before
      the text sha (2026-11-11) holds at orient only, since a row this branch adds can carry the text sha.

"Recorded on or after the change" is read in the commit graph, not by calendar day: the ledger's date is a day, so
a calendar rule reds a run recorded in the evening and committed the next morning, and passes a tweak made after
the run on the same day.

Reads git objects only (the head's files, the merge base's ledger), so a dirty working tree does not change the
verdict. Exit 0 GREEN (nothing to check included), 1 RED, 2 when git cannot read the refs. ASCII stdout.
"""
import argparse
import csv
import importlib.util
import io
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEDGER = "inputs/skill_impact.csv"
SKILL_MD = re.compile(r"^skills/([^/]+)/(?:SKILL\.md|references/[^/]+\.md)$")   # the text a skill loads


def _skill_evals():
    spec = importlib.util.spec_from_file_location("skill_evals_receipt", HERE / "skill_evals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_SE = _skill_evals()
skill_sha = _SE.skill_sha
text_sha = _SE.text_sha


def _key(row):
    return tuple(sorted((k, v or "") for k, v in row.items() if k is not None))


def receipt_findings(changed, head_rows, base_rows):
    """One line per changed skill without a receipt. `changed` is [(skill, sha12 of its head SKILL.md)] for the
    skills with evals the branch changed; `head_rows` and `base_rows` are the ledger at head and at the merge base.
    Pure."""
    on_base = {_key(r) for r in base_rows}
    added = [r for r in head_rows if _key(r) not in on_base]
    out = []
    for skill, sha in changed:
        mine = [r for r in added if r.get("skill") == skill]
        if not mine:
            out.append("%s: its SKILL.md or a reference file changed on this branch (text %s) and %s gained no row for it; stage its evals "
                       "(`tools/skill_evals.py --skill %s --stage <dir>`), run them at Tier 2, `--record` the run "
                       "and commit the row with the edit" % (skill, sha, LEDGER, skill))
            continue
        measured = _SE.measured_shas(mine, skill)
        if sha in measured:
            continue
        if any(r.get("skill_sha") == sha and r.get("decision") == "rejected" for r in mine):
            out.append("%s: the branch carries the text its own row rejected (%s); revert the edit, or record "
                       "an accepted decision with the note that overrules the gate" % (skill, sha))
        else:
            out.append("%s: the row(s) this branch added measured %s, not the text it carries (%s); the skill "
                       "changed after its eval run, so re-run and `--record`"
                       % (skill, ", ".join(sorted(measured)) or "no text that stands", sha))
    return out


def _git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    return r.returncode, r.stdout


def _show(repo, rev, path):
    """A file's text at a revision, or None when it is not there."""
    rc, out = _git(repo, "show", "%s:%s" % (rev, path))
    return out.decode("utf-8", errors="replace") if rc == 0 else None


def _ls_tree(repo, rev, path):
    """`git ls-tree` lines for a directory at a revision, or "" when it is not there."""
    rc, out = _git(repo, "ls-tree", rev, path.rstrip("/") + "/")
    return out.decode("utf-8", errors="replace") if rc == 0 else ""


def _rows(text):
    return list(csv.DictReader(io.StringIO(text))) if text else []


def read_branch(repo, base, head):
    """(changed, head_rows, base_rows) for receipt_findings, read from git objects. Raises RuntimeError when git
    cannot resolve the refs."""
    rc, mb = _git(repo, "merge-base", base, head)
    if rc != 0:
        raise RuntimeError("git cannot find a merge base of %s and %s" % (base, head))
    mb = mb.decode().strip()
    rc, names = _git(repo, "diff", "--name-only", "--diff-filter=d", "%s..%s" % (mb, head))
    if rc != 0:
        raise RuntimeError("git cannot diff %s..%s" % (mb, head))
    changed = []
    for path in names.decode("utf-8", errors="replace").splitlines():
        m = SKILL_MD.match(path.strip())
        if not m:
            continue
        name = m.group(1)
        if _show(repo, head, "skills/%s/evals/evals.json" % name) is None:
            continue
        changed.append((name, _SE.text_sha_at(head, name, show=lambda r, p: _show(repo, r, p),
                                              ls_tree=lambda r, d: _ls_tree(repo, r, d))))
    return sorted(set(changed)), _rows(_show(repo, head, LEDGER)), _rows(_show(repo, mb, LEDGER))


def report_lines(changed, findings):
    if findings:
        head = "RECEIPT: RED  %d of %d changed skill(s) with evals lack a ledger row measuring the text the branch " \
               "carries" % (len(findings), len(changed))
        return [head] + ["  " + f for f in findings]
    if not changed:
        return ["RECEIPT: GREEN  no SKILL.md with evals changed on this branch"]
    return ["RECEIPT: GREEN  %d changed skill(s) with evals, each measured by a row this branch added: %s"
            % (len(changed), ", ".join("%s %s" % c for c in changed))]


def write_summary(path, title, lines):
    """Append a fenced block to a GitHub step summary (or any file)."""
    with open(path, "a", encoding="utf-8") as f:
        f.write("### %s\n\n```\n%s\n```\n\n" % (title, "\n".join(lines)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--repo", default=str(HERE.parent))
    ap.add_argument("--summary", help="append the verdict to this file (CI: $GITHUB_STEP_SUMMARY)")
    a = ap.parse_args(argv)
    try:
        changed, head_rows, base_rows = read_branch(Path(a.repo), a.base, a.head)
    except RuntimeError as e:
        lines, rc = ["RECEIPT: ERROR  %s" % e], 2
    else:
        findings = receipt_findings(changed, head_rows, base_rows)
        lines, rc = report_lines(changed, findings), (1 if findings else 0)
    for line in lines:
        print(line.encode("ascii", "replace").decode("ascii"))
    if a.summary:
        write_summary(a.summary, "skill-eval receipt (gating)", lines)
    return rc


if __name__ == "__main__":
    sys.exit(main())
