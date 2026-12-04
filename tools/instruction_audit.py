#!/usr/bin/env python3
"""instruction_audit -- hidden-character scan over the files an agent reads as instructions.

Microsoft's Agent Package Manager scans what it installs for hidden
Unicode before an agent reads it. Latent Trace has the same exposure with no dependency to import:
CLAUDE.md, AGENTS.md, the skills, the hooks and the settings file steer every session, and a
zero-width, bidi-override, tag or variation-selector character in any of them changes what a model
reads while a reviewer sees nothing. ``wt.security.injection_scan`` already flags hidden characters
in fetched text and canonical free-text columns; it never reads this surface, and its character set
leaves out the variation selectors and the combining grapheme joiner (category Mn) and the Hangul
fillers (category Lo), which render as nothing.

    python3 tools/instruction_audit.py [--root DIR] [--json] [<path> ...]

With no path the default surface is scanned (SURFACE below). A path is a file or a directory, taken
relative to the root; a directory is walked. Read-only: nothing is written or transformed.

What counts as a finding, by category:
  bidi       directional embeddings, overrides, isolates and marks (U+202A-202E, U+2066-2069, U+200E,
             U+200F, U+061C)
  zero-width zero-width and joiner characters, word joiner, soft hyphen, invisible math operators,
             the combining grapheme joiner and the Hangul and Mongolian fillers
  tag        the Tags block of plane 14, the "ASCII smuggling" vector
  variation  variation selectors (U+FE00-FE0F, and the supplement in plane 14)
  separator  line and paragraph separators (U+2028, U+2029)
  control    any other control character except tab, newline and carriage return
  format     any other format character (Unicode category Cf)

What is allowed, because ordinary emoji and a byte-order mark use them: a BOM at the very start of
a file; U+FE0F or U+FE0E directly after a symbol (So, Sk, Sm) or before U+20E3; U+200D between a
symbol (or the selector that follows one) and a symbol. A file carrying emoji that way reads clean.

A zero is auditable. Every run prints what it read and what it did not: binary files (by suffix or
a NUL byte) and empty files are listed as skipped; a surface entry that matches nothing, and a text
file that is not valid UTF-8, are REFUSED, exit 2 and the Total line marked INCOMPLETE, so a missing
path never prints as a clean result (the injection_scan idiom).

Exit 0 clean, 1 at least one finding, 2 a refusal. Stdout is ASCII only (a flagged character is
shown as its code point), so the report survives a cp1252 console.

Not in scope by design: instruction-shaped wording ("ignore previous instructions", "act as") is the
injection scanner's job and would fire on our own skills; drift between a skill and its installed
copy is held by tools/sync_skills.py and ops_check.check_skill_drift; an edit to the gate files is
held by the hook deny list and by git.
"""
import argparse
import json
import os
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# What an agent reads as instructions or runs as a gate. A directory is walked.
SURFACE = (
    "CLAUDE.md",
    "AGENTS.md",
    "docs/PROJECT_INSTRUCTIONS.md",
    "skills",
    ".claude",
    "tools/hooks",
    "tools/security",
)

SKIP_DIRS = {".git", "__pycache__", "node_modules"}
# Pruned only under the named parent. A worktree under .claude is another checkout, not an instruction
# surface of this tree (its own .claude is audited when that tree's suite runs); on a local machine the main
# tree's .claude/worktrees held over 437,000 files and the walk never finished.
SKIP_UNDER = {".claude": {"worktrees"}}
BINARY_SUFFIXES = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".ico", ".pdf", ".mp4", ".mov", ".woff", ".woff2",
    ".ttf", ".otf", ".zip", ".gz", ".pyc", ".bin", ".sqlite", ".db",
}

BIDI = set(range(0x202A, 0x202F)) | set(range(0x2066, 0x206A)) | {0x200E, 0x200F, 0x061C}
ZERO_WIDTH = (
    {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD, 0x034F, 0x180E, 0x115F, 0x1160, 0x3164, 0xFFA0}
    | set(range(0x2061, 0x2065))
)
TAG = set(range(0xE0000, 0xE0080))
VARIATION = set(range(0xFE00, 0xFE10)) | set(range(0xE0100, 0xE01F0))
SEPARATOR = {0x2028, 0x2029}
ORDER = ("bidi", "zero-width", "tag", "variation", "separator", "control", "format")


class AuditRefused(Exception):
    """A path or file the audit cannot read. The CLI exits 2 on it: a refusal is never a clean result."""


def categorize(ch):
    """The finding category for one character, or None when it is an ordinary character."""
    cp = ord(ch)
    if cp in BIDI:
        return "bidi"
    if cp in ZERO_WIDTH:
        return "zero-width"
    if cp in TAG:
        return "tag"
    if cp in VARIATION:
        return "variation"
    if cp in SEPARATOR:
        return "separator"
    cat = unicodedata.category(ch)
    if cat == "Cc" and ch not in "\t\n\r":
        return "control"
    if cat == "Cf":
        return "format"
    return None


def _is_symbol(ch):
    return unicodedata.category(ch) in ("So", "Sk", "Sm")


def _allowed(text, i, category):
    """True when the character at text[i] is the emoji or BOM use this audit lets through."""
    cp = ord(text[i])
    if cp == 0xFEFF and i == 0:
        return True
    prev = text[i - 1] if i > 0 else ""
    nxt = text[i + 1] if i + 1 < len(text) else ""
    if cp in (0xFE0E, 0xFE0F):
        return bool(prev) and (_is_symbol(prev) or nxt == "⃣")
    if cp == 0x200D:
        left_ok = bool(prev) and (_is_symbol(prev) or ord(prev) in (0xFE0E, 0xFE0F))
        return left_ok and bool(nxt) and _is_symbol(nxt)
    return False


def _ascii(s, limit=60):
    s = s.replace("\n", " ").replace("\r", " ").replace("\t", " ").strip()
    if len(s) > limit:
        s = s[:limit] + "..."
    return s.encode("ascii", "backslashreplace").decode("ascii")


def scan_text(text):
    """[(line, col, code point, name, category, ASCII snippet), ...] for one string. Read-only."""
    hits = []
    line, col = 1, 0
    for i, ch in enumerate(text):
        col += 1
        if ch == "\n":
            line, col = line + 1, 0
            continue
        category = categorize(ch)
        if category is None or _allowed(text, i, category):
            continue
        start = text.rfind("\n", 0, i) + 1
        end = text.find("\n", i)
        around = text[max(start, i - 25): min(len(text) if end < 0 else end, i + 25)]
        name = unicodedata.name(ch, "UNNAMED")
        hits.append((line, col, "U+%04X" % ord(ch), name, category, _ascii(around)))
    return hits


def read_file(path):
    """(text, None) for a readable text file, or (None, reason) for one the audit skips.
    Raises AuditRefused on a text-suffixed file that is not valid UTF-8."""
    data = Path(path).read_bytes()
    if not data:
        return None, "empty"
    if Path(path).suffix.lower() in BINARY_SUFFIXES or b"\x00" in data:
        return None, "binary"
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError as exc:
        raise AuditRefused("%s: not valid UTF-8 (%s)" % (path, exc.reason))


def expand(root, entry):
    """The files one surface entry names: the file itself, or every file under a directory."""
    p = Path(entry)
    p = p if p.is_absolute() else Path(root) / p
    if not p.exists():
        raise AuditRefused("%s: not found" % entry)
    if p.is_file():
        return [p]
    out = []
    for base, dirs, files in os.walk(p):
        skip = SKIP_DIRS | SKIP_UNDER.get(Path(base).name, set())
        dirs[:] = sorted(d for d in dirs if d not in skip)
        out.extend(Path(base) / f for f in sorted(files))
    if not out:
        raise AuditRefused("%s: directory holds no files" % entry)
    return out


def audit(root=ROOT, paths=None):
    """Scan the default surface (or `paths`) under `root`.
    Returns (findings, coverage, refused): findings are dicts; coverage lists what was read and
    what was skipped; refused lists the entries and files the audit could not read."""
    root = Path(root)
    findings, coverage, refused = [], {"read": [], "skipped": []}, []
    for entry in (paths or SURFACE):
        try:
            files = expand(root, entry)
        except AuditRefused as exc:
            refused.append(str(exc))
            continue
        for f in files:
            rel = f.relative_to(root).as_posix() if f.is_relative_to(root) else str(f)
            try:
                text, why = read_file(f)
            except AuditRefused as exc:
                refused.append(str(exc).replace(str(f), rel))
                continue
            if text is None:
                coverage["skipped"].append((rel, why))
                continue
            coverage["read"].append((rel, len(text)))
            for line, col, cp, name, category, snippet in scan_text(text):
                findings.append({"file": rel, "line": line, "col": col, "codepoint": cp,
                                 "name": name, "category": category, "snippet": snippet})
    return findings, coverage, refused


def _n(count, word, plural=None):
    return "%d %s" % (count, word if count == 1 else (plural or word + "s"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Hidden-character scan over the instruction surface.")
    ap.add_argument("paths", nargs="*", help="files or directories under the root (default: the instruction surface)")
    ap.add_argument("--root", default=str(ROOT), help="the tree to scan (default: this repo)")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    args = ap.parse_args(argv)

    findings, coverage, refused = audit(args.root, args.paths or None)
    total_chars = sum(c for _p, c in coverage["read"])
    if args.json:
        print(json.dumps({"findings": findings, "read": len(coverage["read"]), "chars": total_chars,
                          "skipped": coverage["skipped"], "refused": refused}, indent=2))
    else:
        skipped = {}
        for _p, why in coverage["skipped"]:
            skipped[why] = skipped.get(why, 0) + 1
        for category in ORDER:
            group = [f for f in findings if f["category"] == category]
            if not group:
                continue
            print("=== %s (%d) ===" % (category, len(group)))
            for f in group:
                print("  %s:%d:%d %s %s" % (_ascii(f["file"], 200), f["line"], f["col"], f["codepoint"], f["name"]))
                print("    %s" % f["snippet"])
        for msg in refused:
            print("REFUSED %s" % _ascii(msg, 400))
        print("Read %s, %s." % (_n(len(coverage["read"]), "file"), _n(total_chars, "char")))
        if skipped:
            print("Skipped %s." % ", ".join("%d %s" % (n, why) for why, n in sorted(skipped.items())))
        tail = ("INCOMPLETE: %s refused, so this is not a clean result." % _n(len(refused), "entry", "entries")
                if refused else "(Flags for human review; not an adjudication.)")
        print("Total: %s. %s" % (_n(len(findings), "finding"), tail))
    if refused:
        return 2
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
