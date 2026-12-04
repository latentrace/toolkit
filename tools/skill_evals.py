#!/usr/bin/env python3
"""skill_evals -- run a skill's evals.json against a folder of model replies.

    py -3.13 tools/skill_evals.py --skill <name> --stage work/skill_evals/<name>/<run>/ [--k 3]
    py -3.13 tools/skill_evals.py --skill <name> --replies <dir> [--baseline <dir>] [--held-in id,id]
    py -3.13 tools/skill_evals.py --skill <name> --replies <dir> ... --record --decision <d> [--by the maintainer]
    py -3.13 tools/skill_evals.py --skill <name> --print-prompts
    py -3.13 tools/skill_evals.py --skill <name> --stage <dir> --no-skill [--k 3]
    py -3.13 tools/skill_evals.py --skill <name> --replies <dir> --off <dir> [--record]

Each skill under
`skills/<name>/evals/evals.json` holds five to thirty-four scenarios (thirty-two until 2026-11-03) drawn from real past
calls (the kickout and verdict logs): a prompt, the frozen fixture files it reads, the expected
outcome, and assertions. The assertions are the oracle (no oracle, no delegation).

The split is deliberate. This script never calls a model. `--stage DIR` writes a clean-room
directory (the skill, the fixtures, one prompt per scenario and STAGED.json) that a Tier 2 run
reads instead of the repository, where recon docs discuss the same scenarios; `--print-prompts`
emits the same scenarios as text. `--replies DIR` then checks each reply against its
assertions. A missing reply is MISSING, never a pass.

An earlier job made the
runner a gate with a memory:
  - Repeats. Replies named `<id>.<n>.md` are scored together; a scenario that passes some runs
    and fails others is UNSTABLE and counts as failed. Run three (`--k 3` at staging).
  - Identical repeats. A scenario whose repeats hold the same
    text twice, line endings and outer whitespace aside, is IDENTICAL and counts as failed: a
    copy, a cached response or a stub repeats one draw and says nothing about run-to-run
    variance. The room F1 found copied one answer into all 34 scenarios and read 99/99 with
    nothing unstable; independent repeats of the same skill read 84/99 with 12 unstable. The
    gate reads INCOMPLETE on either side's identical repeats, the effect reads such a scenario
    as incomplete, and `--record` refuses the run. A single reply makes no repeat claim.
  - The gate. `--baseline DIR` holds replies from the HEAD skill and `--replies DIR` from the
    edited one. An edit that claims to fix a failure names, with `--held-in`, the scenario built
    from that failure, red on the HEAD skill. No scenario's pass rate may fall, whatever HEAD's
    stability on it (SkillOpt-Sleep's per-scenario no-regression); a trade-off that raises the
    total is a REJECT. With scenarios held in, ACCEPT needs their passes to rise (Self-Harness's
    acceptance rule). With nothing held in, ACCEPT needs a held-out rise from a clean HEAD
    failure, 0/k on the HEAD skill. A rise from a scenario unstable on the HEAD skill
    (0 < passes < k) is HEAD variance, not a gain: when every rise is one, the
    verdict is HOLDS, and beside any verdict each is named in a note. With nothing held in,
    nothing dropped and nothing risen, the verdict is HOLDS: the edit broke nothing and showed
    no gain.
  - The ledger. `--record` appends one row to inputs/skill_impact.csv (who decided, on what
    pattern, the scores before and after, the gate's verdict). The verdict is computed; the
    decision is a person's, and overruling the gate takes a note. Before editing a
    skill, read its rows: a rejected edit is there so nobody proposes it again.
  - ops_check WARNs when a skill with evals carries text no recorded run measured.
  - The text is what a trigger loads, SKILL.md and its references/*.md, keyed by `text_sha`
    (2026-11-11); a skill with no reference files keeps SKILL.md's plain sha12.

The skill's effect (2026-11-19). `--stage DIR --no-skill` stages the same scenarios and fixtures with
no skill text (2026-11-17). `--replies DIR --off OFFDIR` scores that arm beside the skill's: each
scenario's rate with the skill and without it, a scenario the arm without the skill passes on every
repeat marked as measuring nothing, and the count of scenarios that measure the skill. Each arm's folder
may carry USAGE.txt, the `<usage>` blocks pasted verbatim from the task notifications of the agents that
wrote its replies, and the run prints each arm's tokens and tool uses from them. `--record` with `--off`
appends one row to inputs/skill_effect.csv. It needs every scenario in both arms and both arms'
USAGE.txt, and it never writes inputs/skill_impact.csv: an effect is a measurement, not a decision, so
the gate stays its own run.

Assertion kinds:
  contains      the reply holds this text (case-insensitive)
  not_contains  the reply does not
  regex         the pattern matches somewhere in the reply
  tally         the reply's last `TALLY: verdicts=N publish=N revise=N hold=N` line carries
                these counts (a dict subset; parsed by wt.checkers.judge.parse_tally)
  verdict       the reply's `VERDICT:` line (or first SAME/DISTINCT/AMBIGUOUS) equals this
  findings      the reply records as a round in the finding ledger: its `####` finding headers
                parse and add up to its TALLY line (wt.checkers.judge.findings_tally_mismatch),
                with at least `min` findings (2026-10-03)
Pair a shape check (a keyword, a heading) with an outcome check, or the scenario passes on form.

Probes: a scenario may carry `"probes": {"pass": [...], "fail": [...]}`,
replies the assertions must accept or refuse. When a run shows a check wrong, the reply that showed
it becomes a probe, so the correction is held by the suite (`probe_failures`). A scenario may not
read a fixture that carries its answers (`answer_key_leaks`). Probes are never staged.
"""
import argparse
import csv
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wt import paths  # noqa
from wt.checkers import judge as jd  # noqa

ASSERTION_KINDS = ("contains", "not_contains", "regex", "tally", "verdict", "findings")
VERDICT_LINE = re.compile(r"^\s*VERDICT\s*(?:per document)?\s*:\s*([A-Za-z]+)", re.I | re.M)
ER_VERDICT = re.compile(r"\b(SAME|DISTINCT|AMBIGUOUS)\b")

IMPACT = paths.INPUTS / "skill_impact.csv"
IMPACT_HEADER = ["date", "skill", "skill_sha", "baseline_sha", "commit", "k", "scenarios",
                 "held_in", "held_in_before", "held_in_after", "held_out_before",
                 "held_out_after", "verdict", "decision", "decided_by", "pattern", "note"]
DECISIONS = ("baseline", "accepted", "rejected", "reverted")
VERDICTS = ("BASELINE", "ACCEPT", "REJECT", "HOLDS", "INCOMPLETE")
MEASURING = ("baseline", "accepted")   # decisions whose skill_sha is the skill as it stands


def evals_path(skill):
    return ROOT / "skills" / skill / "evals" / "evals.json"


def skill_path(skill):
    return ROOT / "skills" / skill / "SKILL.md"


def load(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for s in data["scenarios"]:
        for a in s["assertions"]:
            if a["kind"] not in ASSERTION_KINDS:
                raise ValueError("scenario %s: unknown assertion kind %r" % (s["id"], a["kind"]))
    return data


def skill_sha(text):
    """sha12 of a skill's text with line endings normalized, so a CRLF checkout and an LF
    checkout of the same words measure the same. Pure."""
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()[:12]


def text_sha(skill_text, refs=None):
    """The sha the ledger keys a skill's text by: what a trigger loads, SKILL.md and its `references/*.md`.
    A skill with no reference files keeps the plain sha12 of SKILL.md, so its rows recorded before
    2026-11-11 still match. With reference files it is `<SKILL.md sha12>+<sha12 over the reference files>`,
    each file's name and text with line endings normalized, in name order (2026-11-11:
    an earlier job edited only a reference file and both sides staged as one sha). Pure."""
    base = skill_sha(skill_text)
    if not refs:
        return base
    h = hashlib.sha256()
    for name in sorted(refs):
        h.update(name.encode("utf-8") + b"\0" + refs[name].replace("\r\n", "\n").encode("utf-8") + b"\0")
    return base + "+" + h.hexdigest()[:12]


def is_measured(sha, measured):
    """Whether a recorded run measured the text `sha` names (`measured` from measured_shas). Exact, with one
    bridge: a skill with reference files whose rows all predate text_sha (none in the `+` form) counts as
    measured when its SKILL.md part matches, since those rows could not record the reference files. The first
    row in the `+` form ends the bridge for that skill. Pure."""
    if sha in measured:
        return True
    if "+" not in sha or any("+" in m for m in measured):
        return False
    return sha.split("+", 1)[0] in measured


def current_text_sha(skill):
    """text_sha of the skill as it stands in this tree. I/O."""
    return text_sha(skill_path(skill).read_text(encoding="utf-8"), reference_texts(skill))


def _verdict_of(reply):
    m = VERDICT_LINE.search(reply)
    if m:
        return m.group(1).upper()
    m = ER_VERDICT.search(reply)
    return m.group(1) if m else ""


def check_reply(scenario, reply):
    """Failure strings for one reply; empty means every assertion held. Pure."""
    fails = []
    low = reply.lower()
    for a in scenario["assertions"]:
        kind, value = a["kind"], a["value"]
        if kind == "contains" and str(value).lower() not in low:
            fails.append("contains %r: absent" % value)
        elif kind == "not_contains" and str(value).lower() in low:
            fails.append("not_contains %r: present" % value)
        elif kind == "regex" and not re.search(value, reply, re.I | re.M):
            fails.append("regex %r: no match" % value)
        elif kind == "tally":
            try:
                got = jd.parse_tally(reply)
            except ValueError as e:
                fails.append("tally: %s" % e)
                continue
            for k, v in value.items():
                if got.get(k) != v:
                    fails.append("tally %s: expected %s, got %s" % (k, v, got.get(k)))
        elif kind == "findings":
            try:
                found = jd.parse_findings(reply)
                why = jd.findings_tally_mismatch(found, jd.parse_tally(reply))
            except ValueError as e:
                why = str(e)
            heads = {f["finding"] for f in found} if not why else set()
            if not why and len(heads) < int((value or {}).get("min", 1)):
                why = "%d finding(s), expected at least %s" % (len(heads), value.get("min", 1))
            # A reply can pass every other assertion while it writes the verdict in the severity
            # slot of every finding, which the ledger then records.
            as_verdict = [f["finding"] for f in found if not f["verdict"] and f["severity"] in jd.VERDICT_WORDS]
            if not why and as_verdict:
                why = "finding(s) %s give a verdict word as the severity" % ", ".join(as_verdict)
            if why:
                fails.append("findings: %s" % why)
        elif kind == "verdict":
            got = _verdict_of(reply)
            if got != str(value).upper():
                fails.append("verdict: expected %s, got %s" % (value, got or "none"))
    return fails


# two entity-resolution scenarios read the
# golden file, whose verdict columns held their answers, so a reply could pass them by lookup.
GOLDEN = "tests/fixtures/eval_golden_pairs.csv"
ANSWER_COLUMNS = {"ground_truth", "verdict", "trap_class", "reason", "expected", "answer"}


def csv_header(path):
    """The first row of a CSV file as a list, or None when the file is missing or not a CSV."""
    p = Path(path)
    if p.suffix.lower() != ".csv" or not p.is_file():
        return None
    with open(p, newline="", encoding="utf-8") as f:
        return next(csv.reader(f), [])


def answer_key_leaks(data, header_of):
    """[(scenario id, why)] for every scenario that reads the golden file or a CSV fixture with
    an answer-bearing column. `header_of(rel)` returns a CSV's header list or None. Pure."""
    out = []
    for s in data["scenarios"]:
        for rel in s.get("files", []):
            if rel == GOLDEN:
                out.append((s["id"], "reads %s, which holds the verdicts" % GOLDEN))
                continue
            cols = set(header_of(rel) or [])
            hit = sorted(cols & ANSWER_COLUMNS)
            if hit:
                out.append((s["id"], "%s carries answer column(s) %s" % (rel, ", ".join(hit))))
    return out


def probe_failures(scenario):
    """Failure strings for a scenario's probes: every `pass` reply must satisfy the assertions and
    every `fail` reply must not. A check found wrong (a false pass or a false fail) keeps the reply
    that exposed it as a probe, so the suite holds the correction. Pure."""
    out = []
    probes = scenario.get("probes") or {}
    for i, reply in enumerate(probes.get("pass", [])):
        f = check_reply(scenario, reply)
        if f:
            out.append("pass probe %d fails: %s" % (i, "; ".join(f)))
    for i, reply in enumerate(probes.get("fail", [])):
        if not check_reply(scenario, reply):
            out.append("fail probe %d passes every assertion" % i)
    return out


def reply_files(names, sid):
    """The reply file names for one scenario out of a directory listing: `<id>.md` and
    `<id>.<n>.md`, in run order. `ab.md` is not a reply to `a`. Pure."""
    pat = re.compile(re.escape(sid) + r"(?:\.(\d+))?\.md")
    hits = []
    for n in names:
        m = pat.fullmatch(n)
        if m:
            hits.append((int(m.group(1) or 0), n))
    return [n for _i, n in sorted(hits)]


def same_text(reply):
    """A reply as the repeat check compares it: line endings normalized and outer whitespace stripped,
    so a copy saved through another tool still reads as a copy. Pure."""
    return reply.replace("\r\n", "\n").strip()


def run(evals_file, replies_dir):
    """Score a folder of replies. Each scenario's result carries `distinct`, the number of different
    texts among its repeats, and `identical`, true when two or more repeats hold the same text: such a scenario is never `ok`, whatever its passes, and is listed in the
    report's `identical`. I/O."""
    data = load(evals_file)
    replies_dir = Path(replies_dir)
    names = sorted(p.name for p in replies_dir.iterdir() if p.is_file()) if replies_dir.is_dir() else []
    results, missing = {}, []
    for s in data["scenarios"]:
        files = reply_files(names, s["id"])
        if not files:
            missing.append(s["id"])
            continue
        texts = [(replies_dir / f).read_text(encoding="utf-8", errors="replace") for f in files]
        runs = [check_reply(s, t) for t in texts]
        passes = sum(1 for f in runs if not f)
        distinct = len({same_text(t) for t in texts})
        identical = distinct < len(texts)
        failures = []
        for f in runs:
            failures.extend(x for x in f if x not in failures)
        results[s["id"]] = {"ok": passes == len(runs) and not identical, "passes": passes, "k": len(runs),
                            "distinct": distinct, "identical": identical, "failures": failures}
    passed = sum(1 for r in results.values() if r["ok"])
    unstable = [sid for sid, r in results.items() if 0 < r["passes"] < r["k"]]
    return {"skill": data.get("skill", ""), "passed": passed, "failed": len(results) - passed,
            "missing": missing, "unstable": unstable,
            "identical": [sid for sid, r in results.items() if r["identical"]], "results": results,
            "scenarios": [s["id"] for s in data["scenarios"]]}


def _totals(report, ids):
    p = sum(report["results"][i]["passes"] for i in ids if i in report["results"])
    n = sum(report["results"][i]["k"] for i in ids if i in report["results"])
    return (p, n)


def _rate(report, sid):
    r = report["results"][sid]
    return r["passes"] / r["k"]


def gate(base, new, held_in=()):
    """The acceptance rule over a HEAD-skill report and an edited-skill report. Pure.

    INCOMPLETE when either side misses a reply; REJECT when any scenario's pass rate falls
    (per scenario, so a trade-off that raises the total still fails, and whatever HEAD's
    stability on that scenario) or when held-in scenarios are named and their passes do not
    rise; ACCEPT on a held-in rise. With nothing held in, ACCEPT needs a held-out rise from a
    clean HEAD failure (0/k on the HEAD skill). A held-out rise from a scenario unstable on the
    HEAD skill (0 < passes < k) is HEAD variance, not a gain:
    when every rise is one, the verdict is HOLDS. Each variance rise is named in a note and in
    `variance`, beside any verdict. HOLDS when nothing moved. INCOMPLETE, too, when either side holds
    identical repeats: a copied 0/k reads as a clean HEAD failure and a copied
    k/k as a stable pass, and neither is a measurement."""
    ids = list(new["scenarios"])
    held_in = list(held_in)
    unknown = [h for h in held_in if h not in ids]
    if unknown:
        raise ValueError("held-in ids not in the evals: %s" % ", ".join(unknown))
    held_out = [i for i in ids if i not in held_in]
    out = {"held_in": held_in, "reasons": [], "notes": [], "rows": [],
           "held_in_before": _totals(base, held_in), "held_in_after": _totals(new, held_in),
           "held_out_before": _totals(base, held_out), "held_out_after": _totals(new, held_out)}
    missing = sorted(set(base["missing"]) | set(new["missing"]))
    identical = sorted(set(base["identical"]) | set(new["identical"]))
    if missing:
        out["reasons"].append("missing replies: %s" % ", ".join(missing))
    if identical:
        out["reasons"].append("identical repeats (copies of one draw, not independent runs): %s"
                              % ", ".join(identical))
    if missing or identical:
        out["verdict"] = "INCOMPLETE"
        return out
    rose, dropped = [], []
    for sid in ids:
        b, a = _rate(base, sid), _rate(new, sid)
        out["rows"].append({"id": sid, "role": "in" if sid in held_in else "out",
                            "before": (base["results"][sid]["passes"], base["results"][sid]["k"]),
                            "after": (new["results"][sid]["passes"], new["results"][sid]["k"])})
        if a < b:
            dropped.append(sid)
        elif a > b:
            rose.append(sid)
    for sid in held_in:
        if _rate(base, sid) == 1.0:
            out["notes"].append("%s already passes on the HEAD skill, so it does not discriminate"
                                % sid)
    rose_out = [sid for sid in rose if sid not in held_in]
    out["variance"] = [sid for sid in rose_out if 0 < base["results"][sid]["passes"]
                       < base["results"][sid]["k"]]
    for sid in out["variance"]:
        b, a = base["results"][sid], new["results"][sid]
        out["notes"].append("%s rose from %d/%d to %d/%d and was unstable on the HEAD skill, so the "
                            "rise is HEAD variance, not a gain"
                            % (sid, b["passes"], b["k"], a["passes"], a["k"]))
    if dropped:
        out["reasons"].append("dropped: %s" % ", ".join(dropped))
    if held_in:
        (bp, bn), (ap, an) = out["held_in_before"], out["held_in_after"]
        if ap / an <= bp / bn:
            out["reasons"].append("held-in did not rise (%d/%d to %d/%d)" % (bp, bn, ap, an))
    if out["reasons"]:
        out["verdict"] = "REJECT"
    elif held_in or len(rose_out) > len(out["variance"]):
        out["verdict"] = "ACCEPT"
    elif rose_out:
        out["verdict"] = "HOLDS"
        out["notes"].append("nothing dropped and every rise was HEAD variance: the edit broke "
                            "nothing and showed no gain")
    else:
        out["verdict"] = "HOLDS"
        out["notes"].append("nothing dropped and nothing rose: the edit broke nothing and showed "
                            "no gain")
    return out


# --- the skill's effect: the arm without it ------------------------------------

EFFECT = paths.INPUTS / "skill_effect.csv"
EFFECT_HEADER = ["date", "skill", "skill_sha", "commit", "k", "scenarios", "measuring", "effect",
                 "no_effect", "worse", "measures_nothing", "nothing_ids", "with_passes", "off_passes",
                 "with_agents", "with_tokens", "with_tool_uses", "off_agents", "off_tokens",
                 "off_tool_uses", "per_scenario", "note"]
EFFECT_CLASSES = ("effect", "no effect", "worse with the skill", "measures nothing", "incomplete")
USAGE_FILE = "USAGE.txt"
USAGE_BLOCK = re.compile(r"<usage>(.*?)</usage>", re.S)
USAGE_TOKENS = re.compile(r"\b(?:subagent_tokens|total_tokens)\b\W*?(\d+)")
USAGE_TOOLS = re.compile(r"\btool_uses\b\W*?(\d+)")


def effect(with_rep, off_rep):
    """Per scenario, the skill's arm beside the arm staged without it. Pure.

    A scenario the arm without the skill passes on every repeat measures nothing, whatever the skill's
    arm did (a note says so when the skill's arm failed it). Otherwise the skill's pass rate above the
    other arm's is an effect, below it is worse with the skill, and level is no effect. A scenario
    missing from either arm, or with identical repeats in either, is incomplete.
    `measuring` counts the scenarios that measure the skill."""
    rows, notes = [], []
    for sid in with_rep["scenarios"]:
        w, o = with_rep["results"].get(sid), off_rep["results"].get(sid)
        copied = [arm for arm, r in (("the skill's arm", w), ("the arm without the skill", o))
                  if r and r["identical"]]
        if not (w and o) or copied:
            cls = "incomplete"
            if copied:
                notes.append("%s: identical repeats in %s, so the scenario is incomplete"
                             % (sid, " and ".join(copied)))
        elif o["passes"] == o["k"]:
            cls = "measures nothing"
            if w["passes"] < w["k"]:
                notes.append("%s: the arm without the skill passes every repeat and the skill's arm passes %d/%d"
                             % (sid, w["passes"], w["k"]))
        else:
            rw, ro = w["passes"] / w["k"], o["passes"] / o["k"]
            cls = "effect" if rw > ro else "worse with the skill" if rw < ro else "no effect"
        rows.append({"id": sid, "class": cls, "with": (w["passes"], w["k"]) if w else None,
                     "off": (o["passes"], o["k"]) if o else None})
    counts = {c: sum(1 for r in rows if r["class"] == c) for c in EFFECT_CLASSES}
    return {"skill": with_rep.get("skill", ""), "rows": rows, "counts": counts, "notes": notes,
            "scenarios": len(rows),
            "measuring": len(rows) - counts["measures nothing"] - counts["incomplete"]}


def read_usage(arm_dir):
    """{agents, tokens, tool_uses} summed over the `<usage>` blocks in an arm's USAGE.txt, or None when the
    arm has none. The blocks are pasted verbatim from the task notifications of the agents that wrote the
    arm's replies: the keyboard's form names `subagent_tokens`, a container's `total_tokens`. A file with
    no block, or a block with no token or tool-use count, is refused rather than read as zero. I/O."""
    p = Path(arm_dir) / USAGE_FILE
    if not p.is_file():
        return None
    blocks = USAGE_BLOCK.findall(p.read_text(encoding="utf-8", errors="replace"))
    if not blocks:
        raise ValueError("%s holds no <usage> block" % p)
    tokens = tools = 0
    for i, b in enumerate(blocks, 1):
        t, u = USAGE_TOKENS.search(b), USAGE_TOOLS.search(b)
        if not t:
            raise ValueError("usage block %d in %s carries no token count" % (i, p))
        if not u:
            raise ValueError("usage block %d in %s carries no tool-use count" % (i, p))
        tokens += int(t.group(1))
        tools += int(u.group(1))
    return {"agents": len(blocks), "tokens": tokens, "tool_uses": tools}


def effect_row(skill, skill_sha, eff, with_rep, off_rep, with_usage, off_usage, commit="", note="",
               date=None):
    """One skill_effect.csv row, refused closed on a scenario missing from either arm and on an arm with
    no usage. Pure."""
    gaps = [r["id"] for r in eff["rows"] if r["class"] == "incomplete"]
    if gaps:
        raise ValueError("an effect row needs every scenario in both arms; incomplete: %s" % ", ".join(gaps))
    for name, u in (("the skill's arm", with_usage), ("the arm without the skill", off_usage)):
        if not u:
            raise ValueError("%s has no USAGE.txt: an effect row carries each arm's tokens and tool uses, "
                             "pasted from its agents' task notifications" % name)
    ids = with_rep["scenarios"]
    c = eff["counts"]
    return {"date": date or datetime.date.today().isoformat(), "skill": skill, "skill_sha": skill_sha,
            "commit": commit, "k": str(max(r["k"] for r in with_rep["results"].values())),
            "scenarios": str(eff["scenarios"]), "measuring": str(eff["measuring"]),
            "effect": str(c["effect"]), "no_effect": str(c["no effect"]),
            "worse": str(c["worse with the skill"]), "measures_nothing": str(c["measures nothing"]),
            "nothing_ids": ";".join(r["id"] for r in eff["rows"] if r["class"] == "measures nothing"),
            "with_passes": _frac(_totals(with_rep, ids)), "off_passes": _frac(_totals(off_rep, ids)),
            "with_agents": str(with_usage["agents"]), "with_tokens": str(with_usage["tokens"]),
            "with_tool_uses": str(with_usage["tool_uses"]), "off_agents": str(off_usage["agents"]),
            "off_tokens": str(off_usage["tokens"]), "off_tool_uses": str(off_usage["tool_uses"]),
            "per_scenario": "; ".join("%s %s %s" % (r["id"], _frac(r["with"]), _frac(r["off"]))
                                      for r in eff["rows"]),
            "note": note}


# --- the ledger ---------------------------------------------------------------

def _frac(t):
    return "" if not t else "%d/%d" % t


def impact_row(skill, skill_sha, decision, verdict, baseline_sha="", commit="", k="",
               scenarios="", held_in=(), held_in_before=None, held_in_after=None,
               held_out_before=None, held_out_after=None, decided_by="", pattern="", note="",
               date=None):
    """One ledger row, refused closed on an off-vocab decision or verdict, on a decision other
    than baseline without a baseline, a pattern and a decider, and on an accept that overrules
    the gate without a note. Pure."""
    if decision not in DECISIONS:
        raise ValueError("decision %r not in %s" % (decision, DECISIONS))
    if verdict not in VERDICTS:
        raise ValueError("verdict %r not in %s" % (verdict, VERDICTS))
    if decision != "baseline":
        if not (baseline_sha and pattern.strip() and decided_by.strip()):
            raise ValueError("a %s row names the baseline it was gated against, the pattern "
                             "that motivated the edit and who decided" % decision)
        if decision == "accepted" and verdict != "ACCEPT" and not note.strip():
            raise ValueError("accepting against a %s verdict takes a note saying why" % verdict)
    return {"date": date or datetime.date.today().isoformat(), "skill": skill,
            "skill_sha": skill_sha, "baseline_sha": baseline_sha, "commit": commit,
            "k": str(k), "scenarios": str(scenarios), "held_in": ";".join(held_in),
            "held_in_before": _frac(held_in_before), "held_in_after": _frac(held_in_after),
            "held_out_before": _frac(held_out_before), "held_out_after": _frac(held_out_after),
            "verdict": verdict, "decision": decision, "decided_by": decided_by,
            "pattern": pattern, "note": note}


def append_impact(row, path=None):
    """Append one row, writing the header only when the file is new; prior bytes are never
    rewritten."""
    path = Path(path or IMPACT)
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=IMPACT_HEADER, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow(row)


def append_effect(row, path=None):
    """Append one skill_effect.csv row, the header only when the file is new; as append_impact, prior
    bytes are never rewritten."""
    path = Path(path or EFFECT)
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=EFFECT_HEADER, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow(row)


def read_impact(path=None):
    path = Path(path or IMPACT)
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def measured_shas(rows, skill):
    """The skill texts a recorded run measured as they stood: the skill_sha of a baseline or an
    accepted row, and the baseline_sha of any comparison. A rejected candidate's sha is not
    one; it never became the skill. Pure."""
    out = set()
    for r in rows:
        if r.get("skill") != skill:
            continue
        if r.get("decision") in MEASURING and r.get("skill_sha"):
            out.add(r["skill_sha"])
        if r.get("baseline_sha"):
            out.add(r["baseline_sha"])
    return out


# --- clean-room staging -------------------------------------------------------

STAGE_README = """# Clean-room skill evaluation: {skill}

Use ONLY the files in this directory. Do not open the repository, its docs or any other file:
this run measures the skill below, and the repository discusses these scenarios.

1. Read `SKILL.md` once. It is the skill under test (sha12 {sha}).{refs}
2. For each `<id>.prompt.md`, read the files it names under `files/`, follow the skill, and
   write your reply, and nothing else, to the reply file it names. Repeat number n of the run
   writes `<id>.<n>.md`. Write each repeat fresh and never copy one repeat's reply into another's
   file: the scorer reads identical repeats as one draw, and the run as incomplete.
3. Answer each scenario on its own terms; do not carry a conclusion from one into the next.
4. If a file write is refused, do not route around the refusal with another tool. Return the
   reply text in your final message, naming the file it belongs in; the session saves it.
"""


NO_SKILL = "no-skill"   # STAGED.json's skill_sha for a run staged without the skill's text

NO_SKILL_README = """# Clean-room evaluation without the skill: {skill}

Use ONLY the files in this directory. Do not open the repository, its docs, its skills or any other file:
this run measures how the scenarios go with no skill loaded, as the baseline the skill must beat.

1. There is no skill here. Answer from the scenario and its files alone.
2. For each `<id>.prompt.md`, read the files it names under `files/` and write your reply, and nothing
   else, to the reply file it names. Repeat number n of the run writes `<id>.<n>.md`. Write each repeat
   fresh and never copy one repeat's reply into another's file: the scorer reads identical repeats as
   one draw, and the run as incomplete.
3. Answer each scenario on its own terms; do not carry a conclusion from one into the next.
4. If a file write is refused, do not route around the refusal with another tool. Return the
   reply text in your final message, naming the file it belongs in; the session saves it.
"""


def reference_texts(skill):
    """{file name: text} for the skill's `references/*.md`, the files its SKILL.md opens on demand."""
    d = skill_path(skill).parent / "references"
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(d.glob("*.md"))} if d.is_dir() else {}


def stage(data, skill_text, out_dir, root=None, k=3, refs=None, no_skill=False):
    """Write the clean-room directory: SKILL.md, references/ (the skill's reference files, when it
    has any), files/ (the fixtures, at their repo paths), one <id>.prompt.md per scenario naming its
    reply files <id>.1.md to <id>.<k>.md, README.md and STAGED.json. Returns the STAGED metadata. I/O.
    With no_skill, the same scenarios and fixtures with no SKILL.md, no references/ and a README that
    names no skill: the without-skill arm, scored with --replies and used as the gate's --baseline."""
    root = Path(root or ROOT)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    refs = {} if no_skill else (refs or {})
    sha = NO_SKILL if no_skill else text_sha(skill_text, refs)
    if not no_skill:
        (out / "SKILL.md").write_text(skill_text, encoding="utf-8")
    for name, text in refs.items():
        (out / "references").mkdir(exist_ok=True)
        (out / "references" / name).write_text(text, encoding="utf-8")
    for s in data["scenarios"]:
        for f in s.get("files", []):
            dst = out / "files" / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / f, dst)
        lines = ["# Scenario %s" % s["id"], ""]
        if s.get("files"):
            lines += ["Read first: " + ", ".join("files/" + f for f in s["files"]), ""]
        lines += [s["prompt"].strip(), "",
                  "Reply files: " + ", ".join("%s.%d.md" % (s["id"], n) for n in range(1, k + 1))
                  + " (one per repeat of the run)", ""]
        (out / (s["id"] + ".prompt.md")).write_text("\n".join(lines), encoding="utf-8")
    note = (" It links files under `references/`, staged beside it: open one when a step sends you there."
            if refs else "")
    readme = (NO_SKILL_README.format(skill=data.get("skill", "")) if no_skill
              else STAGE_README.format(skill=data.get("skill", ""), sha=sha, refs=note))
    (out / "README.md").write_text(readme, encoding="utf-8")
    meta = {"skill": data.get("skill", ""), "skill_sha": sha, "arm": NO_SKILL if no_skill else "with-skill", "k": k,
            "staged": datetime.date.today().isoformat(),
            "scenarios": [s["id"] for s in data["scenarios"]]}
    (out / "STAGED.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    return meta


def staged_sha(replies_dir):
    p = Path(replies_dir) / "STAGED.json"
    if not p.is_file():
        return ""
    return json.loads(p.read_text(encoding="utf-8")).get("skill_sha", "")


def staged_arm(replies_dir):
    """STAGED.json's arm for a replies folder: "no-skill", "with-skill", or "" with no STAGED.json. A
    folder staged before the arm was recorded reads its arm from skill_sha."""
    p = Path(replies_dir) / "STAGED.json"
    if not p.is_file():
        return ""
    meta = json.loads(p.read_text(encoding="utf-8"))
    return meta.get("arm") or (NO_SKILL if meta.get("skill_sha") == NO_SKILL else "with-skill")


def _git(*args):
    try:
        r = subprocess.run(["git", "-C", str(ROOT)] + list(args), capture_output=True,
                           text=True, encoding="utf-8", timeout=15)
        return r.stdout if r.returncode == 0 else ""
    except Exception:  # noqa: BLE001 - no git means no commit column, never a crash
        return ""


def text_sha_at(rev, skill, show=None, ls_tree=None):
    """text_sha of a skill at a git revision: its SKILL.md and the `references/*.md` blobs beside it.
    `show(rev, path)` returns a file's text or None, `ls_tree(rev, dir)` the tree's `ls-tree` lines; both
    default to this repository. I/O."""
    show = show or (lambda r, p: _git("show", "%s:%s" % (r, p)) or None)
    ls_tree = ls_tree or (lambda r, d: _git("ls-tree", r, d + "/"))
    base = "skills/%s" % skill
    refs = {}
    for line in (ls_tree(rev, base + "/references") or "").splitlines():
        meta, _, path = line.partition("\t")
        name = path.rsplit("/", 1)[-1]
        if meta.split()[1:2] == ["blob"] and name.endswith(".md"):
            refs[name] = show(rev, path) or ""
    return text_sha(show(rev, base + "/SKILL.md") or "", refs)


def print_prompts(data):
    for s in data["scenarios"]:
        print("### %s  (from %s)" % (s["id"], s.get("source", "?")))
        if s.get("files"):
            print("Read first: " + ", ".join(s["files"]))
        print(s["prompt"].strip())
        print("Reply file: %s.md" % s["id"])
        print()


def _print_report(rep):
    print("SKILL EVALS %s: %d passed, %d failed (%d unstable, %d identical), %d missing"
          % (rep["skill"], rep["passed"], rep["failed"], len(rep["unstable"]), len(rep["identical"]),
             len(rep["missing"])))
    for sid, r in rep["results"].items():
        if r["identical"]:
            print("  [IDENTICAL %d/%d, %d distinct] %s -- repeats hold the same text, so they are one draw, "
                  "not independent runs%s" % (r["passes"], r["k"], r["distinct"], sid,
                                              "; " + "; ".join(r["failures"]) if r["failures"] else ""))
            continue
        if r["ok"]:
            tag = "ok %d/%d" % (r["passes"], r["k"]) if r["k"] > 1 else "ok"
        elif r["passes"]:
            tag = "UNSTABLE %d/%d" % (r["passes"], r["k"])
        else:
            tag = "FAIL %d/%d" % (r["passes"], r["k"]) if r["k"] > 1 else "FAIL"
        print("  [%s] %s%s" % (tag, sid, "" if r["ok"] else " -- " + "; ".join(r["failures"])))
    for sid in rep["missing"]:
        print("  [MISSING] %s" % sid)


def _print_gate(g):
    print("GATE %s: held-in %s to %s, held-out %s to %s"
          % (g["verdict"], _frac(g["held_in_before"]) or "-", _frac(g["held_in_after"]) or "-",
             _frac(g["held_out_before"]), _frac(g["held_out_after"])))
    for r in g["rows"]:
        print("  [%s] %s %s to %s" % (r["role"], r["id"], _frac(r["before"]), _frac(r["after"])))
    for r in g["reasons"]:
        print("  REASON: " + r)
    for n in g["notes"]:
        print("  NOTE: " + n)


def _usage_line(label, u):
    if not u:
        return "USAGE %s: usage not recorded (no %s)" % (label, USAGE_FILE)
    return "USAGE %s: %d agent%s, %d tokens, %d tool uses" % (
        label, u["agents"], "" if u["agents"] == 1 else "s", u["tokens"], u["tool_uses"])


def _print_effect(e, with_usage, off_usage):
    c = e["counts"]
    print("EFFECT %s: %d of %d scenarios measure the skill (%d effect, %d no effect, %d worse with the "
          "skill), %d measure%s nothing, %d incomplete"
          % (e["skill"], e["measuring"], e["scenarios"], c["effect"], c["no effect"],
             c["worse with the skill"], c["measures nothing"], "s" if c["measures nothing"] == 1 else "",
             c["incomplete"]))
    for r in e["rows"]:
        print("  [%s] %s  with %s  without %s" % (r["class"], r["id"], _frac(r["with"]) or "-",
                                                 _frac(r["off"]) or "-"))
    for n in e["notes"]:
        print("  NOTE: " + n)
    print(_usage_line("with the skill", with_usage))
    print(_usage_line("without it", off_usage))


def off_step(a, rep, ledger=None):
    """--off: the arm staged without the skill, scored beside the skill's replies; with --record, one
    row to the effect ledger and none to the impact ledger. Exit 0, 1 on an incomplete arm, 2 on a
    refusal. I/O."""
    off_arm, with_arm = staged_arm(a.off), staged_arm(a.replies)
    refusals = []
    if off_arm and off_arm != NO_SKILL:
        refusals.append("%s was staged with the skill; the arm without it is staged with --no-skill" % a.off)
    if a.record and not off_arm:
        refusals.append("%s has no STAGED.json; an effect row needs the arm staged with --no-skill" % a.off)
    if with_arm == NO_SKILL:
        refusals.append("%s was staged with --no-skill; --replies takes the skill's arm" % a.replies)
    if refusals:
        for r in refusals:
            print("REFUSED: " + r)
        return 2
    off_rep = run(evals_path(a.skill), a.off)
    eff = effect(rep, off_rep)
    try:
        with_usage, off_usage = read_usage(a.replies), read_usage(a.off)
    except ValueError as e:
        print("REFUSED: %s" % e)
        return 2
    _print_effect(eff, with_usage, off_usage)
    if a.record:
        current = current_text_sha(a.skill)
        staged = staged_sha(a.replies)
        if staged and staged != current:
            print("REFUSED: the replies were staged from skill %s and the skill (SKILL.md with its "
                  "references/) is now %s" % (staged, current))
            return 2
        try:
            row = effect_row(a.skill, current, eff, rep, off_rep, with_usage,
                             off_usage, commit=_git("rev-parse", "--short=12", "HEAD").strip(), note=a.note)
        except ValueError as e:
            print("REFUSED: %s" % e)
            return 2
        append_effect(row, ledger)
        print("recorded: %s %s, %s of %s scenarios measure the skill" % (
            row["skill"], row["skill_sha"], row["measuring"], row["scenarios"]))
    return 1 if eff["counts"]["incomplete"] else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--skill", required=True)
    ap.add_argument("--replies", help="folder of <id>.md or <id>.<n>.md replies from the Tier 2 run")
    ap.add_argument("--baseline", help="folder of replies from the HEAD skill, for the gate")
    ap.add_argument("--held-in", default="", help="comma-separated scenario ids the edit claims to fix")
    ap.add_argument("--print-prompts", action="store_true")
    ap.add_argument("--stage", metavar="DIR", help="write the clean-room run directory and exit")
    ap.add_argument("--k", type=int, default=3, help="repeats per scenario, at staging (default 3)")
    ap.add_argument("--no-skill", action="store_true",
                    help="with --stage: stage the scenarios without the skill's text (the without-skill arm)")
    ap.add_argument("--off", metavar="DIR",
                    help="folder of replies from the arm staged with --no-skill: each scenario's rate with the "
                         "skill and without it, beside --replies; with --record, a row to inputs/skill_effect.csv")
    ap.add_argument("--record", action="store_true",
                    help="append the run to inputs/skill_impact.csv (with --off, to inputs/skill_effect.csv)")
    ap.add_argument("--decision", choices=DECISIONS)
    ap.add_argument("--by", default="", help="who decided (required for a decision other than baseline)")
    ap.add_argument("--pattern", default="", help="what motivated the edit: a lesson class, kickout id or correction")
    ap.add_argument("--note", default="")
    ap.add_argument("--ledger", help=argparse.SUPPRESS)
    ap.add_argument("--effect-ledger", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    data = load(evals_path(a.skill))
    if a.print_prompts:
        print_prompts(data)
        return 0
    if a.stage:
        meta = stage(data, skill_path(a.skill).read_text(encoding="utf-8"), a.stage, k=a.k,
                     refs=reference_texts(a.skill), no_skill=a.no_skill)
        print("staged %s (%s, skill %s, %d scenarios, k=%d) at %s"
              % (a.skill, meta["arm"], meta["skill_sha"], len(meta["scenarios"]), a.k, a.stage))
        return 0
    if a.no_skill:
        ap.error("--no-skill goes with --stage; score its replies with --replies, or pass them as --baseline")
    if not a.replies:
        ap.error("--replies DIR, --stage DIR or --print-prompts")
    held_in = [h for h in a.held_in.split(",") if h.strip()]
    if a.off and (a.baseline or a.decision or held_in):
        ap.error("--off measures the skill against no skill; the gate is its own run "
                 "(--baseline, --held-in, --decision)")
    rep = run(evals_path(a.skill), a.replies)
    _print_report(rep)
    if a.off:
        return off_step(a, rep, a.effect_ledger)
    g = base = None
    if a.baseline:
        base = run(evals_path(a.skill), a.baseline)
        g = gate(base, rep, held_in)
        _print_gate(g)
    elif held_in:
        ap.error("--held-in needs --baseline (the HEAD skill's replies)")
    if a.record:
        if not a.decision:
            ap.error("--record needs --decision")
        copied = [(label, r["identical"]) for label, r in (("--replies", rep), ("--baseline", base))
                  if r and r["identical"]]
        if copied:
            print("REFUSED: identical repeats in %s; a recorded run's repeats are independent replies, so "
                  "re-run them fresh"
                  % "; ".join("%s (%s)" % (label, ", ".join(ids)) for label, ids in copied))
            return 2
        current = current_text_sha(a.skill)
        staged = staged_sha(a.replies)
        if staged and staged != current:
            print("REFUSED: the replies were staged from skill %s and the skill (SKILL.md with its "
                  "references/) is now %s" % (staged, current))
            return 2
        if a.decision != "baseline" and not g:
            ap.error("a %s row needs --baseline" % a.decision)
        base_sha = ""
        if g:
            base_sha = staged_sha(a.baseline) or text_sha_at("HEAD", a.skill)
        ids = rep["scenarios"]
        k = max((r["k"] for r in rep["results"].values()), default=0)
        try:
            row = impact_row(
                skill=a.skill, skill_sha=current, baseline_sha=base_sha,
                commit=_git("rev-parse", "--short=12", "HEAD").strip(), k=k, scenarios=len(ids),
                held_in=held_in,
                held_in_before=g["held_in_before"] if g and held_in else None,
                held_in_after=g["held_in_after"] if g and held_in else None,
                held_out_before=g["held_out_before"] if g else None,
                held_out_after=g["held_out_after"] if g else _totals(rep, ids),
                verdict=g["verdict"] if g else "BASELINE", decision=a.decision,
                decided_by=a.by, pattern=a.pattern, note=a.note)
        except ValueError as e:
            print("REFUSED: %s" % e)
            return 2
        append_impact(row, a.ledger)
        print("recorded: %s %s %s (%s)" % (row["skill"], row["skill_sha"], row["decision"],
                                           row["verdict"]))
    if g:
        return 0 if g["verdict"] in ("ACCEPT", "HOLDS") else 1
    return 0 if (rep["failed"] == 0 and not rep["missing"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
