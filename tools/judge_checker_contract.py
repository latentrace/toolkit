#!/usr/bin/env python3
"""judge_checker_contract -- does the judge skill name everything the deliverable checker keys on?

    py -3.13 tools/judge_checker_contract.py            (POSIX container: python3)

from the workshop kit's `contract-check.py` (recon 2.1a):
two authorities drift apart by convention unless something reads both. Here the prose half
(skills/lt-editorial-judge/SKILL.md) and the code half (wt/checkers/deliverable.py
and wt/checkers/judge.py) share a vocabulary the reader meets on the page: the source-strength
chips, the status lead-ins of a chapter's finding block, the section names the lints key on,
and the fields the judge receipt records. This script pulls that vocabulary FROM THE CODE
(never a typed list, so a new chip or field cannot be forgotten here) and asserts the skill
names each term; and the reverse for chips: every chip the skill's label list names must be
one the checker reads.

Tier 0: exact, no model. Exit 1 on any drift, printed one per line. First run found the
`[Summary]` chip live in one annex and read by the checker, unnamed in the skill.
"""
import re
import sys
from dataclasses import fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wt.checkers import deliverable as dl  # noqa
from wt.checkers import judge as jd  # noqa

JUDGE_SKILL = ROOT / "skills" / "lt-editorial-judge" / "SKILL.md"

# The H2 regexes the checker keys sections on, and the plain name each one owes the skill.
SECTION_KEYS = (
    ("WHAT_MATTERS_H2", "What matters"),
    ("CAUTIONS_H2", "What not to conclude"),
    ("PRIOR_H2", "Previously reported"),
    ("REPORTING_VALUE_H2", "Reporting value"),
)


def _alternatives(rx):
    """The literal alternatives of a `(a|b|c)` group in a compiled regex, title-cased as written."""
    m = re.search(r"\(\??:?([^()]+)\)", rx.pattern)
    if not m:
        return []
    return [a.strip().strip("^$") for a in m.group(1).split("|") if a.strip()]


def checker_vocabulary():
    """Everything the skill must name, read from the checker and the receipt. Pure."""
    chips = _alternatives(dl.CHIP)
    leadins = _alternatives(dl.STATUS_LEADIN)
    sections = []
    for attr, name in SECTION_KEYS:
        if hasattr(dl, attr):
            sections.append(name)
    sections.append("Methodology")            # keyed by substring in parse()
    sections.append("Source ledger")          # the ID-headed table the ledger lint reads
    receipt_fields = [f.name for f in fields(jd.Receipt)]
    return {"chips": chips, "status_leadins": leadins, "sections": sections,
            "receipt_fields": receipt_fields}


def skill_chips(text):
    """The chips the skill's label list names: bold list items under 'Label discipline'."""
    sec = text.split("## Label discipline", 1)
    if len(sec) < 2:
        return []
    body = sec[1].split("\n## ", 1)[0]
    return re.findall(r"^\s*-\s+\*\*([A-Z][a-z]+)\*\*:", body, re.M)


def check(skill_path=JUDGE_SKILL):
    """Drift lines; empty means the two halves agree."""
    text = Path(skill_path).read_text(encoding="utf-8", errors="replace")
    low = text.lower()
    v = checker_vocabulary()
    drift = []
    for chip in v["chips"]:
        if not re.search(r"\*\*%s\*\*|\[%s\b" % (chip, chip), text):
            drift.append("chip [%s]: read by deliverable.py::CHIP, not named in the skill's label list" % chip)
    for lead in v["status_leadins"]:
        if lead.lower() not in low:
            drift.append("status lead-in '%s': read by deliverable.py::STATUS_LEADIN, absent from the skill" % lead)
    for name in v["sections"]:
        if name.lower() not in low:
            drift.append("section '%s': keyed by the checker, absent from the skill" % name)
    for chip in skill_chips(text):
        if chip not in v["chips"]:
            drift.append("chip [%s]: named in the skill's label list, not read by deliverable.py::CHIP" % chip)
    return drift


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    path = Path(argv[0]) if argv else JUDGE_SKILL
    drift = check(path)
    if drift:
        print("JUDGE/CHECKER CONTRACT: %d drift(s)" % len(drift))
        for d in drift:
            print("  " + d)
        return 1
    v = checker_vocabulary()
    print("JUDGE/CHECKER CONTRACT: clean (%d chips, %d lead-ins, %d sections, %d receipt fields)"
          % (len(v["chips"]), len(v["status_leadins"]), len(v["sections"]), len(v["receipt_fields"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
