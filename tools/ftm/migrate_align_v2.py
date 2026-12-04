#!/usr/bin/env python3
"""promote USD amounts out of freetext notes into typed FtM fields.

Lock 6. Adds amountUsd (number) + currency to edges_v2 and deals_v2 from the structured
value tags, so canon stores money typed instead of inside `notes`. GOAL (the verification):
the FtM export emits the SAME Payment amounts as before, byte-identical -- this migration
only changes WHERE canon holds the amount, not the exported value.

DEFAULT = dry-run (work/ftm_migrate_v2/, read-only over canon). --apply writes canon + .bak.

edges_v2: + amountUsd + currency. amountUsd = the single structured amount tag in notes --
          amount_usd=N | total=$N,NNN | amount=$N,NNN (the donation/FEC forms). currency = USD.
          CONTENT-VALIDITY: exactly one unambiguous amount per edge; an edge whose notes
          carry multiple DIFFERENT amount values is collected and STOPS (review, never guess).
deals_v2: + amountUsd + currency. amountUsd = value_usd_high ONLY when value_usd_low ==
          value_usd_high (a point value); a true range leaves amountUsd blank and keeps
          value_usd_low/high as the Latent Trace sidecar (FtM has no money range).
"""
import csv, re, sys, shutil
from pathlib import Path
sys.path.insert(0, ".")
from wt import paths

APPLY = "--apply" in sys.argv
AMT = re.compile(r"(?:amount_usd=|total=\$?|amount=\$?)([\d,]+)")  # UNION of the 3 structured FEC tag
# forms: amount_usd=N (donations), total=$N,NNN (FEC aggregates), amount=$N,NNN (FEC single). All
# disjoint and verified 0-ambiguous. PROSE dollars ("$1M", "~$400M", ">=$10M") are NOT captured --
# they carry qualifiers/unit-suffixes a deterministic regex must not guess (left freetext, see FINDINGS).

def dest(c):
    if APPLY: return c
    d = paths.WORK / "ftm_migrate_v2"; d.mkdir(parents=True, exist_ok=True); return d / c.name

def load(p):
    with open(p, newline="", encoding="utf-8") as f:
        r = csv.DictReader(f); return r.fieldnames, list(r)

def save(c, fields, rows):
    o = dest(c)
    if APPLY: shutil.copy2(c, str(c) + ".bak.ftm_align_v2")
    with open(o, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
    return o

# --- edges: amountUsd + currency from the structured amount tag ---
ef, edges = load(paths.EDGES)
e_fields = list(ef) + [c for c in ("amountUsd", "currency") if c not in ef]
ambiguous = []; e_filled = 0
for r in edges:
    vals = [v.replace(",", "") for v in AMT.findall(r.get("notes", "") or "")]
    if len(set(vals)) > 1:
        ambiguous.append((r["edge_id"], sorted(set(vals))))
    amt = vals[0] if vals else ""
    r["amountUsd"] = amt
    r["currency"] = "USD" if amt else ""
    e_filled += bool(amt)
if ambiguous:
    print("CONTENT-VALIDITY FAIL: edges with conflicting amount tags ->",
          ambiguous[:10], f"({len(ambiguous)} total). STOP: review, do not guess.")
    sys.exit(3)

# --- deals: amountUsd from a point value only; ranges stay a sidecar ---
dfh, deals = load(paths.DEALS)
d_fields = list(dfh) + [c for c in ("amountUsd", "currency") if c not in dfh]
d_point = d_range = 0
for r in deals:
    lo = (r.get("value_usd_low", "") or "").strip()
    hi = (r.get("value_usd_high", "") or "").strip()
    if lo and hi and lo == hi:
        r["amountUsd"] = hi; d_point += 1
    else:
        r["amountUsd"] = ""
        if lo or hi: d_range += 1
    r["currency"] = "USD" if r["amountUsd"] else ""

e_out = save(paths.EDGES, e_fields, edges)
d_out = save(paths.DEALS, d_fields, deals)
print(f"MODE: {'APPLY (canon + .bak)' if APPLY else 'DRY-RUN (work/ftm_migrate_v2/)'}")
print(f"edges_v2: +amountUsd +currency; {e_filled} amounts promoted (0 ambiguous) -> {e_out}")
print(f"deals_v2: +amountUsd +currency; {d_point} point-values -> amountUsd, {d_range} ranges kept as sidecar -> {d_out}")
print("REGRESSION GATE (terminal): after project.py reads amountUsd/currency, the FtM export "
      "Payment amounts must be byte-identical to pre-migration -- this only moves the source.")
