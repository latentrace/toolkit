"""Frozen fixtures: the first form read live edges_v2/documents_v2 and
depended on E90254 existing with a populated source_ids. apply_fec touches
edge_id/source_ids/notes on edges and mints doc rows reindexed to the docs
frame's columns; preconditions live here."""
import pandas as pd, pytest
from wt.sources.fec.apply_fec import apply, next_s_id

TODAY = "2026-06-03"


@pytest.fixture
def edges():
    rows = [
        {"edge_id": "E90254", "source": "P90010", "target": "O90050",
         "relationship_canonical": "DONATED_TO",
         "source_ids": "S90123", "notes": "seed edge note"},
        {"edge_id": "E90300", "source": "P90011", "target": "O90051",
         "relationship_canonical": "DONATED_TO",
         "source_ids": "", "notes": ""},
    ]
    return pd.DataFrame(rows, dtype=str)


@pytest.fixture
def docs():
    rows = [
        {"id": "S90123", "name": "Secondary source", "doc_type": "news",
         "outlet": "Wire", "sourceUrl": "https://x/1", "tier": "corroborated",
         "notes": ""},
        {"id": "S90400", "name": "Other doc", "doc_type": "filing",
         "outlet": "", "sourceUrl": "https://x/2", "tier": "ground_truth",
         "notes": ""},
    ]
    return pd.DataFrame(rows, dtype=str)


def _m(edge_id, amt="1000000", img="202406019..."):
    return {"edge_id": edge_id, "status": "matched", "committee_id": "C99000580",
            "amount": amt, "date": "2024-06-01", "image": img,
            "pdf_url": "https://docquery.fec.gov/x.pdf", "sub_id": "SUBA"}


def test_matched_backfills_source_ids_union_and_notes(edges, docs):
    before = edges[edges["edge_id"] == "E90254"].iloc[0]["source_ids"]
    assert before.strip() != ""                       # already had a secondary source
    e_out, d_out = apply(edges, docs, [_m("E90254")], TODAY)
    r = e_out[e_out["edge_id"] == "E90254"].iloc[0]
    new_sid = next_s_id(docs)
    assert before in r["source_ids"] and new_sid in r["source_ids"]   # union, kept
    assert "[FEC 2026-06-03:" in r["notes"]
    # minted FEC doc
    dn = d_out[d_out["id"] == new_sid].iloc[0]
    assert dn["doc_type"] == "fec_schedule_a"


def test_review_logs_attempt_without_changing_source_ids(edges, docs):
    before = edges[edges["edge_id"] == "E90254"].iloc[0]["source_ids"]
    e_out, d_out = apply(edges, docs, [{"edge_id": "E90254", "status": "review",
                                        "candidate_subs": ["A", "B"]}], TODAY)
    r = e_out[e_out["edge_id"] == "E90254"].iloc[0]
    assert r["source_ids"] == before
    assert "[ENRICH_ATTEMPT 2026-06-03:" in r["notes"]
    assert len(d_out) == len(docs)                     # no doc minted


def test_touches_only_target_edge(edges, docs):
    e_out, _ = apply(edges, docs, [_m("E90254")], TODAY)
    assert set(e_out[(e_out != edges).any(axis=1)]["edge_id"]) == {"E90254"}
    assert len(e_out) == len(edges)
