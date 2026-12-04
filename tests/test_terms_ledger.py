"""Canaries for tools/terms_ledger.py: the ledger rejects a row
outside its vocabularies or without the evidence a read owes (hash, byte count, snapshot path,
checked phrase); a changed snapshot is a mismatch and a missing one is absent, not a failure; a
document unread for 180 days is stale; a catalogue row that points at a court-access card owes a
ledger row; and the committed ledger passes. Inline rows and tmp files only; no live data (the
ledger is not canon)."""
import hashlib
import importlib.util
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _tl():
    spec = importlib.util.spec_from_file_location("terms_ledger", ROOT / "tools" / "terms_ledger.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SHA = "a" * 64


def _row(**kw):
    base = {"catalogue_id": "LEGAL-21", "url": "https://media.sd.gov/UJS/eCourts/eCourts_User_Agreement.pdf",
            "read_date": "2026-10-01", "sha256": SHA, "bytes": "119703", "content_type": "application/pdf",
            "snapshot_path": "terms_snapshots/LEGAL-21/2026-10-01_aaaaaaaaaaaa.pdf", "verdict": "read",
            "automation": "silent", "portal_copy": "no-mirror", "case_facts": "public-record",
            "handoff": "facts-only", "clause_ref": "Prohibited Uses", "known_answer_phrase": "Revised 07/2020",
            "note": ""}
    base.update(kw)
    return base


def _problems(*rows):
    tl = _tl()
    return tl.validate(tl.FIELDS, list(rows))


def test_a_consistent_read_row_passes():
    assert _problems(_row()) == []


def test_vocabularies_are_closed():
    assert any("portal_copy" in p for p in _problems(_row(portal_copy="cannot-store")))
    assert any("handoff" in p for p in _problems(_row(handoff="maybe")))
    assert any("verdict" in p for p in _problems(_row(verdict="fetched")))


def test_a_read_row_owes_its_hash_bytes_path_and_checked_phrase():
    assert any("sha256" in p for p in _problems(_row(sha256="")))
    assert any("byte count" in p for p in _problems(_row(bytes="")))
    assert any("snapshot_path" in p for p in _problems(_row(snapshot_path="terms_snapshots/LEGAL-22/x.pdf")))
    assert any("phrase" in p for p in _problems(_row(known_answer_phrase="")))


def test_an_egress_blocked_row_needs_no_hash():
    blocked = _row(verdict="egress-blocked", sha256="", bytes="", snapshot_path="", known_answer_phrase="",
                   note="HTTP 403, not retried")
    assert _problems(blocked) == []


def test_a_duplicate_read_is_flagged():
    assert any("duplicate" in p for p in _problems(_row(), _row()))


def test_staleness_uses_the_newest_read_of_each_document():
    tl = _tl()
    old = _row(read_date="2026-01-01")
    new = _row(read_date="2026-09-30")
    assert tl.stale([old], today=date(2026, 10, 1)) != []
    assert tl.stale([old, new], today=date(2026, 10, 1)) == []


def test_a_changed_snapshot_is_a_mismatch_and_a_missing_one_is_absent(tmp_path):
    tl = _tl()
    body = b"%PDF-1.7 terms"
    rel = "terms_snapshots/LEGAL-21/2026-10-01_x.pdf"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_bytes(body)
    good = _row(sha256=hashlib.sha256(body).hexdigest(), snapshot_path=rel)
    bad = _row(snapshot_path=rel)
    gone = _row(snapshot_path="terms_snapshots/LEGAL-21/missing.pdf")
    statuses = [s for _, s in tl.hash_status([good, bad, gone], tmp_path)]
    assert statuses == ["ok", "mismatch", "absent"]


def test_a_catalogue_row_pointing_at_a_card_owes_a_ledger_row():
    tl = _tl()
    catalogue = [{"id": "LEGAL-21", "evidence": "docs/sources/court_access/SD.md"},
                 {"id": "LEGAL-23", "evidence": "docs/sources/court_access/NM.md"},
                 {"id": "CORP-01", "evidence": "wt/sources/edgar"},
                 {"id": "LEGAL-17", "evidence": "docs/sources/court_access/README.md"}]
    assert tl.uncovered(catalogue, [_row()]) == ["LEGAL-23"]


def test_the_committed_ledger_passes():
    tl = _tl()
    header, rows = tl.load()
    assert tl.validate(header, rows) == []
    assert [r for r, s in tl.hash_status(rows) if s == "mismatch"] == []
