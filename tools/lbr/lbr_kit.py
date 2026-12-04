#!/usr/bin/env python3
"""tools/lbr/lbr_kit.py - the Luxembourg Business Registers adapter of the registry kit.

The keyboard half of an LBR run; the browser half is tools/lbr/pane.js in the maintainer's signed-in pane.
Skill: skills/lt-registry-kit/ (SKILL.md, the shared procedure; sites/lbr.md, this site's card).

  py -3.13 tools/lbr/lbr_kit.py filings  READ.json [--digest HEX] --out FILINGS.json
  py -3.13 tools/lbr/lbr_kit.py plan     FILINGS.json [--deposit L.. ...] [--category DEP ...] [--since YYYY-MM-DD] --out PLAN.json
  py -3.13 tools/lbr/lbr_kit.py ingest   PLAN.json --downloads DIR --held HELD_DIR --rcs B123456 [--clicked CLICKED.json] [--since-minutes 60]
  py -3.13 tools/lbr/lbr_kit.py skeleton READ.json PLAN.json --held HELD_DIR [--out TABLES.md]
  py -3.13 tools/lbr/lbr_kit.py log      READ.json --log SEARCH_LOG.csv
  py -3.13 tools/lbr/lbr_kit.py render   PDF [PDF ...] --out PNG_DIR [--zoom 3] [--grid 2x2]
  py -3.13 tools/lbr/lbr_kit.py idcheck  ID_KEYS.csv --name "PERSON NAME"

READ.json is the list of `LBR.open(rcs)` results from the pane: the app's own cached responses
({status, data}) for the company and its filings. The API is Friendly-Captcha gated, so nothing here or
in pane.js calls it: the app fetches, the kit reads what it fetched.

The app saves every filing as <RCS>.pdf, <RCS> (1).pdf ..., so a file name does not say which filing it
is. `ingest` matches each download by the deposit number its text layer prints (deeds, notices); a scan
with no text layer is matched by the order pane.js clicked it (CLICKED.json, from `LBR.download()`) against
the files' modification times. A file printing a deposit outside the plan is never held. Downloads are
copied, never moved or deleted.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.registry_kit import core  # noqa

SOURCE = "lbr.app"
DEPOSIT_RE = re.compile(r"\bL\d{9}\b")
RCS_RE = re.compile(r"^[A-Z]\d{1,6}$")

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

digest, read_json, render = core.digest, core.read_json, core.render


def idcheck(keys_path, name):
    """Luxembourg national identification numbers (13 digits); no checksum implemented yet."""
    return core.idcheck(keys_path, name, scheme="none", length=13)


# --- the app's cached responses ---------------------------------------------------------------

def _iso(ddmmyyyy):
    s = (ddmmyyyy or "").strip()
    if not re.match(r"^\d{8}$", s):
        raise ValueError("not a ddmmyyyy date: %r" % (s,))
    return "%s-%s-%s" % (s[4:], s[2:4], s[:2])


def _label(labels):
    by = {x.get("language"): x.get("label", "") for x in labels or []}
    return by.get("EN") or by.get("FR") or next(iter(by.values()), "")


def filings_rows(cached):
    """The app's cached /companies/<RCS>/deposits response -> one row per filing, oldest first."""
    items = (cached or {}).get("data", {}).get("items", [])
    rows = [{"rcs": it["companyNumber"], "deposit": it["depositNumber"], "iso_date": _iso(it["depositDate"]),
             "category": it.get("depositTypeCategoryCode", ""), "type": it.get("depositTypeCode", ""),
             "label": _label(it.get("depositTypeLabel")), "file_id": it.get("fileId", "")} for it in items]
    return sorted(rows, key=lambda r: (r["iso_date"], r["deposit"]))


def company_name(cached):
    d = (cached or {}).get("data", {})
    return ((d.get("headOffice") or {}).get("mainTradeName") or {}).get("name", "")


# --- plan -------------------------------------------------------------------------------------

def _name(f):
    if f["category"] == "DEP" and f["type"].startswith("CPT"):
        return "LBR_%s_accounts_%s_%s.pdf" % (f["rcs"], f["iso_date"][:4], f["deposit"])
    return "LBR_%s_%s_%s.pdf" % (f["rcs"], f["iso_date"], f["deposit"])


def plan(filings, deposits=None, categories=None, since=None):
    """Filings to download, named LBR_<RCS>_<YYYY-MM-DD>_<deposit>.pdf (accounts: _accounts_<year filed>_)."""
    known = {f["deposit"] for f in filings}
    if deposits:
        missing = [d for d in deposits if d not in known]
        if missing:
            raise ValueError("not in the filings list: %s" % ", ".join(missing))
    out = []
    for f in filings:
        if deposits and f["deposit"] not in deposits:
            continue
        if categories and f["category"] not in categories:
            continue
        if since and f["iso_date"] < since:
            continue
        out.append(dict(f, name=_name(f)))
    return out


# --- ingest -----------------------------------------------------------------------------------

def _candidates(dl, rcs, since):
    files = [p for p in Path(dl).glob("%s*.pdf" % rcs) if p.is_file()]
    if since is not None:
        files = [p for p in files if p.stat().st_mtime >= since]
    return sorted(files, key=lambda p: p.stat().st_mtime)


def ingest(dl, planned, held, rcs, clicked=None, since=None, text_of=None):
    """Hold each planned filing from the downloads folder; see the module docstring for the matching."""
    if not RCS_RE.match(rcs or ""):
        raise ValueError("not an RCS number: %r" % (rcs,))
    text_of = text_of or core.pdf_text
    want = {p["deposit"]: p for p in planned}
    matched, textless = {}, []
    for f in _candidates(dl, rcs, since):
        body = f.read_bytes()
        if not body.startswith(b"%PDF-"):
            continue
        printed = set(DEPOSIT_RE.findall(text_of(f) or ""))
        if not printed:
            textless.append(f)
            continue
        hits = printed & set(want)
        if len(hits) == 1:
            dep = hits.pop()
            matched.setdefault(dep, (f, "printed deposit number"))
        # printed but outside the plan, or ambiguous: never held
    order = [d for d in (clicked or []) if d in want and d not in matched]
    if order and len(order) == len(textless):
        for dep, f in zip(order, textless):
            matched[dep] = (f, "download order")
    out = []
    for dep, p in want.items():
        if dep not in matched:
            why = "no download printed this deposit"
            if order and len(order) != len(textless):
                why += "; order fallback refused (%d clicked, %d scans)" % (len(order), len(textless))
            out.append({"deposit": dep, "name": p["name"], "status": "UNMATCHED", "how": why})
            continue
        f, how = matched[dep]
        got = core.hold_bytes(held, "lbr/" + p["name"], f.read_bytes())
        out.append(dict(got, deposit=dep, name=p["name"], how=how, src=f.name))
    return out


# --- search log and skeleton ------------------------------------------------------------------

def search_entry(label, filings, company=None):
    name = company_name(company) if company else ""
    return {"label": "%s (%s)" % (label, name) if name else label, "count": len(filings), "rows": filings}


def entries_from_reads(reads):
    out = []
    for r in reads:
        rows = filings_rows(r.get("deposits"))
        out.append(search_entry("number %s" % r.get("rcs", ""), rows, company=r.get("company")))
    return out


COLUMNS = [("Deposit", "deposit"), ("Date", "iso_date"), ("Category", "category"), ("Type", "type"),
           ("Filing", "label")]


def skeleton(searches, planned, held):
    return core.skeleton(searches, COLUMNS, key="deposit", files={p["deposit"]: p["name"] for p in planned},
                         manifest=core.manifest(held), sort_key=lambda r: (r["iso_date"], r["deposit"]))


def log_searches(searches, log_path):
    return core.log_searches(searches, log_path, SOURCE, lambda s: s["label"], key="deposit")


# --- CLI --------------------------------------------------------------------------------------

def _reads(p, expect=None):
    obj = read_json(p, expect)
    return obj if isinstance(obj, list) else [obj]


def main(argv=None):
    ap = argparse.ArgumentParser(description="LBR adapter of the registry kit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("filings")
    f.add_argument("reads")
    f.add_argument("--digest")
    f.add_argument("--out", required=True)
    p = sub.add_parser("plan")
    p.add_argument("filings")
    p.add_argument("--deposit", action="append")
    p.add_argument("--category", action="append")
    p.add_argument("--since")
    p.add_argument("--out", required=True)
    i = sub.add_parser("ingest")
    i.add_argument("plan")
    i.add_argument("--downloads", default=str(Path.home() / "Downloads"))
    i.add_argument("--held", required=True)
    i.add_argument("--rcs", required=True)
    i.add_argument("--clicked", help="JSON list of deposit numbers in click order (LBR.download)")
    i.add_argument("--since-minutes", type=float, default=120.0)
    s = sub.add_parser("skeleton")
    s.add_argument("reads")
    s.add_argument("plan")
    s.add_argument("--held", required=True)
    s.add_argument("--out")
    lg = sub.add_parser("log")
    lg.add_argument("reads")
    lg.add_argument("--log", required=True)
    r = sub.add_parser("render")
    r.add_argument("pdf", nargs="+")
    r.add_argument("--out", required=True)
    r.add_argument("--zoom", type=float, default=3.0)
    r.add_argument("--grid", default="2x2")
    ic = sub.add_parser("idcheck")
    ic.add_argument("keys")
    ic.add_argument("--name", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "filings":
        rows = [row for rd in _reads(a.reads, a.digest) for row in filings_rows(rd.get("deposits"))]
        Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        for row in rows:
            print("%s  %s  %-4s %-8s %s" % (row["deposit"], row["iso_date"], row["category"], row["type"], row["label"]))
    elif a.cmd == "plan":
        out = plan(read_json(a.filings), a.deposit, a.category, a.since)
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        for row in out:
            print("%s  %s" % (row["deposit"], row["name"]))
        print("deposits for LBR.download: %s" % json.dumps([row["deposit"] for row in out]))
    elif a.cmd == "ingest":
        clicked = read_json(a.clicked) if a.clicked else None
        if clicked and isinstance(clicked[0], dict):
            clicked = [c["deposit"] for c in clicked if c.get("status") == "CLICKED"]
        for o in ingest(a.downloads, read_json(a.plan), a.held, a.rcs, clicked=clicked,
                        since=time.time() - 60 * a.since_minutes):
            print("%-9s %s  %s%s" % (o["status"], o["name"], o.get("how", ""),
                                     "  <- %s  sha256 %s" % (o["src"], o["sha256"]) if o.get("src") else ""))
    elif a.cmd == "skeleton":
        md = skeleton(entries_from_reads(_reads(a.reads)), read_json(a.plan), a.held)
        if a.out:
            Path(a.out).write_text(md, encoding="utf-8")
            print("wrote %s" % a.out)
        else:
            print(md)
    elif a.cmd == "log":
        print("logged to %s" % log_searches(entries_from_reads(_reads(a.reads)), a.log))
    elif a.cmd == "render":
        rows, cols = (int(x) for x in a.grid.lower().split("x"))
        for pdf in a.pdf:
            for p in render(pdf, a.out, a.zoom, rows, cols):
                print(p)
    elif a.cmd == "idcheck":
        print("\n".join(idcheck(a.keys, a.name)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
