"""T1-B leg A3 run driver: fetch submissions JSON per CIK-holding org, stage diff.

    py -3.13 -m wt.sources.edgar.run_t1b_a3 [--dry-run N]

Runs from the maintainer's terminal (sandbox sec.gov egress proxy-blocked). Reads
LT_SEC_UA from env or .env. Driver only — frozen edgar_client.py
untouched; fetch/probe helpers from t1b_submissions_enrich, parsing from
t1b_apply.parse_submission (both tested, batch 0).

Roster (kickoff §1): active orgs (status != redirect) holding a CIK: token in
registrationNumber after A1+A2 — re-derived from canonical at run time, both
padded and unpadded tokens accepted (the 7 legacy padded rows normalize in
batch 4, not here).

Gates (kickoff §3; failure = stop, runlog written):
  - schema probe on the FIRST 5 fetches: cik, name, stateOfIncorporation,
    ein, formerNames keys present; any missing key aborts the run
  - S-id minted at STAGING (retro 06-11 §9.2) and asserted == S82; the
    Document row itself is created at apply

Writes (all UTF-8, all under work/ — nothing canonical):
  work/t1b_a3_checkpoint.csv  one row per fetched CIK, flushed per row;
                              re-running skips org_ids already present
  work/t1b_a3_diff.csv        staged diff for review (name_check column flags
                              canonical-vs-SEC name mismatches for the reviewer)
  work/t1b_a3_runlog.txt      probe result, counts, sha256, fetched-at

--dry-run N processes only N pending rows, all outputs to *_dryrun paths —
the live checkpoint is never touched (hazard #5).

STOPS after staging. Apply waits for the maintainer's diff review (kickoff §6 step 3:
pilot apply 25 -> review -> remainder).
"""
import argparse
import csv
import datetime
import hashlib
import math
import os
import re
import sys
from collections import Counter

import pandas as pd

from wt.paths import DOCUMENTS, NODES, ROOT, WORK
from wt.sources._base.applyutil import next_s_id
from wt.sources.edgar.edgar_client import EdgarClient
from wt.sources.edgar.t1b_apply import _near_exact, parse_submission
from wt.sources.edgar.t1b_submissions_enrich import fetch_raw, probe_schema

EXPECTED_SOURCE_ID = "S82"   # the id this run expects next; set it for your own graph
BATCH = 250
CKPT_COLS = ["org_id", "name", "cik", "fetch_status", "sec_name", "name_check",
             "state_of_incorporation", "ein", "former_names", "fetched_at"]


def _ua():
    ua = os.environ.get("LT_SEC_UA")
    if not ua:
        env = ROOT / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.startswith("LT_SEC_UA="):
                    ua = line.split("=", 1)[1].strip().strip('"')
    if not ua or "@" not in ua:
        sys.exit("Set LT_SEC_UA in env or .env ('Name (email)') — SEC 403s without it.")
    return ua


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", type=int, default=0, metavar="N",
                    help="process only N pending rows; all outputs to *_dryrun paths")
    args = ap.parse_args()
    tag = "_dryrun" if args.dry_run else ""
    ckpt_path = WORK / f"t1b_a3_checkpoint{tag}.csv"
    diff_path = WORK / f"t1b_a3_diff{tag}.csv"
    runlog_path = WORK / f"t1b_a3_runlog{tag}.txt"

    log = [f"T1-B A3 run driver — start {_utcnow()}"
           + (f" [DRY-RUN n={args.dry_run}]" if args.dry_run else "")]

    def write_log():
        runlog_path.write_text("\n".join(log) + "\n", encoding="utf-8")
        print("\n".join(log))

    nodes = pd.read_csv(NODES, dtype=str)
    org = nodes[(nodes["schema"] == "Organization")
                & (nodes["status"].fillna("").str.lower() != "redirect")].copy()
    reg = org["registrationNumber"].fillna("")
    roster = org[reg.str.contains("CIK:", na=False)].copy()
    roster["cik"] = (roster["registrationNumber"]
                     .str.extract(r"CIK:0*(\d+)", flags=re.IGNORECASE)[0])
    if roster["cik"].isna().any() or roster["cik"].nunique() != len(roster):
        log.append("ROSTER GATE FAILED: unparseable or duplicate CIK tokens")
        write_log()
        sys.exit("roster gate failed — inspect registrationNumber tokens; stop.")
    log.append(f"roster (active orgs holding a CIK): {len(roster)}")

    client = EdgarClient(user_agent=_ua())

    done = set()
    if ckpt_path.exists():
        done = set(pd.read_csv(ckpt_path, dtype=str)["org_id"])
        log.append(f"resume: checkpoint already has {len(done)} rows; skipping those")
    pending = [(r["id"], r["name"] or "", r["cik"])
               for _, r in roster.fillna("").iterrows() if r["id"] not in done]
    if args.dry_run:
        pending = pending[: args.dry_run]
    n_batches = max(1, math.ceil(len(pending) / BATCH))
    log.append(f"pending: {len(pending)} of {len(roster)} (fetch-batches of {BATCH}: {n_batches})")

    probes = 0
    new_file = not ckpt_path.exists()
    with open(ckpt_path, "a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new_file:
            w.writerow(CKPT_COLS)
            fh.flush()
        counts = Counter()
        for org_id, name, cik in pending:
            try:
                raw = fetch_raw(client, cik)
            except Exception as e:
                w.writerow([org_id, name, cik, "fetch_error", "", "", "", "",
                            "", _utcnow()])
                fh.flush()
                counts["fetch_error"] += 1
                log.append(f"fetch_error {org_id} CIK:{cik}: {type(e).__name__}")
                continue
            if probes < 5:
                ok, msg = probe_schema(raw)
                probes += 1
                log.append(f"schema probe {probes}/5 (CIK:{cik}): "
                           f"{'PASS' if ok else 'FAIL'} | {msg}")
                if not ok:
                    write_log()
                    sys.exit("SCHEMA PROBE FAILED — stop and re-plan (kickoff §3).")
            d = parse_submission(raw)
            # Review-aid only (never gates a mutation): EDGAR appends a
            # /XX/ state-of-incorporation suffix to some registrant names.
            sec_name = re.sub(r"\s*/[A-Z]{2}/?\s*$", "", d["name"])
            check = "exact" if _near_exact(name, sec_name) else "MISMATCH"
            w.writerow([org_id, name, cik, "ok", d["name"], check,
                        d["state_of_incorporation"], d["ein"],
                        "|".join(d["former_names"]), _utcnow()])
            fh.flush()
            counts["ok"] += 1
        log.append(f"fetch done {_utcnow()}: counts={dict(counts)}")

    ck = pd.read_csv(ckpt_path, dtype=str).fillna("")
    if not args.dry_run and len(ck) < len(roster):
        log.append("INCOMPLETE — not staging a partial diff; re-run to resume.")
        write_log()
        sys.exit(f"checkpoint has {len(ck)}/{len(roster)} rows; diff not staged.")

    diff = (roster[["id"]].rename(columns={"id": "org_id"})
            .merge(ck, on="org_id", how="left" if args.dry_run else "inner"))
    if args.dry_run:
        diff = diff[diff["fetch_status"].fillna("") != ""].fillna("")
    sid = next_s_id(pd.read_csv(DOCUMENTS, dtype=str))
    if sid != EXPECTED_SOURCE_ID:
        log.append(f"S-ID MISMATCH at staging: next_s_id={sid}, expected "
                   f"{EXPECTED_SOURCE_ID} — concurrent documents_v2 writer?")
        write_log()
        sys.exit("S-ID GATE FAILED — diff not staged; diagnose before re-staging.")
    ok_rows = diff["fetch_status"] == "ok"
    diff["source_id"] = ""
    diff.loc[ok_rows, "source_id"] = sid
    diff.to_csv(diff_path, index=False, encoding="utf-8")
    dsha = hashlib.sha256(diff_path.read_bytes()).hexdigest()

    mm = diff[diff["name_check"] == "MISMATCH"]
    log.append(f"staged {diff_path.name}: {len(diff)} rows, source_id={sid} on "
               f"{int(ok_rows.sum())} fetched rows")
    log.append(f"name MISMATCH rows (REVIEW THESE): {len(mm)}"
               + (f" -> {sorted(mm['org_id'])}" if len(mm) else ""))
    log.append(f"diff sha256: {dsha}")
    log.append(f"finished {_utcnow()}")
    log.append("STAGED ONLY — no apply, no canonical writes. Review gate next "
               "(kickoff §6 step 3: pilot apply 25 -> review -> remainder).")
    write_log()


if __name__ == "__main__":
    main()
