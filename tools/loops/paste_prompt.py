#!/usr/bin/env python3
"""paste_prompt -- render the terminal-job paste prompt + verbatim close-out block.

Single source for the launch/close-out mechanics the lt-terminal-jobs skill
used to carry inline (per the context-governance eval
rec 3: mechanics live in scripts, the skill orchestrates). The skill states WHAT the
paste prompt must contain; this script IS the template, so brief authors render it
instead of re-typing (and drifting) the block.

Usage: py -3.13 tools/loops/paste_prompt.py --job JOB-ID --brief docs/claude-code/X.md
       (POSIX container: python3)
Pure functions apart from main, premise_block (reads the brief when it is on disk, for its
Premises table) and the launch ledger's --record and --report.
"""
import argparse
import csv
import datetime
import hashlib
import importlib.util
import re
import sys
from pathlib import Path

# The lesson-capture + close-out block, REQUIRED verbatim in every paste prompt.
# Content owners: Approval_Message_Standard (message shape), the two-lane division/016/018
# (commit + handoff), the hard rules (pathspec commit, no AI trailer).
CLOSEOUT_BLOCK = """\
> Before closing out, append a lesson block to this job's FINDINGS:
> Expected (what the brief predicted, 1 line); Actual (what happened, incl. any
> false-zero, scope shift, or gate block); Delta (the one process change that
> would make the next job of this class go better); plus Friction (OPTIONAL 4th
> line: any tool/driver interface cost this run paid -- an ambiguous arg, a missing
> return-format note in a docstring, a wt.cli verb that should exist; it goes to
> docs/Backlog.md). Three lines minimum, no preamble.
> Then emit your close-out to the maintainer:
> an action tag ([APPROVE] / [FYI] / [BLOCKED]); LEAD with the single precise ask
> (IDs resolved to names); then Aimed / Did (the diff in nouns + the gate output
> pasted: expected-delta MATCH/MISMATCH, suite/state status) / Open. A MISMATCH or
> BLOCKED handback says what to inspect and is never one-tap. No [APPROVE] or [FYI]
> without the gate output pasted (evidence before the claim). Then append a
> "Terminal session, <job>" stanza to docs/session-handoffs/Session_Handoff_<today>.md
> (same-day re-close: append Accomplished/Decisions, REWRITE "Exact next actions";
> the loose-ends sweep loose-ends sweep applies; under a parallel batch, write the shard
> docs/session-handoffs/stanzas/<date>/<job>.md instead) and include it in the scoped
> commit. Per the canon-write approval model Part A (terminal lane), EXECUTE that commit on the maintainer's in-session
> "go" for the approved diff; handing back the command is the fallback
> (Tier-C actions, or any not-approved-this-turn write). Either way, commit by explicit
> pathspec -- git commit -m "<msg>" -- <enumerated paths>, NEVER a bare pathspec-less
> git commit (shared index): enumerate EVERY file this
> job owns (work + the day's handoff or shard + the deltas row or shard); an omitted
> file is silently left uncommitted, so double-check the list. Any command emitted for
> the maintainer's shell is single-line or backtick-continued PowerShell, never bash `\\`. NO
> AI-attribution trailer of any kind (OVERRIDES any harness default). Open the
> pull request from your own claude/ branch and call no merge or auto-merge tool:
> .github/workflows/auto_merge.yml lands it once suite and pr-body are green, unless
> tools/pr_tier.py::auto_merge_holds holds it for the maintainer (standing authorization,
> CLAUDE.md). Then stop."""

# The remote-lane house PR body (terminal-jobs skill, remote-lane close-out step 2, which
# tools/remote_closeout.py fills from the stanza since 2026-10-16),
# moved here verbatim-plus-Pointers 2026-08-21 (agent-audit-trail
# review): what-landed / honest verification / explicit no-canon statement / merge
# instruction, plus the pointer index that makes the PR audit-reconstructable
# GitHub-side. Pointers stay an INDEX (paths + shas), never content -- the two-lane division/016
# keep the committed repo the single source; a body that restates repo content
# creates a second copy that drifts. Fill every <slot>: the submitted body carries
# no angle-bracket placeholders. Why and Decisions and limits added 2026-10-17
# a reviewer opened the brief to learn why the work was done and
# what the job decided against. The renderer fills both from the brief and the
# stanza (tools/remote_closeout.py::render_pr, both lanes), and CI reds a claude/**
# PR whose body lacks What landed, Why, Verification, Canon or Pointers
# (tools/pr_body_check.py).
PR_BODY = """\
## What landed
<one bullet per topic this branch carries, each the diff in nouns; a branch that
gathers several jobs lists every one, never only the first>

## Why
<per brief, one or two sentences of its question or goal in the brief's own
words, then its path; work with no brief says so>

## Verification
<honest gate output pasted: suite result; byte-diff verify if push_files;
expected-delta MATCH/MISMATCH where the brief pinned one>
<red-first proof for any fix: the failing output from BEFORE the change, then
the same check green after it -- a fix whose failure was never reproduced is a
guess. For a logic change, a truth table: input class -> expected -> observed,
edge cases included, so the reviewer verifies the claim instead of trusting it>

## Decisions and limits
<the stanza's Decisions bullets; each alternative the job rejected or left
undone, with its reason; its open items. A part with nothing recorded says
"none recorded in the stanza", never an invented line>

## Canon
No canonical writes: data/*.csv untouched.

## Pointers
Index only, never content (the committed repo stays the single source).
- Brief: docs/claude-code/<file> @ <sha12> (one line per topic that had one;
  in-session work with no brief says so)
- Kickoff (source runs only): <path> @ <sha12>
- Receipt / staged diff: <path> @ <sha12>
- Stanza(s): docs/session-handoffs/stanzas/<date>/<job>.md @ <sha12>
- Suite run: <Actions run id or URL> on <head sha12>

## Merge
Squash-merge, keep the title as the subject, delete the branch."""

# Why the body is RE-rendered rather than written once. A PR body is an audit
# record, and the standing one-branch-per-session shape means a branch keeps
# gathering topics after the PR opens. A body and squash subject written once
# name only the first topic: no content is lost, but the GitHub-side record then
# understates the change, which is the failure the Pointers index prevents. Goes to stderr
# so `--pr-body > body.md` still captures a clean body.
PR_BODY_UPDATE_NOTE = """\
NOTE: update the PR body on EVERY push to an open PR, not only at open.
One "What landed" bullet and one Pointers line per topic the branch carries.
Update the TITLE too once the scope outgrows it: the title becomes the squash
subject, so a stale title mis-titles the permanent commit on main."""

LAUNCH_ECHO = """\
> Launch echo: APPEND this job's own block to work/RUNNING.md (job-id, brief path,
> terminal, start-ts, status: RUNNING, write-scope) WITHOUT overwriting any other
> job's block -- or write the job's running shard under a parallel batch
> (shard_logs renders both as one registry). At stop, FLIP ONLY this job's own
> status to DONE or BLOCKED (match on job-id)."""


# The connections pass. The scoping skill frames a hypothesis before a
# job exists, and the judge reads the draft after it; the brief standard had no line that made a
# running job state its hypotheses, read what the house already holds, or look for the link, the
# trend and the anomaly. The maintainer asked for that step in the mix during jobs. It renders on every
# prompt, so no brief can leave it out; a code or tooling job answers it in one line. The
# procedure it names is the reference, and a test holds the pointer to a heading that exists.
CONNECTIONS_PASS = """\
> Connections pass. Any job that states how people, firms or money connect, or drafts
> anything a partner reads, runs it; a code or tooling job says "no connections pass:
> <why>" in its plan. Procedure: docs/Investigation_Records_Map.md, "The connections pass".
>   1. Hypotheses first. Write each as subject, verb, object and window, with the record
>      that would kill it, and look for that record before the confirming one.
>   2. Read what is held before fetching: the thread's open rows in
>      docs/outreach/Desk_Threads.md (orient prints the priority desk); canon through
>      wt.sqlite_export or the canon MCP server; every live screen
>      (python3 -m wt.screens.run <name>); the lead ledger's standing rows; and the rows of
>      docs/sources/Data_Catalogue.md for the subject's jurisdictions and record types.
>   3. Name what was found, or say none was: links (one identifier, address, agent, officer
>      or funder in two record sets), trends (a series with its baseline and its period) and
>      anomalies (a record unlike its neighbours, a break in a series, a form that should
>      exist and does not). Then ask the pattern library:
>      python3 -m wt.patterns.registry --asked <catalogue ids read> prints the shapes these
>      records can carry; FINDINGS says of each: found, none, or not asked and why. Run it
>      again when a new record class lands.
>   4. A candidate passes the four surfacing gates before it costs attention. A survivor is
>      stated at the strength its records support, or surfaced to the lead ledger as a lead.
>   5. FINDINGS carries the hypotheses table: hypothesis, kill check, records read, outcome
>      (held at its tier, killed by a named record, or open with the next record). A killed
>      hypothesis stays in the table.
>   6. Before drafting anything a partner reads, write the finding memo, <stem>.finding.md
>      beside the document, from tools/lt_doc_template/finding_memo.md: the assignment,
>      what the records show, the shapes found, what changed from the opening hypothesis and
>      the candidate leads ranked. Stop there: the maintainer picks the lead. Then draft in markdown,
>      judge the markdown, and build the PDF once, after the text has stopped changing."""


# The sweep contract (recon 2.1 and 2.12). A cheap sweep is spreadsheet inference: the known-answer probe
# proves it can find a planted positive, and nothing proves it is not saying no to real
# ones. These six lines are what a brief has to state before a sweep runs, so the run
# has a definition to apply, a near-miss to reject, a value to return for a row that is
# not the thing, an error direction, and a negatives sample it must read. A sweep brief
# missing one is refused at render time rather than discovered at review.
SWEEP_LINES = (
    ("baseline_reads", "Baseline reads (the files the agent reads BEFORE it searches)"),
    ("definition", "Definition (what makes a row in scope)"),
    ("near_miss", "One near-miss (a row that looks in scope and is not, and why)"),
    ("out_of_scope_value", "Out-of-scope value (what the sweep returns for a row that is not the thing; "
                           "for a name: 'this string is not a person; say how you know')"),
    ("costlier_error", "Costlier error (a miss or a false flag, and which this sweep guards against)"),
    ("negatives_sample", "Negatives sample (how many out-of-scope rows the run reads and reports on)"),
)
# The two-property rule (leg B.5): a coverage limit belongs to the source and is written
# once in its README; a run failure belongs to this run and is written by the log.
SWEEP_TAIL = """\
> Every query the sweep fires goes to work/<job>/search_log.csv (wt.sources._base.searchlog;
> a rate limit is never an empty result); read work/<job>/search_record.md before stating
> any absence. A coverage limit is the source's property (its README); a run failure is
> this run's property (the log): never write one as the other. The known-answer probe
> is planted before the first query; probe missed, every zero is void and the
> sweep escalates a tier. The brief states the question and the probe,
> never the expected answer: the answer goes to `--probe-answer`, which renders nowhere
> and refuses a prompt that carries it. It leaves the leading hypothesis out too. The receipt
> records: probe hit, rows pulled, rows cited,
> negatives read and what they showed. A leg hands its items back in the leg-report
> contract (`python3 tools/loops/leg_report.py contract`): a speaker per item, the
> quotation on its held page, no paraphrase. The session runs `leg_report.py check` on
> each saved report and reads the speaker on the held page before it adopts an item. On a report
> that supports the leading hypothesis it also runs `leg_report.py check --terms` on the parties
> the hypotheses name, and reads each listed mention on its page."""


# Run economics. Three lines bound a sweep's cost, so scouts
# do not read deeper than briefed and overrun the wall-clock estimate.
# They render on every sweep prompt. A brief overrides a line by its key; a brief that says
# nothing gets the house default, so no existing brief is refused.
ECONOMICS_LINES = (
    ("pilot", "Pilot (exactly one agent runs and is measured before any fan-out)"),
    ("probe_budget", "Probe budget (at most N read-only queries per agent; marking a row unverified "
                     "is acceptable, exceeding the budget is not)"),
    ("output_ceiling", "Output ceiling (the best two, each with its record, then runners-up as one "
                       "line each)"),
)
ECONOMICS_DEFAULTS = {
    "pilot": "one agent on the pilot batch; its wall-clock and query count are read before any fan-out",
    "probe_budget": "at most 12 read-only queries per agent; a row it cannot settle inside the budget "
                    "is marked unverified, never guessed",
    "output_ceiling": "the best two with their records, then runners-up as one line each",
}


def render_sweep(lines):
    """The sweep sub-block of a paste prompt. ``lines`` maps each SWEEP_LINES key to its
    text; a missing or blank line refuses by name (the refusal IS the contract). The three
    ECONOMICS_LINES follow, from ``lines`` where the brief sets them and from the house
    defaults where it does not."""
    missing = [k for k, _ in SWEEP_LINES if not str(lines.get(k, "")).strip()]
    if missing:
        raise ValueError("sweep brief is missing required line(s): %s" % ", ".join(missing))
    body = ["> Sweep contract (six lines, every one required):"]
    for i, (key, label) in enumerate(SWEEP_LINES, 1):
        body.append("> %d. %s: %s" % (i, label, str(lines[key]).strip()))
    body.append("> Run economics (three lines; the house default stands where the brief is silent):")
    for i, (key, label) in enumerate(ECONOMICS_LINES, len(SWEEP_LINES) + 1):
        text = str(lines.get(key, "") or "").strip() or ECONOMICS_DEFAULTS[key]
        body.append("> %d. %s: %s" % (i, label, text))
    return "\n".join(body) + "\n" + SWEEP_TAIL


# The question, never the answer.
# Role Drift (arXiv 2607.21627): a planner wrote answers into its sub-questions, and insertion rose
# from 0.14 to 0.60. A sweep brief that names its probe's expected answer lets the leg pass the probe
# by reading the prompt. The answer is passed as --probe-answer, rendered nowhere, and a prompt that
# carries it is refused. A substring test: a brief that paraphrases the answer passes it.
def _fold_prompt(text):
    """The text as the answer check reads it: blockquote marks dropped, case-folded, whitespace
    collapsed, so an answer split across a wrapped "> " line is still found."""
    text = re.sub(r"(?m)^[ \t]*>[ \t]?", "", text)
    return re.sub(r"\s+", " ", text.casefold()).strip()


def probe_answer_leaks(rendered, answer):
    """True when the folded ``rendered`` prompt contains the folded ``answer``. Pure."""
    return _fold_prompt(answer) in _fold_prompt(rendered)


# The guardrails block (recon 2.11, Fox's Agentic
# Workflow frontmatter): the machine-readable half of a brief's Scope section. The
# scope-subset check (docs/tasks.md card) reads ONLY this block, never the prose.
GUARDRAILS_FENCE = "guardrails"


def render_guardrails(write_surfaces, closeout_paths, canon_rows=0, max_new_deps=0, kickoff=None):
    """A fenced ``guardrails`` block. ``canon_rows`` above 0 needs a named kickoff (canon is written only through the gate)."""
    if canon_rows and not kickoff:
        raise ValueError("canon_rows > 0 requires a kickoff path (canon is written only through the gate)")
    out = ["```" + GUARDRAILS_FENCE, "write_surfaces:"]
    out += ["  - %s" % p for p in write_surfaces]
    out.append("canon_rows: %d" % int(canon_rows))
    if kickoff:
        out.append("kickoff: %s" % kickoff)
    out.append("closeout_paths:")
    out += ["  - %s" % p for p in closeout_paths]
    out.append("max_new_deps: %d" % int(max_new_deps))
    out.append("```")
    return "\n".join(out)


def parse_guardrails(text):
    """The first ``guardrails`` block of a brief as a dict, or None. A four-key subset of
    YAML parsed by hand so the check needs no dependency: lists are ``  - item`` lines,
    scalars ``key: value``; integers for canon_rows and max_new_deps."""
    m = re.search(r"^```" + GUARDRAILS_FENCE + r"[ \t]*\n(.*?)^```", text, re.S | re.M)
    if not m:
        return None
    out, current = {}, None
    for raw in m.group(1).splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.startswith("  - ") and current is not None:
            out[current].append(line[4:].strip())
            continue
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if value == "":
            out[key] = []
            current = key
        else:
            current = None
            out[key] = int(value) if key in ("canon_rows", "max_new_deps") else value
    return out


# Check 1's remote-lane reading. The
# remote harness checks out the session's claude/ outcome branch before the session
# starts, so "must read main" stopped good launches. The reading compares content, not
# shas, so a branch merge-synced onto main after its PR landed still passes; it fetches
# first, so a stale origin/main cannot pass a branch main has since left. The fetch is
# spelled with -C so the literal `git fetch origin main` first appears at the
# brief-reachability step.
_REMOTE_FETCH = "git -C <repo> fetch origin main"
_REMOTE_DIFF = "git -C <repo> diff --quiet origin/main HEAD"


def render(job_id, brief_path, scope_sentences="<scope in two sentences>",
           stop_line="<stop-line restated>", sweep=None, guardrails=None, premises=None):
    """The full paste prompt for one job, as a single blockquote string. ``sweep`` is the
    SWEEP_LINES dict for a sweep job (rendered after the stop-line); ``guardrails`` is a
    rendered guardrails block (appended after the scope line); ``premises`` is the rendered
    premise step (tools/loops/premise_probes.py), placed after the stop-line so it runs
    before any edit."""
    head = (f"> Job: {job_id}. Read {brief_path} (the brief) and its named binding docs.\n"
            f"> Precondition (pre-flight #6; the branch-and-tree\n"
            f"> check). Before any other step, check the tree you\n"
            f"> were launched in (<repo> is this repository's root):\n"
            f">   1. `git -C <repo> branch --show-current` must read main. In the remote lane,\n"
            f">      where the harness checks out the session's `claude/` outcome branch, it may\n"
            f">      read that `claude/...` branch instead, when after `{_REMOTE_FETCH}`\n"
            f">      the content check `{_REMOTE_DIFF}` exits 0. The branch\n"
            f">      name alone proves nothing: a `claude/` branch whose content differs fails.\n"
            f">   2. `git -C <repo> status --short` must print nothing.\n"
            f">   3. `<repo>/.git/MERGE_HEAD` must not exist (no merge in progress).\n"
            f"> If the branch is not main and not a `claude/` branch matching origin/main, the\n"
            f"> tree is not empty, or MERGE_HEAD exists, STOP and report which of the three failed.\n"
            f"> Do not switch branches, stash, or merge to clear it. On a local machine the remedy\n"
            f"> is a linked worktree off origin/main:\n"
            f">   `git -C <repo> worktree add -b claude/<job>-<date> .claude/worktrees/<job> origin/main`\n"
            f"> and it needs the maintainer's yes before you run it. In the remote lane a failed check stops\n"
            f"> and reports: the session does not switch, reset or merge to clear it.\n"
            f"> Only when all three pass, check the brief is reachable at HEAD before launch:\n"
            f"> `git fetch origin main` then `git cat-file -e origin/main:{brief_path}`\n"
            f"> exits 0. A brief that lives only on an unmerged branch is an unmet\n"
            f"> precondition: STOP and land it first.\n"
            f"> Orient first, then show me your plan before running unattended.\n"
            f"> Scope: {scope_sentences}\n"
            f"> Stop-line: {stop_line}\n")
    parts = [head]
    if premises:
        parts += [premises, ""]
    if guardrails:
        parts += [guardrails, ""]
    if sweep is not None:
        parts += [render_sweep(sweep), ""]
    parts += [CONNECTIONS_PASS, "", LAUNCH_ECHO, "", CLOSEOUT_BLOCK]
    return "\n".join(parts)


# The pull-without-branch-check lint. A
# hand-written paste prompt told the executor to `git checkout main` and
# `git pull origin main`; the human ran the pull while the shared tree sat on a feature
# branch, which left MERGE_HEAD and an unresolved file. The rendered prompt never pulls
# (render() above); this checks the prompts that were typed by hand. Pure: a markdown
# string in, a list of findings out, so ops_check can call it over docs/claude-code/*.md
# and docs/plans/*.md without this module touching the filesystem.
_RISKY_GIT = re.compile(
    r"\bgit\s+(?:-C\s+\S+\s+)?(?:pull(?![\w-])|(?:checkout|switch)\s+main(?![\w./-]))")
_BRANCH_CHECK = re.compile(r"\bbranch\s+--show-current\b")
_TREE_CHECK = re.compile(r"\bstatus\s+--short\b")


def _blockquote_runs(text):
    """Yield (first_line_number, one_line_text) for each contiguous run of ``>`` lines.
    A blank or non-quote line ends the run; a bare ``>`` line stays inside it."""
    run, start = [], 0
    for n, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if stripped.startswith(">"):
            if not run:
                start = n
            run.append(stripped.lstrip(">").strip())
        elif run:
            yield start, re.sub(r"\s+", " ", " ".join(run))
            run = []
    if run:
        yield start, re.sub(r"\s+", " ", " ".join(run))


def pull_without_branch_check(text):
    """One finding per blockquote paste prompt in ``text`` that tells the executor to
    ``git pull`` or ``git checkout main`` without first naming the branch check
    (``branch --show-current``) and the clean-tree check (``status --short``). The checks
    count only when they come BEFORE the first risky command: the prompt named
    ``status --short`` after its pull, and the pull had already landed by then. Each
    contiguous run of ``>`` lines is one prompt; prose outside a blockquote is not
    scanned. A finding names the line the prompt starts on, the first risky command,
    and whichever check is missing."""
    findings = []
    for line_no, prompt in _blockquote_runs(text):
        risky = _RISKY_GIT.search(prompt)
        if not risky:
            continue
        before = prompt[:risky.start()]
        missing = []
        if not _BRANCH_CHECK.search(before):
            missing.append("the branch check (`git branch --show-current`)")
        if not _TREE_CHECK.search(before):
            missing.append("the clean-tree check (`git status --short`)")
        if missing:
            findings.append(
                "line %d: paste prompt runs `%s` without naming %s; verify the branch and "
                "the tree before any pull or checkout" % (line_no, risky.group(0), " or ".join(missing)))
    return findings


# --- The launch-prompt stamp (eval recommendation 6) -----------------
# The eval could not relate prompt size to rework because no record held the size of the prompt that launched
# a job: cycle_log's prompt_sha was retired unfilled and a brief gains its
# findings after the run, so its length overstates the launch. The stamp is computed over the rendered prompt
# as the executor reads it and printed as its last line (the hash covers the text above that line). --record
# keeps it in inputs/launch_prompts.csv beside the brief's own sha12, and --report joins that ledger to
# cycle_log's rounds and the deltas shards' correction rows per job, so the read is one command.
ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "inputs" / "launch_prompts.csv"
LEDGER_HEADER = ["date", "job", "brief", "brief_sha12", "prompt_words", "prompt_sha12"]
STAMP_RE = re.compile(r"^> Launch prompt: (\d+) words, sha12 ([0-9a-f]{12})\b")


def _premise_probes():
    """tools/loops/premise_probes.py, loaded by path (this directory is not a package)."""
    spec = importlib.util.spec_from_file_location("premise_probes", Path(__file__).with_name("premise_probes.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def premise_block(brief, root=ROOT, no_premises=None):
    """(rendered premise step or None, refusal or None) for the brief at ``brief``.
    A brief not on disk renders as before, with no step. A Premises table with a row lacking its check or its
    expected result is refused; so is a brief dated on or after premise_probes.REQUIRED_FROM with no table, unless
    ``no_premises`` gives the reason it lists none. I/O (reads the brief)."""
    pp = _premise_probes()
    p = Path(brief)
    if not p.is_absolute():
        p = Path(root) / brief
    if not p.is_file():
        return None, None
    text = p.read_text(encoding="utf-8")
    rows = pp.parse(text)
    if rows is None:
        if no_premises and no_premises.strip():
            return pp.render_none(no_premises), None
        if pp.required(brief):
            return None, ("the brief has no Premises table: list each factual premise with its check and "
                          "expected result under a '## Premises' heading, or pass --no-premises with the reason "
                          "it lists none")
        return None, None
    bad = pp.findings(text)
    if bad:
        return None, "the brief's Premises table has a premise without its check: " + "; ".join(bad)
    return pp.render_step(rows), None


def _prompt_hash():
    """tools/loops/prompt_hash.py, loaded by path (this directory is not a package)."""
    spec = importlib.util.spec_from_file_location("prompt_hash", Path(__file__).with_name("prompt_hash.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stamp(rendered):
    """(words, sha12) of the rendered prompt: Python's whitespace split, and the first 12 hex of sha256 over
    the UTF-8 text, the cell format prompt_hash.py pins. Pure."""
    return len(rendered.split()), hashlib.sha256(rendered.encode("utf-8")).hexdigest()[:12]


def stamp_line(rendered):
    words, sha12 = stamp(rendered)
    return ("> Launch prompt: %d words, sha12 %s (the hash covers the prompt above this line; "
            "`tools/loops/paste_prompt.py --record` keeps both in inputs/launch_prompts.csv)." % (words, sha12))


def _read_csv_rows(path):
    p = Path(path)
    if not p.is_file():
        return []
    with open(p, encoding="utf-8", newline="") as f:
        try:
            return list(csv.DictReader(f))
        except csv.Error:
            return []


def read_ledger(path=LEDGER):
    return _read_csv_rows(path)


def record_launch(job, brief, rendered, ledger=LEDGER, root=ROOT, today=None):
    """Append one row per (job, prompt sha12, brief sha12); a re-render of the same prompt adds nothing. The
    brief must exist, because its sha12 is read from its bytes (OSError otherwise, before any write). Returns
    True when a row was written. I/O."""
    brief_path = Path(brief)
    if not brief_path.is_absolute():
        brief_path = Path(root) / brief
    brief_sha12 = _prompt_hash().prompt_sha(str(brief_path))
    words, sha12 = stamp(rendered)
    rows = read_ledger(ledger)
    if any(r.get("job") == job and r.get("prompt_sha12") == sha12 and r.get("brief_sha12") == brief_sha12
           for r in rows):
        return False
    p = Path(ledger)
    new = not p.is_file() or p.stat().st_size == 0
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(LEDGER_HEADER)
        w.writerow([today or datetime.date.today().isoformat(), job, str(brief).replace("\\", "/"),
                    brief_sha12, words, sha12])
    return True


def join_report(launch_rows, cycle_rows, deltas_rows):
    """One row per launch stamp with the job's cycle rounds and outcomes and its count of deltas rows, joined
    on the job name (case-insensitive). Pure."""
    by_job = {}
    for r in cycle_rows:
        by_job.setdefault((r.get("job") or "").strip().upper(), []).append(r)
    deltas = {}
    for r in deltas_rows:
        k = (r.get("job") or "").strip().upper()
        deltas[k] = deltas.get(k, 0) + 1
    out = []
    for r in launch_rows:
        k = (r.get("job") or "").strip().upper()
        cyc = by_job.get(k, [])
        rounds = [(c.get("rounds") or "").strip() for c in cyc if (c.get("rounds") or "").strip()]
        outcomes = [(c.get("outcome") or "").strip() for c in cyc if (c.get("outcome") or "").strip()]
        out.append({"job": r.get("job", ""), "date": r.get("date", ""),
                    "prompt_words": r.get("prompt_words", ""), "prompt_sha12": r.get("prompt_sha12", ""),
                    "brief_sha12": r.get("brief_sha12", ""), "rounds": ";".join(rounds),
                    "outcome": ";".join(outcomes), "deltas": deltas.get(k, 0), "cycle_rows": len(cyc)})
    return out


def render_report(rows):
    fmt = "%-34s %-10s %6s %-12s %-8s %-18s %6s"
    lines = [fmt % ("job", "date", "words", "prompt_sha12", "rounds", "outcome", "deltas")]
    for r in rows:
        lines.append(fmt % (r["job"][:34], r["date"], r["prompt_words"], r["prompt_sha12"], r["rounds"][:8],
                            r["outcome"][:18], r["deltas"]))
    with_rounds = sum(1 for r in rows if r["rounds"])
    lines.append("%d launch stamp(s); %d with a rounds figure in cycle_log; the size-to-rework read needs both"
                 % (len(rows), with_rounds))
    return "\n".join(lines)


def report(root=ROOT, ledger=LEDGER):
    """The ledger joined to inputs/cycle_log.csv and every deltas row (the log and the shards). I/O."""
    root = Path(root)
    deltas = _read_csv_rows(root / "inputs" / "deltas_log.csv")
    for shard in sorted((root / "inputs" / "deltas").glob("*.csv")):
        deltas += _read_csv_rows(shard)
    return render_report(join_report(read_ledger(ledger), _read_csv_rows(root / "inputs" / "cycle_log.csv"),
                                     deltas))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--job")
    ap.add_argument("--brief")
    ap.add_argument("--scope", default="<scope in two sentences>")
    ap.add_argument("--stop-line", default="<stop-line restated>")
    ap.add_argument("--sweep", action="append", metavar="KEY=TEXT",
                    help="a sweep-contract line (repeat for all six: %s); any missing refuses"
                         % ", ".join(k for k, _ in SWEEP_LINES))
    ap.add_argument("--write-surface", action="append", default=[],
                    help="a path the job may touch (repeat); renders the guardrails block")
    ap.add_argument("--closeout-path", action="append", default=[],
                    help="a standing close-out path (stanza shard, deltas shard); repeat")
    ap.add_argument("--canon-rows", type=int, default=0)
    ap.add_argument("--max-new-deps", type=int, default=0)
    ap.add_argument("--kickoff", default=None)
    ap.add_argument("--pr-body", action="store_true",
                    help="print the remote-lane house PR body template and exit")
    ap.add_argument("--probe-answer", default=None, metavar="TEXT",
                    help="the known-answer probe's expected answer: rendered nowhere; a prompt that "
                         "carries it is refused (exit 2)")
    ap.add_argument("--record", action="store_true",
                    help="append the launch stamp (date, job, brief, brief sha12, prompt words, prompt sha12) "
                         "to inputs/launch_prompts.csv; the brief must exist on disk")
    ap.add_argument("--report", action="store_true",
                    help="print the launch ledger joined to cycle_log rounds and the deltas rows per job, then exit")
    ap.add_argument("--no-premises", default=None, metavar="REASON",
                    help="the brief lists no factual premises, and why; renders in place of the premise step")
    ap.add_argument("--ledger", default=str(LEDGER), help=argparse.SUPPRESS)
    ap.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.pr_body:
        print(PR_BODY)
        print(PR_BODY_UPDATE_NOTE, file=sys.stderr)
        return
    if a.report:
        print(report(a.root, a.ledger))
        return
    if not (a.job and a.brief):
        ap.error("--job and --brief are required unless --pr-body is given")
    sweep = None
    if a.sweep:
        sweep = {}
        for item in a.sweep:
            k, _, v = item.partition("=")
            sweep[k.strip()] = v
        try:
            render_sweep(sweep)
        except ValueError as e:
            ap.error(str(e))
    guardrails = None
    if a.write_surface or a.closeout_path:
        try:
            guardrails = render_guardrails(a.write_surface, a.closeout_path, a.canon_rows,
                                           a.max_new_deps, a.kickoff)
        except ValueError as e:
            ap.error(str(e))
    premises, refusal = premise_block(a.brief, root=a.root, no_premises=a.no_premises)
    if refusal:
        print("paste_prompt: REFUSED: %s" % refusal, file=sys.stderr)
        sys.exit(2)
    rendered = render(a.job, a.brief, a.scope, a.stop_line, sweep=sweep, guardrails=guardrails,
                      premises=premises)
    if a.probe_answer is not None:
        if not _fold_prompt(a.probe_answer):
            ap.error("--probe-answer is blank")
        if probe_answer_leaks(rendered, a.probe_answer):
            # the answer is not echoed: this refusal is printed where the prompt would have been read
            print("paste_prompt: REFUSED: the rendered prompt carries the probe's expected answer; "
                  "state the question and the probe, never the answer", file=sys.stderr)
            sys.exit(2)
    line = stamp_line(rendered)
    if a.record:
        try:
            record_launch(a.job, a.brief, rendered, ledger=a.ledger, root=a.root)
        except OSError as e:
            ap.error("--record needs the brief on disk to pin its sha12: %s" % e)
    print(rendered)
    print(line)


if __name__ == "__main__":
    main()
