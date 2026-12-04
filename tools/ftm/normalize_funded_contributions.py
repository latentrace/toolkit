#!/usr/bin/env python3
"""v2 pre-step: normalize mis-canonicalized political contributions.

36 core edges carry relationship_canonical=FUNDED while their original_verb is
CONTRIBUTED, role is donor/contributor, and notes carry the donation amount_usd
tag -- i.e. they are political CONTRIBUTIONS that were canonicalized to the wrong
verb (FUNDED, which the FtM projector routes to a generic UnknownLink). This
retags them to CONTRIBUTED_TO, the verb the signed map (amendment #6) already
routes to FtM Payment, so the typed amountUsd surfaces as Payment:amount on
export. The 31 OTHER FUNDED edges (role funder/backer/seeder; no amount, no
CONTRIBUTED origin) are genuine VC/PE funding ties and are left untouched.

DETERMINISTIC, no LLM. DEFAULT = dry-run (work/ftm_v2_norm/, read-only over
canon). --apply writes canon in place with a .bak alongside.

SELECTION (triple-guarded): relationship_canonical == FUNDED AND original_verb ==
CONTRIBUTED. Asserts the set equals {role ~ donor/contributor} and {has
amount_usd=} (all three partitions are the same 36 edges) before writing; any
divergence STOPS (a count-is-not-content guard, the V1 lesson).
"""
import csv, re, sys, shutil
from pathlib import Path
sys.path.insert(0, ".")
from wt import paths

APPLY = "--apply" in sys.argv
OLD, NEW = "FUNDED", "CONTRIBUTED_TO"
AMT = re.compile(r"amount_usd=[0-9]")
NOTE = ("[JOB-GNBRGV-V2 2026-06-18: relationship_canonical FUNDED->CONTRIBUTED_TO "
        "(political contribution; original_verb CONTRIBUTED; routes to FtM Payment)]")

def dest(c: Path) -> Path:
    if APPLY: return c
    d = paths.WORK / "ftm_v2_norm"; d.mkdir(parents=True, exist_ok=True); return d / c.name

def load(p):
    with open(p, newline="", encoding="utf-8") as f:
        r = csv.DictReader(f); return r.fieldnames, list(r)

fields, edges = load(paths.EDGES)
sel = [r for r in edges
       if r["relationship_canonical"] == OLD and (r.get("original_verb") or "") == "CONTRIBUTED"]

# --- content-validity guards (STOP, never guess) ---
by_role = [r for r in edges if r["relationship_canonical"] == OLD
           and re.search(r"donor|contributor", r.get("role") or "")]
by_amt = [r for r in edges if r["relationship_canonical"] == OLD
          and AMT.search(r.get("notes") or "")]
sids, rids, aids = ({r["edge_id"] for r in s} for s in (sel, by_role, by_amt))
if not (sids == rids == aids):
    print("CONTENT-VALIDITY FAIL: the FUNDED+CONTRIBUTED / role / amount partitions "
          f"diverge -> sel={len(sids)} role={len(rids)} amt={len(aids)}. STOP.")
    sys.exit(3)
if len(sel) != 36:
    print(f"EXPECTED-DELTA FAIL: selected {len(sel)} edges, expected 36. STOP (re-derive).")
    sys.exit(3)

# --- apply the retag + append-only provenance ---
for r in sel:
    r["relationship_canonical"] = NEW
    n = (r.get("notes") or "").rstrip()
    r["notes"] = (n + " | " + NOTE) if n else NOTE

out = dest(paths.EDGES)
if APPLY:
    shutil.copy2(paths.EDGES, str(paths.EDGES) + ".bak.ftm_v2_norm")
with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(edges)

print(f"MODE: {'APPLY (canon + .bak)' if APPLY else 'DRY-RUN (work/ftm_v2_norm/)'}")
print(f"edges_v2: relationship_canonical {OLD}->{NEW} on {len(sel)} edges "
      f"(FUNDED+CONTRIBUTED == role donor/contributor == has amount_usd; 31 other "
      f"FUNDED untouched) -> {out}")
print("EXPECTED-DELTA: exactly 36 edges retagged FUNDED->CONTRIBUTED_TO + 36 notes "
      "appended; 0 rows added/removed; no other column or edge touched.")
