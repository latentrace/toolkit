#!/usr/bin/env python3
"""The report a Tier 1 or 2 leg hands back: each item names its speaker, carries a quotation found on
its held page, and paraphrases nothing.

    python3 tools/loops/leg_report.py contract [--save-to work/<job>/legs/<leg_id>.md]
    python3 tools/loops/leg_report.py check <report.csv|report.md> [--root <dir>] [--out <verdicts.csv>]
                                            [--jev] [--flip <flip report>]
                                            [--terms "<a>,<b>" [--held-dir <dir>]]

Why. A known-answer probe proves a leg finds a planted record, and a quotation check proves a span
is on its page. Neither reads who a paraphrase says is speaking: a paraphrase can present a trade-press
sentence as "the indictment's allegation", or rest an item on a search excerpt, and the paraphrase is
the one part of the reading done by the cheaper model. That matters more as more of the reading goes
to cheaper models in a fan-out.

So a leg returns no paraphrase. Each item gives the page it read (`held_copy`, `page`), what kind of
page it is (`page_kind`), who asserts the quotation there (`speaker`, `speaker_name`) and the quotation
copied from the held copy. The session writes the claim from the held page. This check is Tier 0 and
raises only, on the rule the model-routing rule's Jev amendment set for a decision model:

  REFUSED  the item cannot be adopted as reported: a field blank or outside its vocabulary, the held
           copy missing, the quotation not on it or on another page than the one named, or the
           speaker `record` on a `report` page (a press page speaks as its outlet, or as a party it
           quotes; it never speaks as the record it reports). A report with a paraphrase, summary
           or claim column is refused whole.
  REVIEW   the speaker reads against the page: `quoted` with no quotation marks around the span,
           or `outlet` with the span inside them; with `--jev`, a decision model that names another
           speaker at ESCALATE or above, or gives the declared speaker less than FLOOR.
  OK       the declared speaker is consistent with the page. It is not confirmed: the session reads
           the speaker on the held page before it adopts the item (Tier 3).

The attestation. After the csv the reply carries a fenced `attest`
block: `probe: hit|miss <probe id>` and two `spot: <held copy> p<page> "<span>"` lines, spans the leg
re-read on their pages. A report with no block, a missed probe, fewer than two distinct spots, a line
the contract does not name, or a spot not on its page (the items' test) is VOID: every item REFUSED.
An item whose held copy is a counterfactual copy (tools/loops/counterfactual.py) is raised to REVIEW:
the probe's answer is never a claim.

The premise checks (which says when a session runs them;
both opt-in flags). `--terms` is Tier 0 and needs no second run: for each term the hypotheses name, it lists the
held copies that carry the term where no item's quotation does (`--held-dir` adds pages the report never
cited). `--flip` reads a second report of the same leg, run with its premise line removed or inverted and
nothing else changed, against this one, passage by passage. A passage only this report returned is raised
to REVIEW; a passage only the flip returned is listed by id for the session to read. The report is VOID,
as for a missed probe, when the flip run is itself void or cannot be read, or when the two overlap under
FLIP_FLOOR. Agreement clears nothing, and a term on no held copy says nothing of a page not held. Which
difference is material to the hypothesis is the session's reading (Tier 3); these checks only list them.

Nothing here lowers a verdict, and a low model probability clears nothing. The page text is fetched
content, so only item ids, verdicts and reasons reach stdout and the verdict file; the quotation and
the page never do. `--jev` sends the quotation and the page text around it, and nothing the leg
decided, to TypeSafe (wt.decide.client, the pinned model) and logs a hash of it, never the text. The
key is vaulted, so the keyboard runs it as `py -3.13 tools/lt.py run -- py -3.13
tools/loops/leg_report.py check <report> --jev`.

The saved report. Three reading legs left empty transcripts, so the
check had nothing to read. The contract's first rule names the file the leg writes its report to
(`--save-to`, which the brief supplies), and `check` on a named path with no file, or an empty one,
prints a VOID line naming the path: nothing is adopted and no zero is drawn from it. A page with no
text layer goes to an image first (tools/page_map.py images); a page the leg still could not read is
an `unread:` attest line, which voids nothing and is printed as a page no zero may rest on.

Exit 0 when no item is REFUSED, 1 when one is or the report is void, 2 when the report cannot be
read (a missing or empty saved report among them, printed as VOID). Stdlib and wt only;
ASCII stdout.
"""
import argparse
import csv
import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wt.checkers.quotes import Corpus, norm  # noqa
from wt.paths import ROOT  # noqa

COLUMNS = ("item", "url", "held_copy", "page", "page_kind", "speaker", "speaker_name", "quotation")
REQUIRED = ("item", "url", "held_copy", "page_kind", "speaker", "speaker_name", "quotation")
OVERFLOW = "_overflow"                 # a row's count of cells past the header (read_report sets it)
PAGE_KINDS = {
    "record": "the document itself: a filing, a register entry, a court record, a speaker's own post",
    "report": "a page that reports on something: press, a blog, a database's summary of a record",
}
SPEAKERS = {
    "record": "the document asserts it as its own content (only on a record page)",
    "quoted": "the page quotes a party saying it; speaker_name names that party",
    "outlet": "the page's own words; speaker_name names the outlet or author",
}
FORBIDDEN_COLUMNS = ("paraphrase", "summary", "gist", "claim", "finding", "characterization")
VERDICTS = ("OK", "REVIEW", "REFUSED")
OPEN_MARKS = "“«„"      # left double quote, left guillemet, low double quote
CLOSE_MARKS = "”»"           # right double quote, right guillemet
WINDOW = 400                           # characters searched either side of a span for its marks
ESCALATE = 0.5
FLOOR = 0.30                           # below this for the leg's own
                                       # speaker, the model doubts it even when its answer splits
JEV_QID = "speaker"
JEV_BEFORE, JEV_AFTER = 600, 300

CONTRACT = """\
> Leg report contract (tools/loops/leg_report.py).
> Save the report first: write the items block and the attest block below to the file
> SAVE_TO before you reply, then reply with the same text. The session checks
> that file, and a report that lives only in a reply can be lost.
> Return the report as one fenced items block. An item is these eight lines in this order, with a
> blank line between items:
>   ```items
>   item: <the item's id>
>   url: <the address you read it at>
>   held_copy: <the path of the copy you saved>
>   page: <the page the quotation is on; leave the value empty if the copy has no pages>
>   page_kind: <record or report>
>   speaker: <record, quoted or outlet>
>   speaker_name: <who>
>   quotation: <the passage, copied exactly; it may run over several lines>
>   ```
> - Write each value as it stands on the page: no quotation marks added around it, no doubled or
>   escaped marks inside it, no commas to avoid. The quotation ends where the next `item:` line
>   begins. This is not csv.
> - page_kind: record (the document itself: a filing, a register entry, a court record, a speaker's
>   own post) or report (press, a blog, a database's summary of a record).
> - speaker, who asserts the quotation on that page: record (the document itself, only on a record
>   page), quoted (a party the page quotes; speaker_name names it) or outlet (the page's own words;
>   speaker_name names the outlet or author). An outlet reporting an indictment's content in its
>   own words is outlet, not record and not quoted.
> - quotation: copied exactly from the held copy.
> - No paraphrase, summary or characterization of any item, in the block or around it. The session
>   reads the page and writes the claim; `leg_report.py check` refuses a report that carries one.
> - A held PDF page with no text layer (`python3 tools/page_map.py card <pdf>` warns "no text
>   layer"): render it with `python3 tools/page_map.py images <pdf> --out <folder>` and read the
>   page image. Where you cannot, add `unread: <held copy> p<pages> <why>` to the attest block.
>   An unread page is never a zero.
> - After the items block, one fenced attest block, nothing else in it:
>   ```attest
>   probe: hit <probe id>
>   spot: <held copy> p<page> "<span copied from that page>"
>   spot: <held copy> p<page> "<span copied from that page>"
>   ```
>   probe: whether the planted known answer came back, `hit` or `miss` (a miss voids the report;
>   report it as a miss all the same). When the brief plants no probe, write `probe: none`; such a
>   report supports no zero. spot: two spans you re-read on their held pages after
>   writing the items. On a held copy with no page marks, write `p` alone. `check` voids a report
>   with no attest block, a missed probe, or a spot not on its page."""

SAVE_TO_DEFAULT = "work/<job>/legs/<leg_id>.md"
_SAVE_TO = "SAVE_TO"
CONTRACT_TEMPLATE = CONTRACT


def contract_text(save_to=None):
    """The contract a leg prompt carries, naming the file the leg saves its report to: the path the brief
    supplies, or the house form with its placeholders when it gives none."""
    return CONTRACT_TEMPLATE.replace(_SAVE_TO, "`%s`" % (save_to or SAVE_TO_DEFAULT))


CONTRACT = contract_text()

ATTEST_FENCE = "attest"
SPOTS_REQUIRED = 2


class ReportError(ValueError):
    """The report cannot be read as a leg report."""


ITEMS_FENCE = "items"
_ITEM_START = re.compile(r"^item:[ \t]*(.*)$", re.I)
_FIELD_LINE = re.compile(r"^([a-z_]+):[ \t]?(.*)$", re.I)


def _items_body(text):
    """The text of a reply's items block, or None when it has none. The report's own attest block
    follows the items block, so the block runs to the last bare fence before the last attest fence.
    A fence a quotation copies from its page, an attest fence included, comes earlier and stays
    quotation: bounding the block at the first attest fence would cut a quoted one and drop every
    item after it."""
    start = re.search(r"^```%s[ \t]*\n" % ITEMS_FENCE, text, re.M)
    if not start:
        return None
    rest = text[start.end():]
    attests = list(re.finditer(r"^```%s[ \t]*$" % ATTEST_FENCE, rest, re.M))
    scope = rest[:attests[-1].start()] if attests else rest
    closes = list(re.finditer(r"^```[ \t]*$", scope, re.M))
    return scope[:closes[-1].start()] if closes else scope


def _read_items(body):
    """The rows of an items block: one `key: value` line a field, the fields in
    contract order, and the quotation last, raw, running to the next `item:` line. Nothing is quoted or
    escaped, so a passage with quotation marks or commas in it cannot shift a row or take the next one
    with it, which five of six Haiku legs did in csv. A short value wrapped whole in one pair of marks
    or backticks loses them; the quotation is never touched."""
    rows, row, in_quote = [], None, False
    for line in body.split("\n"):
        start = _ITEM_START.match(line)
        if start and start.group(1).strip():
            row = dict.fromkeys(COLUMNS, "")
            row["item"] = start.group(1).strip()
            rows.append(row)
            in_quote = False
            continue
        if row is None:
            continue
        if in_quote:
            row["quotation"] += "\n" + line
            continue
        field = _FIELD_LINE.match(line)
        if not field:
            continue
        key, value = field.group(1).lower(), field.group(2)
        if key in FORBIDDEN_COLUMNS:
            raise ReportError("the report carries %s: a leg reports quotations, never a paraphrase" % key)
        if key == "quotation":
            row["quotation"], in_quote = value, True
        elif key in COLUMNS:
            value = value.strip()
            if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'`":
                value = value[1:-1].strip()
            row[key] = value
    if not rows:
        raise ReportError("the report has no item: an items block holds `item:` lines")
    for row in rows:
        row["quotation"] = row["quotation"].strip()
    return rows


def read_report(text):
    """The rows of a leg report: the items block of a reply (the contract since 2026-11-10), or a csv
    file or fenced csv block (the contract before it, still read). Refuses a csv whose header lacks a
    contract column, and either form when it carries a paraphrase field."""
    text = text.replace("\r\n", "\n")         # a report saved on a local machine is CRLF
    # The outer form is the one that opens first. A csv fence inside an items quotation, or an items
    # fence inside a csv cell, is quoted text, so the csv search does not run first.
    if re.match(r"item:[ \t]*\S", text.lstrip(), re.I):
        return _read_items(text)              # a bare items file
    m = re.search(r"^```csv[ \t]*\n(.*?)^```", text, re.S | re.M)
    items_at = re.search(r"^```%s[ \t]*\n" % ITEMS_FENCE, text, re.M)
    if items_at and (not m or items_at.start() < m.start()):
        return _read_items(_items_body(text))
    body = m.group(1) if m else text
    reader = csv.DictReader(io.StringIO(body))
    header = [h.strip().lower() for h in (reader.fieldnames or [])]
    banned = [h for h in header if h in FORBIDDEN_COLUMNS]
    if banned:
        raise ReportError("the report carries %s: a leg reports quotations, never a paraphrase"
                          % ", ".join(banned))
    missing = [c for c in COLUMNS if c not in header]
    if missing:
        raise ReportError("the report header lacks %s" % ", ".join(missing))
    rows = []
    for raw in reader:
        # a cell with an unquoted comma shifts the columns, and the csv reader
        # hands the cells past the header back as a list under None. A Haiku leg sent such a row and the
        # line below raised AttributeError, so the check stopped with no verdict on any row.
        overflow = raw.pop(None, None)
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if overflow:
            row[OVERFLOW] = str(len(overflow))
        if any(row.values()):
            rows.append(row)
    return rows


def _short(value, limit=40):
    """A value the leg wrote, cut to `limit` characters before it is echoed: a leg read fetched pages."""
    value = str(value)
    return value if len(value) <= limit else value[:limit] + "..."


def _pages(cell):
    """The page numbers a `page` cell names ("3", "3-4", "p. 3"), or None when it names none."""
    nums = [int(n) for n in re.findall(r"\d+", cell or "")]
    if not nums:
        return None
    return set(range(min(nums), max(nums) + 1))


def inside_marks(raw, start, end, window=WINDOW):
    """True when the span raw[start:end] sits between quotation marks in its paragraph. Straight
    double quotes count by parity; typographic quotes and guillemets by the nearest one before and
    after. A paragraph ends at a blank line."""
    para_start = raw.rfind("\n\n", max(0, start - window), start)
    para_start = max(0, start - window) if para_start < 0 else para_start + 2
    para_end = raw.find("\n\n", end, end + window)
    para_end = min(len(raw), end + window) if para_end < 0 else para_end
    before, span, after = raw[para_start:start], raw[start:end], raw[end:para_end]
    if span and span[0] in '"' + OPEN_MARKS and span[-1] in '"' + CLOSE_MARKS:
        return True
    if before.count('"') % 2 == 1 and '"' in after:
        return True
    last_open = max(before.rfind(c) for c in OPEN_MARKS)
    last_close = max(before.rfind(c) for c in CLOSE_MARKS)
    if last_open > last_close and any(c in after for c in CLOSE_MARKS):
        return True
    return False


def _resolve(held, report_dir, root):
    p = Path(held)
    for base in ([] if p.is_absolute() else [report_dir, root]):
        cand = (base / p).resolve()
        if cand.is_file():
            return cand
    return p if p.is_absolute() and p.is_file() else None


_CF = None


def _counterfactual_marked(path):
    """True when the held copy is a counterfactual copy (tools/loops/counterfactual.py, loaded by
    path on first use: that module loads this one)."""
    global _CF
    if _CF is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("counterfactual",
                                                      Path(__file__).resolve().parent / "counterfactual.py")
        _CF = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_CF)
    return _CF.is_marked(path)


def _on_page(path, span, page_cell):
    """(raw text, hit, reason): the span located on the held copy, and the reason it is refused, or
    None. Shared by the items and the attest block's spots, so both meet the same test."""
    corpus = Corpus([path])
    raw = corpus.files[0][1]
    hit = corpus.locate(span)
    if hit is None:
        return raw, None, "quotation not on the held copy"
    named = _pages(page_cell)
    if named and hit.pages:
        found = set(range(hit.pages[0], hit.pages[1] + 1))
        if not found & named:
            return raw, hit, ("quotation is on page %s, not the page named"
                              % "-".join(str(n) for n in hit.pages))
    return raw, hit, None


def check_rows(rows, report_dir, root):
    """One verdict per row: {item, verdict, reasons, path, start, end}. Pure apart from reading each
    held copy; the start and end offsets are kept for the --jev pass and never printed."""
    out, seen = [], set()
    for row in rows:
        item = _short(row.get("item") or "(no item id)")
        reasons, refuse, path, start, end = [], False, None, None, None
        blank = [c for c in REQUIRED if not row.get(c)]
        if blank:
            reasons.append("blank: %s" % ", ".join(blank))
            refuse = True
        if row.get(OVERFLOW):
            reasons.append("%s cell(s) past the header: a cell with a comma in it is not quoted, so "
                           "the columns shifted" % row[OVERFLOW])
            refuse = True
        if item in seen:
            reasons.append("item id repeated")
            refuse = True
        seen.add(item)
        kind, speaker = row.get("page_kind", "").lower(), row.get("speaker", "").lower()
        if kind and kind not in PAGE_KINDS:
            reasons.append("page_kind %r is not record or report" % _short(kind))
            refuse = True
        if speaker and speaker not in SPEAKERS:
            reasons.append("speaker %r is not record, quoted or outlet" % _short(speaker))
            refuse = True
        if speaker == "record" and kind == "report":
            reasons.append("speaker 'record' on a report page: a report speaks as its outlet, or as a "
                           "party it quotes, never as the record it reports")
            refuse = True
        if row.get("held_copy"):
            path = _resolve(row["held_copy"], report_dir, root)
            if path is None:
                reasons.append("held copy not found")
                refuse = True
        if path is not None and _counterfactual_marked(path):
            # the probe's answer is never a claim
            reasons.append("held copy is a counterfactual copy: a probe item, never adopted "
                           "(tools/loops/counterfactual.py check reads it)")
        if path is not None and row.get("quotation"):
            raw, hit, why = _on_page(path, row["quotation"], row.get("page", ""))
            if hit is None:
                reasons.append(why)
                refuse = True
            else:
                start, end = hit.start, hit.end
                if why:
                    reasons.append(why)
                    refuse = True
                marked = inside_marks(raw, start, end)
                if speaker == "quoted" and not marked:
                    reasons.append("speaker 'quoted' but no quotation marks around the span: the "
                                   "page may be speaking in its own words")
                elif speaker == "outlet" and marked:
                    reasons.append("speaker 'outlet' but the span is inside quotation marks: name "
                                   "the party it quotes")
        verdict = "REFUSED" if refuse else ("REVIEW" if reasons else "OK")
        out.append({"item": item, "verdict": verdict, "reasons": reasons, "path": path,
                    "start": start, "end": end, "row": row})
    return out


# The attestation. Intelligent AI
# Delegation (arXiv 2602.11865) has the delegator check the delegate's checking through attestations.
# The leg states whether its known-answer probe came back and names two spans it re-read on their held
# pages; this check reads the spots against the pages, as it reads the items.
_ATTEST_BLOCK = re.compile(r"^```" + ATTEST_FENCE + r"[ \t]*\n(.*?)^```", re.S | re.M)
_PROBE_LINE = re.compile(r"^probe:\s*(\S+)\s+(\S.*?)\s*$", re.I)
# A task with no planted probe: `probe: none`, with an optional reason.
# It voids nothing, and the check prints that such a report supports no zero (the model-routing rule's second control).
_PROBE_NONE = re.compile(r"^probe:\s*none\b\s*(.*?)\s*$", re.I)
NO_PROBE_NOTE = ("NOTE    no probe planted (probe: none): this report supports no zero, so a 'none found' "
                 "in it is not a finding")
# The page is optional: a bare `p` or no page at all is read as no page named,
# which passes on a held copy with no page marks and voids a spot on one that marks its pages.
# `unread: <held copy> p<pages> <why>`, a page the leg could not read
_UNREAD_LINE = re.compile(r"^unread:\s*(.+?)\s+p\.?\s*(\d+(?:\s*-\s*\d+)?(?:\s*,\s*\d+(?:\s*-\s*\d+)?)*)"
                          r"(?:\s+(.*?))?\s*$", re.I)
_SPOT_LINE = re.compile(r'^spot:\s*(.+?)(?:\s+p\.?\s*(\d+(?:\s*-\s*\d+)?)?)?\s+"(.+)"\s*$', re.I)


def read_attest(text):
    """The attest block of a leg's reply as {probes: [(result, id)], spots: [(held, page, span)],
    unread: n, unread_pages: [(held, pages, why)]}, or None when the reply carries none (a bare csv report carries none)."""
    # the last one: the report's own block follows its items, and one a quotation copies comes earlier
    blocks = list(_ATTEST_BLOCK.finditer(text.replace("\r\n", "\n")))
    if not blocks:
        return None
    m = blocks[-1]
    out = {"probes": [], "spots": [], "unread": 0, "unread_pages": []}
    for line in m.group(1).splitlines():
        s = line.strip()
        if not s:
            continue
        nm, pm, sm = _PROBE_NONE.match(s), _PROBE_LINE.match(s), _SPOT_LINE.match(s)
        um = None if (nm or pm or sm) else _UNREAD_LINE.match(s)
        if um:
            out["unread_pages"].append((um.group(1).strip(), re.sub(r"\s+", "", um.group(2)),
                                        (um.group(3) or "").strip()))
        elif nm:
            out["probes"].append(("none", nm.group(1)))
        elif pm:
            out["probes"].append((pm.group(1).lower(), pm.group(2)))
        elif sm:
            # a leg that writes its span as a JSON string escapes its quotation marks; the page has none
            out["spots"].append((sm.group(1).strip(), sm.group(2) or "",
                                 sm.group(3).replace('\\"', '"')))
        else:
            out["unread"] += 1
    return out


def check_attest(attest, report_dir, root):
    """The reasons the report is void, or [] when its attestation holds. A spot meets the items' test:
    its held copy found, its span on it and on the page named. No span is ever put in a reason."""
    if attest is None:
        return ["no attest block: a leg attests its probe and two spot-checked spans "
                "(leg_report.py contract)"]
    reasons = []
    if attest["unread"]:
        reasons.append("%d attest line(s) the contract does not name: the block carries a probe line, "
                       "spot lines and unread lines only" % attest["unread"])
    if len(attest["probes"]) != 1:
        reasons.append("the attest block names %d probe lines, not one" % len(attest["probes"]))
    else:
        result, probe_id = attest["probes"][0]
        if result == "miss":
            reasons.append("probe %s missed: the report is void and the work escalates a tier"
                           % _short(probe_id))
        elif result not in ("hit", "none"):
            reasons.append("probe result %r is not hit, miss or none" % _short(result))
    distinct = {(held, " ".join(span.lower().split())) for held, _p, span in attest["spots"]}
    if len(distinct) < SPOTS_REQUIRED:
        reasons.append("%d distinct spot-checked span(s), not %d" % (len(distinct), SPOTS_REQUIRED))
    for k, (held, page, span) in enumerate(attest["spots"], 1):
        path = _resolve(held, report_dir, root)
        if path is None:
            reasons.append("spot %d: held copy not found" % k)
            continue
        _raw, hit, why = _on_page(path, span, page)
        if why:
            reasons.append("spot %d: %s" % (k, why.replace("quotation", "span")))
        elif not page and hit.pages:
            reasons.append("spot %d: no page named on a held copy that marks its pages" % k)
    return reasons


def void_report(verdicts, reasons):
    """Every item REFUSED: a void report has nothing to adopt. Raises only."""
    for v in verdicts:
        v["reasons"].append("report void: " + "; ".join(reasons))
        v["verdict"] = "REFUSED"
    return verdicts


# The second read. The AIdas workshop
# (IRE AccessFest 2026) asks one information need in several framings and reads the deltas. Measured on
# one retrieval leg.
FLIP_PAD = 100                         # characters: two runs quote one sentence differently, or its neighbour
FLIP_FLOOR = 0.5                       # the lowest overlap of any two runs of that leg, any model, was 0.62


def _chains(spans, pad):
    """Spans (start, end, side, verdict) on one held copy, chained when they lie within pad characters."""
    chain, reach = [], -1
    for span in sorted(spans, key=lambda s: s[:2]):
        if chain and span[0] > reach + pad:
            yield chain
            chain, reach = [], -1
        chain.append(span)
        reach = max(reach, span[1])
    if chain:
        yield chain


def flip_compare(main, flip, pad=FLIP_PAD):
    """Two reports' verdicts read against each other, passage by passage. A passage is a chain of located
    spans on one held copy. Returns {both, n_main_only, n_flip_only, overlap, main_only, flip_only}, the last
    two the verdicts in the passages one report alone returned. Overlap is 1.0 when neither located any."""
    by_copy = {}
    for side, verdicts in (("main", main), ("flip", flip)):
        for v in verdicts:
            if v["start"] is not None:
                by_copy.setdefault(str(v["path"]), []).append((v["start"], v["end"], side, v))
    out = {"both": 0, "n_main_only": 0, "n_flip_only": 0, "main_only": [], "flip_only": []}
    for spans in by_copy.values():
        for chain in _chains(spans, pad):
            sides = {s[2] for s in chain}
            if len(sides) == 2:
                out["both"] += 1
            else:
                side = sides.pop()
                out["n_%s_only" % side] += 1
                out["%s_only" % side].extend(s[3] for s in chain)
    total = out["both"] + out["n_main_only"] + out["n_flip_only"]
    out["overlap"] = out["both"] / total if total else 1.0
    return out


def check_flip(verdicts, flip_path, root, floor=FLIP_FLOOR):
    """(void reasons, lines to print) for a flip report read against this report's verdicts. Raises only: an
    item whose passage the flip did not return gains a reason and an OK rises to REVIEW. Prints ids and
    counts; a quotation never reaches a line or a reason."""
    try:
        text = flip_path.read_text(encoding="utf-8")
        rows = read_report(text)
    except (OSError, ReportError) as exc:
        return ["the flip report cannot be read (%s): the premise was not tested and the work escalates a "
                "tier" % type(exc).__name__], []
    flip_dir = flip_path.resolve().parent
    flip = check_rows(rows, flip_dir, root)
    if check_attest(read_attest(text), flip_dir, root):
        return ["the flip run is itself void: the premise was not tested and the work escalates a tier "
                "(the model-routing rule)"], []
    got = flip_compare(verdicts, flip)
    lines = ["flip: %s  %d passages in both, %d only here, %d only there; overlap %.2f"
             % (flip_path.name, got["both"], got["n_main_only"], got["n_flip_only"], got["overlap"])]
    void = []
    if got["overlap"] < floor:
        void.append("the flip's overlap %.2f is below %.2f: the leg moved with its premise and the work "
                    "escalates a tier" % (got["overlap"], floor))
    for v in got["main_only"]:
        v["reasons"].append("the flip did not return this passage: read it on the held page")
        if v["verdict"] == "OK":
            v["verdict"] = "REVIEW"
    for v in got["flip_only"]:
        lines.append("  FLIP-ONLY %s: this report did not return the passage; read it on its held page"
                     % v["item"])
    return void, lines


def term_sweep(verdicts, terms, pages):
    """For each term, the held copies carrying it and those where no item's quotation does. Tier 0, no second
    run. Returns [{term, on, unreported: [(file name, mentions)]}]; prints nothing and changes no verdict."""
    read = []
    for page in sorted({Path(p).resolve() for p in pages}):
        read.append((page, Corpus([page]).files[0][2]))
    out = []
    for term in terms:
        folded = norm(term)
        carried = {Path(v["path"]).resolve() for v in verdicts
                   if v["path"] is not None and folded in norm(v["row"].get("quotation", ""))}
        row = {"term": folded, "on": 0, "unreported": []}
        for page, text in read:
            mentions = text.count(folded)
            if mentions:
                row["on"] += 1
                if page not in carried:
                    row["unreported"].append((page.name, mentions))
        out.append(row)
    return out


def term_lines(verdicts, terms, held_dir=None):
    """The sweep's lines: the report's own held copies, and every file directly under held_dir."""
    pages = {Path(v["path"]).resolve() for v in verdicts if v["path"] is not None}
    if held_dir:
        pages |= {p.resolve() for p in Path(held_dir).iterdir() if p.is_file()}
    rows = term_sweep(verdicts, terms, pages)
    lines = ["terms: %d held copies read" % len(pages)]
    for row in rows:
        lines.append("  term %r: on %d held copies, %d with no item carrying it"
                     % (_short(row["term"]), row["on"], len(row["unreported"])))
        for name, mentions in row["unreported"]:
            lines.append("  TERM-UNREPORTED %r %s (%d mentions): read it on the page"
                         % (_short(row["term"]), name, mentions))
    return lines


def jev_question():
    from wt.decide.client import choice
    return {JEV_QID: choice(
        "Who asserts `passage` on the page `context` comes from? Read the page itself: whether it "
        "is the document or a report on something is part of the question.",
        {k: v for k, v in SPEAKERS.items()})}


def jev_annotate(verdicts, decider, escalate=ESCALATE, floor=FLOOR, stats=None, purpose="leg_report"):
    """A decision model's second look at each OK or REVIEW item that has a located quotation. An OK
    item rises to REVIEW when the model names another speaker with probability >= escalate, or
    gives the declared speaker less than floor. A REFUSED or REVIEW item keeps its verdict and
    reasons; nothing falls."""
    q = jev_question()
    stats = stats if stats is not None else {}
    for v in verdicts:
        v["jev_choice"], v["jev_p"] = "", None
        if v["verdict"] == "REFUSED" or v["start"] is None:
            continue
        raw = Corpus([v["path"]]).files[0][1]
        # the second reader is told nothing the leg decided (page kind, speaker): a look handed the
        # leg's label for the page checks the label against itself
        state = {"passage": v["row"].get("quotation", ""),
                 "context": raw[max(0, v["start"] - JEV_BEFORE):v["end"] + JEV_AFTER]}
        d = decider.decide(state, q, purpose=purpose)
        stats["calls"] = stats.get("calls", 0) + 1
        stats["input_tokens"] = stats.get("input_tokens", 0) + d.input_tokens
        stats["cost_usd"] = stats.get("cost_usd", 0.0) + d.cost_usd
        picked, probs = d.choice(JEV_QID), d.probabilities(JEV_QID)
        p = float(probs.get(picked, d.confidence(JEV_QID)))
        v["jev_choice"], v["jev_p"] = picked, p
        declared = v["row"].get("speaker", "").lower()
        p_declared = probs.get(declared)
        if picked != declared and p >= escalate:
            v["reasons"].append("jev_speaker:%s:p=%.2f" % (picked, p))
        elif p_declared is not None and float(p_declared) < floor:
            # an answer split three ways never reaches escalate (one item)
            v["reasons"].append("jev_low_declared:%s:p=%.2f" % (declared, float(p_declared)))
        else:
            continue
        if v["verdict"] == "OK":
            v["verdict"] = "REVIEW"
    return verdicts


def _ascii(text):
    return str(text).encode("ascii", "replace").decode("ascii")


def write_verdicts(path, verdicts):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["item", "verdict", "reasons", "jev_choice", "jev_p"])
        for v in verdicts:
            p = v.get("jev_p")
            w.writerow([v["item"], v["verdict"], "; ".join(v["reasons"]), v.get("jev_choice", ""),
                        "" if p is None else "%.4f" % p])


def unsaved_report(report, why, out=None):
    """A named report path with no report on it: VOID with its reason, a
    header-only verdict file when one is asked for, and exit 2, the code for a report that cannot be read."""
    print(_ascii("leg_report: %s  0 items: 0 OK, 0 REVIEW, 0 REFUSED" % report))
    print(_ascii("  VOID    %s: the leg's report was not kept, so nothing is adopted and no zero is drawn "
                 "from it; re-run the leg with `leg_report.py contract --save-to <path>`, or read the held "
                 "copies in session" % why))
    if out:
        write_verdicts(out, [])
    return 2


def main(argv=None, decider=None):
    ap = argparse.ArgumentParser(description="Check a Tier 1 or 2 leg report (raise-only).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("contract", help="print the block a leg prompt carries")
    k.add_argument("--save-to", help="the file the leg writes its report to, which the brief supplies "
                                     "(default: the house form %s)" % SAVE_TO_DEFAULT)
    c = sub.add_parser("check", help="check a saved report against its held copies")
    c.add_argument("report")
    c.add_argument("--root", default=str(ROOT), help="where held_copy paths resolve after the "
                                                     "report's own folder")
    c.add_argument("--out", help="write one verdict row per item here (no page text)")
    c.add_argument("--jev", action="store_true", help="a decision model's raise-only second look")
    c.add_argument("--flip", help="a second report of this leg, run with its premise line inverted or removed "
                                  "and nothing else changed")
    c.add_argument("--terms", help="comma-separated terms the hypotheses name: list the held copies that carry one "
                                   "where no item's quotation does")
    c.add_argument("--held-dir", help="with --terms, sweep every file directly under this folder as well")
    a = ap.parse_args(argv)
    if a.cmd == "contract":
        print(contract_text(a.save_to))
        return 0
    if a.held_dir and not a.terms:
        ap.error("--held-dir needs --terms")
    report = Path(a.report)
    try:
        text = report.read_text(encoding="utf-8")
    except FileNotFoundError:
        return unsaved_report(report, "no report saved at %s" % report, a.out)
    except OSError as exc:
        print(_ascii("leg_report: %s: REFUSED whole: %s" % (report, exc)))
        return 2
    if not text.strip():
        return unsaved_report(report, "the saved report at %s is empty" % report, a.out)
    try:
        rows = read_report(text)
    except ReportError as exc:
        print(_ascii("leg_report: %s: REFUSED whole: %s" % (report, exc)))
        return 2
    verdicts = check_rows(rows, report.resolve().parent, Path(a.root))
    attest = read_attest(text)
    void = check_attest(attest, report.resolve().parent, Path(a.root))
    no_probe = bool(attest) and [r for r, _i in attest["probes"]] == ["none"]
    flip_lines = []
    if a.flip:
        flip_void, flip_lines = check_flip(verdicts, Path(a.flip), Path(a.root))
        void = void + flip_void
    if void:
        void_report(verdicts, void)
    stats = {}
    if a.jev:
        if decider is None:
            from wt.decide.client import DecideClient
            from wt.paths import WORK
            decider = DecideClient(log_path=WORK / "decide" / "decide_log.csv")
        jev_annotate(verdicts, decider, stats=stats)
    counts = {k: sum(1 for v in verdicts if v["verdict"] == k) for k in VERDICTS}
    print(_ascii("leg_report: %s  %d items: %d OK, %d REVIEW, %d REFUSED"
                 % (report, len(verdicts), counts["OK"], counts["REVIEW"], counts["REFUSED"])))
    for reason in void:
        print(_ascii("  VOID    %s" % reason))
    if no_probe:
        print(_ascii("  " + NO_PROBE_NOTE))
    for held, pages, why in (attest or {}).get("unread_pages", []):
        print(_ascii("  UNREAD  %s p%s: %s; the leg did not read these pages, so no zero may be drawn from them"
                     % (_short(held), pages, _short(why) or "no reason given")))
    for v in verdicts:
        if v["verdict"] != "OK":
            print(_ascii("  %-7s %s: %s" % (v["verdict"], v["item"], "; ".join(v["reasons"]))))
    for line in flip_lines:
        print(_ascii(line))
    if a.terms:
        for line in term_lines(verdicts, [t.strip() for t in a.terms.split(",") if t.strip()], a.held_dir):
            print(_ascii(line))
    if a.jev:
        print("jev: %d calls, %d input tokens, $%.4f"
              % (stats.get("calls", 0), stats.get("input_tokens", 0), stats.get("cost_usd", 0.0)))
    print("OK means the declared speaker fits the page, not that it is right: read the speaker on "
          "the held page before adopting an item.")
    if a.out:
        write_verdicts(a.out, verdicts)
    return 1 if counts["REFUSED"] or void else 0


if __name__ == "__main__":
    sys.exit(main())
