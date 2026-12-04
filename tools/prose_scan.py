"""Count the hedges and machine-prose patterns in a markdown or text file.

The maintainer corrected hedging in deliverables six times between
September 19 and 29, and asked twice for scrubs of "ai-isms and claude-ese". The sessions that did
those scrubs counted by hand ("zero negation reveals, zero banned words, zero hedge tics"). This
makes the count one command, so a prose pass reports a before and after number and a subagent
doing the sweep has an oracle (Tier 0 code).

    python3 tools/prose_scan.py <file> [<file> ...] [--show CATEGORY] [--json]

Categories, counted per file and per 1,000 words:
  hedge        the desk describing its own shortfall ("the records do not establish"), or a modal
               qualifier on a stated fact ("appears to", "possibly", "may have been")
  contrast     the negation reveal: "not just X but Y", "X is not Y. It is Z", "..., not a footnote."
  colon        a colon mid-sentence introducing a lowercase clause (the dramatic reveal)
  mannered     metaphor and flourish in place of a literal phrase ("earns its place", "load-bearing",
               "does the work", "the move")
  logic        prose announcing its own logic: the deliverable lint's PROSE_TELL list
  banned       the lt-invisible-writing skill's banned words
  intensifier  "genuinely", "honestly", "actually", "really", "truly"
  pressure     capitalized NEVER / MUST / ALWAYS / CRITICAL / IMPORTANT / ABSOLUTE (instruction files)
  dash         em and en dashes
  passive      a be-verb before a past participle ("was approved by", "were quietly filed",
               "is not filed", "was read")
  thing        a record, number or search doing what a person does ("the cost identifies",
               "the invitation settles"); a thing is active only when the verb states its
               condition or contents ("the deed records", "the page prints"), and a company or
               organisation is a person
  semicolon    a semicolon in running prose

The last two, and the over_20 and over_25 sentence counts, come from ASD-STE100 Simplified Technical
English: active voice, one statement per sentence, a 20-word cap on an
instruction and 25 on a description. They measure the register of the files a model reads;
the STE word list is not used, because it drops the attribution and modal words a finding needs.

Code fences, inline code, URLs, HTML comments, block quotes and inline quotations are skipped, so
a quoted source does not count against the writer, and so is a block the maintainer supplied between
`<!-- verbatim -->` and `<!-- /verbatim -->`, which is his text. Nothing here fails a build. A hit
marks a place to look, and several categories (a colon, "may have") have ordinary uses, so compare
rates before and after a pass rather than chasing zero.
"""
import argparse
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wt.checkers.deliverable import (MANNERED, NEGATION_REVEAL, NOT_PARTICIPLE, PASSIVE,  # noqa
                                     PROSE_TELL, THING_ACTOR, verbatim_lines)

_I = re.I
PATTERNS = {
    "hedge": re.compile(
        r"\bthe records? (?:reviewed |held |in hand |we hold |we reviewed |examined )?"
        r"(?:do|does|did) not (?:show|establish|reveal|identify|say)\b"
        r"|\bnot (?:yet )?established (?:in|by|from) the records?\b"
        r"|\b(?:we|the desk) (?:could not|cannot|can't|were unable to|was unable to|did not) "
        r"(?:establish|confirm|determine|verify)\b"
        r"|\bit is (?:possible|unclear|not clear) (?:that|whether|to)\b"
        r"|\b(?:appears?|appeared|seems?|seemed) to\b"
        r"|\b(?:possibly|potentially|arguably|presumably|apparently|perhaps)\b"
        r"|\bmay (?:have|reflect|indicate|suggest)\b|\bmight (?:have|be)\b"
        r"|\bcould (?:suggest|indicate|reflect)\b", _I),
    # the two reveal shapes the deliverable lint warns on, plus the bare ", not a footnote." shape
    "contrast": re.compile(NEGATION_REVEAL.pattern
                           + r"|,\s+not\s+(?:a|an|the)\s+[\w-]+(?:\s+[\w-]+){0,2}[.;]", _I),
    "mannered": MANNERED,
    "banned": re.compile(
        r"\b(?:delve|delves|delving|realm|tapestry|landscape|leverag(?:e|es|ed|ing)|robust|seamless(?:ly)?"
        r"|comprehensive|transformative|innovative|showcas(?:e|es|ed|ing)|underscor(?:e|es|ed|ing)"
        r"|nuanced|multifaceted|intricate|pivotal|crucial|vital|foster(?:s|ed|ing)?|boasts?|testament)\b", _I),
    "intensifier": re.compile(r"\b(?:genuinely|honestly|actually|really|truly)\b", _I),
    "pressure": re.compile(r"\b(?:NEVER|MUST|ALWAYS|CRITICAL|IMPORTANT|ABSOLUTE(?:LY)?)\b"),
    "dash": re.compile("[—–]"),
    "logic": PROSE_TELL,
    "thing": THING_ACTOR,
}
_NOT_PARTICIPLE = NOT_PARTICIPLE
_ENTITY = re.compile(r"&#?\w{2,8};")
SEMICOLON = re.compile(r";")
# A colon that introduces a lowercase clause mid-sentence. A label ("**Why it matters:**", "Note:"),
# a time (6:30), a statute (R.S. 12:345) and a list lead-in ending the line are not counted.
COLON = re.compile(r"(?<![\d*])[a-z)\"'”]:\s+(?=[a-z])")
LABEL = re.compile(r"^\s*(?:[-*]\s+|\d+\.\s+)?(?:\*\*[^*]{1,60}\*\*|[A-Z][\w'()-]*(?:\s[\w'()-]+){0,2}):")
CATEGORIES = ("hedge", "contrast", "colon", "mannered", "logic", "banned", "intensifier", "pressure", "dash",
              "passive", "thing", "semicolon")

_FENCE = re.compile(r"^\s*(```|~~~)")
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_URL = re.compile(r"\(https?://[^)\s]*\)|https?://\S+")
_COMMENT = re.compile(r"<!--.*?-->", re.S)
# A source's words sit in quotation marks (the editorial-judge house rule), so a quoted "appears to"
# is the source's hedge. The span becomes an empty pair, keeping a sentence end that sat inside it
# and a colon reveal that follows it (2026-10-03; before, only block quotes were skipped).
_QUOTED = re.compile('"([^"\\n]{1,400})"|\u201c([^\u201d\\n]{1,400})\u201d')
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“(])")


def _quote_stub(m):
    inner = (m.group(1) or m.group(2) or "").rstrip()
    return '""' + (inner[-1] if inner[-1:] in (".", "!", "?") else "")


def prose_lines(text):
    """(line number, text) for every line of prose: an owner's verbatim block, code fences, inline
    code, URLs, inline quotations, HTML comments and block quotes removed, and table pipes turned
    into spaces."""
    held = verbatim_lines(text.split("\n"))
    if held:
        text = "\n".join("" if n in held else ln for n, ln in enumerate(text.split("\n"), 1))
    text = _COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    out, in_fence = [], False
    raw = text.split("\n")
    front = 0
    if raw and raw[0].strip() == "---":
        front = next((i + 1 for i in range(1, len(raw)) if raw[i].strip() == "---"), 0)
    for n, line in enumerate(raw, 1):
        if n <= front:
            continue
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence or line.lstrip().startswith(">"):
            continue
        line = _QUOTED.sub(_quote_stub, _URL.sub(" ", _INLINE_CODE.sub(" ", line)))
        if line.lstrip().startswith("|"):
            if set(line.strip()) <= set("|-: "):
                continue
            line = line.replace("|", " ")
        out.append((n, line))
    return out


def _colon_hits(line):
    if line.lstrip().startswith("#"):
        return []
    if LABEL.match(line):
        line = line[LABEL.match(line).end():]
    if line.rstrip().endswith(":"):
        return []
    return list(COLON.finditer(line))


def _passive_hits(line):
    return [m for m in PASSIVE.finditer(line) if m.group(1).lower() not in _NOT_PARTICIPLE]


def _semicolon_hits(line):
    return list(SEMICOLON.finditer(_ENTITY.sub(" ", line)))


def scan_text(text):
    """Counts per category, hit lines per category, word count and sentence statistics."""
    lines = prose_lines(text)
    counts = {c: 0 for c in CATEGORIES}
    hits = {c: [] for c in CATEGORIES}
    words = 0
    for n, line in lines:
        words += len(_WORD.findall(line))
        for cat, rx in PATTERNS.items():
            found = [m.group(0) for m in rx.finditer(line)]
            if found:
                counts[cat] += len(found)
                hits[cat].append((n, line.strip()))
        for cat, fn in (("colon", _colon_hits), ("passive", _passive_hits), ("semicolon", _semicolon_hits)):
            found = fn(line)
            if found:
                counts[cat] += len(found)
                hits[cat].append((n, line.strip()))
    body = " ".join(l for _, l in lines if l.strip() and not l.lstrip().startswith("#"))
    lengths = [len(_WORD.findall(s)) for s in _SENT_SPLIT.split(body) if len(_WORD.findall(s)) >= 3]
    stats = {
        "sentences": len(lengths),
        "mean_words": round(statistics.mean(lengths), 1) if lengths else 0.0,
        "stdev_words": round(statistics.pstdev(lengths), 1) if lengths else 0.0,
        "over_20": sum(1 for x in lengths if x > 20),
        "over_25": sum(1 for x in lengths if x > 25),
        "over_35": sum(1 for x in lengths if x > 35),
    }
    return {"words": words, "counts": counts, "hits": hits, "sentences": stats}


def per_thousand(result):
    w = result["words"] or 1
    return {c: round(1000 * result["counts"][c] / w, 1) for c in CATEGORIES}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--show", choices=CATEGORIES, action="append", default=[],
                    help="print the lines that hit this category (repeatable)")
    ap.add_argument("--json", action="store_true", help="one JSON object per file")
    a = ap.parse_args(argv)
    if a.show and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a Windows console is cp1252; a hit line can carry any script
    total = {"words": 0, "counts": {c: 0 for c in CATEGORIES}}
    print_rows = not a.json
    if print_rows:
        print(f"{'file':44} {'words':>7} " + " ".join(f"{c[:6]:>6}" for c in CATEGORIES))
    for f in a.files:
        p = Path(f)
        r = scan_text(p.read_text(encoding="utf-8", errors="replace"))
        total["words"] += r["words"]
        for c in CATEGORIES:
            total["counts"][c] += r["counts"][c]
        if a.json:
            print(json.dumps({"file": f, "words": r["words"], "counts": r["counts"],
                              "per_1000": per_thousand(r), "sentences": r["sentences"]}))
        else:
            name = f if len(f) <= 44 else "..." + f[-41:]
            print(f"{name:44} {r['words']:>7} " + " ".join(f"{r['counts'][c]:>6}" for c in CATEGORIES))
        for c in a.show:
            for n, line in r["hits"][c]:
                print(f"    {c} L{n}: {line[:160]}")
    if print_rows and len(a.files) > 1:
        pk = per_thousand(total)
        print(f"{'TOTAL':44} {total['words']:>7} " + " ".join(f"{total['counts'][c]:>6}" for c in CATEGORIES))
        print(f"{'per 1,000 words':44} {'':>7} " + " ".join(f"{pk[c]:>6}" for c in CATEGORIES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
