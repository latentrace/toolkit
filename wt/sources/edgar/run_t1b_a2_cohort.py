"""T1-B leg A2, step 1: extract the fund-vehicle cohort, stage for review.

    py -3.13 -m wt.sources.edgar.run_t1b_a2_cohort   (or python3, sandbox)

Read-only on canonical. Writes (UTF-8, under work/ only):
  work/t1b_a2_cohort.csv         the cohort, one row per org, with basis flags
  work/t1b_a2_cohort_runlog.txt  criteria, counts, sha256

Cohort rule (kickoff §1): active orgs (state.py sense: status != redirect,
inactive/defunct included) with no CIK: token in registrationNumber, AND
(classification == pe_fund  OR  legalForm in LP set  OR  LP/Fund token in name).
LP legalForm set derived 2026-06-11: limited_partnership, FUND, plus ELF codes
T91T and 6XB7 (LP-dominant by member names; HZEH/XTIQ verified non-LP).

STOPS after staging. Review gate (kickoff §6 step 2) precedes the live gate
and any fetch. Expected-no_match note (hazard #1): adviser/GP/management-co
rows cannot match Form-D FTS; adviser_like flags them for the reviewer.
"""
import hashlib

import pandas as pd

from wt.paths import NODES, WORK

LP_FORMS = {"limited_partnership", "FUND", "T91T", "6XB7"}
LP_NAME = r"\b(?:L\.P\.|LP)\b"
FUND_NAME = r"\bFUNDS?\b"
TRAP_TOKENS = ("CAP CORP", "BDC", "INVESTMENT CORP", "TRUST", "FUND",
               "PARTNERS", " GP", "HOLDINGS")  # parent/sub-trap eyeball list (A1)
ADVISER_TOKENS = (" MANAGEMENT", " ADVISORS", " ADVISERS", " GP", " MANAGER")


def main():
    nodes = pd.read_csv(NODES, dtype=str)
    org = nodes[(nodes["schema"] == "Organization")
                & (nodes["status"].fillna("").str.lower() != "redirect")]
    nocik = org[~org["registrationNumber"].fillna("").str.contains("CIK:", na=False)].copy()
    name_u = nocik["name"].fillna("").str.upper()

    b_pe = nocik["classification"] == "pe_fund"
    b_lf = nocik["legalForm"].isin(LP_FORMS)
    b_nm = name_u.str.contains(LP_NAME, regex=True) | name_u.str.contains(FUND_NAME, regex=True)

    cohort = nocik[b_pe | b_lf | b_nm].copy()
    cu = cohort["name"].fillna("").str.upper()
    cohort["basis"] = (b_pe.loc[cohort.index].map({True: "pe_fund;", False: ""})
                       + b_lf.loc[cohort.index].map({True: "legalform;", False: ""})
                       + b_nm.loc[cohort.index].map({True: "name;", False: ""})).str.rstrip(";")
    cohort["trap_flag"] = cu.str.contains("|".join(TRAP_TOKENS), na=False)
    cohort["adviser_like"] = cu.str.contains("|".join(ADVISER_TOKENS), na=False)

    out = cohort[["id", "name", "classification", "legalForm", "status", "tier",
                  "basis", "trap_flag", "adviser_like"]].sort_values("id")
    out_path = WORK / "t1b_a2_cohort.csv"
    out.to_csv(out_path, index=False, encoding="utf-8")
    sha = hashlib.sha256(out_path.read_bytes()).hexdigest()

    lines = [
        "T1-B A2 cohort extract",
        f"nodes_v2 rows read: {len(nodes)} | active orgs: {len(org)} | no-CIK: {len(nocik)}",
        f"basis counts: pe_fund={int(b_pe.sum())} legalform={int(b_lf.sum())} name={int(b_nm.sum())}",
        f"cohort (union): {len(out)}  [draft estimate was ~1,096 on 2026-06-06; delta = drift + rule pinning, review]",
        f"trap_flag rows: {int(out['trap_flag'].sum())} | adviser_like (expected no_match): {int(out['adviser_like'].sum())}",
        f"cohort sha256: {sha}",
        "STAGED ONLY — review gate (kickoff §6 step 2) before live gate / any fetch.",
    ]
    log = "\n".join(lines) + "\n"
    (WORK / "t1b_a2_cohort_runlog.txt").write_text(log, encoding="utf-8")
    print(log)


if __name__ == "__main__":
    main()
