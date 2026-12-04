"""FEC provenance backfill driver (T1-B #7) — the FEC-eligible DONATED_TO edges.

Run in the network-enabled terminal lane (needs api.open.fec.gov egress):
    export FEC_API_KEY=...            # do NOT hardcode; client reads this
    python run_fec.py --validate
    python run_fec.py --dry-run
    python run_fec.py

Outputs (audit logs; NOT canonical):
    fec_extract.csv      per eligible edge: committee_id, FEC amount/date, sub_id,
                         image, pdf_url, match status
    fec_edges_diff.csv   matched -> source-id backfill instructions for apply_fec
    fec_ineligible.csv   the DONATED_TO edges FEC can't cover (gifts/payments/
                         (c)(4) transfers) -> relationship-relabel candidates for chat

Resolves recipient committee -> committee_id, pins the specific Schedule-A receipt
by donor surname + the edge's stated amount. apply_fec (gated) unions the FEC
source into source_ids and mints the Schedule-A document; tier upgrade is suggested,
decided in chat.
"""
from wt import paths
import argparse
import csv
import os
import re
import pandas as pd
from wt.sources.fec.fec_resolver import match_committee, match_contribution
from wt.sources.fec.fec_parse import parse_amount, clean_committee_name

PAC = re.compile(r"\bPAC\b|committee|super pac|victory|for (congress|senate|president)",
                 re.I)
EXTRACT_COLS = ["edge_id", "donor", "recipient", "committee_id", "committee_src",
                "fec_amount", "fec_date", "sub_id", "image", "pdf_url", "status"]
DIFF_COLS = ["edge_id", "status", "committee_id", "amount", "date", "image", "pdf_url", "sub_id"]
INELIG_COLS = ["edge_id", "donor", "recipient", "reason"]


class _DryClient:
    def committees(self, name): return []
    def schedule_a(self, cid, donor): return []


def _eligible(recipient_name, recipient_class):
    return bool(PAC.search(recipient_name)) or "pac" in (recipient_class or "").lower() \
        or "committee" in (recipient_class or "").lower()


def load_overrides(path=str(paths.INPUTS / "committee_overrides.csv")):
    """Hand-verified recipient -> committee_id map (keyed by edge_id), each with a
    source_url. Lets us pin a committee the FEC name-search can't surface (buried
    past the result window, renamed, or sharing a name with other committees)
    WITHOUT the gate guessing — the human-verified id replaces the name match, and
    the contribution is still pinned honestly against it."""
    try:
        df = pd.read_csv(path, dtype=str).fillna("")
    except FileNotFoundError:
        return {}
    return {row["edge_id"]: {"committee_id": row["committee_id"],
                             "source_url": row.get("source_url", "")}
            for _, row in df.iterrows() if row.get("committee_id")}


def run(client, nodes_path=str(paths.NODES), edges_path=str(paths.EDGES),
        overrides_path=str(paths.INPUTS / "committee_overrides.csv")):
    n = pd.read_csv(nodes_path, dtype=str).fillna("")
    e = pd.read_csv(edges_path, dtype=str).fillna("")
    nm = dict(zip(n["id"], n["name"])); ncls = dict(zip(n["id"], n["classification"]))
    dt = e[(e["relationship_canonical"] == "DONATED_TO") & (e["tier"] == "tentative")]
    overrides = load_overrides(overrides_path)

    extract, diff, inelig = [], [], []
    for _, r in dt.iterrows():
        donor, recip = nm.get(r["source"], ""), nm.get(r["target"], "")
        if not _eligible(recip, ncls.get(r["target"], "")):
            inelig.append({"edge_id": r["edge_id"], "donor": donor, "recipient": recip,
                           "reason": "not FEC-eligible (gift/payment/501c transfer) — relabel relationship"})
            continue
        amount = parse_amount(r["notes"])
        ov = overrides.get(r["edge_id"])
        if ov:
            cid, src = ov["committee_id"], ov["source_url"]
        else:
            cm = match_committee(clean_committee_name(recip), client.committees(clean_committee_name(recip)))
            if cm.status != "matched":
                extract.append({**{c: "" for c in EXTRACT_COLS}, "edge_id": r["edge_id"],
                                "donor": donor, "recipient": recip, "status": f"committee_{cm.status}"})
                diff.append({"edge_id": r["edge_id"], "status": f"committee_{cm.status}",
                             "committee_id": "", "amount": amount or "", "date": "",
                             "image": "", "pdf_url": "", "sub_id": ""})
                continue
            cid, src = cm.committee_id, ""
        m = match_contribution(donor, amount, client.schedule_a(cid, donor))
        extract.append({"edge_id": r["edge_id"], "donor": donor, "recipient": recip,
                        "committee_id": cid, "committee_src": src, "fec_amount": m.amount or "",
                        "fec_date": m.date, "sub_id": m.sub_id, "image": m.image,
                        "pdf_url": m.pdf_url, "status": m.status})
        diff.append({"edge_id": r["edge_id"], "status": m.status,
                     "committee_id": cid, "amount": m.amount or amount or "",
                     "date": m.date, "image": m.image, "pdf_url": m.pdf_url, "sub_id": m.sub_id})

    for path, cols, rows in [("fec_extract.csv", EXTRACT_COLS, extract),
                             ("fec_edges_diff.csv", DIFF_COLS, diff),
                             ("fec_ineligible.csv", INELIG_COLS, inelig)]:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader(); w.writerows(rows)

    matched = sum(1 for x in extract if x["status"] == "matched")
    print(f"DONATED_TO tentative={len(dt)} | FEC-eligible={len(extract)} matched={matched} | "
          f"ineligible(relabel)={len(inelig)}")
    print("wrote fec_extract.csv + fec_edges_diff.csv + fec_ineligible.csv "
          "(apply_fec backfills source_ids behind the gate)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--validate", action="store_true")
    a = ap.parse_args()
    if a.validate:
        from wt.sources.fec.fec_client import BASE, _load_dotenv
        _load_dotenv()
        tok = "set" if os.environ.get("FEC_API_KEY") else "MISSING — set FEC_API_KEY (or add it to .env)"
        print(f"FEC_API_KEY: {tok}\nConfirm live:\n  GET {BASE}/committees/?q=ActBlue&api_key=...  -> results[] with committee_id\n"
              f"  GET {BASE}/schedules/schedule_a/?committee_id=<id>&contributor_name=Doe&api_key=...  -> results[]\n"
              "If response keys differ, adjust normalize_contribution in fec_parse.py.")
    elif a.dry_run:
        run(_DryClient())
    else:
        from wt.sources.fec.fec_client import FecClient
        run(FecClient())
