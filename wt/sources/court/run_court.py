"""CourtListener driver — litigation hydration (T2-A).

Run in the network-enabled terminal lane (needs courtlistener.com egress; set COURTLISTENER_TOKEN to
raise the rate limit):
    python run_court.py --validate
    python run_court.py --dry-run
    python run_court.py

Outputs (audit logs; NOT canonical):
    court_nodes_diff.csv      litigation node -> [COURTLISTENER] docket note (apply_court)
    court_parties_extract.csv docket parties (people + orgs), each cross-referenced
                              to an existing graph node or flagged net-new
    court_counsel_extract.csv attorney + firm per party -> the (currently empty)
                              counsel graph, as candidates

No nodes/edges minted. Party/counsel node minting, REPRESENTED_BY edges, and the
Deal-vs-Event dedup are adjudicated in chat.
"""
from wt import paths
import argparse
import csv
import os
import pandas as pd
from wt.sources.court.court_resolver import match_docket, match_graph_node, build_node_index

NODE_COLS = ["node_id", "label", "status", "docket_id", "case_name", "court",
             "docket_number", "date_filed", "cl_url", "candidate_ids"]
PARTY_COLS = ["case_node_id", "docket_id", "party_name", "party_type",
              "matched_node_id", "matched_schema", "match_status"]
COUNSEL_COLS = ["case_node_id", "docket_id", "attorney_name", "firm",
                "represents_party"]


class _DryClient:
    def search_dockets(self, label): return []
    def parties_with_counsel(self, did): return []


def litigation_targets(nodes, deals):
    d = deals[deals["deal_type"].str.contains("legal|litig|dispos", case=False, na=False)]
    targets = [(r["id"], r["label"]) for _, r in d.iterrows()]
    ev = nodes[(nodes["schema"] == "Event")
               & nodes["name"].str.contains(r"lawsuit|v\.| case|sec v|litig|suit",
                                            case=False, na=False, regex=True)]
    targets += [(r["id"], r["name"]) for _, r in ev.iterrows()]
    return targets


def run(client, nodes_path=str(paths.NODES), deals_path=str(paths.DEALS), limit=None):
    nodes = pd.read_csv(nodes_path, dtype=str).fillna("")
    deals = pd.read_csv(deals_path, dtype=str).fillna("")
    index = build_node_index(nodes)
    targets = litigation_targets(nodes, deals)
    if limit:
        targets = targets[:limit]

    node_rows, party_rows, counsel_rows = [], [], []
    matched = 0
    for nid, label in targets:
        try:
            candidates = client.search_dockets(label)
        except Exception as e:
            # CourtListener 500s on some queries (e.g. a literal "/" in "9/11").
            # A per-target failure is data, not a reason to abort the whole run.
            node_rows.append({"node_id": nid, "label": label, "status": "search_error",
                              "docket_id": "", "case_name": "", "court": "",
                              "docket_number": "", "date_filed": "", "cl_url": "",
                              "candidate_ids": type(e).__name__})
            continue
        m = match_docket(label, candidates)
        url = f"https://www.courtlistener.com/docket/{m.docket_id}/" if m.docket_id else ""
        node_rows.append({"node_id": nid, "label": label, "status": m.status,
                          "docket_id": m.docket_id, "case_name": m.case_name,
                          "court": m.court, "docket_number": m.docket_number,
                          "date_filed": getattr(m, "date_filed", ""), "cl_url": url,
                          "candidate_ids": "|".join(m.candidate_ids)})
        if m.status != "matched":
            continue
        matched += 1
        for party, atts in client.parties_with_counsel(m.docket_id):
            gm = match_graph_node(party["name"], index)
            party_rows.append({"case_node_id": nid, "docket_id": m.docket_id,
                               "party_name": party["name"], "party_type": party["party_type"],
                               "matched_node_id": gm.node_id, "matched_schema": gm.schema,
                               "match_status": gm.status})
            for a in atts:
                counsel_rows.append({"case_node_id": nid, "docket_id": m.docket_id,
                                     "attorney_name": a["name"], "firm": a["firm"],
                                     "represents_party": party["name"]})

    for path, cols, rows in [(str(paths.WORK / "court_nodes_diff.csv"), NODE_COLS, node_rows),
                             (str(paths.WORK / "court_parties_extract.csv"), PARTY_COLS, party_rows),
                             (str(paths.WORK / "court_counsel_extract.csv"), COUNSEL_COLS, counsel_rows)]:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols); w.writeheader(); w.writerows(rows)

    tied = sum(1 for p in party_rows if p["match_status"] == "matched")
    print(f"targets={len(targets)} dockets_matched={matched} | parties={len(party_rows)} "
          f"(tied to existing nodes={tied}) | counsel={len(counsel_rows)}")
    print("wrote court_nodes_diff.csv + court_parties_extract.csv + court_counsel_extract.csv "
          "(no nodes/edges minted — adjudicate in chat)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--validate", action="store_true")
    a = ap.parse_args()
    if a.validate:
        from wt.sources.court.court_client import BASE
        tok = "set" if os.environ.get("COURTLISTENER_TOKEN") else "MISSING (slower, still works)"
        print(f"Token: {tok}\nConfirm live:\n  GET {BASE}/search/?q=Example%20Corp&type=r"
              f" -> results[] with docket_id + caseName\n  GET {BASE}/parties/?docket=<id>"
              f" -> results[] with party_types + nested attorneys\nIf keys differ, adjust"
              " court_parse.py normalizers.")
    elif a.dry_run:
        run(_DryClient(), limit=a.limit)
    else:
        from wt.sources.court.court_client import CourtClient
        run(CourtClient(), limit=a.limit)
