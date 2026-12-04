"""The finding memo: `<stem>.finding.md` beside a deliverable, written before the draft.

In four of the five
graded investigations the frame was reset by the maintainer's read of a draft, after judge rounds had been
spent on text that was then rebuilt. The memo moves that read ahead of the draft: one page that sets the assignment, the
opening hypothesis, what the records show, the shapes the pattern pass found, what changed, and
the candidate leads side by side, with one recommended. The maintainer picks the lead and the memo records
the pick. Lead to finding is his call; nothing here makes it.

    python3 -m wt.checkers.finding_memo <document.md>     # read the memo beside it; exit 1 on a warning

The template is `tools/lt_doc_template/finding_memo.md`; its guidance sits in HTML comments, so an
untouched copy reads as empty. The order of work is the deliverable architecture's section 9b.
Every code here is warn class for a document in general: `tools/deliverable_qa.py` prints them and
the ship verdict never waits on one. A document published before the rule's date and holding no
memo is left alone, so the check adds no standing warning to the packages already shipped.

One briefing ran 33 judge rounds with this
check at WARN, and the front it shipped answered three of the partner's six questions. For a partner
briefing (meta `label=BRIEFING` and a `Prepared for <partner>` line) published on or after
`PARTNER_FROM`, every code is FAIL (`gate_for`), and the memo owes two more things: "The assignment"
is a table, one row per question with its id, the partner's tier and the message it came from
(`assignment`), and the Decision line opens the freeze. Research that lands after the Decision enters
through a `Fold:` line in "Folds after the freeze" (`folds`). The Decision may carry the agreed page
budget, `Pages: 9-11` and `Front: 4` (`budget`).

the partner-briefing rule. The judge's round budget counts by installment (`epochs`;
`wt/checkers/judge.py`): the Decision opens the first, and a `Sent: <version> to <partner> on
YYYY-MM-DD` line closes it and opens the next from the following day (`sent`).
A fold does not open a budget.

The send is not reported ("i will not be informing you when i email
partners, so remove that send logged requirement"). The line that closes an installment had been one only
the maintainer could supply, so open items waited on a report of his own mail. A deliverable is done when it is ready
to send, and the session that makes it ready writes `Ready: <version> for <partner> on YYYY-MM-DD` at its
close-out (`ready`, `closed`). That line closes the installment. A `Sent:` line is still read the same way
where someone chooses to keep one, and nothing asks for it.

The partner editor's question (2026-11-07). The maintainer puts every draft to an outside editor with one prompt:
what matters most that the partner might not know already, most significant first, against what the partner has
always cared about, and what is already reported, by US or overseas newsrooms, against what is new. Three judge
rounds cleared one briefing and that one read reordered it, so a partner briefing published on or after `EDITOR_FROM`
owes the answer before any draft (`editor_bound`, `editor_faults`): the partner's standing interest, a coverage
search reaching past US English press, and candidate leads that separate published, earlier in this series and new.

The desk's standing questions (2026-11-12). A desk thread's open items live in `docs/outreach/desk_threads.csv`, and a
memo says what became of each in a "Desk items" section, one line per open item of its thread: `<ID>: answered (L<n>)`,
`<ID>: advanced (L<n>)` or `<ID>: no advance`, the L numbers being the memo's claim-ledger rows (`desk_items`). The
memo's thread is its meta line's `thread=`, written as the register writes it, or else the one thread whose items it
cites (`memo_thread`); the prose form "Desk item <ID>" counts as a citation (`desk_mentions`). A memo dated on or after
`DESK_FROM`, or one that carries the block, is warned for each open item it leaves unlisted (`desk_items_faults`).
The code is warn class in every gate for its first release.
"""
from __future__ import annotations

import re
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

MEMO_SUFFIX = ".finding.md"
RULE_FROM = "2026-10-05"
PARTNER_FROM = "2026-10-12"        # the memo is a gate for a partner briefing from here
EDITOR_FROM = "2026-11-07"         # the partner editor's question: the memo answers it from here
DESK_FROM = "2026-11-12"           # the Desk items block: a memo lists its thread's open items from here (warn class)
DESK_SECTION = "Desk items"
INTEREST_SECTION = "The partner's standing interest"
REPORTED_SECTION = "Already reported"
_US_ENGLISH = re.compile(r"^\W*(?:us|u\.s\.?|usa|united states|american|english)\b", re.I)
SECTIONS =("The assignment", "The opening hypothesis", "What the records show", "Shapes found",
            "What changed from the opening hypothesis", "Candidate leads", "Recommended lead", "Decision")
OPTIONAL_SECTIONS = ("Folds after the freeze", DESK_SECTION)

_HEADING = re.compile(r"^##\s+(?:\d+\.\s+)?(.+?)\s*$")
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_PUBLISHED = re.compile(r"<!--\s*meta:[^>]*?\bpublished=(\d{4}-\d{2}-\d{2})")
_LABEL = re.compile(r"<!--\s*meta:[^>]*?\blabel=([^;>]+?)\s*(?:;|-->)", re.I)
_PREPARED_FOR = re.compile(r"^\s*\**\s*Prepared for\s+([^·|*\n]+?)\s*(?:[·|]|\*\*|$)", re.M)
_LEAD = re.compile(r"^Lead:[ \t]*(\S.*?)\s*$", re.M)
_DECIDED = re.compile(r"^Decided by:[ \t]*(\S.*?)\s+on\s+(\d{4}-\d{2}-\d{2})\s*$", re.M)
# The date need not end the line, so a trailing quote does not drop a fold.
_FOLD = re.compile(r"^Fold:[ \t]*(\S.*?);\s*decided by\s+(\S.*?)\s+on\s+(\d{4}-\d{2}-\d{2})\b[^\n]*$", re.M | re.I)
_SENT = re.compile(r"^Sent:[ \t]*(\S.*?)\s+on\s+(\d{4}-\d{2}-\d{2})\b[^\n]*$", re.M | re.I)
_READY = re.compile(r"^Ready:[ \t]*(\S.*?)\s+on\s+(\d{4}-\d{2}-\d{2})\b[^\n]*$", re.M | re.I)
_BUDGET = re.compile(r"^(Pages|Front):[ \t]*(\d+(?:\s*-\s*\d+)?)\s*$", re.M | re.I)
_QID = re.compile(r"^Q\d{1,2}$")
_TABLE_RULE = re.compile(r"^\|\s*:?-{3,}")
_MEMO_META = re.compile(r"<!--\s*memo:(.*?)-->", re.S)
_DESK_ID = re.compile(r"\b[A-Z]+-\d{2}\b")
# "Desk item X-01." or "Desk items X-01, X-02 and X-03.", the id free to wrap onto the next line
_MENTION = re.compile(r"\b(?i:desk\s+items?)\s+([A-Z]+-\d{2}\b(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)[A-Z]+-\d{2}\b)*)")
_DESK_LINE = re.compile(r"^[-*]?\s*([A-Z]+-\d{2}):\s*(?:((?i:answered|advanced))\s*\(\s*(L\d+(?:\s*,\s*L\d+)*)\s*\)"
                        r"|((?i:no\s+advance)))\s*\.?$")
DESK_FORM = "'<ID>: answered (L<n>)', '<ID>: advanced (L<n>)' or '<ID>: no advance'"
REGISTER_REL = "docs/outreach/desk_threads.csv"


def memo_path(md_path) -> Path:
    """The memo sits beside the document it is for, named from its stem."""
    md_path = Path(md_path)
    return md_path.parent / (md_path.stem + MEMO_SUFFIX)


def sections(text: str) -> OrderedDict:
    """heading -> body with comments removed, for the memo's known headings, in the order written."""
    out, name, buf = OrderedDict(), None, []
    for ln in _COMMENT.sub("", text).splitlines():
        m = _HEADING.match(ln)
        if m:
            if name is not None:
                out[name] = "\n".join(buf).strip()
            name = m.group(1) if m.group(1) in SECTIONS + OPTIONAL_SECTIONS else None
            buf = []
        elif name is not None:
            buf.append(ln)
    if name is not None:
        out[name] = "\n".join(buf).strip()
    return out


def _data_rows(body: str) -> int:
    rows = [ln for ln in body.splitlines() if ln.strip().startswith("|")]
    return max(0, len([ln for ln in rows if not _TABLE_RULE.match(ln.strip())]) - 1)


def decided(text: str) -> Optional[Tuple[str, str, str]]:
    """(lead, who, date) when the Decision section names a lead with its signer and day, else None."""
    body = sections(text).get("Decision", "")
    lead, by = _LEAD.search(body), _DECIDED.search(body)
    if not (lead and by):
        return None
    return lead.group(1), by.group(1), by.group(2)


def _cells(line: str) -> List[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def assignment(text: str) -> List[Dict[str, object]]:
    """The assignment table's rows, in order: {"id": "Q1", "question": ..., "tier": 1 or None,
    "source": ...}. A row whose first cell is not a question id (Q1, Q2 ...) is not a question;
    [] when the section holds no such table. Pure."""
    body = sections(text).get("The assignment", "")
    rows = [ln for ln in body.splitlines() if ln.strip().startswith("|") and not _TABLE_RULE.match(ln.strip())]
    if len(rows) < 2:
        return []
    head = [h.lower() for h in _cells(rows[0])]

    def col(*names):
        return next((i for i, h in enumerate(head) if h in names), None)
    qi, ti, si = col("q", "id", "question id"), col("tier"), col("source")
    wi = col("question")
    if qi is None:
        return []
    out = []
    for ln in rows[1:]:
        c = _cells(ln)
        get = (lambda i: c[i] if i is not None and i < len(c) else "")
        qid = get(qi).strip("*")
        if not _QID.match(qid):
            continue
        tier = get(ti)
        out.append({"id": qid, "question": get(wi), "tier": int(tier) if tier.isdigit() else None,
                    "source": get(si)})
    return out


def assignment_faults(text: str) -> List[Tuple[str, str]]:
    """What a partner briefing's assignment table lacks: the table itself, a tier (1 = what the partner's
    own text puts first) and a source (the message and its date) on every row, one row per id. Pure."""
    rows = assignment(text)
    if not rows:
        return [("finding_memo_assignment", "'The assignment' holds no table of the partner's questions "
                 "(| Q | Question | Tier | Source |, one row per question: Q1, Q2 ...)")]
    out, seen = [], set()
    for r in rows:
        if r["id"] in seen:
            out.append(("finding_memo_assignment", f"{r['id']} appears twice in the assignment table"))
        seen.add(r["id"])
        if not r["tier"]:
            out.append(("finding_memo_assignment", f"{r['id']} has no tier (1 = what the partner's own text puts first; emphasis inside one item ranks nothing across items)"))
        if not str(r["source"]).strip():
            out.append(("finding_memo_assignment", f"{r['id']} has no source (the partner's message and its date)"))
    return out


def budget(text: str) -> Dict[str, str]:
    """The page budget the Decision records: {"pages": "9-11", "front": "4"}, either key absent when
    the line is. Pure."""
    body = sections(text).get("Decision", "")
    return {m.group(1).lower(): re.sub(r"\s+", "", m.group(2)) for m in _BUDGET.finditer(body)}


def folds(text: str) -> List[Tuple[str, str, str]]:
    """(what, who, date) for every `Fold:` line under "Folds after the freeze", in order. Pure."""
    body = sections(text).get("Folds after the freeze", "")
    return [(m.group(1), m.group(2), m.group(3)) for m in _FOLD.finditer(body)]


def _real_date(day: str) -> bool:
    from datetime import date
    try:
        date.fromisoformat(day)
        return True
    except ValueError:
        return False


def sent(text: str) -> List[Tuple[str, str]]:
    """(what, date) for every `Sent:` line in the memo whose date is a real one, in order: the send of an
    installment (`Sent: v1.2 to the partner on 2026-10-16`). An optional record: no check asks for the
    line. Pure."""
    body = _COMMENT.sub("", text or "")
    return [(m.group(1), m.group(2)) for m in _SENT.finditer(body) if _real_date(m.group(2))]


def ready(text: str) -> List[Tuple[str, str]]:
    """(what, date) for every `Ready:` line in the memo whose date is a real one, in order: the day a
    version was ready to send (`Ready: v1.2 for the desk on 2026-10-16`), written by the session at
    its close-out. Pure."""
    body = _COMMENT.sub("", text or "")
    return [(m.group(1), m.group(2)) for m in _READY.finditer(body) if _real_date(m.group(2))]


def closed(text: str) -> List[Tuple[str, str, str]]:
    """(kind, what, date) for every line that closes an installment, in date order: kind is "ready" or
    "send". One version carrying both lines closes its installment once, on the earlier date. Pure."""
    rows = [("ready", w, d) for w, d in ready(text)] + [("send", w, d) for w, d in sent(text)]
    out, seen = [], set()
    for kind, what, day in sorted(rows, key=lambda r: r[2]):
        version = " ".join(re.sub(r"\s+for\s+", " to ", what, count=1, flags=re.I).lower().split())
        if version in seen:
            continue
        seen.add(version)
        out.append((kind, what, day))
    return out


def sent_faults(text: str) -> List[str]:
    """The `Ready:` and `Sent:` lines whose date is no calendar date (`on 2026-02-30`), so the round
    budget refuses by name instead of crashing or dropping a closed installment. Pure."""
    body = _COMMENT.sub("", text or "")
    hits = sorted(list(_SENT.finditer(body)) + list(_READY.finditer(body)), key=lambda m: m.start())
    return [m.group(0).strip() for m in hits if not _real_date(m.group(2))]


def epochs(text: str) -> List[Tuple[str, str]]:
    """(start date, label) for each installment, in date order: the Decision opens the first and each
    line that closes one (`closed`: a `Ready:` line, or a `Sent:` line where one is kept) opens the next
    from the following day. The judge's round budget counts within the
    last. Folds open none. [] when the memo records no Decision. Pure."""
    from datetime import date, timedelta
    d = decided(text)
    if d is None:
        return []
    out = [(d[2], f"the Decision ({d[1]})")]
    for kind, what, day in closed(text):
        nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        label = f"after the send of {what} on {day}" if kind == "send" else f"after {what} was ready on {day}"
        out.append((nxt, label))
    return sorted(out, key=lambda e: e[0])


def partner(doc_text: str) -> Optional[str]:
    """The partner a briefing is prepared for, when the document is a partner briefing: meta
    `label=BRIEFING` and a `Prepared for <partner>` line. None otherwise. Pure."""
    lab = _LABEL.search(doc_text or "")
    if not lab or lab.group(1).strip().upper() != "BRIEFING":
        return None
    m = _PREPARED_FOR.search(doc_text or "")
    return m.group(1).strip() if m else None


def gated(doc_text: str) -> bool:
    """Whether the partner-briefing gates bind: a partner briefing published on or after
    PARTNER_FROM, or not yet dated. Shipped packages are never failed retroactively. Pure."""
    if partner(doc_text) is None:
        return False
    m = _PUBLISHED.search(doc_text or "")
    return m is None or m.group(1) >= PARTNER_FROM


def from_editor_date(doc_text: str) -> bool:
    """Whether a document carries a publication date on or after EDITOR_FROM. Pure."""
    m = _PUBLISHED.search(doc_text or "")
    return m is not None and m.group(1) >= EDITOR_FROM


def editor_bound(doc_text: str) -> bool:
    """Whether a document owes the editor's question: a partner briefing published on or after EDITOR_FROM, or
    not yet dated. Shipped packages are never failed retroactively. Pure."""
    if partner(doc_text) is None:
        return False
    return _PUBLISHED.search(doc_text or "") is None or from_editor_date(doc_text)


def _named_section(text: str, name: str) -> str:
    """The body of one `##` section with comments removed, '' when it is absent or holds only comments. Pure."""
    out, inside = [], False
    for ln in _COMMENT.sub("", text).splitlines():
        m = _HEADING.match(ln)
        if m:
            inside = m.group(1) == name
        elif inside:
            out.append(ln)
    return "\n".join(out).strip()


def _table_rows(body: str) -> List[List[str]]:
    """A section's table as cell lists, header first, the rule row left out. Pure."""
    return [_cells(ln) for ln in body.splitlines()
            if ln.strip().startswith("|") and not _TABLE_RULE.match(ln.strip())]


def editor_faults(text: str) -> List[Tuple[str, str]]:
    """What a memo lacks against the partner editor's question: the partner's standing interest; a coverage search
    reaching past US English press, since reports in the place itself are the ones a desk misses; and candidate
    leads that keep published, earlier in this series and new apart on every row. Pure."""
    out: List[Tuple[str, str]] = []
    if not _named_section(text, INTEREST_SECTION):
        out.append(("finding_memo_interest", f"section {INTEREST_SECTION!r} is missing or empty: what this partner has "
                    "always cared about, in the maintainer's words; the leads are ranked against it"))
    reported = _table_rows(_named_section(text, REPORTED_SECTION))[1:]
    if len(reported) < 2 or all(_US_ENGLISH.match(r[0]) for r in reported if r):
        out.append(("finding_memo_reported", f"section {REPORTED_SECTION!r} needs one row per region or language "
                    "searched, at least two, one of them past US English press (the local language of each place "
                    "in the story, overseas newsrooms)"))
    leads = _table_rows(sections(text).get("Candidate leads", ""))
    head = [h.lower() for h in leads[0]] if leads else []

    def col(prefix):
        return next((i for i, h in enumerate(head) if h.startswith(prefix)), None)
    wanted = {"Published": col("published"), "Earlier in this series": col("earlier"), "New here": col("new here")}
    missing = [k for k, i in wanted.items() if i is None]
    if missing:
        out.append(("finding_memo_history", "the candidate leads table has no column for " + ", ".join(missing)))
    else:
        for row in leads[1:]:
            blank = [k for k, i in wanted.items() if i is not None and (i >= len(row) or not row[i].strip())]
            if blank:
                out.append(("finding_memo_history", f"lead {row[0]} leaves {', '.join(blank)} blank; write 'nothing' "
                            "where there is nothing"))
    return out


def candidate_leads(text: str) -> List[List[str]]:
    """The candidate leads table's data rows as cell lists, the header and rule rows left out. Pure."""
    return _table_rows(sections(text).get("Candidate leads", ""))[1:]


def memo_meta(text: str) -> Dict[str, str]:
    """The memo's meta line, `<!-- memo: deliverable=...; thread=...; date=... -->`, as a dict. Pure."""
    m = _MEMO_META.search(text or "")
    if not m:
        return {}
    pairs = (part.split("=", 1) for part in m.group(1).split(";") if "=" in part)
    return {k.strip().lower(): v.strip() for k, v in pairs}


def _desk_lines(text: str) -> List[str]:
    return [ln.strip() for ln in _named_section(text, DESK_SECTION).splitlines() if ln.strip()]


def desk_items(text: str) -> "OrderedDict[str, Tuple[str, List[str]]]":
    """The Desk items block: id -> (status, ledger rows), status one of answered, advanced, no advance, in the
    order written. A line not in the form is left out here and named by `desk_items_faults`. Pure."""
    out: "OrderedDict[str, Tuple[str, List[str]]]" = OrderedDict()
    for ln in _desk_lines(text):
        m = _DESK_LINE.match(ln)
        if m:
            status = " ".join((m.group(2) or m.group(4)).lower().split())
            out[m.group(1)] = (status, re.findall(r"L\d+", m.group(3) or ""))
    return out


def desk_mentions(text: str) -> List[str]:
    """The desk ids the memo's prose cites in the form "Desk item <ID>" or "Desk items <ID>, <ID> and <ID>", a line
    break allowed before an id, in first-seen order. Bare and parenthesised ids are not citations. Pure."""
    seen: List[str] = []
    for m in _MENTION.finditer(_COMMENT.sub("", text or "")):
        for rid in _DESK_ID.findall(m.group(1)):
            if rid not in seen:
                seen.append(rid)
    return seen


def _norm(name: str) -> str:
    return " ".join((name or "").split()).casefold()


def _cited_threads(text: str, rows) -> List[str]:
    by_id = {r["id"]: r["thread"] for r in rows}
    out: List[str] = []
    for rid in list(desk_items(text)) + desk_mentions(text):
        t = by_id.get(rid)
        if t and t not in out:
            out.append(t)
    return out


def memo_thread(text: str, rows) -> Optional[str]:
    """The register thread a memo belongs to: its meta `thread=` when that names one (case and spacing ignored), else
    the one thread whose items it cites, else None. `rows` are desk_threads.csv rows (id, thread, status). Pure."""
    name = _norm(memo_meta(text).get("thread", ""))
    if name:
        for r in rows:
            if _norm(r["thread"]) == name:
                return r["thread"]
    cited = _cited_threads(text, rows)
    return cited[0] if len(cited) == 1 else None


def desk_bound(text: str) -> bool:
    """Whether the Desk items rule binds a memo: its meta date is on or after DESK_FROM, or its Desk items section
    holds a line. Memos shipped before the rule are left alone. Pure."""
    day = memo_meta(text).get("date", "")
    return bool(_desk_lines(text)) or (_real_date(day) and day >= DESK_FROM)


def register_rows(path=None) -> List[Dict[str, str]]:
    """The desk register's rows (docs/outreach/desk_threads.csv); [] when the file is absent. I/O."""
    import csv
    if path is None:
        from wt.paths import ROOT
        path = ROOT / REGISTER_REL
    path = Path(path)
    if not path.is_file():
        return []
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def desk_items_faults(text: str, rows=None) -> List[Tuple[str, str]]:
    """What a bound memo's Desk items block lacks against the register: a thread it can be read against, a line in
    the form for each entry, no entry outside its thread, and one line for every open item of the thread. Warn
    class. `rows` defaults to the live register, read only when the memo is bound."""
    if not desk_bound(text):
        return []
    rows = register_rows() if rows is None else rows
    thread = memo_thread(text, rows)
    code = "finding_memo_desk_items"
    if thread is None:
        name = memo_meta(text).get("thread", "")
        cited = _cited_threads(text, rows)
        why = (f"cites desk items of {len(cited)} threads ({', '.join(cited)})" if cited
               else "cites no desk item")
        return [(code, f"thread {name!r} is not a thread in {REGISTER_REL} and the memo {why}: write the thread's "
                 "name as the register writes it")]
    out: List[Tuple[str, str]] = []
    for ln in _desk_lines(text):
        if not _DESK_LINE.match(ln):
            out.append((code, f"line {ln!r} in {DESK_SECTION} is not in the form {DESK_FORM}"))
    mine = [r for r in rows if r["thread"] == thread]
    ids = {r["id"] for r in mine}
    listed = desk_items(text)
    for rid in listed:
        if rid not in ids:
            out.append((code, f"{rid} in {DESK_SECTION} is not an item of {thread!r} in {REGISTER_REL}"))
    missing = [r["id"] for r in mine if r["status"] == "open" and r["id"] not in listed]
    if missing:
        out.append((code, f"the {DESK_SECTION} block leaves {len(missing)} open item{'' if len(missing) == 1 else 's'} "
                    f"of {thread!r} unlisted: {', '.join(missing)} (one line each: {DESK_FORM})"))
    return out


def load(md_path) -> Optional[str]:
    """The memo's text beside a document, or None when there is none. I/O."""
    p = memo_path(md_path)
    return p.read_text(encoding="utf-8") if p.is_file() else None


def check(text: str, partner_briefing: bool = False, editor: bool = False) -> List[Tuple[str, str]]:
    """Every warning as (code, message); [] means the memo is whole and the lead is picked. A partner
    briefing's memo also owes the assignment table (`assignment_faults`), and from EDITOR_FROM the answer to
    the partner editor's question (`editor_faults`)."""
    got = sections(text)
    out = []
    for name in SECTIONS:
        if name == "Decision":
            continue
        if name not in got:
            out.append(("finding_memo_section", f"section {name!r} is missing"))
        elif name == "Candidate leads":
            if _data_rows(got[name]) == 0:
                out.append(("finding_memo_no_leads", "the candidate leads table has no row: rank at least one finding "
                            "by evidence, novelty and consequence"))
        elif name == "Shapes found":
            if _data_rows(got[name]) == 0:
                out.append(("finding_memo_section", f"section {name!r} is empty"))
        elif name == "The assignment":
            prose = [ln for ln in got[name].splitlines() if ln.strip() and not ln.strip().startswith("|")]
            if _data_rows(got[name]) == 0 and not prose:      # the template's bare table header is not content
                out.append(("finding_memo_section", f"section {name!r} is empty"))
        elif not got[name]:
            out.append(("finding_memo_section", f"section {name!r} is empty"))
    if partner_briefing:
        out.extend(assignment_faults(text))
    if editor:
        out.extend(editor_faults(text))
    if decided(text) is None:
        out.append(("finding_memo_undecided", "no lead is recorded with its signer and date (Lead: <n>, Decided by: "
                    "<who> on <YYYY-MM-DD>): the maintainer picks the lead before the draft is written"))
    return out


def applies(doc_text: str) -> bool:
    """Whether a document with no memo owes one: published on or after the rule's date, or undated."""
    m = _PUBLISHED.search(doc_text or "")
    return m is None or m.group(1) >= RULE_FROM


def check_for(md_path, doc_text: str, register=None) -> List[Tuple[str, str]]:
    """The warnings for a document: its memo's, with its Desk items faults against `register` (the live register
    when None), or that it has none when the rule covers it."""
    memo = memo_path(md_path)
    if memo.is_file():
        text = memo.read_text(encoding="utf-8")
        return check(text) + desk_items_faults(text, register)
    if applies(doc_text):
        return [("finding_memo_missing", f"no finding memo beside {Path(md_path).name} "
                 f"(tools/lt_doc_template/finding_memo.md; the architecture's section 9b, step 2)")]
    return []


def gate_for(md_path, doc_text: str, register=None) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """(fails, warns) for a document. A partner briefing under PARTNER_FROM owes a memo with the
    assignment table and the Decision, and every code is a FAIL but the Desk items one, a warning in its
    first release; any other document gets `check_for`'s warnings, unchanged."""
    if not gated(doc_text):
        return [], check_for(md_path, doc_text, register)
    memo = load(md_path)
    if memo is None:
        return [("finding_memo_missing", f"no finding memo beside {Path(md_path).name}: a partner briefing "
                 f"is drafted from one (tools/lt_doc_template/finding_memo.md; the architecture's section 9b)")], []
    return (check(memo, partner_briefing=True, editor=editor_bound(doc_text)),
            desk_items_faults(memo, register))


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python3 -m wt.checkers.finding_memo <document.md>")
        return 2
    doc = Path(argv[0])
    warns = check_for(doc, doc.read_text(encoding="utf-8") if doc.is_file() else "")
    for code, msg in warns:
        print(f"WARN {code}: {msg}")
    if warns:
        return 1
    memo = memo_path(doc)
    if memo.is_file():
        lead, who, day = decided(memo.read_text(encoding="utf-8")) or ("", "", "")
        print(f"{memo.name}: lead {lead}, decided by {who} on {day}")
    else:
        print(f"{doc.name}: published before {RULE_FROM} and holds no memo; nothing owed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
