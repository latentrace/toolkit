"""Build the frozen FtM export fixture. A fixture builder, not a test: the leading underscore keeps pytest from
collecting it. Every row is invented, on the demo graph's cast, and exists to reach one branch of the projector:
node typing, edge families, the security tri-split, the office four-way, the deal fold and the Tier C columns. It
writes the CSVs and regenerates expected_entities.json from the code as it stands, so read that diff before
committing one.

    PYTHONPATH=. python tests/fixtures/ftm_demo/_build.py
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from wt.dossier.loader import CanonSource
from wt.ftm_export.project import build_export

OUT = Path(__file__).resolve().parent
ANCHOR = "P90001"

NODE_COLS = ["id", "name", "schema", "subtype_legacy", "classification", "ownership_context", "person_role", "jurisdiction",
             "nationality", "incorporationDate", "address", "address_normalized", "key_identifier", "leiCode", "taxNumber",
             "registrationNumber", "legalForm", "status", "tier", "canonical_node_id", "external_ids", "notes", "alias", "topics",
             "cikCode", "uniqueEntityId", "vatCode", "cageCode", "giiNumber", "isin", "isinCode", "ticker", "wikidataId", "dunsCode",
             "country", "amountUsd"]
EDGE_COLS = ["edge_id", "source", "target", "relationship_canonical", "original_verb", "role", "post", "tier", "Q", "R", "F", "C",
             "confidence_score", "source_ids", "startDate", "endDate", "status", "extraction_method", "lead_type", "notes", "sharesValue"]
LEAF_COLS = [c for c in EDGE_COLS if c not in ("post", "sharesValue")]
DOC_COLS = ["id", "name", "type", "doc_type", "outlet", "sourceUrl", "archive_url", "date", "tier", "notes", "contentHash"]
DEAL_COLS = ["id", "name", "type", "deal_type", "instrument_legacy", "value_usd_low", "value_usd_high", "date", "legal_authority",
             "cfius_status", "status", "tier", "notes", "amountUsd", "currency"]

NODES = [
    dict(id=ANCHOR, name="Avery Lindqvist", schema="Person", subtype_legacy="engineer", person_role="gov_official;executive", status="active"),
    dict(id="P90051", name="Callum Desrosiers", schema="Person", subtype_legacy="political_appointee", person_role="gov_official", jurisdiction="US", status="active"),
    dict(id="O90001", name="Lindqvist Marine Engineering LLC", schema="Organization", classification="pe_fund", ownership_context="fund_vehicle",
         jurisdiction="US-DE", address="200 Example Street, Northmarch", leiCode="DEMO00GRAPH000012931", taxNumber="000000001",
         registrationNumber="CRD:9900001;SEC#:801-000001", legalForm="limited_partnership", status="active", cikCode="9900133", country="US", amountUsd="1200000"),
    dict(id="O90050", name="Northmarch Harbor Commission", schema="Organization", classification="gov_entity", address="1 Quay Road, Northmarch", status="active"),
    dict(id="O96384", name="officeholder", schema="Position", key_identifier="org=O90050", status="active", tier="corroborated"),
    dict(id="O90061", name="Lindqvist Family GP LP", schema="Organization", classification="pe_fund", ownership_context="fund_vehicle", status="active", amountUsd="99999"),
    dict(id="O90034", name="Skerrowmere Terminals LLC", schema="Organization", classification="contractor", jurisdiction="US-DE", leiCode="DEMO00GRAPH000000127",
         legalForm="limited_partnership", status="active"),
    dict(id="O97119", name="Desrosiers for Northmarch Committee", schema="Organization", classification="political_party", registrationNumber="FEC:C99000027", status="active", tier="ground_truth"),
    dict(id="O91070", name="Quillmere GP LLC", schema="Organization", classification="pe_fund", ownership_context="fund_vehicle", status="unknown", tier="lead"),
    dict(id="O91072", name="Harrow Widgets Inc", schema="Security", status="unknown", tier="lead"),
    dict(id="O91118", name="Northmarch bank cash", schema="Security", status="unknown", tier="lead"),
    dict(id="O90229", name="Harbor Street Program", schema="Organization", classification="gov_entity", status="active"),
    dict(id="O99001", name="Synthetic Charitable Foundation", schema="Organization", classification="nonprofit_501c", taxNumber="990001234"),
    dict(id="O99002", name="Synthetic Holdings Inc", schema="Security", ticker="SYN"),
    dict(id="O99003", name="Harbor Residence Property", schema="Security"),
    dict(id="O99004", name="Synthetic Agency", schema="Organization", classification="gov_entity"),
    dict(id="O99005", name="Synthetic Operating Co", schema="Organization"),
    dict(id="O99006", name="Synthetic Counsel LLP", schema="Organization"),
    dict(id="O99050", name="Sentinel Holdings LLC", schema="Organization", classification="[GAP: LOW_PRIORITY]", legalForm="limited_liability_company", status="redirect"),
]
EDGES = [
    dict(edge_id="E90001", source=ANCHOR, target="O90001", relationship_canonical="FOUNDED", original_verb="CO_FOUNDED", role="cofounder", tier="corroborated", source_ids="S90186", startDate="2009"),
    dict(edge_id="E90002", source=ANCHOR, target="O90050", relationship_canonical="HOLDS_POSITION", original_verb="HOLDS_POSITION", role="Chairman", post="O96384", tier="ground_truth", source_ids="S90001", startDate="3/18/2024", status="active"),
    dict(edge_id="E93409", source=ANCHOR, target="O90061", relationship_canonical="HOLDS_POSITION", original_verb="HOLDS_POSITION", tier="lead", source_ids="S90177", startDate="2016-08"),
    dict(edge_id="E99304", source=ANCHOR, target="O97119", relationship_canonical="DONATED_TO", original_verb="DONATED_TO", role="donor", tier="ground_truth", source_ids="S90386;S90387", startDate="2016-07-11", status="active",
         notes="[FEC 2026-06-15: Avery Lindqvist (P90001) -> Desrosiers for Northmarch Committee (C99000027); total=$36,400 across 2 receipts / 2 contributions; cycles=2016; src=fec_schedule_a discovery]"),
    dict(edge_id="E94227", source=ANCHOR, target="O91070", relationship_canonical="RECEIVED_COMPENSATION", original_verb="RECEIVED_COMPENSATION", tier="lead", source_ids="S90177", startDate="2021-04"),
    dict(edge_id="E90355", source=ANCHOR, target="O90229", relationship_canonical="HAS_CONFLICT_WITH", original_verb="CONFLICT_INTEREST", role="conflict_of_interest", tier="tentative", source_ids="S90285"),
    dict(edge_id="E92030", source=ANCHOR, target="D90012", relationship_canonical="PARTICIPATED_IN", original_verb="deal.parties_derived", role="grantor", tier="tentative", source_ids="S90285", startDate="2024-02"),
    dict(edge_id="E98402", source=ANCHOR, target="O91072", relationship_canonical="FORMER_BENEFICIAL_OWNER", tier="corroborated", source_ids="S90163", status="divested", sharesValue="250000"),
    dict(edge_id="E94251", source=ANCHOR, target="O91118", relationship_canonical="SPOUSE_HOLDS_ASSET", original_verb="SPOUSE_HOLDS_ASSET", tier="lead", source_ids="S90177"),
    dict(edge_id="E99018", source=ANCHOR, target="O90034", relationship_canonical="ADVOCATED_FOR", original_verb="CHAMPIONED", role="champion", tier="tentative", source_ids="S90239", startDate="12/16/2024"),
    dict(edge_id="E99011", source=ANCHOR, target="O99001", relationship_canonical="HOLDS_ASSET", tier="corroborated", status="active"),
    dict(edge_id="E99012", source=ANCHOR, target="O99002", relationship_canonical="HOLDS_ASSET", tier="corroborated", status="active"),
    dict(edge_id="E99013", source=ANCHOR, target="O99003", relationship_canonical="HOLDS_ASSET", tier="corroborated", status="active"),
    dict(edge_id="E99014", source=ANCHOR, target="O99004", relationship_canonical="HELD_POSITION_AT", role="Secretary", tier="corroborated", status="active"),
    dict(edge_id="E90005", source=ANCHOR, target="O90034", relationship_canonical="HELD_POSITION_AT", role="Director", tier="corroborated", status="active"),
    dict(edge_id="E90006", source=ANCHOR, target="O99005", relationship_canonical="HOLDS_POSITION", role="CEO", tier="corroborated", status="active"),
    dict(edge_id="E90007", source=ANCHOR, target="O99006", relationship_canonical="REPRESENTED_BY", tier="corroborated", status="active"),
    dict(edge_id="E90008", source="P90051", target=ANCHOR, relationship_canonical="APPOINTED", role="appointee", tier="corroborated", startDate="3/12/2024", status="active"),
    dict(edge_id="E99019", source=ANCHOR, target="O99050", relationship_canonical="HOLDS_ASSET", tier="corroborated", status="active"),
]
LEAF = [
    dict(edge_id="E92842", source="O91072", target=ANCHOR, relationship_canonical="UNDERLYING_ASSET_OF", original_verb="HOLDS_SECURITIES", tier="lead", source_ids="S90002", status="divested"),
]
DOCS = [
    dict(id="S90001", name="Regional Council: Roll Call Vote", type="Document", doc_type="official_record", date="2024-03-12", tier="ground_truth", sourceUrl="https://example.org/votes/council", contentHash="779a857000000000"),
    dict(id="S90002", name="Office of Public Ethics: Statement of Financial Interests", type="Document", doc_type="official_filing", date="2026", tier="ground_truth", sourceUrl="https://example.org/ethics/statement"),
    dict(id="S90163", name="Office of Public Ethics: Divestiture Agreement", type="Document", doc_type="ethics_filing", date="2024-02-18", tier="ground_truth", sourceUrl="https://example.org/ethics/agreement"),
    dict(id="S90177", name="Office of Public Ethics: Nominee Report", type="Document", doc_type="official_filing", tier="ground_truth", sourceUrl="https://example.org/ethics/nominee"),
    dict(id="S90186", name="Regional Authority: Biography", type="Document", doc_type="official_record", date="2024-03-18", tier="corroborated", sourceUrl="https://example.org/authority/biography"),
    dict(id="S90239", name="The Northmarch Ledger: Terminal Deal", type="Document", doc_type="news_article", date="2024-12-16", tier="corroborated", sourceUrl="https://example.org/ledger/terminal"),
    dict(id="S90285", name="Regional Authority: Notice", type="Document", doc_type="government_record", date="2024-03-12", tier="ground_truth", sourceUrl="https://example.org/authority/notice"),
    dict(id="S90386", name="State Elections Board: Schedule A", type="Document", doc_type="fec_schedule_a", tier="ground_truth", sourceUrl="https://example.org/elections/a1"),
    dict(id="S90387", name="State Elections Board: Schedule A", type="Document", doc_type="fec_schedule_a", tier="ground_truth", sourceUrl="https://example.org/elections/a2"),
]
DEALS = [
    dict(id="D90012", name="Lindqvist Quillmere Divestiture to Family Trusts", type="Deal", deal_type="gift_or_transfer", instrument_legacy="irrevocable_trust_gift", date="2024-02-18", legal_authority="regional_charter", status="completed", tier="corroborated"),
]


def write(name, rows, cols):
    with open(OUT / name, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n", restval="")
        w.writeheader()
        w.writerows(rows)


def main():
    write("nodes.csv", NODES, NODE_COLS)
    write("edges_core.csv", EDGES, EDGE_COLS)
    write("edges_leaf.csv", LEAF, LEAF_COLS)
    write("documents.csv", DOCS, DOC_COLS)
    write("deals.csv", DEALS, DEAL_COLS)
    export = build_export(ANCHOR, CanonSource.from_dir(OUT))
    got = sorted(export.entities, key=lambda e: (e["schema"], e["id"]))
    (OUT / "expected_entities.json").write_text(json.dumps(got, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print("%d entities" % len(got))


if __name__ == "__main__":
    main()
