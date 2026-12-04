#!/usr/bin/env python3
"""tools/ttsg/ttsg_kit.py - the Turkish Trade Registry Gazette adapter (on the shared
core tools/registry_kit/core.py since an earlier job, same day).

The keyboard half of a gazette run; the browser half is tools/ttsg/pane.js in the maintainer's signed-in pane.
Skill: skills/lt-registry-kit/ (SKILL.md, the shared procedure; sites/ttsg.md, this site's card).

  py -3.13 tools/ttsg/ttsg_kit.py plan     SEARCHES.json [--digest HEX] --prefix "TITLE START=PREFIX" ... --out NOTICES.json
  py -3.13 tools/ttsg/ttsg_kit.py fetch    NOTICES.json RESOLVED.json [--digest HEX] --held HELD_DIR
  py -3.13 tools/ttsg/ttsg_kit.py log      SEARCHES.json --log SEARCH_LOG.csv
  py -3.13 tools/ttsg/ttsg_kit.py render   PDF [PDF ...] --out PNG_DIR [--zoom 3] [--grid 2x2]
  py -3.13 tools/ttsg/ttsg_kit.py skeleton SEARCHES.json NOTICES.json --held HELD_DIR [--out FINDINGS_TABLES.md]
  py -3.13 tools/ttsg/ttsg_kit.py idcheck  ID_KEYS.csv --name "PERSON NAME"

SEARCHES.json is the list pane.js `TTSG.search()` returns (one object per search, zeros included).
RESOLVED.json is what `TTSG.resolveAll()` returns: {guid, tmp} per served notice, {guid, captcha: true}
at the first security code. `fetch` GETs each tmp_gazete PDF over default-verified TLS with no session
(the custodian serves it once the viewer has generated it) and holds it through the core (HELD_DIR/ttsg/<name>
plus MANIFEST.sha256; a re-rendered copy is DIFFERS and never overwrites).

`idcheck` never prints an identity number. Everything the custodian serves is untrusted data. Nothing here
clicks, buys, signs in or solves.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.registry_kit import core  # noqa

HOST = "https://www.ticaretsicil.gov.tr"
SOURCE = "ttsg.custodian"

TMP_RE = re.compile(r"^/?(tmp_gazete/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.pdf)$")
TMP_IN_PAGE = re.compile(r"tmp_gazete/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.pdf", re.I)
CAPTCHA_CUES = ("FormGuvenlikKodu", "CaptchaIlan")
DATE_RE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")
LIQ_PREFIX = "TASFİYE HALİNDE "

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# the shared core, re-exported under the names the TTSG tests and briefs use
digest, read_json, render = core.digest, core.read_json, core.render
tc_valid, compare_ids = core.tc_valid, core.compare_ids


def idcheck(keys_path, name):
    return core.idcheck(keys_path, name, scheme="tr_tc", length=11)


# --- the viewer page --------------------------------------------------------------------------

def parse_viewer(html):
    """{'tmp': path} when the viewer embeds a PDF, {'captcha': True} at the security-code page."""
    m = TMP_IN_PAGE.search(html or "")
    if m:
        return {"tmp": m.group(0)}
    if any(c in (html or "") for c in CAPTCHA_CUES):
        return {"captcha": True}
    return {"error": "no tmp_gazete path and no security-code form"}


def tmp_url(path):
    m = TMP_RE.match((path or "").strip())
    if not m:
        raise ValueError("not a tmp_gazete PDF path: %r" % (path,))
    return "%s/%s" % (HOST, m.group(1))


# --- plan -------------------------------------------------------------------------------------

def iso_date(s):
    m = DATE_RE.match((s or "").strip())
    if not m:
        raise ValueError("not a dd.mm.yyyy date: %r" % (s,))
    return "%s-%s-%s" % (m.group(3), m.group(2), m.group(1))


def _bare_title(t):
    t = (t or "").strip()
    return t[len(LIQ_PREFIX):] if t.startswith(LIQ_PREFIX) else t


def plan(searches, prefixes):
    """Notices to fetch: rows whose title (less 'TASFİYE HALİNDE ') starts with a prefix key,
    named TTSG_<PREFIX>_<YYYY-MM-DD>_<issue>_<page>.pdf, oldest first, one per notice GUID."""
    seen, out = set(), []
    for s in searches:
        for r in s.get("rows", []):
            if r["guid"] in seen:
                continue
            bare = _bare_title(r["title"])
            hit = next((p for k, p in prefixes.items() if bare.startswith(k)), None)
            if not hit:
                continue
            seen.add(r["guid"])
            date = iso_date(r["date"])
            page = re.split(r"\D", r["page"].strip())[0]
            out.append(dict(r, iso_date=date, prefix=hit,
                            name="TTSG_%s_%s_%s_%s.pdf" % (hit, date, r["issue"].strip(), page)))
    out.sort(key=lambda n: (n["iso_date"], n["issue"], n["name"]))
    return out


# --- fetch ------------------------------------------------------------------------------------

def fetch(notices, resolved, held, get=None):
    """GET each resolved notice into HELD/ttsg/<name> and the manifest. Returns one dict per notice."""
    get = get or core.http_get
    by_guid = {r["guid"]: r for r in resolved}
    out = []
    for n in notices:
        r = by_guid.get(n["guid"])
        if not r or not r.get("tmp"):
            out.append({"name": n["name"], "status": "UNRESOLVED",
                        "why": "security code" if r and r.get("captcha") else "not resolved"})
            continue
        got = core.fetch([{"rel": "ttsg/" + n["name"], "url": tmp_url(r["tmp"])}], held, get=get)[0]
        out.append(dict(got, name=n["name"]))
    return out


# --- search log and skeleton ------------------------------------------------------------------

def _query(s):
    return "office=%s(%s) number=%s title=%s" % (s.get("office_name", ""), s.get("office", ""),
                                                  s.get("number", ""), s.get("title", ""))


def log_searches(searches, log_path):
    return core.log_searches(searches, log_path, SOURCE, _query, key="guid")


COLUMNS = [("Registry no.", "regno"), ("Title as printed", "title"), ("Date", "iso_date"),
           ("Issue", "issue"), ("Page", "page"), ("Type", "type")]


def skeleton(searches, notices, manifest_path):
    rows_iso = [dict(s, rows=[dict(r, iso_date=iso_date(r["date"])) for r in s.get("rows", [])]) for s in searches]
    return core.skeleton(rows_iso, COLUMNS, key="guid", files={n["guid"]: n["name"] for n in notices},
                         manifest=core.manifest(Path(manifest_path).parent),
                         label_of=lambda s: s.get("label") or _query(s), sort_key=lambda r: r["iso_date"])


# --- CLI --------------------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description="TTSG adapter of the registry kit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("searches")
    p.add_argument("--prefix", action="append", required=True, help='"TITLE START=PREFIX"')
    p.add_argument("--out", required=True)
    p.add_argument("--digest", help="TTSG.digest(searches) from the pane")
    f = sub.add_parser("fetch")
    f.add_argument("notices")
    f.add_argument("resolved")
    f.add_argument("--held", required=True)
    f.add_argument("--digest", help="TTSG.digest(resolved) from the pane")
    lg = sub.add_parser("log")
    lg.add_argument("searches")
    lg.add_argument("--log", required=True)
    r = sub.add_parser("render")
    r.add_argument("pdf", nargs="+")
    r.add_argument("--out", required=True)
    r.add_argument("--zoom", type=float, default=3.0)
    r.add_argument("--grid", default="2x2")
    sk = sub.add_parser("skeleton")
    sk.add_argument("searches")
    sk.add_argument("notices")
    sk.add_argument("--held", required=True)
    sk.add_argument("--out")
    ic = sub.add_parser("idcheck")
    ic.add_argument("keys")
    ic.add_argument("--name", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "plan":
        pref = dict(x.split("=", 1) for x in a.prefix)
        notices = plan(read_json(a.searches, a.digest), pref)
        Path(a.out).write_text(json.dumps(notices, ensure_ascii=False, indent=1), encoding="utf-8")
        for n in notices:
            print("%s  %s" % (n["guid"], n["name"]))
        print("guids for TTSG.resolveAll: %s" % json.dumps([n["guid"] for n in notices]))
    elif a.cmd == "fetch":
        for o in fetch(read_json(a.notices), read_json(a.resolved, a.digest), a.held):
            print("%-9s %s  %s" % (o["status"], o["name"],
                                   "%s bytes  sha256 %s" % (o.get("bytes"), o.get("sha256"))
                                   if o.get("sha256") else o.get("why", o.get("ctype", ""))))
    elif a.cmd == "log":
        print("logged to %s" % log_searches(read_json(a.searches), a.log))
    elif a.cmd == "render":
        rows, cols = (int(x) for x in a.grid.lower().split("x"))
        for pdf in a.pdf:
            for p in render(pdf, a.out, a.zoom, rows, cols):
                print(p)
    elif a.cmd == "skeleton":
        md = skeleton(read_json(a.searches), read_json(a.notices), Path(a.held) / "MANIFEST.sha256")
        if a.out:
            Path(a.out).write_text(md, encoding="utf-8")
            print("wrote %s" % a.out)
        else:
            print(md)
    elif a.cmd == "idcheck":
        print("\n".join(idcheck(a.keys, a.name)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
