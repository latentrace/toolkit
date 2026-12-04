#!/usr/bin/env python3
"""remote_closeout -- the remote-lane close-out in one command: scope, suite, render QA on the whole
package, the stanza check, and the PR title and body rendered from the stanza.

    python3 tools/remote_closeout.py --brief docs/claude-code/<JOB>_<date>.md \
        --stanza docs/session-handoffs/stanzas/<date>/<JOB>.md [--brief <second brief>] \
        [--base origin/main] [--head HEAD] [--body-out work/<job>/pr_body.md]

A close-out step that exists only in prose can be skipped, and a step a tool runs
holds. The command runs, in order, and stops at the first RED:

1. ``tools/loops/scope_check.py`` against the briefs' guardrails blocks (several briefs: the union);
2. the suite (``-m "not live_graph"``);
3. ``tools/deliverable_qa.py`` on every document in the package the write surfaces name: a named
   document brings its annex and addendum of the same date, and a directory surface brings the
   documents the diff changed, each ``.md`` with its ``.pdf``; each verdict line is written into the
   stanza under "Render QA (remote_closeout)" (one annex failed render QA for a day because
   close-out checked only the documents the job edited); a document on ``INTERNAL_DOCS`` is not a
   partner deliverable, and its line reads RENDER QA SKIP with the reason instead of a verdict;
1a. the scoping brief's ontology pass (``tools/scope_ontology_gate.py``): a scoping brief
   among the briefs or the changed files names each link kind's verb, or a model gap, and each atom's FtM property;
   a cheap refusal, before the suite;
1d. the cycle row: a stanza dated from that day on owes its job's row in
   ``inputs/cycle_log/<job>.csv``, committed, with the columns ``tools/loops/cycle_row.py`` derives from
   the session transcript (start, end, requests, model, tool and wait time, tokens);
4. the stanza check: an item still open under Owed, open items or next actions that another line of
   the same stanza records done is RED (one briefing job's stanza asked for the quote binding its own Did
   bullet recorded done);
5. the claims step, the one step that reports and never stops:
   every suite count and gate word the stanza states, read against this run's suite line (the after
   count) and the captures under ``work/`` its ``Captures:`` line names (every other claim); a claim
   no record backs prints ``CLAIMS: UNBACKED`` into Verification;
6. the PR title from the stanza's heading and the house body (``tools/loops/paste_prompt.py``
   ``PR_BODY``): What landed from the Did bullets, Why from the brief's goal, Verification from this
   run, Decisions and limits from the stanza's decision, not-done and open headings, Canon from the
   diff, Pointers from the brief and stanza paths. Run it again before every push and paste both: the
   title becomes the squash subject (PRs 272 and 273 landed under stale ones). The local checkout
   renders the same body through ``render_pr`` (``tools/closeout.py --body-out``), and CI reds a
   ``claude/**`` PR whose body lacks a house heading (``tools/pr_body_check.py``).

Exit 0 GREEN, 1 at the first RED, 2 when a brief has no guardrails block. The push stays the
session's own ``git push -u origin claude/<branch>``. Stdlib only.
"""
import argparse
import bisect
import collections
import fnmatch
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QA_HEADING = "### Render QA (remote_closeout)"
OPEN_HEADING = re.compile(r"(?i)\b(owed|open items?|next actions)\b")
DID_HEADING = re.compile(r"(?i)^#{2,4}\s+(did\b|.*\bclose\b)")
ITEM = re.compile(r"^(?:[-*]|\d+\.)\s+")
CLOSED = re.compile(r"(?i)^(?:[-*]|\d+\.)\s+(?:\*\*)?(?:\[(?:done|closed|landed|resolved|decided)\b|~~|"
                    r"(?:done|closed|decided)\b)")
NEGATION = {"not", "never", "nothing", "un", "no", "without"}
DECISION_RECORD = re.compile(r"(?i)^(?:[-*]|\d+\.)\s+jkr(?:'s)?\b[^.:]{0,40}(?:in session|said|decided|:)")
DONE_WORD = re.compile(r"\[DONE\b|\b[Dd]one\b")
DOC_STEM = re.compile(r"^(?P<base>.+?)(?:_(?:Annex|Addendum)[^_]*)?_(?P<date>\d{4}-\d{2}-\d{2})$")
SUITE_LINE = re.compile(r"\d+ (passed|failed|error)")
STOP = set("""about above after again against also among another because been before being below between
both cannot could does doing down during each even every from further have having here into itself
just more most much must only other over same should since some such than that their them then there
these they this those through under until upon very were what when where which while with within
without would your three four five first second third last next left once into onto line lines item
items stanza brief session jobs none still that's it's""".split())
# "done" in lower or sentence case, or the [DONE tag; calibrated on the 304 committed stanzas
# (one calibration run): "landed", "resolved" and the label "DONE WHEN" read
# other ways ("listed as landed", "resolved to a section") and fired on open items that were open
DONE_TOKEN = re.compile(r"^(?:\[DONE|done|Done)$")
DONE_STEMS = {"done"}
DONE_WINDOW = 10
MIN_SHARED = 3


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _scope():
    return _load("scope_check", ROOT / "tools" / "loops" / "scope_check.py")


def _paste():
    return _load("paste_prompt", ROOT / "tools" / "loops" / "paste_prompt.py")


# ---------------------------------------------------------------- the stanza

def _blocks(text):
    """[(heading, item text, first line number)] for every list item, continuation lines joined."""
    out, heading, cur = [], "", None
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw.rstrip()
        if line.startswith("#"):
            heading, cur = line, None
            continue
        if ITEM.match(line):
            cur = [heading, line, n]
            out.append(cur)
        elif cur is not None and line.startswith((" ", "\t")) and line.strip():
            cur[1] += " " + line.strip()
        elif not line.strip():
            cur = None
    return [tuple(b) for b in out]


def _stem(w):
    if len(w) < 4 or w in STOP or w.isdigit():
        return None
    for suf in ("ing", "ed", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[:-len(suf)]
    return w


WORD = re.compile(r"\[?[a-z0-9]+(?:[-_][a-z0-9]+)*")  # a hyphenated compound is one word


def _terms(text):
    return {s for s in (_stem(w.lstrip("[")) for w in WORD.findall(text.lower().replace("'s", "")))
            if s and s not in DONE_STEMS}


def _near_done(text, window=DONE_WINDOW):
    """The distinctive terms within ``window`` words of a done word in ``text``: what the line says
    was done, not everything else the line mentions. "not done" and "name-resolved" are no done word."""
    raw = re.findall(r"\[?[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*", text.replace("'s", ""))
    words = [w.lstrip("[").lower() for w in raw]
    out = set()
    for i in range(len(words)):
        if DONE_TOKEN.match(raw[i]) and not NEGATION & set(words[max(0, i - 3):i]):
            for x in words[max(0, i - window):i + window + 1]:
                s = _stem(x)
                if s and s not in DONE_STEMS:
                    out.add(s)
    return out


def stanza_findings(text):
    """One line per item still open under an Owed / open items / next actions heading that another
    line of the same stanza records done: at least MIN_SHARED of the item's distinctive terms sit
    within DONE_WINDOW words of "done" (or a [DONE tag) in that line, which sits under Did, Findings or a
    later close, or is itself an item tagged done. An item
    tagged [DONE ...] or struck through is closed; a record of the maintainer's words is not an item."""
    blocks = _blocks(text)
    # a line that records work: under Did, Findings or a later close, or an item tagged done
    done = [(h, t, n) for h, t, n in blocks if DONE_WORD.search(t)
            and ((DID_HEADING.match(h) or re.search(r"(?i)findings", h)) and not OPEN_HEADING.search(h)
                 or CLOSED.match(t))]
    out = []
    for h, t, n in blocks:
        if not OPEN_HEADING.search(h) or CLOSED.match(t) or DECISION_RECORD.match(t):
            continue
        mine = _terms(t)
        for _dh, dt, dn in done:
            if dn == n:
                continue
            shared = mine & _near_done(dt)
            if len(shared) >= MIN_SHARED:
                out.append("L%d open: %s | L%d records it done: %s | shared: %s"
                           % (n, t[:200], dn, dt[:200], ", ".join(sorted(shared))))
                break
    return out


def write_qa_section(text, lines):
    """The stanza with its Render QA section replaced (or added before the shard's end marker)."""
    section = QA_HEADING + "\n\n" + "\n".join(lines) + "\n"
    rows = text.split("\n")
    if QA_HEADING in rows:
        i = rows.index(QA_HEADING)
        j = next((k for k in range(i + 1, len(rows))
                  if rows[k].startswith("#") or rows[k].startswith("<!-- /stanza-shard")), len(rows))
        rows[i:j] = section.split("\n")
        return "\n".join(rows)
    end = next((k for k, r in enumerate(rows) if r.startswith("<!-- /stanza-shard")), None)
    if end is None:
        return text.rstrip("\n") + "\n\n" + section
    rows[end:end] = section.split("\n")
    return "\n".join(rows)


# ---------------------------------------------------------------- the claims

# a stanza types its suite counts and gate
# words by hand, and the Approval Message Standard's paste was the only check on them. The step reads
# each one and looks for the record that backs it: this run's own suite line for the after count, and
# for every claim a capture under work/ that the stanza's "Captures:" line names. It reports and never
# blocks, because most committed stanzas name no capture (the calibration in the brief's Findings).
COUNT_WORD = r"(?:failed|passed|skipped|deselected|xfailed|xpassed|errors?|warnings?)"
COUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)"  # a stanza writes "2,551 passed" (41 lines in 31 shards)
SUITE_CLAIM = re.compile(r"(?<![\d,.])%s %s(?:, %s %s)*" % (COUNT, COUNT_WORD, COUNT, COUNT_WORD))
GATE_CLAIM = re.compile(r"\b(?:MISMATCH|MATCH|GREEN|RED|SMOKE OK)\b|\b[Ee]xits? 0\b")
TAG_WORD = re.compile(r"(?i)\b(before|after)\b")
# a sentence ends at a blank line, at a list item, heading or table row, or at . ! ? before a capital
SENTENCE_BREAK = re.compile(r"\n[ \t]*\n|\n(?=[ \t]*(?:[-*+] |\d+\. |#|\|))|(?<=[.!?])\s+(?=[A-Z0-9`*\"(\[])")
CAPTURES_LINE = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?Captures:(?:\*\*)?\s*(.*)$")
Claim = collections.namedtuple("Claim", "line kind text tag sentence")


def read_claims(text):
    """[Claim] for every suite count (a pytest summary naming passed or failed) and gate word in a
    stanza, in order: its line, kind ("suite" or "gate"), text, the nearest "before" or "after" ahead
    of it in its sentence (None when there is none) and the sentence. A fence or a quotation is read
    like any other line, and the timing after a summary is not part of the claim."""
    bounds = [(m.start(), m.end()) for m in SENTENCE_BREAK.finditer(text)]
    ends = [e for _s, e in bounds]
    found = [(m, "suite") for m in SUITE_CLAIM.finditer(text) if re.search(r"passed|failed", m.group())]
    found += [(m, "gate") for m in GATE_CLAIM.finditer(text)]
    out = []
    for m, kind in sorted(found, key=lambda f: f[0].start()):
        i = bisect.bisect_right(ends, m.start())
        start = ends[i - 1] if i else 0
        stop = next((s for s, _e in bounds[i:] if s >= m.end()), len(text))
        tags = TAG_WORD.findall(text[start:m.start()])
        out.append(Claim(text.count("\n", 0, m.start()) + 1, kind, m.group(), tags[-1].lower() if tags else None,
                         " ".join(text[start:stop].split())))
    return out


def capture_refs(text):
    """([(line, path)], [(line, path)]): the paths the stanza's "Captures:" lines name, split into the
    captures (relative, under work/, no ".." part) and the refused (any other path; it backs nothing)."""
    refs, refused = [], []
    for n, line in enumerate(text.split("\n"), 1):
        m = CAPTURES_LINE.match(line)
        if not m:
            continue
        for tok in re.split(r"[\s,;]+", m.group(1)):
            p = tok.strip("`'\"()[]").replace("\\", "/")
            if not p or set(p) == {"."}:
                continue
            if p.startswith("work/") and ".." not in p.split("/"):
                refs.append((n, p))
            else:
                refused.append((n, p))
    return refs, refused


def read_capture(path):
    """A capture's text: UTF-16 when it opens with a byte-order mark (Windows PowerShell 5.1 writes a
    ``*>`` redirect that way), else UTF-8."""
    data = Path(path).read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def suite_counts(text):
    """{word: n} from a pytest summary; warnings and the timing are left out, "error" reads "errors"."""
    out = {}
    for n, w in re.findall(r"(%s) (%s)" % (COUNT, COUNT_WORD), text):
        if not w.startswith("warning"):
            out["errors" if w.startswith("error") else w] = int(n.replace(",", ""))
    return out


def _gate_key(word):
    """"exit 0", "exits 0" and "Exit 0" are one claim; every other gate word is itself."""
    return "exit 0" if word[:4].lower() == "exit" else word


def _counts_agree(claim, record):
    """Every count the claim states is the record's, and the record shows no failure or error the claim
    leaves out."""
    return all(claim.get(k, 0) == record.get(k, 0) for k in set(claim) | {"failed", "errors"})


def _backed(claim, records):
    """True when a record holds the claim: a suite count by its counts, a gate word as the same word."""
    for rec in records:
        if claim.kind == "suite":
            mine = suite_counts(claim.text)
            if any(_counts_agree(mine, suite_counts(m.group())) for m in SUITE_CLAIM.finditer(rec)):
                return True
        elif any(_gate_key(m.group()) == _gate_key(claim.text) for m in GATE_CLAIM.finditer(rec)):
            return True
    return False


def claims_step(repo, stanza_text, suite_line=None):
    """The claims lines for Verification: a REFUSED line per capture path outside work/, a MISSING line
    per named capture not on disk, an UNREADABLE line per capture the read fails on, an UNBACKED line
    per claim no record backs, then the count. An after
    count is also backed when it agrees with ``suite_line``, this run's suite verdict. It sets no exit
    code: the reader cannot tell a claim from prose about another tool, so a person reads the line."""
    repo = Path(repo)
    refs, refused = capture_refs(stanza_text)
    out = ["CLAIMS: REFUSED L%d %s (a capture is a file under work/; it backs nothing)" % r for r in refused]
    records = []
    for n, p in refs:
        if not (repo / p).is_file():
            out.append("CLAIMS: MISSING L%d %s (named, not on disk; it backs nothing)" % (n, p))
            continue
        try:
            records.append(read_capture(repo / p))
        except OSError as e:
            # a permission or a Windows sharing lock must not stop a close-out
            out.append("CLAIMS: UNREADABLE L%d %s (%s; it backs nothing)" % (n, p, type(e).__name__))
    run = suite_counts(suite_line or "")
    claims = read_claims(stanza_text)
    backed = 0
    for c in claims:
        if _backed(c, records) or (c.kind == "suite" and c.tag == "after" and run
                                   and _counts_agree(suite_counts(c.text), run)):
            backed += 1
            continue
        tag = " (%s)" % c.tag if c.kind == "suite" and c.tag else ""
        out.append('CLAIMS: UNBACKED L%d "%s"%s' % (c.line, c.text, tag))
    out.append("CLAIMS: OK %d of %d backed" % (backed, len(claims)) if backed == len(claims) else
               "CLAIMS: %d of %d backed (the step reports and never blocks)" % (backed, len(claims)))
    return out


# ---------------------------------------------------------------- the package

# the internal documents render QA skips, each by its path and
# with the reason the SKIP line prints. Every other .md with a .pdf beside it is a partner deliverable,
# and "internal" is never read off a folder or a name pattern. The architecture doc is built by its own
# script and fails the partner checks on main (the [internal-doc-render-qa] row of
# inputs/deltas/an earlier job.csv), so each edit of it closed out RED on render QA alone.
INTERNAL_DOCS = {
    "docs/System_Architecture.md": "an internal reference built by tools/build_system_architecture.sh "
                                   "(pandoc and LibreOffice), not by the partner render pipeline",
}


def package_documents(surfaces, tracked, changed=()):
    """[(md, pdf)] for every document the write surfaces name. A surface naming a file brings that
    document's package (same folder, same base name and date: the briefing, its annex, its
    addendum); a directory or glob surface brings the packages of the documents the diff changed.
    Only an .md with a tracked .pdf of the same stem counts. Sorted, no duplicates."""
    sc = _scope()
    tracked = list(tracked)
    have = set(tracked)
    changed = set(changed)
    named = set()
    for s in surfaces or []:
        pat = sc._pattern(s)
        explicit = pat and not pat.endswith("*") and "*" not in pat
        for t in tracked:
            if t.endswith(".md") and fnmatch.fnmatchcase(t, pat) and (explicit or t in changed):
                named.add(t)
    out = set()
    for md in named:
        folder, name = md.rsplit("/", 1) if "/" in md else ("", md)
        m = DOC_STEM.match(name[:-3])
        if not m:
            if md[:-3] + ".pdf" in have:
                out.add((md, md[:-3] + ".pdf"))
            continue
        for t in tracked:
            f2, n2 = t.rsplit("/", 1) if "/" in t else ("", t)
            if f2 != folder or not n2.endswith(".md"):
                continue
            m2 = DOC_STEM.match(n2[:-3])
            if m2 and m2.group("base") == m.group("base") and m2.group("date") == m.group("date") \
                    and t[:-3] + ".pdf" in have:
                out.add((t, t[:-3] + ".pdf"))
    return sorted(out)


# ---------------------------------------------------------------- the PR

def pr_title(stanza_text):
    """The squash subject from the stanza's heading: "JOB: what landed"."""
    head = next((ln for ln in stanza_text.split("\n") if ln.startswith("## ")), "")
    head = re.sub(r"^##\s+", "", head).strip()
    head = re.sub(r"^[A-Za-z ]*session,\s*", "", head)
    m = re.match(r"^(\S+) \((.*)\)$", head)
    return "%s: %s" % (m.group(1), m.group(2)) if m else head


def did_bullets(stanza_text):
    return [t for h, t, _n in _blocks(stanza_text)
            if DID_HEADING.match(h) and not re.search(r"(?i)owed", h) and t.startswith(("- ", "* "))]


# Why and Decisions and limits, from the job's own records. The Why comes
# from the brief. Over the 195 committed briefs, 35 yield it from a why, goal or question section, 152
# from the title's goal phrase ("JOB BRIEF: NAME (goal)", "NAME: goal", "NAME (date): goal"), and 8 get
# the plain line. The decisions come from the stanza's section headings, counted over its 313 shards:
# Decisions (94, plus "decisions and open items for the maintainer" 19), "not done, and why" or "deliberately",
# and the open lists (exact next actions 189, owed, open, loose ends, blocked). Nothing is inferred
# from prose.
WHY_SECTION = re.compile(r"(?i)^##\s+(?:\d+(?:\.\d+)*\.?\s+)?(?:.*\b(?:why|goal)\b|(?:the\s+)?(?:[\w-]+'s\s+)?questions?\b)")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9`*\"(\[])")
WHY_CAP = 400
DECISION_PARTS = (("Decisions", re.compile(r"(?i)\bdecision")),
                  ("Rejected or not done", re.compile(r"(?i)\b(?:rejected|alternatives?|declined|not done|deliberately)\b")),
                  ("Open", re.compile(r"(?i)\b(?:owed|open|next actions?|loose[- ]ends?|blocked|hazards?)\b")))
MAX_PART_ITEMS = 10
NO_BRIEF = "No brief named for this work; the stanza is the record."


def _sentences(text, n=2):
    """The first ``n`` sentences, fewer when they run past WHY_CAP, cut at a word past that."""
    parts = SENTENCE_END.split(re.sub(r"\s+", " ", text).strip())
    while n > 1 and len(" ".join(parts[:n])) > WHY_CAP:
        n -= 1
    out = " ".join(parts[:n])
    return out if len(out) <= WHY_CAP else out[:WHY_CAP].rsplit(" ", 1)[0] + " (...)"


def _paragraphs(lines):
    """The prose paragraphs of a section's lines; tables, fences, quotes and comments are skipped."""
    out, cur = [], []
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith(("|", "```", "<!--", ">")) or s.startswith("*Written"):
            if cur:
                out.append(" ".join(cur))
                cur = []
            continue
        cur.append(ITEM.sub("", s))
    return out + ([" ".join(cur)] if cur else [])


def _why_section(text):
    """From the brief's first level-2 heading naming a why or a goal, or leading with the question:
    its first paragraph, or from "Goal" on when the section names one. A fit section names its goal
    or is passed over (its first paragraph is the lane, not the aim). None when no section serves."""
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if not WHY_SECTION.match(ln):
            continue
        end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith("#")), len(lines))
        paras = _paragraphs(lines[i + 1:end])
        goal = next((p[p.index("Goal"):] for p in paras if "Goal" in p), None)
        if goal:
            return _sentences(goal.replace("**", ""))
        # a paragraph that ends on a colon introduces a list ("The three items, in the order the
        # job runs them:"); the title says more than it does
        if paras and not re.search(r"(?i)\bfit\b", ln) and not _sentences(paras[0]).endswith(":"):
            return _sentences(paras[0])
    return None


def _title_goal(text):
    """The goal phrase of the brief's title ("JOB BRIEF: NAME (goal)", "NAME: goal", "NAME (date):
    goal", "NAME - goal"), else a descriptive title of four words or more, else None."""
    title = next((ln[2:].strip() for ln in text.split("\n") if ln.startswith("# ")), "")
    title = re.sub(r"(?i)^(?:claude code )?job(?: brief)?\s*[:\-—]?\s+", "", title)
    name, date = r"[A-Z0-9][A-Za-z0-9_-]*[A-Z0-9]", r"\(?\d{4}-\d{2}-\d{2}\)?"
    goal = None
    for pat in (r"^%s,?\s+%s\s*[:\-—]\s*(.+)$" % (name, date), r"^%s\s+\((.+)\)$" % name,
                r"^%s\s*:\s+(.+)$" % name, r"^%s\s+[-—]\s+(.+)$" % name):
        m = re.match(pat, title)
        if m:
            goal = m.group(1).strip()
            break
    if goal is None and len(title.split()) >= 4 and not re.fullmatch(r"%s\W+%s" % (name, date), title):
        goal = title
    if not goal or re.fullmatch(date, goal):
        return None
    return _sentences(goal if goal[-1:] in ".!?" else goal + ".")


def why_lines(briefs):
    """[(path, text)] -> the Why section's lines: per brief, one or two sentences of its goal and its
    path, in the brief's own words; a plain line when it states none, or when no brief is named."""
    if not briefs:
        return [NO_BRIEF]
    out = []
    for path, text in briefs:
        goal = _why_section(text or "") or _title_goal(text or "") or "the brief states no goal line; read it there."
        out.append("- `%s`: %s" % (path, goal))
    return out


def decision_parts(stanza_text):
    """{part: [bullet]} for the stanza's items under a Decisions heading, a rejected or not-done
    heading, and an open heading (### or ####; a heading counts for its first matching part).
    An item tagged done or struck through is not open."""
    parts = {name: [] for name, _rx in DECISION_PARTS}
    for h, t, _n in _blocks(stanza_text):
        if not re.match(r"^#{3,4}\s", h) or h == QA_HEADING:
            continue
        # the heading's own words: a parenthetical or a quotation names a pass, not the list
        # ("Second push (same day, on the maintainer's \"proceed on open items\")" is not an open list)
        words = re.sub(r"\([^)]*\)?|\"[^\"]*\"?|“[^”]*”?", " ", h)
        name = next((nm for nm, rx in DECISION_PARTS if rx.search(words)), None)
        if name is None or (name == "Open" and CLOSED.match(t)):
            continue
        parts[name].append("- " + ITEM.sub("", t, count=1))
    return parts


def _decision_lines(stanza_text):
    """One block per part, blank-line separated (a label right after a list item would read as part
    of that item): its items under a label, or a plain "none recorded" line."""
    out = []
    for name, items in decision_parts(stanza_text).items():
        more = len(items) - MAX_PART_ITEMS
        block = ([name + ":", *items[:MAX_PART_ITEMS]] + (["- (and %d more in the stanza)" % more] if more > 0 else [])
                 if items else ["%s: none recorded in the stanza." % name])
        out += ([""] if out else []) + block
    return out


def pr_body(stanza_text, verification, canon, pointers, why=None):
    did = did_bullets(stanza_text) or ["- (the stanza has no Did bullets)"]
    canon_line = ("No canonical writes: data/*.csv untouched." if not canon else
                  "Canonical writes in this diff: %s (the gate's kickoff and receipt carry them)." % ", ".join(canon))
    return "\n".join(["## What landed", *did, "", "## Why", *(why or [NO_BRIEF]), "",
                      "## Verification", *["- " + v for v in verification], "",
                      "## Decisions and limits", *_decision_lines(stanza_text), "",
                      "## Canon", canon_line, "", "## Pointers",
                      "Index only, never content (the committed repo stays the single source).",
                      *pointers, "", "## Merge", "Squash-merge, keep the title as the subject, delete the branch.",
                      ""])


# ---------------------------------------------------------------- the run

def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, encoding="utf-8",
                          errors="replace")


def _default_qa(repo):
    def qa(md, pdf):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "deliverable_qa.py"), str(Path(repo) / md),
                            str(Path(repo) / pdf)], capture_output=True, encoding="utf-8", errors="replace",
                           cwd=str(repo))
        lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip()]
        verdict = next((ln for ln in lines if ln.startswith("RENDER QA")), "RENDER QA - no verdict (exit %d)" % r.returncode)
        ship = next((ln.strip() for ln in lines if ln.strip().startswith("SHIPPABLE")), "")
        return r.returncode == 0, [verdict] + ([ship] if ship else [])
    return qa


def _sha12(repo, head, path):
    r = _git(repo, "log", "-1", "--format=%H", head, "--", path)
    return (r.stdout.strip()[:12] or "uncommitted") if r.returncode == 0 else "uncommitted"


def brief_exists(repo, head, path):
    """True when the brief is committed at ``head`` or present in the working copy."""
    return _git(repo, "cat-file", "-e", "%s:%s" % (head, path)).returncode == 0 or (Path(repo) / path).is_file()


def brief_text(repo, head, path):
    """The brief as committed at ``head``, else the working copy, else ""."""
    r = _git(repo, "show", "%s:%s" % (head, path))
    if r.returncode == 0:
        return r.stdout
    p = Path(repo) / path
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def scope_verdict(repo, blocks, base="origin/main", head="HEAD"):
    """(changed, outside lines, verdict line) for the changed paths against the briefs' blocks."""
    sc = _scope()
    changed = sc.changed_paths(repo, base, head)
    bad = sc.scope_violations_any(changed, blocks)
    label = ", ".join(p for p, _b in blocks)
    line = ("SCOPE: RED  %d of %d changed path(s) outside %s" % (len(bad), len(changed), label) if bad else
            "SCOPE: GREEN  %d changed path(s), all inside %s" % (len(changed), label))
    return changed, bad, line


def suite_command(find_spec=None):
    """The suite's command. Where pytest-xdist is installed (the keyboard's optional
    requirements-dev.txt) the run takes every core; where it is not (CI, a cloud container, the
    public tree) the run is serial and the result is the same."""
    cmd = [sys.executable, "-m", "pytest", "-q", "-m", "not live_graph"]
    try:
        parallel = (find_spec or importlib.util.find_spec)("xdist") is not None
    except Exception:  # noqa: BLE001 - a finder that raises means no parallel run, never no run
        parallel = False
    return cmd + ["-n", "auto"] if parallel else cmd


def run_suite(repo, cmd=None):
    """(green, verdict line) for the suite run in ``repo``."""
    cmd = cmd or suite_command()
    r = subprocess.run(cmd, cwd=str(repo), capture_output=True, encoding="utf-8", errors="replace")
    tail = [ln.strip() for ln in (r.stdout or "").splitlines() if SUITE_LINE.search(ln)]
    summary = tail[-1] if tail else "no summary line (exit %d)" % r.returncode
    return r.returncode == 0, ("SUITE: GREEN  " if r.returncode == 0 else "SUITE: RED  ") + summary


def render_pr(repo, briefs, stanza, verification, base="origin/main", head="HEAD", changed=None):
    """(title, body): the house PR from the stanza, the briefs and the verification lines. Both lanes
    call it: this script's close-out and ``tools/closeout.py --body-out``."""
    repo = Path(repo)
    sc = _scope()
    text = (repo / stanza).read_text(encoding="utf-8")
    if changed is None:
        changed = sc.changed_paths(repo, base, head)
    canon = [p for p in changed if sc.CANON.match(p)]
    pointers = ["- Brief: %s @ %s" % (p, _sha12(repo, head, p)) for p in briefs]
    dirty = _git(repo, "status", "--porcelain", "--", stanza).stdout.strip()
    pointers.append("- Stanza: %s @ %s%s" % (stanza, _sha12(repo, head, stanza),
                                             " (edited by this run: commit it, then run again)" if dirty else ""))
    pointers.append("- Head: %s" % (_git(repo, "rev-parse", head).stdout.strip()[:12]))
    why = why_lines([(p, brief_text(repo, head, p)) for p in briefs])
    return pr_title(text), pr_body(text, verification, canon, pointers, why)


CYCLE_FROM = "2026-11-19"   # stanzas dated from here on owe a derived cycle row


def cycle_step(repo, stanza, head="HEAD"):
    """The job's cycle row: a stanza dated from CYCLE_FROM on owes a
    row dated that day in its job's shard, inputs/cycle_log/<job>.csv, committed at ``head``, carrying the
    transcript-derived columns (tools/loops/cycle_row.py writes it; the job is the stanza's file
    name). Returns (refusals, verdict line)."""
    m = re.search(r"stanzas/(\d{4}-\d{2}-\d{2})/([^/]+)\.md$", stanza)
    if not m or m.group(1) < CYCLE_FROM:
        return [], "CYCLE: not read  the stanza is dated before %s" % CYCLE_FROM
    date, job = m.group(1), m.group(2)
    sl = _load("shard_logs", ROOT / "tools" / "loops" / "shard_logs.py")
    rel = sl.cycle_shard_path(job, Path(repo)).relative_to(Path(repo)).as_posix()
    shown = _git(Path(repo), "show", "%s:%s" % (head, rel))
    fix = ("python3 tools/loops/cycle_row.py --job %s --capability <domain> --outcome <outcome> "
           "[--stage delivered], then commit %s" % (job, rel))
    if shown.returncode != 0:
        return ["%s is not committed at %s; %s" % (rel, head, fix)], "CYCLE: RED  no cycle row for %s" % job
    import csv
    import io
    # the row for this close-out's own day: a job that runs again on a later day owes a new row. A run
    # that closed out on both sides of midnight keeps one row dated its first day (write_shard_row), so a
    # row whose start_ts..end_ts span covers the day counts too.
    def _covers(r):
        if (r.get("date") or "") == date:
            return True
        start, end = (r.get("start_ts") or "")[:10], (r.get("end_ts") or "")[:10]
        return bool(start and end) and start <= date <= end
    rows = [r for r in csv.DictReader(io.StringIO(shown.stdout))
            if (r.get("job") or "") == job and _covers(r)]
    derived = [r for r in rows if (r.get("session_id") or "").strip() and (r.get("wait_secs") or "").strip()]
    if not derived:
        return (["%s holds no transcript-derived row for %s dated %s; %s" % (rel, job, date, fix)],
                "CYCLE: RED  the row for %s was typed, not derived" % job)
    r = derived[-1]
    return [], ("CYCLE: GREEN  %s in %s: %s to %s, wait on a person %ss over %s turn(s), model %ss, tools %ss, "
                "%s requests" % (r.get("run_id"), rel, r.get("start_ts"), r.get("end_ts"), r.get("wait_secs"),
                                 r.get("human_turns"), r.get("model_secs"), r.get("tool_secs"), r.get("requests")))


def scope_ontology_step(doc_texts, vocab=None):
    """The scoping brief's ontology pass (tools/scope_ontology_gate.py). A scoping brief among
    the job's briefs or its changed files, dated from the gate's day on or carrying a LINK KINDS table, names each
    link kind's verb and the FtM property each atom fills. `doc_texts` is [(path, text)]; `vocab` None reads the
    relationship vocabulary. Returns (the refusals, the verdict line)."""
    gate = _load("scope_ontology_gate", ROOT / "tools" / "scope_ontology_gate.py")
    bad, read, seen = [], 0, set()
    for path, text in doc_texts:
        if path in seen or not gate.binds(path, text):
            continue
        seen.add(path)
        read += 1
        if vocab is None:
            vocab = gate.load_vocab()
        bad += ["%s%s: %s" % (path, ":%d" % n if n else "", msg) for n, msg in gate.findings(text, vocab)]
    if bad:
        return bad, ("SCOPE ONTOLOGY: RED  %d refusal(s); a scoping brief maps each link kind to a verb or a model "
                     "gap, and each atom to its FtM property" % len(bad))
    if not read:
        return [], "SCOPE ONTOLOGY: not read  no scoping brief bound in the briefs or the diff"
    return [], ("SCOPE ONTOLOGY: GREEN  %d scoping brief(s) carry their LINK KINDS table and atoms mapped to FtM"
                % read)


def closeout(repo, briefs, stanza, base="origin/main", head="HEAD", suite_cmd=None, qa=None, body_out=None,
             out=print):
    repo = Path(repo)
    if body_out:
        # a RED run must not leave the last GREEN run's body where gh --body-file reads
        Path(body_out).unlink(missing_ok=True)
    parse = _paste().parse_guardrails
    blocks = []
    for b in briefs:
        b = b.replace("\\", "/")
        block = parse(brief_text(repo, head, b))
        if not block:
            out("SCOPE: REFUSED  %s has no guardrails block; the check reads only the block, never prose" % b)
            return 2
        blocks.append((b, block))

    # 1. scope
    changed, bad, scope_line = scope_verdict(repo, blocks, base, head)
    out(scope_line)
    if bad:
        for line in bad:
            out("  " + line)
        return 1

    # 1a. the scoping brief's ontology pass, a cheap refusal before the suite
    gate_so = _load("scope_ontology_gate", ROOT / "tools" / "scope_ontology_gate.py")
    so_paths = [p for p, _b in blocks] + [c for c in changed if gate_so.scoping_path(c)]
    ontology_bad, ontology_line = scope_ontology_step(
        [(p, brief_text(repo, head, p)) for p in dict.fromkeys(so_paths) if gate_so.scoping_path(p)])
    out(ontology_line)
    if ontology_bad:
        for line in ontology_bad:
            out("  " + line)
        return 1

    # 1d. the job's cycle row, derived from the transcript and committed in its shard
    cycle_bad, cycle_line = cycle_step(repo, stanza.replace("\\", "/"), head)
    out(cycle_line)
    if cycle_bad:
        for line in cycle_bad:
            out("  " + line)
        return 1

    # 2. suite
    ok, suite_line = run_suite(repo, suite_cmd)
    out(suite_line)
    if not ok:
        return 1

    # 3. render QA on the whole package
    surfaces = [s for _p, b in blocks for s in (b.get("write_surfaces") or [])]
    tracked = [t for t in _git(repo, "ls-tree", "-r", "--name-only", head).stdout.splitlines() if t]
    docs = package_documents(surfaces, tracked, changed)
    qa = qa or _default_qa(repo)
    qa_lines, red, skipped = [], False, 0
    for md, pdf in docs:
        if md in INTERNAL_DOCS:
            skipped += 1
            qa_lines.append("- `%s`: RENDER QA SKIP  internal document, %s" % (md, INTERNAL_DOCS[md]))
            continue
        ok, lines = qa(md, pdf)
        red |= not ok
        qa_lines.append("- `%s`: %s" % (md, "; ".join(ln.strip() for ln in lines)))
    stanza_path = repo / stanza
    if qa_lines:
        text = stanza_path.read_text(encoding="utf-8")
        stanza_path.write_text(write_qa_section(text, qa_lines), encoding="utf-8", newline="\n")
        for ln in qa_lines:
            out("RENDER QA " + ln[2:])
        if red:
            out("RENDER QA: RED  a document in the package is not shippable; its verdict is in the stanza")
            return 1
        checked = len(qa_lines) - skipped
        qa_summary = ("RENDER QA: GREEN  %d document(s) in the package, verdicts in the stanza" % checked
                      if checked else "RENDER QA: no deliverable checked")
        if skipped:
            qa_summary += "; %d internal document(s) skipped by name (INTERNAL_DOCS)" % skipped
    else:
        qa_summary = "RENDER QA: no deliverable (an .md with its .pdf) under the write surfaces"
    out(qa_summary)

    # 4. the stanza
    found = stanza_findings(stanza_path.read_text(encoding="utf-8"))
    if found:
        out("STANZA: RED  %d open item(s) the stanza itself records done; tag each [DONE <date>, <pointer>]"
            % len(found))
        for f in found:
            out("  " + f)
        return 1
    stanza_line = "STANZA: GREEN  no open item that the stanza records done"
    out(stanza_line)

    # 5. the claims: reported into Verification, never a stop
    claim_lines = claims_step(repo, stanza_path.read_text(encoding="utf-8"), suite_line)
    for ln in claim_lines:
        out(ln)

    # 6. the PR
    title, body = render_pr(repo, [p for p, _b in blocks], stanza,
                            [ontology_line] + [scope_line, cycle_line, suite_line, qa_summary, *[ln[2:] for ln in qa_lines], stanza_line,
                             *claim_lines], base, head, changed)
    out("PR TITLE: " + title)
    out("----- PR BODY -----")
    out(body)
    out("----- END PR BODY -----")
    if body_out:
        Path(body_out).write_text(body, encoding="utf-8", newline="\n")
        out("body written to %s (gh pr edit <n> --title <title> --body-file <it>, on every push)" % body_out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--brief", action="append", required=True, help="the job brief (repeat for several)")
    ap.add_argument("--stanza", required=True, help="the job's stanza shard, relative to the repository root")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--repo", default=str(ROOT))
    ap.add_argument("--body-out", default=None, help="write the PR body here for gh --body-file")
    a = ap.parse_args(argv)
    return closeout(a.repo, a.brief, a.stanza.replace("\\", "/"), base=a.base, head=a.head, body_out=a.body_out)


if __name__ == "__main__":
    sys.exit(main())
