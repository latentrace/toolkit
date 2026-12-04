"""Canaries for wt/graph/render_review.py — the render-only adjudication
review page (R1 Phase 2a).

Contract under test:
- evidence-RICH for the human: the page shows the flagger's basis,
  all_matches, suggested_note, and the canon node's notes. This is the
  inverse of the model-packet starvation in wt/graph/preannotate.py, on
  purpose: starvation is an anti-correlation device for MODEL packets only;
  the human gate is designed to see the evidence.
- advisory column: when a pre-annotation advisory map is provided the page
  shows it, labeled advisory; absent, the column reads unannotated. The
  advisory is a column, not a decision.
- no append template: the page used to carry a ready-to-edit append_kickout.py command per item;
  the kickout log and its writer were retired 2026-10-04, so the page carries no command.
- render-only: writes exactly the caller's output path; no canon path is
  written; input is staged rows, never a live fetch.
- escaping: hostile text in a name/note renders inert.
"""
from pathlib import Path

from wt.graph import render_review as rr

REPORT_ROWS = [
    {"cand_id": "C001", "cand_name": "Quillmere GSI AIV II, L.P.",
     "disposition": "REVIEW", "near_id": "O90982",
     "near_name": "Quillmere GSI AIV, L.P.",
     "basis": "1-token core miss: ii", "suggested_note": "possible sibling fund",
     "all_matches": "O90982:near_name"},
    {"cand_id": "C002", "cand_name": "<script>alert(1)</script> Holdings",
     "disposition": "REVIEW", "near_id": "", "near_name": "",
     "basis": "new quillmere-family node", "suggested_note": "",
     "all_matches": ""},
]
NODES = {
    "O90982": {"id": "O90982", "name": "Quillmere GSI AIV, L.P.",
              "schema": "Organization", "jurisdiction": "US-DE",
              "leiCode": "LEI0982", "tier": "corroborated",
              "notes": "[TAG 2026-06-13: prior adjudication DISTINCT vs O96780]"},
}


def test_page_is_evidence_rich(tmp_path):
    out = tmp_path / "review.html"
    rr.write_page(REPORT_ROWS, NODES, out_path=out, batch_id="B1")
    html_text = out.read_text(encoding="utf-8")
    assert "1-token core miss: ii" in html_text          # flagger basis
    assert "O90982:near_name" in html_text                # all_matches
    assert "possible sibling fund" in html_text          # suggested_note
    assert "prior adjudication DISTINCT vs O96780" in html_text  # canon notes
    assert "LEI0982" in html_text                        # canon identity field


def test_advisory_column_when_present_and_absent(tmp_path):
    out = tmp_path / "review.html"
    rr.write_page(REPORT_ROWS, NODES, out_path=out, batch_id="B1",
                  advisories={"C001": "ROUTE"})
    text = out.read_text(encoding="utf-8")
    assert "ROUTE" in text and "advisory" in text.lower()
    assert "unannotated" in text.lower()  # C002 has none


def test_no_command_for_the_retired_kickout_writer_rides_the_page(tmp_path):
    # tools/loops/append_kickout.py is gone; a page that still told
    # the reader to run it would send them to a script that does not exist.
    out = tmp_path / "review.html"
    rr.write_page(REPORT_ROWS, NODES, out_path=out, batch_id="B1")
    text = out.read_text(encoding="utf-8")
    assert "append_kickout" not in text and "kickout" not in text.lower()
    assert "class=\"cmd\"" not in text and "append command" not in text
    assert "C001" in text                                # each item still names its candidate


def test_hostile_text_is_escaped(tmp_path):
    out = tmp_path / "review.html"
    rr.write_page(REPORT_ROWS, NODES, out_path=out, batch_id="B1")
    text = out.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in text
    assert "&lt;script&gt;" in text


def test_writes_only_the_given_path(tmp_path):
    out = tmp_path / "sub" / "review.html"
    rr.write_page(REPORT_ROWS, NODES, out_path=out, batch_id="B1")
    assert out.exists()
    assert {p.name for p in tmp_path.rglob("*") if p.is_file()} == {"review.html"}
