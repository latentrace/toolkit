#!/usr/bin/env python3
"""skill_growth_scan -- what each skill gained since a base commit, and the register of the lines it gained.

eval recommendation 5 of the job brief.
An earlier job rewrote the eighteen skills for the current models and counted by hand, before
and after, the signals of the register a model takes on from what it reads: capitals for emphasis, em and en
dashes, pressure words, dated tags, "never", prohibition-led bullets, colon reveals. The eighteen then grew 16% in
29 days. This makes that count one command over the growth alone, so a later pass starts where the register is
instead of re-reading 52,000 words.

    python3 tools/skill_growth_scan.py --base <commit> [--head <commit>] [--skills-dir skills]
                                       [--show <skill>] [--top N] [--json]

For every skills/<name>/SKILL.md at head: the word count at base and head (Python's whitespace split, the method
the eval used, beside ops_check's wc_words rule), the lines added since base (a line-level diff), and over the
added prose lines the register signals beside the fact signals (backticked paths and commands, numbers, ADR and
map-row references). --show ranks one skill's added lines by their register score so a reader opens the file at
the right lines. The scan classifies text for a reader and edits nothing. A hit marks a place to look (a date can
set a rule's scope, a capital can be a controlled value), so compare skills and read the lines rather than chasing
zero.

Head defaults to the working tree (what an edit will commit); --head <commit> reads git instead. Base must be a
commit. A skill absent at base counts every line as added. Read-only; stdlib only.
"""
import argparse
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The register signals, as an earlier job named them. CAPITALS are ordinary words set in capitals for
# emphasis; PRESSURE are the anxious words; a controlled value (MISMATCH, GREEN) or an acronym counts as neither.
CAPITALS = {"NEVER", "ALWAYS", "ONLY", "BEFORE", "AFTER", "MUST", "EVERY", "ALL", "NOT", "NO", "DO", "NOTHING",
            "FIRST", "STOP", "BOTH", "ANY", "EXACT", "EXACTLY", "THEN", "THIS", "IS", "ARE", "ONE", "EACH"}
PRESSURE = {"MANDATORY", "CRITICAL", "IMPORTANT", "ABSOLUTE", "ABSOLUTELY", "ESSENTIAL", "VITAL", "URGENT"}
IMPERATIVES = {"run", "read", "write", "name", "stop", "ask", "keep", "use", "check", "open", "paste", "record",
               "list", "score", "grade", "treat", "leave", "put", "hand", "say", "state", "verify", "confirm",
               "draft", "build", "send", "set", "look", "probe", "sample", "enumerate", "fix", "replace", "return",
               "report", "count", "search", "grep", "cite", "add", "prefer", "avoid", "hold", "flag", "note",
               "start", "stage", "commit", "re-derive", "rerun", "re-run", "restate", "quote", "copy", "bind",
               "measure", "compute", "recompute", "refuse", "reject", "score", "rule", "mark", "pin", "match"}

_DATE = re.compile(r"\b20\d\d-\d\d-\d\d\b")
_DASH = re.compile("[\\u2013\\u2014]")
_NEVER = re.compile(r"\b[Nn]ever\b")
_CODE = re.compile(r"`[^`\n]*`")
_URL = re.compile(r"https?://\S+")
_WORD_CAPS = re.compile(r"\b[A-Z][A-Z-]{1,}\b")
_BULLET = re.compile(r"^\s*(?:[-*]|\d+\.)\s+(?:\*\*)?(.*)$")
_PROHIBITION = re.compile(r"^(?:No|Never|Do not|Don't|Not|Avoid)\b", re.I)
_COLON = re.compile(r"[A-Za-z)\]`\"']: [a-z]")
_CODENAME = re.compile(r"\b[A-Z][A-Z0-9]*[A-Z][A-Z0-9]*(?:-[A-Z0-9]{2,})+\b")
_ONCE = re.compile(r"\bonce\b")
_REF = re.compile(r"\bADR-\d+\b|\brows? \d+(?:(?:,| and| to) \d+)*\b|#\d+\b|\bS\d{3,}\b|§\d+\b|\bPR \d+\b")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_SENTENCE_SPLIT = re.compile(r"(?<=[.;:!?])\s+")
_FENCE = re.compile(r"^\s*(```|~~~)")

SIGNALS = ("pressure", "capitals", "dash", "never", "prohibition", "dated", "incident", "colon", "imperative")
FACTS = ("code", "numbers", "refs")


def count_words(text):
    """Python's whitespace split: the eval's method (claim 8)."""
    return len(text.split())


def wc_words(text):
    """ops_check's rule: a word holds at least one printable ASCII character, so a lone dash counts as none."""
    return sum(1 for w in re.findall(r"\S+", text, re.ASCII) if re.search(r"[!-~]", w, re.ASCII))


def prose_lines(lines):
    """Index and text of the lines outside code fences that are not blank. Pure."""
    out = []
    in_fence = False
    for i, line in enumerate(lines):
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence or not line.strip():
            continue
        out.append((i, line))
    return out


def line_signals(line):
    """The register and fact signals of one prose line. Pure. Inline code and URLs are facts and are removed
    before the register is read, so a capital inside a command or a date inside a path counts as neither."""
    code_spans = _CODE.findall(line)
    stripped = _URL.sub(" ", _CODE.sub(" ", line))
    caps_words = _WORD_CAPS.findall(stripped)
    sig = {k: 0 for k in SIGNALS + FACTS}
    sig["pressure"] = sum(1 for w in caps_words if w in PRESSURE)
    sig["capitals"] = sum(1 for w in caps_words if w in CAPITALS)
    sig["dash"] = len(_DASH.findall(stripped))
    sig["never"] = len(_NEVER.findall(stripped))
    m = _BULLET.match(stripped)
    body = m.group(1) if m else stripped.strip()
    sig["prohibition"] = 1 if (m and _PROHIBITION.match(body)) else 0
    dates = _DATE.findall(stripped)
    sig["dated"] = len(dates)
    codenames = [c for c in _CODENAME.findall(stripped) if not re.fullmatch(r"ADR-\d+", c)]
    sig["incident"] = len(codenames) + len(_ONCE.findall(stripped))
    sig["colon"] = len(_COLON.findall(stripped))
    first_words = []
    for sent in _SENTENCE_SPLIT.split(body):
        w = re.sub(r"^[*_\"'(]+", "", sent.strip()).split(" ", 1)[0].lower().rstrip(",.;:")
        if w:
            first_words.append(w)
    sig["imperative"] = sum(1 for w in first_words if w in IMPERATIVES)
    sig["code"] = len(code_spans)
    refs = _REF.findall(stripped)
    sig["refs"] = len(refs)
    without = _REF.sub(" ", _DATE.sub(" ", stripped))
    sig["numbers"] = len(_NUMBER.findall(without))
    sig["register"] = (sig["pressure"] * 2 + sig["capitals"] + sig["dash"] + sig["never"] + sig["prohibition"]
                       + sig["dated"] + sig["incident"] + sig["colon"] + sig["imperative"])
    sig["fact"] = sig["code"] + sig["numbers"] + sig["refs"]
    return sig


def added_and_removed(base_text, head_text):
    """(added head lines as (index, text), removed base lines as (index, text)) by a line-level diff. Pure."""
    base = base_text.splitlines() if base_text is not None else []
    head = head_text.splitlines()
    added, removed = [], []
    sm = difflib.SequenceMatcher(None, base, head, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("insert", "replace"):
            added += [(j, head[j]) for j in range(j1, j2)]
        if tag in ("delete", "replace"):
            removed += [(i, base[i]) for i in range(i1, i2)]
    return added, removed


def scan_skill(base_text, head_text):
    """One skill's summary and its ranked added lines. Pure."""
    added, removed = added_and_removed(base_text, head_text)
    added_idx = {i for i, _ in added}
    head_lines = head_text.splitlines()
    prose = [(i, t) for i, t in prose_lines(head_lines) if i in added_idx]
    ranked = []
    totals = {k: 0 for k in SIGNALS + FACTS + ("register", "fact")}
    for i, t in prose:
        sig = line_signals(t)
        for k in totals:
            totals[k] += sig[k]
        ranked.append({"line": i + 1, "text": t.strip(), **sig})
    ranked.sort(key=lambda r: (-r["register"], r["fact"], r["line"]))
    summary = {
        "words_base": count_words(base_text) if base_text is not None else None,
        "words_head": count_words(head_text),
        "wc_base": wc_words(base_text) if base_text is not None else None,
        "wc_head": wc_words(head_text),
        "lines_added": len(added), "lines_removed": len(removed),
        "prose_lines_added": len(prose),
        "words_added": sum(count_words(t) for _, t in added),
        "words_removed": sum(count_words(t) for _, t in removed),
        "register_lines": sum(1 for r in ranked if r["register"] > 0),
    }
    summary["delta"] = (summary["words_head"] - summary["words_base"]) if summary["words_base"] is not None else None
    summary.update(totals)
    return summary, ranked


# --- I/O ---------------------------------------------------------------------

def git_show(root, commit, rel):
    """The file's text at a commit, or None when absent there. I/O."""
    r = subprocess.run(["git", "-C", str(root), "show", "%s:%s" % (commit, rel)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout if r.returncode == 0 else None


def git_skill_paths(root, commit, skills_dir):
    r = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "--name-only", commit, skills_dir],
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise SystemExit("skill_growth_scan: cannot read %s at %s: %s" % (skills_dir, commit, r.stderr.strip()))
    return sorted(p for p in r.stdout.split() if p.endswith("/SKILL.md"))


def scan(root, base, head=None, skills_dir="skills"):
    """Every skill at head against base. Returns {skill: (summary, ranked)}. I/O."""
    root = Path(root)
    if head:
        paths = git_skill_paths(root, head, skills_dir)
        read_head = lambda rel: git_show(root, head, rel)  # noqa
    else:
        paths = sorted(str(p.relative_to(root)).replace("\\", "/")
                       for p in (root / skills_dir).glob("*/SKILL.md"))
        read_head = lambda rel: (root / rel).read_text(encoding="utf-8")  # noqa
    out = {}
    for rel in paths:
        name = rel.split("/")[-2]
        out[name] = scan_skill(git_show(root, base, rel), read_head(rel))
    return out


def render_table(results):
    cols = ("words_base", "words_head", "delta", "prose_lines_added", "register_lines", "pressure", "capitals",
            "dash", "never", "prohibition", "dated", "incident", "colon", "imperative", "code", "numbers", "refs")
    head = "%-38s %7s %7s %6s %6s %6s %4s %4s %4s %5s %5s %5s %5s %5s %5s %5s %5s %5s" % (
        "skill", "base", "head", "delta", "added", "regl", "prs", "cap", "dash", "never", "proh", "date", "inc",
        "colon", "imp", "code", "num", "refs")
    lines = [head]
    tot = {c: 0 for c in cols}
    for name in sorted(results):
        s = results[name][0]
        vals = [s[c] if s[c] is not None else "-" for c in cols]
        for c in cols:
            if isinstance(s[c], int):
                tot[c] += s[c]
        lines.append("%-38s %7s %7s %6s %6s %6s %4s %4s %4s %5s %5s %5s %5s %5s %5s %5s %5s %5s" % (name, *vals))
    lines.append("%-38s %7s %7s %6s %6s %6s %4s %4s %4s %5s %5s %5s %5s %5s %5s %5s %5s %5s" % (
        "TOTAL", *[tot[c] for c in cols]))
    return "\n".join(lines)


def render_show(name, ranked, top):
    lines = ["%s: %d added prose lines, ranked by register score (pressure x2, capitals, dash, never, "
             "prohibition, dated, incident, colon, imperative); fact = code + numbers + refs" % (name, len(ranked))]
    for r in ranked[:top]:
        tags = ",".join("%s=%d" % (k, r[k]) for k in SIGNALS if r[k])
        lines.append("L%-5d reg=%d fact=%d  [%s]  %s" % (r["line"], r["register"], r["fact"], tags, r["text"][:140]))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", required=True, help="the commit the growth is measured from")
    ap.add_argument("--head", default=None, help="a commit to read instead of the working tree")
    ap.add_argument("--skills-dir", default="skills")
    ap.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    ap.add_argument("--show", default=None, metavar="SKILL", help="rank one skill's added lines")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    results = scan(a.root, a.base, a.head, a.skills_dir)
    if a.json:
        print(json.dumps({k: {"summary": v[0], "lines": v[1]} for k, v in results.items()}, indent=1))
        return 0
    if a.show:
        if a.show not in results:
            print("skill_growth_scan: no skill named %s" % a.show, file=sys.stderr)
            return 2
        print(render_show(a.show, results[a.show][1], a.top))
        return 0
    print(render_table(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
