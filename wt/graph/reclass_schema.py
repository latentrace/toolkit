"""Schema reclass: mis-modeled financial instruments/accounts Organization->Security
(lt-graph-mutation). Matches canonical convention (bonds/swaps/accounts/
money-market are Security; SICAV-RAIF fund ENTITIES stay Organization). Clears the
wrong classification, appends a [SCHEMA-FIX] note. Edges/ids untouched. Backup+verify.
"""
from wt import paths
import re, shutil
from datetime import date
import pandas as pd

if __name__ != "__main__":  # layout hygiene: script module, runs canonical writes
    raise ImportError(f"{__name__} is a run-on-execute script; invoke via python -m, never import")


TODAY = date.today().isoformat()
n = pd.read_csv(str(paths.NODES), dtype=str).fillna("")
org = n["schema"] == "Organization"

name = n["name"]
def has(p): return name.str.contains(p, case=False, regex=True, na=False)
bond = has(r"corporate bond")
swap = has(r"total return swap|\bswap\b")
acct = has(r"brokerage account|bank account|bank.*cash|\bbank #?\d* .*cash|\(cash\)|money market")
# \bIRA\b is case-SENSITIVE (all-caps only): person given names like "Ira"
# must not match. The named-account forms stay case-insensitive.
ira  = name.str.contains(r"\bIRA\b", case=True, regex=True, na=False) \
       | has(r"ro[t]h ira|rollover ira")

# EXCLUDE: operating LLCs with asset-description names, SICAV fund entities
exclude = has(r"underlying asset") | has(r"sicav")
EXPLICIT_EXCLUDE = set()  # asset-holding LLCs by id, your graph's own
target = org & (bond | swap | acct | ira) & ~exclude & ~n["id"].isin(EXPLICIT_EXCLUDE)

ids = n[target]["id"].tolist()
print(f"reclassifying {len(ids)} Organization -> Security")
print(f"  bonds={int((target&bond).sum())} swaps={int((target&swap).sum())} "
      f"accounts={int((target&acct&~ira).sum())} iras={int((target&ira).sum())}")
print("manifest (id | old_classification | name):")
for _,r in n[target].iterrows():
    print(f"  {r['id']} | {r['classification'] or '-':18} | {r['name'][:60]}")

shutil.copy(str(paths.NODES), str(paths.NODES) + ".pre_schema_reclass.bak")

before_counts = dict(n["schema"].value_counts())
for i in n[target].index:
    old = n.at[i,"classification"]
    n.at[i,"schema"] = "Security"
    n.at[i,"classification"] = ""   # existing Securities carry empty classification
    note = (f"[SCHEMA-FIX {TODAY}: reclassified Organization->Security "
            f"(financial instrument/account); prior classification={old or 'none'}]")
    n.at[i,"notes"] = (n.at[i,"notes"] + " " + note).strip()

# verify
assert len(n) == len(pd.read_csv(str(paths.NODES) + ".pre_schema_reclass.bak", dtype=str)), "row count changed"
remaining = n[(n["schema"]=="Organization") & (bond|swap|acct|ira) & ~exclude & ~n["id"].isin(EXPLICIT_EXCLUDE)]
assert remaining.empty, f"unreclassed instruments remain: {remaining['id'].tolist()}"
after_counts = dict(n["schema"].value_counts())
print(f"schema before: {before_counts}")
print(f"schema after:  {after_counts}")
# .get(): degenerate inputs (zero Security before, zero Organization after)
# must not KeyError between mutation and write
org_b, org_a = before_counts.get("Organization", 0), after_counts.get("Organization", 0)
sec_b, sec_a = before_counts.get("Security", 0), after_counts.get("Security", 0)
print(f"Organization {org_b} -> {org_a} (-{org_b-org_a}); "
      f"Security {sec_b} -> {sec_a}")

n.to_csv(str(paths.NODES), index=False, encoding="utf-8")
print("wrote nodes_v2.csv (edges untouched; ids preserved)")
