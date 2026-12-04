"""Source annex generator: a partner-facing source annex from a JSON registry.

An annex built by hand takes several iterations
before it holds (a prose annex, a rebuild to a deliverable standard, an editorial-judge pass,
then a plain-language edit). What makes the later ones cheap is
a registry: every source as one record (key, record markdown with its link, date of
record, status, notes), from which the ids, the counts, the tile values, the source-file
headers, the README manifest, and the self-checks all derive. This module is that
registry's renderer, so the next annex starts from data, never from a blank page.

The registry (JSON, one file per annex):

  head       org / title / subtitle / meta (the `<!-- meta: ... -->` stamp body)
  tiles      cover bands: each a list of three rows (values, labels, scope lines)
  front      blocks before the first chapter (paragraphs, a rule)
  chapters   ordered; each has num (or null), title, optional claim, and blocks
  folder     the source-file folder: path, name, url (the partner-reachable link), listing
             (file name and byte count per file, read back from the folder; owed when url is set),
             header_line (the standard second paragraph of every source file),
             titles and reviewed (per two-digit file number), readme title and intro
  counts     extra placeholder values (n_statutes, n_press, ...)
  id_base    optional; the number the first source id takes (401 numbers the first source 401), so a
             briefing's ledger can carry the annex's ids; absent, ids run S01, S02, ...

Blocks: {"p": text} | {"h3": text} | {"hr": true}
        {"table": {"widths": "...", "columns": [...], "rows": [[...], ...]}}
        {"sources": {"widths": "...", "columns": [...], "entries": [[key, record,
                     date, status, notes], ...]}}
        {"manifest": {"widths": "...", "columns": [...]}}

Text placeholders: {n_caps} source files, {n_links} links in the rendered annex,
{n_sources} source rows, {folder_name}, {folder_url}, plus any key of `counts`.
An id reference is written as {{KEY}} and resolves to the S## assigned in registry
order, so rows can be reordered or inserted without renumbering by hand.

Self-checks (the build refuses on any): unique keys; every {{KEY}} resolves; every
source row carries a hyperlink; every source file is cited by at least one row
("Source folder, file NN"); every cited file exists. The rendered text then runs the
deliverable structure lints (wt.checkers.deliverable) and the build refuses on a
fail-class violation, the same gate the PDF renderer applies.

Side effects of a build, all inside the registry's own paths: the annex markdown, the
folder README (full SHA-256 manifest), and two header lines of each source file
(the standard line and its "Source URL(s):" line, derived from the rows that cite it).
Nothing canonical is touched. `check` renders without writing and reports drift
against the annex on disk and fails an unproven or stale folder link (`folder.listing`,
the file names and byte counts read back from the linked folder). `verify` audits a
delivered folder against its README.

Run:  python3 -m wt.dossier.source_annex build <registry.json>
      python3 -m wt.dossier.source_annex check <registry.json>
      python3 -m wt.dossier.source_annex verify <folder>
ASCII-only stdout (cp1252 lane).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wt.paths import ROOT

FILE_NUM = re.compile(r"^(\d\d)_.*\.md$")
CITED_FILE = re.compile(r"\bfile (\d\d)\b")
KEY_TOKEN = re.compile(r"\{\{([A-Za-z0-9_.-]+)\}\}")
COUNT_TOKEN = re.compile(r"\{(n_[a-z_]+|folder_name|folder_url)\}")
MD_LINK = re.compile(r"\]\((https?://[^)\s]+)\)")
HEADER_PREFIXES = ("Source file held by", "Capture held by")
URL_LINE = "Source URL(s): "
URL_FALLBACK = "Source URL(s): see the annex row for this record."
# A record listed as still to be obtained that the package already holds (for example a dated
# notice listed as missing while the annex carries it as a source, when what is missing is
# proof of its posting). A row names the same kind of document and the same date as a
# held source; unless the row says what it holds ("held", "in hand"), it is flagged.
DOC_NOUN = re.compile(r"\b(notices?|minutes|agendas?|transcripts?|recordings?|resolutions?|leases?|by-?laws|"
                      r"articles|summary|letters?|deeds?|conveyances?|certificates?|packets?|briefs?)\b", re.I)
MONTH_DAY = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|"
                       r"November|December) \d{1,2}\b")
HELD_CUE = re.compile(r"\b(held|in hand|in (?:the|this) package)\b", re.I)
_LINK_TEXT = re.compile(r"\[([^\]]*)\]\([^)]*\)")


class RegistryError(ValueError):
    """A registry that cannot render: the message lists every violation."""


def _resolve(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else ROOT / path


def _read(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _write(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def load_registry(path: Path) -> dict:
    return json.loads(_read(path))


# ---------- the source folder ----------

def folder_files(folder: Path) -> Dict[str, Path]:
    """Two-digit number -> path for every `NN_*.md` source file in the folder."""
    out = {}
    for p in sorted(folder.iterdir()):
        m = FILE_NUM.match(p.name)
        if m:
            out[m.group(1)] = p
    return out


def file_digest(path: Path) -> Tuple[int, str]:
    b = path.read_bytes()
    return len(b), hashlib.sha256(b).hexdigest()


def assign_ids(chapters: List[dict], base: int = 1) -> Dict[str, str]:
    """Registry order -> S01, S02, ... ; a repeated key is a registry error.

    `base` (the registry's optional `id_base`) starts the numbering elsewhere, so a briefing can
    carry its annex's ids unchanged (the deliverable standard's coupling rule). The briefing lint
    recognizes only S-ids of three or four digits (wt.checkers.deliverable SOURCE_ID), so a base
    is 100 or more and the last id stays under ten thousand; the default 1 keeps the two-digit S01,
    S02, ... of every annex built before the option existed.
    """
    if base != 1 and (isinstance(base, bool) or not isinstance(base, int) or base < 100):
        raise RegistryError(f"id_base must be 1 or an integer of 100 or more, not {base!r}")
    ids: Dict[str, str] = {}
    dupes = []
    for ch in chapters:
        for block in ch.get("blocks", []):
            if "sources" in block:
                for e in block["sources"]["entries"]:
                    key = e[0]
                    if key in ids:
                        dupes.append(key)
                    else:
                        ids[key] = f"S{len(ids) + 1:02d}" if base == 1 else f"S{base + len(ids)}"
    if dupes:
        raise RegistryError("duplicate source keys: " + ", ".join(dupes))
    if base != 1 and ids and base + len(ids) - 1 > 9999:
        raise RegistryError(f"id_base {base} with {len(ids)} sources runs past four digits")
    return ids


def all_entries(chapters: List[dict]) -> List[list]:
    return [e for ch in chapters for b in ch.get("blocks", []) if "sources" in b
            for e in b["sources"]["entries"]]


def cited_urls(chapters: List[dict]) -> Dict[str, List[str]]:
    """File number -> the URLs of every row that cites it, in row order."""
    urls: Dict[str, List[str]] = {}
    for e in all_entries(chapters):
        m = CITED_FILE.search(e[4])
        if not m:
            continue
        bucket = urls.setdefault(m.group(1), [])
        for u in MD_LINK.findall(e[1]):
            if u not in bucket:
                bucket.append(u)
    return urls


def rewrite_headers(folder: Path, files: Dict[str, Path], header_line: str,
                    urls: Dict[str, List[str]]) -> List[str]:
    """Set each source file's standard line and its Source URL(s) line; returns the
    names of files whose bytes changed."""
    changed = []
    for num, path in files.items():
        before = _read(path)
        lines = before.split("\n")
        for i, ln in enumerate(lines):
            if ln.startswith(HEADER_PREFIXES):
                lines[i] = header_line
                break
        for i, ln in enumerate(lines):
            if ln.startswith("Source URL"):
                found = urls.get(num, [])
                lines[i] = (URL_LINE + " ; ".join(found)) if found else URL_FALLBACK
                break
        after = "\n".join(lines)
        if after != before:
            _write(path, after)
            changed.append(path.name)
    return changed


# ---------- rendering ----------

def substitute(text: str, ids: Dict[str, str], counts: Dict[str, object]) -> str:
    missing = [k for k in KEY_TOKEN.findall(text) if k not in ids]
    if missing:
        raise RegistryError("unresolved id tokens: " + ", ".join(sorted(set(missing))))
    text = KEY_TOKEN.sub(lambda m: ids[m.group(1)], text)

    def _count(m):
        k = m.group(1)
        return str(counts[k]) if k in counts else m.group(0)
    return COUNT_TOKEN.sub(_count, text)


def _table(widths: Optional[str], columns: List[str], rows: List[List[str]]) -> List[str]:
    out = []
    if widths:
        out.append(f"<!-- widths: {widths} -->")
    out.append("| " + " | ".join(columns) + " |")
    out.append("|" + "---|" * len(columns))
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    out.append("")
    return out


def render(reg: dict, manifest_rows: List[List[str]]) -> Tuple[str, Dict[str, str]]:
    """The annex markdown (with {n_links} resolved last) and the key -> id map."""
    chapters = reg["chapters"]
    ids = assign_ids(chapters, reg.get("id_base", 1))
    counts: Dict[str, object] = dict(reg.get("counts", {}))
    counts["n_caps"] = len(manifest_rows)
    counts["n_sources"] = len(ids)
    counts["folder_name"] = reg["folder"]["name"]
    counts["folder_url"] = reg["folder"]["url"]
    counts["n_links"] = "LINKCOUNT"

    L: List[str] = []
    head = reg["head"]
    L.append(f"# {head['org']}\n")
    L.append(f"## {head['title']}\n")
    L.append(f"{head['subtitle']}\n")
    L.append(f"<!-- meta: {head['meta']} -->\n")
    for band in reg.get("tiles", []):
        L.append("<!-- tiles -->")
        for i, row in enumerate(band):
            line = "| " + " | ".join(row) + " |"
            L.append(line + ("\n" if i == 2 else ""))

    def blocks(items: List[dict]) -> None:
        for b in items:
            if "p" in b:
                L.append(b["p"] + "\n")
            elif "h3" in b:
                L.append(f"### {b['h3']}\n")
            elif "hr" in b:
                L.append("---\n")
            elif "table" in b:
                t = b["table"]
                L.extend(_table(t.get("widths"), t["columns"], t["rows"]))
            elif "sources" in b:
                s = b["sources"]
                rows = [[ids[e[0]], e[1], e[2], e[3], e[4]] for e in s["entries"]]
                L.extend(_table(s.get("widths"), s["columns"], rows))
            elif "manifest" in b:
                m = b["manifest"]
                L.extend(_table(m.get("widths"), m["columns"], manifest_rows))
            else:
                raise RegistryError("unknown block: " + ", ".join(b))

    blocks(reg.get("front", []))
    for ch in chapters:
        L.append(f"## {ch['num']} {ch['title']}\n" if ch.get("num") else f"## {ch['title']}\n")
        if ch.get("claim"):
            L.append(f"### {ch['claim']}\n")
        blocks(ch.get("blocks", []))
    if reg.get("footer"):
        L.append(reg["footer"] + "\n")

    text = substitute("\n".join(L), ids, counts)
    n_links = len(MD_LINK.findall(text))
    text = text.replace("LINKCOUNT", str(n_links))
    return text, ids


def check_registry(reg: dict, files: Dict[str, Path]) -> List[str]:
    """Every self-check violation as one line; empty means clean."""
    problems = []
    chapters = reg["chapters"]
    try:
        assign_ids(chapters, reg.get("id_base", 1))
    except RegistryError as e:
        problems.append(str(e))
    cited = set()
    for e in all_entries(chapters):
        if len(e) != 5:
            problems.append(f"row {e[0] if e else '?'}: expected 5 fields, got {len(e)}")
            continue
        if not (MD_LINK.search(e[1]) or MD_LINK.search(e[4])):
            problems.append(f"row {e[0]}: no hyperlink in the record or the notes")
        m = CITED_FILE.search(e[4])
        if m:
            cited.add(m.group(1))
            if m.group(1) not in files:
                problems.append(f"row {e[0]}: cites file {m.group(1)}, which is not in the folder")
    for num in sorted(files):
        if num not in cited:
            problems.append(f"file {num} ({files[num].name}) is cited by no source row")
    return problems


def check_folder_listing(fo: dict, files: Dict[str, Path]) -> List[str]:
    """The folder link is a read-back fact, never a promise: a registry that
    links a folder (`url`) carries `listing`, the file names and byte counts read back from
    that folder through the connector, and every source file must be in it at its local
    byte count after the build's header rewrite. No url, no listing owed. `build` reports
    the problems (drafting goes on); `check`, the pre-handback gate, fails on them."""
    if not fo.get("url"):
        return []
    listing = fo.get("listing")
    if not isinstance(listing, list):
        return ["folder url is set but folder.listing is absent: read the folder back through the "
                "connector (file name and byte count per file) and record it before the annex links the folder"]
    problems, seen = [], {}
    for row in listing:
        if isinstance(row, (list, tuple)) and len(row) == 2:
            try:
                seen[str(row[0])] = int(row[1])
            except (TypeError, ValueError):
                problems.append(f"folder.listing row {row!r}: the byte count is not an integer")
        else:
            problems.append(f"folder.listing row {row!r}: expected [file name, bytes]")
    for num in sorted(files):
        name, size = files[num].name, files[num].stat().st_size
        if name not in seen:
            problems.append(f"file {num} ({name}) is not in the read-back folder listing")
        elif seen[name] != size:
            problems.append(f"file {num} ({name}) is {size} bytes locally and {seen[name]} "
                            "in the read-back folder listing")
    return problems


def _nouns_dates(text: str) -> Tuple[set, set]:
    t = _LINK_TEXT.sub(r"\1", text)
    nouns = {m.group(1).lower().rstrip("s").replace("-", "") for m in DOC_NOUN.finditer(t)}
    return nouns, {m.group(0) for m in MONTH_DAY.finditer(t)}


def missing_but_held(reg: dict) -> List[str]:
    """Every "still to be obtained" row that names a record the annex already carries as a source:
    same kind of document, same date, and no word in the row saying what is held. The fix is never
    to delete the row; it is to name exactly what is missing beyond the held record."""
    held = []
    for e in all_entries(reg["chapters"]):
        if len(e) == 5:
            nouns, dates = _nouns_dates(" ".join((e[1], e[2])))
            if nouns and dates:
                own = {m.group(0) for m in MONTH_DAY.finditer(e[2])}        # the record's own date
                held.append((e[0], _LINK_TEXT.sub(r"\1", e[1]), nouns, dates, own))
    out = []
    for ch in reg["chapters"]:
        for block in ch.get("blocks", []):
            tbl = block.get("table") if isinstance(block, dict) else None
            if not tbl:
                continue
            cols = [c.lower() for c in tbl.get("columns", [])]
            if "record" not in cols or not any("establish" in c for c in cols):
                continue
            k = cols.index("record")
            for row in tbl.get("rows", []):
                record = row[k] if k < len(row) else ""
                if HELD_CUE.search(" ".join(row)):
                    continue
                nouns, dates = _nouns_dates(record)
                hits = [(key, title, own) for key, title, hn, hd, own in held if nouns & hn and dates & hd]
                # the held record dated that day is the one meant, not one merely approved or cited then
                hits.sort(key=lambda h: not (dates & h[2]))
                if hits:
                    key, title, _ = hits[0]
                    out.append(f"'{record[:70]}' is listed as still to obtain, but the annex holds "
                               f"{key} ({title[:60]}); name what is missing beyond it, or say it is held")
    return out


def manifest(reg: dict, files: Dict[str, Path]) -> List[List[str]]:
    titles = reg["folder"]["titles"]
    reviewed = reg["folder"]["reviewed"]
    rows = []
    for num in sorted(files):
        n, sha = file_digest(files[num])
        rows.append([num, titles[num], f"{n:,}", sha[:16], reviewed[num]])
    return rows


def readme_text(reg: dict, files: Dict[str, Path], counts: Dict[str, object]) -> str:
    fo = reg["folder"]
    rows = []
    for num in sorted(files):
        n, sha = file_digest(files[num])
        t = _read(files[num])
        m = re.search(r"Source URL\(s\): (.*)", t)
        urls = m.group(1).strip() if m else "see the annex"
        rows.append(f"| {files[num].name} | {fo['titles'][num]} | {n:,} | {sha} | "
                    f"{fo['reviewed'][num]} | {urls} |")
    intro = COUNT_TOKEN.sub(lambda m: str(counts.get(m.group(1), m.group(0))), fo["readme_intro"])
    return (f"# {fo['readme_title']}\n\n{intro}\n\n"
            "| File | Record | Bytes | SHA-256 | Reviewed | Source URL(s) |\n"
            "|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n")


def build(registry_path: Path, write: bool = True) -> dict:
    """Render the annex; write it, the README, and the source-file headers when
    `write`. Returns a summary dict; raises RegistryError on any self-check."""
    reg = load_registry(registry_path)
    folder = _resolve(reg["folder"]["path"])
    files = folder_files(folder)
    problems = check_registry(reg, files)
    if problems:
        raise RegistryError("registry self-checks failed:\n  " + "\n  ".join(problems))
    changed: List[str] = []
    if write:
        changed = rewrite_headers(folder, files, reg["folder"]["header_line"],
                                  cited_urls(reg["chapters"]))
    folder_unproven = check_folder_listing(reg.get("folder", {}), files)
    held_listed = missing_but_held(reg)
    rows = manifest(reg, files)
    text, ids = render(reg, rows)
    from wt.checkers import deliverable as dl  # the same gate the PDF renderer runs
    if not dl.ok(text):
        raise RegistryError("deliverable lints failed:\n" + dl.report(text))
    out = _resolve(reg["out_md"])
    counts = dict(reg.get("counts", {}), n_caps=len(rows), n_sources=len(ids),
                  n_links=len(MD_LINK.findall(text)),
                  folder_name=reg["folder"]["name"], folder_url=reg["folder"]["url"])
    drift = (not out.exists()) or _read(out) != text
    if write:
        _write(out, text)
        _write(folder / "README.md", readme_text(reg, files, counts))
    return {"out": str(out), "words": len(text.split()), "links": counts["n_links"],
            "sources": len(ids), "files": len(rows), "headers_changed": changed,
            "drift": drift, "folder_unproven": folder_unproven, "missing_but_held": held_listed,
            "text": text}


def verify_folder(folder: Path) -> List[str]:
    """Audit a delivered source folder: every NN_*.md carries a title line, the
    standard line, and a Source URL(s) line with a link; README.md lists every file
    with the byte count and SHA-256 that the file actually has, and nothing else."""
    problems = []
    files = folder_files(folder)
    if not files:
        return [f"no NN_*.md source files under {folder}"]
    for num, path in files.items():
        lines = _read(path).split("\n")
        if not lines or not lines[0].startswith("# "):
            problems.append(f"{path.name}: first line is not a title")
        if not any(ln.startswith(HEADER_PREFIXES) for ln in lines[:6]):
            problems.append(f"{path.name}: no standard 'Source file held by' line in the header")
        url_lines = [ln for ln in lines[:8] if ln.startswith("Source URL")]
        if not url_lines or "http" not in url_lines[0]:
            problems.append(f"{path.name}: no Source URL(s) line with a link")
    readme = folder / "README.md"
    if not readme.exists():
        problems.append("README.md is missing")
        return problems
    listed: Dict[str, Tuple[str, str]] = {}
    for ln in _read(readme).split("\n"):
        if not ln.startswith("| ") or ln.startswith("| File |"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) >= 4 and FILE_NUM.match(cells[0]):
            listed[cells[0]] = (cells[2], cells[3])
    for num, path in files.items():
        if path.name not in listed:
            problems.append(f"README.md does not list {path.name}")
            continue
        n, sha = file_digest(path)
        size, digest = listed[path.name]
        if size.replace(",", "") != str(n):
            problems.append(f"{path.name}: README says {size} bytes, file has {n}")
        if digest != sha:
            problems.append(f"{path.name}: README SHA-256 does not match the file")
    for name in listed:
        if name not in {p.name for p in files.values()}:
            problems.append(f"README.md lists {name}, which is not in the folder")
    return problems


def main(argv: List[str]) -> int:
    usage = ("usage: python3 -m wt.dossier.source_annex build|check <registry.json>\n"
             "       python3 -m wt.dossier.source_annex verify <folder>")
    if len(argv) != 3 or argv[1] not in ("build", "check", "verify"):
        print(usage)
        return 1
    try:
        if argv[1] == "verify":
            problems = verify_folder(_resolve(argv[2]))
            print("SOURCE FOLDER - %s (%d problem(s))" % ("PASS" if not problems else "FAIL", len(problems)))
            for p in problems:
                print("  " + p.encode("ascii", "replace").decode("ascii"))
            return 0 if not problems else 2
        res = build(_resolve(argv[2]), write=(argv[1] == "build"))
    except RegistryError as e:
        print(("SOURCE ANNEX - FAIL\n" + str(e)).encode("ascii", "replace").decode("ascii"))
        return 2
    verb = "written" if argv[1] == "build" else "rendered"
    print("SOURCE ANNEX - %s: %d words, %d links, %d sources, %d source files%s" % (
        verb, res["words"], res["links"], res["sources"], res["files"],
        ", headers changed: " + ", ".join(res["headers_changed"]) if res["headers_changed"] else ""))
    if res["folder_unproven"]:
        print("FOLDER LINK - UNPROVEN (the annex links a folder the registry has not read back)")
        for p in res["folder_unproven"]:
            print("  " + p.encode("ascii", "replace").decode("ascii"))
    if res["missing_but_held"]:
        print("MISSING BUT HELD - %d row(s) list a record the annex already carries" % len(res["missing_but_held"]))
        for p in res["missing_but_held"]:
            print("  " + p.encode("ascii", "replace").decode("ascii"))
    if argv[1] == "check":
        print("DRIFT - %s" % ("the rendered annex differs from the file on disk" if res["drift"] else "none"))
        return 2 if (res["drift"] or res["folder_unproven"] or res["missing_but_held"]) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))


__all__ = ["missing_but_held", "RegistryError", "load_registry", "folder_files", "file_digest", "assign_ids",
           "all_entries", "cited_urls", "rewrite_headers", "substitute", "render",
           "check_registry", "check_folder_listing", "manifest", "readme_text", "build",
           "verify_folder", "main"]
