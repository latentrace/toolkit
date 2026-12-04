"""FARA retrieval driver (API-first) — agent/registrant set discovered from the graph.

Targets are NOT a frozen list: role==lobbyist + source-side of FARA edges + a
curated allowlist of known FARA agents, empty here. Extend with
--extra-ids. (role==revolving_door alone is excluded — 111 nodes, mostly non-filers.)

Run in the network-enabled terminal lane (needs efile.fara.gov egress):
    python run_fara.py --validate                 # confirm the moved endpoints
    python run_fara.py --dry-run                   # offline: proves discovery + wiring
    python run_fara.py --extra-ids <id>,<id>       # add more if desired

Outputs (audit logs; NOT canonical): fara_nodes_diff.csv (address + FARA#),
fara_extract.csv (foreign principals -> EDGE CANDIDATES for in-chat adjudication).
Mints NO edges: foreign-principal->node mapping (PIF vs embassy), polarity, tier,
and re-targeting the existing mis-pointed edges are adjudicated in chat.

Writes go to --outdir (default: cwd). Tests pass tmp_path so pytest never
litters the repo root (2026-06-06).
"""
from wt import paths
import argparse
import csv
import os
import pandas as pd
from wt.sources.fara.fara_parse import discover_targets, automap_columns, extract_for_registrants
from wt.sources.fara.fara_resolver import match_registrant, match_person

ALLOWLIST = set()   # known FARA agents the rules miss, by id
NODE_COLS = ["org_id", "name", "status", "reg_number", "address", "reg_status",
             "reg_date", "term_date", "confidence", "reject_reasons"]
EXTRACT_COLS = ["org_id", "registrant_name", "reg_number", "foreign_principal",
                "fp_country", "fees_total", "services"]
PERSON_COLS = ["person_id", "person_name", "reg_number", "primary_registrant",
               "foreign_principal", "match_status"]


def run(registrants, fp_rows, fp_keys, short_forms=(), extra_ids=frozenset(),
        client=None, outdir=str(paths.WORK), person_edges_path=None):
    nodes = pd.read_csv(str(paths.NODES), dtype=str).fillna("")
    edges = pd.read_csv(str(paths.EDGES), dtype=str).fillna("")
    targets = discover_targets(nodes, edges, ALLOWLIST, extra_ids)
    name_of = dict(targets)

    reg_to_orgid, node_rows = {}, []
    for oid, name in targets:
        m = match_registrant(name, registrants)
        node_rows.append({"org_id": oid, "name": name, "status": m.status,
                          "reg_number": m.reg_number, "address": m.address,
                          "reg_status": m.reg_status,
                          "reg_date": m.reg_date, "term_date": m.term_date,
                          "confidence": m.confidence,
                          "reject_reasons": "|".join(m.reject_reasons)})
        if m.status == "matched":
            reg_to_orgid[m.reg_number] = oid

    # API-first: foreign principals + short forms are per-registration-number, so
    # they are fetched only for the firms we matched (respects the 5 req/10s limit).
    # Offline/dry-run passes fp_rows/short_forms directly with client=None.
    if client is not None:
        fp_rows, short_forms = [], list(short_forms)
        for reg in reg_to_orgid:
            fp_rows.extend(client.to_foreign_principals(client.foreign_principals_for(reg)[0]))
            sf_raw, sf_keys = client.short_forms_for(reg)
            short_forms.extend(client.to_shortforms(sf_raw, sf_keys))
        fp_keys = list(fp_rows[0].keys()) if fp_rows else []

    colmap = automap_columns(fp_keys) if fp_keys else {}
    extract = extract_for_registrants(fp_rows, colmap, reg_to_orgid) if colmap else []
    for r in extract:
        r["registrant_name"] = name_of.get(r["org_id"], "")

    # reg_number -> foreign principals (for joining short-form lobbyists to principals)
    reg_fps = {}
    for r in extract:
        reg_fps.setdefault(r["reg_number"], []).append(r["foreign_principal"])

    # PERSON CATCH: named lobbyists on our matched firms' short-forms. Match each discovered PERSON target against those short-forms.
    our_sf = [s for s in short_forms if s.reg_number in reg_to_orgid]
    person_rows = []
    for pid, pname in targets:
        if not pid.startswith("P"):
            continue
        pm = match_person(pname, our_sf)
        if pm.status == "no_match":
            continue
        fps = reg_fps.get(pm.reg_number, [pm.foreign_principal])
        for fp in (fps or [""]):
            person_rows.append({"person_id": pid, "person_name": pname,
                                "reg_number": pm.reg_number,
                                "primary_registrant": pm.primary_registrant,
                                "foreign_principal": fp, "match_status": pm.status})

    with open(os.path.join(outdir, "fara_nodes_diff.csv"), "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=NODE_COLS); w.writeheader(); w.writerows(node_rows)
    with open(os.path.join(outdir, "fara_extract.csv"), "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=EXTRACT_COLS, extrasaction="ignore")
        w.writeheader(); w.writerows(extract)
    # Person edges land under work/, and the destination is explicit so a test can contain it.
    pe_path = person_edges_path or str(paths.WORK / "fara_person_edges.csv")
    with open(pe_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=PERSON_COLS); w.writeheader(); w.writerows(person_rows)

    matched = sum(r["status"] == "matched" for r in node_rows)
    caught = sorted({r["person_id"] for r in person_rows})
    print(f"targets discovered={len(targets)} | registrants matched={matched} | "
          f"foreign-principal rows={len(extract)} | persons caught={len(caught)} {caught}")
    print(f"wrote fara_nodes_diff.csv + fara_extract.csv (-> {outdir}) + {pe_path} "
          "(no edges minted — adjudicate in chat)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--extra-ids", default="")
    ap.add_argument("--outdir", default=str(paths.WORK))
    a = ap.parse_args()
    extra = {x.strip() for x in a.extra_ids.split(",") if x.strip()}
    if a.validate:
        from wt.sources.fara.fara_client import BASE, FOREIGN_PRINCIPALS, REGISTRANTS, SHORT_FORMS
        # print-only by design: exit 2, so nothing keyed on the status reads it as a passed probe
        print("NO REQUEST MADE: --validate prints the endpoints to check by hand; it is not a live probe.\n"
              "Confirm these return JSON record arrays (Registrants is whole-dataset;\n"
              "FP + short-forms are per registration number — {reg} is required):\n"
              f"  {BASE}{REGISTRANTS}\n"
              f"  {BASE}{FOREIGN_PRINCIPALS}\n"
              f"  {BASE}{SHORT_FORMS}\n"
              "If a path moved, update the constants in fara_client.py only.")
        raise SystemExit(2)
    elif a.dry_run:
        run([], [], [], extra_ids=extra, outdir=a.outdir)   # offline: proves discovery + wiring
    else:
        from wt.sources.fara.fara_client import FaraClient
        c = FaraClient()
        reg_rows, reg_keys = c.registrants()
        run(c.to_registrants(reg_rows, reg_keys), [], [], (), extra, client=c, outdir=a.outdir)
