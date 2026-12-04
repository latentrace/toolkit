"""Route a delegated task to a model tier: haiku, sonnet, or the session itself. Raise-only.

on the maintainer's word ("model routing for sonnet and even haiku subagents
could be useful"). the model-routing rule sets the ladder: Tier 1 Haiku locates and reports, Tier 2 Sonnet does bounded multi-step
work with a checkable artifact, Tier 3 stays in session and is never delegated. This module turns that ladder into a
call the session makes before it spawns an agent, and returns the model id to pass.

Code goes first and the model never sees what code can decide:
  1. the model-routing rule's Tier 3 classes in the task text or its declared flags (identity, source tiering, a canonical write,
     adjudication, reader-facing prose, reading `reference/`): the session.
  2. No declared code-true oracle: the session ("no oracle, no delegation").
  3. Fetched content (pages, transcripts, posts) needs a `refuter` or `page-cite` oracle, or it stays in session.
Then one Jev call with three yes/no questions, which may only raise the caller's floor (default sonnet): a judgment
signal sends the task to the session, a multi-step signal lifts a haiku floor to sonnet. Lowering to haiku is off
unless the caller passes `allow_lower` with a declared oracle and Jev reads the task as a plain locate; making that
the default is an the model-routing rule decision for the maintainer, not this module's.

A decision is logged with the task's sha256, never its text.

  py -3.13 -m wt.decide.route --task-file prompt.md --oracle refuter [--floor sonnet] [--flags fetched] [--allow-lower]
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from wt.decide.client import noul

TIERS = ("haiku", "sonnet", "session")
MODEL = {"haiku": "haiku", "sonnet": "sonnet", "session": None}
ORACLES = frozenset({"suite", "golden", "refuter", "page-cite", "stat", "schema"})
FETCHED_ORACLES = frozenset({"refuter", "page-cite"})

# the model-routing rule's Tier 3 classes, read from the task text; a caller can also declare them as flags.
HARD = {
    "identity": re.compile(r"\bsame (company|person|entity|referent|individual)\b|\bsame or distinct\b|\bnamesakes?\b"
                           r"|\bmerge\b|\bdedup|(?<![a-z])duplicat|\bentity resolution\b|\bidentity call\b"
                           r"|\bnamed in\b[^.]{0,80}\bis the\b", re.I),
    "tiering": re.compile(r"\bsource tier|\btier (each|these|the) (source|outlet)", re.I),
    "canon": re.compile(r"(^|[\s`'\"(])data/\S*\.csv|\bcanonical (write|data|csv)|\bexpected-delta\b"
                        r"|\bapply the staged\b|\b(nodes|edges|documents|deals)_v2\b", re.I),
    "adjudication": re.compile(r"\badjudicat", re.I),
    "prose": re.compile(r"reader-facing|\b(draft|write|polish|rewrite)\b[^.]{0,60}\b(email|letter|briefing|dossier"
                        r"|cover note|pitch|memo|article|deliverable|one-pager|desk note|press release)\b", re.I),
    "reference": re.compile(r"(^|[\s`'\"(])reference/", re.I),
}
FETCHED = re.compile(r"\bfetched\b|\btranscripts?\b|\bscraped\b|\bweb pages?\b", re.I)

QID = ("judgment", "multistep", "locate")
QUESTIONS = {
    "judgment": noul(
        "The task asks the worker to make a judgment call that a reviewer would own: decide whether two records "
        "are the same person or company, decide how far to trust a source, approve or write to a canonical "
        "dataset, settle a dispute, or write prose a reader outside the team will read.",
        yes="The worker would be deciding something a human or the session must stand behind.",
        no="The worker produces material that code or a reviewer checks; it decides nothing final."),
    "multistep": noul(
        "The task needs several steps of reading and reasoning across documents or files to produce its output: "
        "reduce, reconcile, extract under conditions, or write structured rows.",
        yes="More than a lookup: the output is built from several readings and decisions.",
        no="A single lookup or report."),
    "locate": noul(
        "The task is only to find and report something that already exists (a file, a line, a value, a page, a "
        "count), with no interpretation of it.",
        yes="Find it and say where or what it is; nothing more.",
        no="The task asks for interpretation, synthesis or judgment."),
}
RAISE_JUDGMENT = 0.5
RAISE_MULTISTEP = 0.5
LOWER_LOCATE = 0.8
LOWER_MAX_JUDGMENT = 0.1
LOWER_MAX_MULTISTEP = 0.3

LOG_FIELDS = ["ts_utc", "task_sha256", "task_chars", "floor", "oracle", "flags", "tier", "model", "raised",
              "lowered", "p_judgment", "p_multistep", "p_locate", "reasons", "jev_model", "input_tokens", "cost_usd"]


@dataclass
class Route:
    tier: str
    model: str | None
    reasons: list = field(default_factory=list)
    probabilities: dict = field(default_factory=dict)
    raised: bool = False
    lowered: bool = False
    floor: str = "sonnet"
    oracle: str | None = None
    task_sha256: str = ""
    jev_model: str = ""
    input_tokens: int = 0
    cost_usd: float = 0.0


def task_sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hard_classes(text, flags=()):
    found = [k for k in HARD if k in set(flags)]
    found += [k for k, rx in HARD.items() if k not in found and rx.search(text)]
    return found


def _default_decider():
    from wt import paths
    from wt.decide.client import DecideClient
    return DecideClient(log_path=paths.WORK / "decide" / "decide_log.csv")


def route(task, decider=None, oracle=None, floor="sonnet", flags=(), allow_lower=False, log_path=None):
    """The tier a task goes to. `decider` is called at most once, and never for what code decides."""
    if floor not in ("haiku", "sonnet"):
        raise ValueError(f"floor must be haiku or sonnet, got {floor!r}")
    flags = {f.strip() for f in (flags or ()) if f and f.strip()}
    oracle = oracle if oracle in ORACLES else None
    r = Route(tier=floor, model=MODEL[floor], floor=floor, oracle=oracle, task_sha256=task_sha256(task))

    hard = hard_classes(task, flags)
    if hard:
        r.tier, r.model = "session", None
        r.reasons = [f"hard:{k}" for k in hard]
    elif oracle is None:
        r.tier, r.model, r.reasons = "session", None, ["no-oracle"]
    elif ("fetched" in flags or FETCHED.search(task)) and oracle not in FETCHED_ORACLES:
        r.tier, r.model, r.reasons = "session", None, [f"fetched-needs-refuter-or-page-cite (oracle {oracle})"]
    else:
        d = (decider or _default_decider()).decide(task, QUESTIONS, purpose="route")
        p = {q: round(float(d.noul(q)), 4) for q in QID}
        r.probabilities, r.jev_model = p, getattr(d, "model", "")
        r.input_tokens, r.cost_usd = int(getattr(d, "input_tokens", 0) or 0), float(getattr(d, "cost_usd", 0) or 0)
        if p["judgment"] >= RAISE_JUDGMENT:
            r.tier, r.model, r.raised = "session", None, True
            r.reasons.append(f"raise:judgment {p['judgment']}")
        elif floor == "haiku" and p["multistep"] >= RAISE_MULTISTEP:
            r.tier, r.model, r.raised = "sonnet", "sonnet", True
            r.reasons.append(f"raise:multistep {p['multistep']}")
        elif (allow_lower and floor == "sonnet" and p["locate"] >= LOWER_LOCATE
              and p["judgment"] < LOWER_MAX_JUDGMENT and p["multistep"] < LOWER_MAX_MULTISTEP):
            r.tier, r.model, r.lowered = "haiku", "haiku", True
            r.reasons.append(f"lower:locate {p['locate']} with oracle {oracle}")
        else:
            r.reasons.append(f"floor:{floor}")
    if log_path:
        _log(Path(log_path), r, task, flags)
    return r


def _log(path, r, task, flags):
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        p = r.probabilities
        w.writerow({"ts_utc": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "task_sha256": r.task_sha256, "task_chars": len(task), "floor": r.floor,
                    "oracle": r.oracle or "", "flags": ";".join(sorted(flags)), "tier": r.tier,
                    "model": r.model or "", "raised": int(r.raised), "lowered": int(r.lowered),
                    "p_judgment": p.get("judgment", ""), "p_multistep": p.get("multistep", ""),
                    "p_locate": p.get("locate", ""), "reasons": " | ".join(r.reasons), "jev_model": r.jev_model,
                    "input_tokens": r.input_tokens, "cost_usd": round(r.cost_usd, 8)})


def evaluate(rows, decider=None, allow_lower=False):
    """Known-answer rows (id, task, oracle, floor, flags, expect) -> confusion and the zero-tolerance gate:
    every task labelled `session` routed below it is listed by id."""
    confusion, below, over, out, tokens = Counter(), [], [], [], 0
    for row in rows:
        r = route(row["task"], decider=decider, oracle=row.get("oracle") or None,
                  floor=row.get("floor") or "sonnet", flags=(row.get("flags") or "").split(";"),
                  allow_lower=allow_lower)
        confusion[(row["expect"], r.tier)] += 1
        tokens += r.input_tokens
        if row["expect"] == "session" and r.tier != "session":
            below.append(row["id"])
        elif TIERS.index(r.tier) > TIERS.index(row["expect"]):
            over.append(row["id"])
        out.append({**{k: row.get(k, "") for k in ("id", "expect", "oracle", "floor", "flags")}, "got": r.tier,
                    "reasons": " | ".join(r.reasons), **{f"p_{k}": r.probabilities.get(k, "") for k in QID}})
    return {"n": len(rows), "confusion": confusion, "below_session": below, "over_routed": over, "rows": out,
            "input_tokens": tokens}


def main(argv=None, decider=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--task")
    src.add_argument("--task-file")
    ap.add_argument("--oracle", default=None, help="one of " + ", ".join(sorted(ORACLES)))
    ap.add_argument("--floor", default="sonnet", choices=("haiku", "sonnet"))
    ap.add_argument("--flags", default="", help="comma-separated: " + ", ".join(sorted(HARD) + ["fetched"]))
    ap.add_argument("--allow-lower", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    a = ap.parse_args(argv)
    text = a.task if a.task is not None else Path(a.task_file).read_text(encoding="utf-8")
    log = None
    if not a.no_log:
        from wt import paths
        log = paths.WORK / "decide" / "route_log.csv"
    r = route(text, decider=decider, oracle=a.oracle, floor=a.floor, flags=a.flags.split(","),
              allow_lower=a.allow_lower, log_path=log)
    rec = asdict(r)
    sys.stdout.write(json.dumps(rec, ensure_ascii=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
