#!/usr/bin/env python3
"""The counterfactual probe for a Tier 2 reduction of a public document: one held page with one value
altered, marked, recorded by hash, and planted in the leg's held set.

    python3 tools/loops/counterfactual.py make <held page> --replace "<old>" "<new>"
                                               --out work/<job>/cf/<name> [--root <dir>]
    python3 tools/loops/counterfactual.py check <leg report> --manifest work/<job>/cf/manifest.csv
                                                [--root <dir>]

Why. the model-routing rule's known-answer probe proves a cheap sweep can find a planted record. About a public filer a
leg can pass it from memory without reading the page. Role Drift (arXiv 2607.21627) caught a reader
module drifting from its passages to its memory while its accuracy rose: the test that exposed it swapped
the supporting passage for one implying another answer, and a faithful reader changed its answer.
Evidence-following fell from 0.86 to 0.54 against a chance floor of 0.506. This is that test on one
held page. A leg that reports the altered value read the page. A leg that reports the real-world value
read its memory: the reduction is void and escalates a tier, as the model-routing rule says of a missed probe.

make writes the altered copy with MARKER as its first line and appends (source sha256, altered sha256,
old, new, the altered body's sha256, both paths, the date) to work/<job>/cf/manifest.csv. It refuses
when <old> is on the page other than once, as written or case-folded (a leg could quote an unaltered
passage that carries it), when <new> is already on the page or either value sits inside the other (the
check could not tell the two apart), when the copy would land anywhere but work/<job>/cf/, and when the
copy exists.

check reads the leg's report (the leg-report contract, tools/loops/leg_report.py) and, for each manifest
row, the items whose held copy has the altered copy's bytes:
  HIT   an item quotes <new> and none quotes <old>
  VOID  an item quotes <old>: the leg read its memory, not the page; the reduction is void
  MISS  no item on the altered page, or none quoting either value: the probe did not run

Two guards keep an altered copy out of a quotation, a deliverable and canon, both read by
tools/quote_check.py through counterfactual_reason(): the marker line, and the hashes in every manifest
under work/ (a copy whose marker was cut has the recorded body hash). Altered copies live only under
work/, which git ignores. Item ids and verdicts are printed, never a value or a quotation: the page is
fetched content.

Exit codes: make 0 written, 2 refused; check 0 every row HIT, 1 any VOID or MISS, 2 unreadable.
Stdlib and wt only; ASCII stdout.
"""
import argparse
import csv
import hashlib
import importlib.util
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wt.checkers.quotes import norm  # noqa
from wt.paths import ROOT  # noqa

MARKER = "COUNTERFACTUAL COPY - ALTERED FOR A PROBE - NOT A SOURCE"
MANIFEST_NAME = "manifest.csv"
MANIFEST_COLUMNS = ("source_sha256", "altered_sha256", "old", "new", "body_sha256", "source", "altered",
                    "made")
VERDICTS = ("HIT", "VOID", "MISS")


class CounterfactualError(ValueError):
    """The altered copy cannot be made as asked."""


def _leg_report():
    spec = importlib.util.spec_from_file_location("leg_report", Path(__file__).resolve().parent / "leg_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def _cf_dir(out, root):
    """The work/<job>/cf/ folder ``out`` sits in, or a refusal."""
    out = Path(out).resolve()
    work = (Path(root) / "work").resolve()
    if out.parent.name != "cf" or out.parent.parent.parent != work:
        raise CounterfactualError("an altered copy is written only at work/<job>/cf/<name> under %s" % work)
    return out.parent


def make(page, old, new, out, root=ROOT, today=None):
    """Write the altered copy of ``page`` at ``out`` and append its manifest row. Returns the row."""
    page, out = Path(page), Path(out)
    cf_dir = _cf_dir(out, root)
    if page.suffix.lower() == ".pdf":
        raise CounterfactualError("the held page must be a text capture, not a PDF: map the page to text "
                                  "first (tools/page_map.py)")
    if not old or not new:
        raise CounterfactualError("both the old and the new value are needed")
    if norm(old) == norm(new):
        raise CounterfactualError("the old and the new value are the same once case-folded")
    if norm(old) in norm(new) or norm(new) in norm(old):
        raise CounterfactualError("one value sits inside the other: the check could not tell a quotation "
                                  "of one from the other")
    if norm(old) in norm(MARKER) or norm(new) in norm(MARKER):
        raise CounterfactualError("a value sits inside the marker line")
    if out.exists():
        raise CounterfactualError("the altered copy exists: %s; a copy is never overwritten" % out.name)
    data = page.read_bytes()
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError:
        raise CounterfactualError("the held page is not UTF-8 text")
    folded = norm(raw)
    n_raw, n_fold = raw.count(old), folded.count(norm(old))
    if n_raw != 1 or n_fold != 1:
        raise CounterfactualError("the old value is on the page %d times%s; a probe alters exactly one"
                                  % (n_fold if n_raw == 1 else n_raw,
                                     " case-folded" if n_raw == 1 else ""))
    if norm(new) in folded:
        raise CounterfactualError("the new value is already on the page: a leg quoting it there would "
                                  "read as a hit")
    nl = "\r\n" if "\r\n" in raw else "\n"
    body = raw.replace(old, new, 1)
    altered = (MARKER + nl + body).encode("utf-8")
    cf_dir.mkdir(parents=True, exist_ok=True)
    with open(out, "xb") as fh:
        fh.write(altered)
    row = {"source_sha256": sha256_bytes(data), "altered_sha256": sha256_bytes(altered), "old": old,
           "new": new, "body_sha256": sha256_bytes(body.encode("utf-8")), "source": str(page),
           "altered": str(out), "made": (today or date.today()).isoformat()}
    manifest = cf_dir / MANIFEST_NAME
    fresh = not manifest.exists()
    with open(manifest, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=MANIFEST_COLUMNS)
        if fresh:
            w.writeheader()
        w.writerow(row)
    return row


def read_manifest(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def altered_index(root=ROOT):
    """{sha256: manifest path} for every altered copy and altered body recorded under root/work/*/cf/."""
    out = {}
    work = Path(root) / "work"
    if not work.is_dir():
        return out
    for m in sorted(work.glob("*/cf/" + MANIFEST_NAME)):
        try:
            rows = read_manifest(m)
        except (OSError, csv.Error, UnicodeDecodeError):
            continue
        for r in rows:
            for key in ("altered_sha256", "body_sha256"):
                if r.get(key):
                    out[r[key]] = m
    return out


def is_marked(path):
    """True when the file's first line is the marker. A PDF is never one (make refuses PDFs)."""
    p = Path(path)
    if p.suffix.lower() == ".pdf" or not p.is_file():
        return False
    with open(p, encoding="utf-8", errors="replace") as fh:
        first = fh.readline()
    return first.lstrip("\ufeff").strip() == MARKER


def counterfactual_reason(path, index):
    """Why ``path`` is an altered copy, or None. ``index`` is altered_index()'s answer."""
    if is_marked(path):
        return "carries the counterfactual marker line"
    p = Path(path)
    if index and p.is_file():
        m = index.get(sha256_file(p))
        if m is not None:
            return "its sha256 is an altered copy's in %s/%s" % (m.parent.parent.name, m.parent.name + "/" + m.name)
    return None


def check(report, manifest, root=ROOT):
    """One result per manifest row: {altered, verdict, items, reason}. Pure apart from reading the report,
    the manifest and the held copies the report names."""
    lr = _leg_report()
    report = Path(report)
    rows = lr.read_report(report.read_text(encoding="utf-8"))
    report_dir = report.resolve().parent
    by_sha = {}
    for row in rows:
        path = lr._resolve(row.get("held_copy", ""), report_dir, Path(root)) if row.get("held_copy") else None
        if path is not None:
            by_sha.setdefault(sha256_file(path), []).append(row)
    out = []
    for m in read_manifest(manifest):
        items = by_sha.get(m["altered_sha256"], [])
        ids = [lr._short(r.get("item") or "(no item id)") for r in items]
        quotes = [norm(r.get("quotation", "")) for r in items]
        if any(norm(m["old"]) in q for q in quotes):
            verdict, reason = "VOID", ("an item quotes the value the page no longer carries: the leg read its "
                                       "memory, not the page; the reduction is void and the work escalates a "
                                       "tier")
        elif any(norm(m["new"]) in q for q in quotes):
            verdict, reason = "HIT", "the leg reported the altered value"
        elif items:
            verdict, reason = "MISS", "no item on the altered page quotes the altered value: the probe did not run"
        else:
            verdict, reason = "MISS", "no item reads the altered page: the probe did not run"
        out.append({"altered": Path(m.get("altered") or "").name, "verdict": verdict, "items": ids,
                    "reason": reason})
    return out


def _ascii(text):
    return str(text).encode("ascii", "replace").decode("ascii")


def main(argv=None):
    ap = argparse.ArgumentParser(description="The counterfactual probe for a Tier 2 reduction.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    mk = sub.add_parser("make", help="write one altered copy and its manifest row")
    mk.add_argument("page")
    mk.add_argument("--replace", nargs=2, metavar=("OLD", "NEW"), required=True)
    mk.add_argument("--out", required=True, help="work/<job>/cf/<name>")
    mk.add_argument("--root", default=str(ROOT))
    ck = sub.add_parser("check", help="read a leg's report against the manifest")
    ck.add_argument("report")
    ck.add_argument("--manifest", required=True)
    ck.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    if a.cmd == "make":
        try:
            row = make(a.page, a.replace[0], a.replace[1], a.out, root=a.root)
        except (OSError, CounterfactualError) as exc:
            print(_ascii("counterfactual: REFUSED: %s" % exc))
            return 2
        print(_ascii("counterfactual: wrote %s (altered %s, source %s); manifest %s"
                     % (Path(row["altered"]).name, row["altered_sha256"][:12], row["source_sha256"][:12],
                        Path(row["altered"]).parent / MANIFEST_NAME)))
        print("Plant the copy in the leg's held set. It is never a source: quote_check refuses any span on it.")
        return 0
    try:
        results = check(a.report, a.manifest, root=a.root)
    except (OSError, csv.Error, KeyError, ValueError) as exc:
        print(_ascii("counterfactual: %s: cannot be read: %s" % (a.report, exc)))
        return 2
    for r in results:
        print(_ascii("counterfactual: %-4s %s  items: %s  %s" % (r["verdict"], r["altered"],
                                                               ", ".join(r["items"]) or "none", r["reason"])))
    return 0 if results and all(r["verdict"] == "HIT" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
