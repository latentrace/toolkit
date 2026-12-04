#!/usr/bin/env python3
"""v1 migration: deals column renames + nodes cikCode promote (Lock 6).

Deterministic, no LLM. DEFAULT = dry-run (writes to work/ftm_migrate_v1/, read-only
over canon). --apply writes canon in place with a .bak alongside. This script does
ONLY the CSV transform; code-reader updates are coordinated by the job per the brief.

deals_v2: label -> name ; effective_date -> date   (value_usd_* deferred to the money job)
nodes_v2: + cikCode (additive). SOURCE CONTRACT = the structured `registrationNumber`
          field ONLY. `notes` is a poison well for identity tokens: it carries the
          adjudications that REMOVED/REASSIGNED CIKs (one reassignment of 2026-06-04
          lives there), so a notes regex resurrects retired CIKs.
CONTENT-VALIDITY GATE: no duplicate cikCode across distinct nodes; a collision STOPS
(a count-match is not a content-match).
"""
import csv, re, sys, shutil
from collections import Counter
from pathlib import Path
sys.path.insert(0, ".")
from wt import paths

APPLY = "--apply" in sys.argv
DEALS_RENAME = {"label": "name", "effective_date": "date"}
CIK = re.compile(r"CIK:(\d+)")

def dest(canon: Path) -> Path:
    if APPLY: return canon
    d = paths.WORK / "ftm_migrate_v1"; d.mkdir(parents=True, exist_ok=True)
    return d / canon.name

def load(p):
    with open(p, newline="", encoding="utf-8") as f:
        r = csv.DictReader(f); return r.fieldnames, list(r)

def save(canon, fields, rows):
    out = dest(canon)
    if APPLY:
        shutil.copy2(canon, str(canon) + ".bak.ftm_align_v1")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
    return out

# --- deals: rename columns ---
df, deals = load(paths.DEALS)
deals_fields = [DEALS_RENAME.get(c, c) for c in df]
for r in deals:
    for old, new in DEALS_RENAME.items():
        if old in r: r[new] = r.pop(old)

# --- nodes: add cikCode (additive) from the STRUCTURED field only ---
nf, nodes = load(paths.NODES)
n_fields = list(nf) + (["cikCode"] if "cikCode" not in nf else [])
filled = 0
for r in nodes:
    m = CIK.search(r.get("registrationNumber", "") or "")   # structured identity field ONLY
    r["cikCode"] = m.group(1) if m else ""
    filled += bool(r["cikCode"])

# --- content-validity gate: no duplicate cikCode across distinct nodes ---
dups = {c: n for c, n in Counter(r["cikCode"] for r in nodes if r["cikCode"]).items() if n > 1}
if dups:
    offenders = {c: [r["id"] for r in nodes if r["cikCode"] == c] for c in dups}
    print("CONTENT-VALIDITY FAIL: duplicate cikCode across nodes ->", offenders)
    sys.exit(3)

d_out = save(paths.DEALS, deals_fields, deals)
n_out = save(paths.NODES, n_fields, nodes)
print(f"MODE: {'APPLY (canon + .bak)' if APPLY else 'DRY-RUN (work/ftm_migrate_v1/)'}")
print(f"deals_v2: renamed {DEALS_RENAME}; rows={len(deals)} (values unchanged) -> {d_out}")
print(f"nodes_v2: +cikCode from registrationNumber ONLY; cikCode filled={filled} (no dup) -> {n_out}")
print(f"EXPECTED-DELTA: deals 2 cols renamed (0 values changed); nodes +1 col cikCode "
      f"({filled} populated, all structured-sourced, no duplicate, no other field touched).")
