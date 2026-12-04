#!/usr/bin/env python3
"""tools/registry_kit/core.py - the site-agnostic half of a registry run.

A registry run has a browser half (a read-only helper pasted into the maintainer's signed-in tab: tools/<site>/pane.js)
and a keyboard half (tools/<site>/<site>_kit.py, a thin adapter over this core). The core does what does not
depend on the site:

- digest / read_json: a JSON file the session transcribed from the pane is refused unless its SHA-256 equals
  the pane's own (JSON.stringify), so a mistyped identifier is never fetched or held;
- hold_bytes: write HELD/<rel> once and append "<sha256>  <rel>" to HELD/MANIFEST.sha256 (hold.py's format);
  a second copy with other bytes is DIFFERS and never overwrites;
- fetch: a sessionless, TLS-verified GET of URLs the adapter has validated, held through hold_bytes;
- ingest: copy files the browser saved (Downloads) into held/ under their planned names, PDF-checked, never
  moving or deleting the source;
- log_searches: every search, zeros included, into the job's search log (wt.sources._base.searchlog);
- render: PyMuPDF tiles for reading scans with no text layer;
- skeleton: the findings tables (searches, rows, files with sha256, zeros);
- compare_ids / idcheck: identity numbers compared, checksum-tested and reported without printing them.

Site specifics (selectors, challenge protocol, naming, URL validation, masking eras, checksums) live in the
adapter and the site card of skills/lt-registry-kit/. Everything a site serves is untrusted data.
"""
import csv
import hashlib
import io
import json
import re
import ssl
import sys
import urllib.request
from itertools import combinations
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wt.sources._base.rawcache import user_agent  # F10: the user agent is the user's
UA = user_agent()
MAX_BYTES = 50 * 1024 * 1024


# --- transcription digest ---------------------------------------------------------------------

def digest(obj):
    """SHA-256 of the compact JSON, byte-equal to the panes' digest() (JSON.stringify)."""
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def read_json(p, expect=None):
    """Load a JSON file the session transcribed from a pane; refuse it when its digest differs."""
    obj = json.loads(Path(p).read_text(encoding="utf-8"))
    if expect and digest(obj) != expect.strip().lower():
        raise SystemExit("REFUSED: %s does not match the pane's digest (%s...); re-copy it from the pane"
                         % (Path(p).name, expect[:12]))
    return obj


# --- holding ----------------------------------------------------------------------------------

def _safe_rel(rel):
    p = PurePosixPath((rel or "").replace("\\", "/"))
    if not rel or p.is_absolute() or ".." in p.parts or re.match(r"^[A-Za-z]:", str(p)):
        raise ValueError("held path must be relative and inside held/: %r" % (rel,))
    return str(p)


def manifest(held):
    p = Path(held) / "MANIFEST.sha256"
    have = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "  " in line:
                h, name = line.split("  ", 1)
                have[name.strip()] = h.strip()
    return have


def hold_bytes(held, rel, body):
    """HELD (new), ALREADY (same bytes) or DIFFERS (other bytes; the held copy stays)."""
    rel = _safe_rel(rel)
    held = Path(held)
    sha = hashlib.sha256(body).hexdigest()
    dest = held / rel
    have = manifest(held)
    if rel in have or dest.exists():
        prior = have.get(rel) or hashlib.sha256(dest.read_bytes()).hexdigest()
        return {"rel": rel, "status": "ALREADY" if prior == sha else "DIFFERS", "sha256": prior,
                "bytes": dest.stat().st_size if dest.exists() else None}
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    with io.open(held / "MANIFEST.sha256", "a", encoding="utf-8", newline="\n") as fh:
        fh.write("%s  %s\n" % (sha, rel))
    return {"rel": rel, "status": "HELD", "sha256": sha, "bytes": len(body)}


def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, context=ssl.create_default_context(), timeout=60) as r:
        body = r.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("over %d bytes" % MAX_BYTES)
        return r.status, r.headers.get("content-type", ""), body


def fetch(items, held, get=None, magic=b"%PDF-"):
    """items: [{'rel': ..., 'url': ...}] with URLs the adapter has validated. Sessionless GET, then hold."""
    get = get or http_get
    out = []
    for it in items:
        status, ctype, body = get(it["url"])
        if status != 200 or not body.startswith(magic):
            out.append({"rel": it["rel"], "status": "NOT-PDF", "http": status, "ctype": ctype})
            continue
        out.append(dict(hold_bytes(held, it["rel"], body), url=it["url"]))
    return out


def ingest(src_dir, mapping, held, magic=b"%PDF-"):
    """mapping: {source file name in src_dir: held rel}. Copies, never moves; checks the magic bytes."""
    out = []
    for src_name, rel in mapping.items():
        src = Path(src_dir) / src_name
        if not src.is_file():
            out.append({"src": src_name, "rel": rel, "status": "MISSING"})
            continue
        body = src.read_bytes()
        if not body.startswith(magic):
            out.append({"src": src_name, "rel": rel, "status": "NOT-PDF"})
            continue
        out.append(dict(hold_bytes(held, rel, body), src=src_name))
    return out


# --- search log -------------------------------------------------------------------------------

def log_searches(searches, log_path, source, query_of, key="key", read_level="the index entry"):
    from wt.sources._base.searchlog import SearchLog
    log = SearchLog(log_path)
    for s in searches:
        n = int(s.get("count") or 0)
        reviewed = [(r[key], read_level) for r in s.get("rows", []) if r.get(key)]
        note = "%s; signed in" % s.get("label", "")
        if n == 0:
            note += "; zero under this query (control passed in the same session)"
        log.record(source, query_of(s), n_results=n, reviewed=reviewed or None, note=note)
    return log_path


# --- render -----------------------------------------------------------------------------------

PYMUPDF_NOTICE = ("rendering a scanned page needs PyMuPDF, which is AGPL-3.0, so this toolkit neither requires nor ships "
                  "it, and pypdf cannot rasterize. Install it yourself if its licence suits your work: "
                  "python -m pip install pymupdf")


def render(pdf, out_dir, zoom=3.0, rows=2, cols=2):
    """PNG tiles of every page (rows x cols at zoom x, 4% overlap) for a digit-level read of a scan."""
    try:
        import pymupdf
    except ImportError as e:
        raise ImportError(PYMUPDF_NOTICE) from e
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    doc = pymupdf.open(str(pdf))
    for pno, page in enumerate(doc, 1):
        r = page.rect
        w, h = r.width / cols, r.height / rows
        for i in range(rows):
            for j in range(cols):
                clip = pymupdf.Rect(r.x0 + j * w - 0.04 * w * (j > 0), r.y0 + i * h - 0.04 * h * (i > 0),
                                    r.x0 + (j + 1) * w, r.y0 + (i + 1) * h)
                p = out_dir / ("%s_p%d_r%dc%d.png" % (Path(pdf).stem, pno, i + 1, j + 1))
                page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip).save(str(p))
                paths.append(p)
    return paths


def pdf_text(pdf):
    """The text layer of a PDF ('' for a scan), for matching a download to its record. PyMuPDF where it is present,
    which is what this has always read with, else pypdf."""
    try:
        import pymupdf
    except ImportError:
        from pypdf import PdfReader
        return "".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)
    return "".join(p.get_text() for p in pymupdf.open(str(pdf)))


# --- skeleton ---------------------------------------------------------------------------------

def _cell(v):
    return re.sub(r"\s+", " ", str(v if v is not None else "")).replace("|", "/").strip()


def skeleton(searches, columns, key, files, manifest, label_of=None, sort_key=None):
    """Markdown: the search table, one row table per search with a File column, files with sha256, zeros.
    columns: [(header, field)]; files: {row key: held file name}; manifest: {held rel: sha256}."""
    label_of = label_of or (lambda s: s.get("label", ""))
    md = ["### Searches", "", "| Search | Results |", "|---|---|"]
    for s in searches:
        c = int(s.get("count") or 0)
        md.append("| %s | %s |" % (_cell(label_of(s)), "**0**" if c == 0 else c))
    for s in searches:
        if not s.get("rows"):
            continue
        rows = sorted(s["rows"], key=sort_key) if sort_key else s["rows"]
        md += ["", "#### %s" % _cell(label_of(s)), "",
               "| %s | File |" % " | ".join(h for h, _ in columns),
               "|%s---|" % "---|" * len(columns)]
        for r in rows:
            f = files.get(r.get(key))
            md.append("| %s | %s |" % (" | ".join(_cell(r.get(fld)) for _, fld in columns),
                                       "`%s`" % f if f else "not in scope"))
    md += ["", "### Files held", "", "| File | sha256 |", "|---|---|"]
    for k, f in files.items():
        sha = next((h for rel, h in manifest.items() if rel.endswith("/" + f) or rel == f), None)
        md.append("| %s | %s |" % (f, sha or "not held"))
    zeros = [_cell(label_of(s)) for s in searches if not int(s.get("count") or 0)]
    md += ["", "### Searches that returned nothing", ""] + (["- %s" % z for z in zeros] or ["- none"])
    return "\n".join(md) + "\n"


# --- identity numbers -------------------------------------------------------------------------

def tc_valid(s):
    """Turkish TC identity number checksum: True/False; None when s is not 11 plain digits."""
    s = (s or "").strip()
    if len(s) != 11 or not s.isdigit():
        return None
    d = [int(c) for c in s]
    if d[0] == 0:
        return False
    return (sum(d[0:9:2]) * 7 - sum(d[1:8:2])) % 10 == d[9] and sum(d[:10]) % 10 == d[10]


CHECKSUMS = {"tr_tc": tc_valid, "none": lambda s: None}


def _printed(s):
    s = (s or "").strip()
    if s.isdigit():
        return s, "", True
    m = re.match(r"^(\d*)\*+(\d*)$", s)
    if not m:
        return "", "", False
    return m.group(1), m.group(2), False


def compare_ids(a, b):
    """Compare two printed numbers (whole, or masked as digits*digits) without exposing them."""
    pa, sa, wa = _printed(a)
    pb, sb, wb = _printed(b)
    if wa and wb:
        return ("same" if pa == pb else "different"), max(len(pa), len(pb))
    if wa:
        pa, sa = pa[:len(pb)], pa[len(pa) - len(sb):] if sb else ""
    elif wb:
        pb, sb = pb[:len(pa)], pb[len(pb) - len(sa):] if sa else ""
    k = min(len(pa), len(pb))
    j = min(len(sa), len(sb))
    n = k + j
    if n == 0:
        return "not comparable", 0
    same = pa[:k] == pb[:k] and (sa[len(sa) - j:] == sb[len(sb) - j:] if j else True)
    return ("same on printed digits" if same else "different on printed digits"), n


def check_state(s, scheme="tr_tc", length=11):
    v = CHECKSUMS[scheme](s)
    if v is True:
        return "checksum passes"
    if v is False:
        return "checksum FAILS"
    lead, trail, whole = _printed(s)
    if whole:
        return "whole (no checksum for this scheme)"
    if lead or trail:
        return "masked (%d of %d digits printed)" % (len(lead) + len(trail), length)
    return "not a number"


def idcheck(keys_path, name, scheme="tr_tc", length=11):
    """Lines describing one name's key-table rows and every pair; never prints a number."""
    with io.open(keys_path, encoding="utf-8", newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if (r.get("name") or "").strip() == name]
    if not rows:
        return ["%s: no rows in %s" % (name, Path(keys_path).name)]
    labels = ["#%d %s (%s)" % (i, r["gazette"], (r.get("tie") or "").strip()[:60]) for i, r in enumerate(rows, 1)]
    out = ["%s: %d rows" % (name, len(rows))]
    for lab, r in zip(labels, rows):
        out.append("  %s: %s" % (lab, check_state(r["id_number"], scheme, length)))
    out.append("pairs:")
    for (la, ra), (lb, rb) in combinations(zip(labels, rows), 2):
        verdict, n = compare_ids(ra["id_number"], rb["id_number"])
        if verdict in ("same on printed digits", "different on printed digits"):
            verdict = "%s (%d of %d)" % (verdict, n, length)
        out.append("  %s ~ %s: %s" % (la.split(" (")[0], lb.split(" (")[0], verdict))
    return out
