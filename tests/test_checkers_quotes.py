"""Canaries for wt.checkers.quotes: every quoted passage in a deliverable
bound to a span of its held source (file digest, offsets, span hash, provenance) and audited at every
receipt. The failure it encodes: one report's transcripts were replaced three times and each
replacement changed the wording of a quote already on the page; the hand check caught it, the tool
did not, because tools/quote_check.py found quotes and never bound them. tmp_path only."""
import hashlib
import json
from datetime import date

from wt.checkers import quotes as qt

META = ("<!-- meta: label=BRIEFING; series=T; number=1; published=%s; asof=2026-10-03; "
        "version=1.0; ground=paper -->\n")


def _files(tmp_path, published="2026-10-03"):
    tmp_path.mkdir(parents=True, exist_ok=True)
    tx = tmp_path / "meeting-transcript.md"
    tx.write_text("[00:05:00] Counsel said the companies\n reserve the right to end that on thirty days notice.\n"
                  "[00:09:00] No, there's no credit if they finish early.\n", encoding="utf-8")
    scan = tmp_path / "lease-ocr.txt"
    scan.write_text("The Lessee shall file the certificate within thirty days.\n", encoding="utf-8")
    md = tmp_path / "doc.md"
    md.write_text("# LATENT TRACE\n\n## T: a title\n\n" + META % published +
                  '\nCounsel said the companies "reserve the right to end that on thirty days notice" '
                  "[Secondary, the April 21 transcript].\n\n"
                  'The lease says the lessee "shall file the certificate within thirty days" [Primary, the lease].\n\n'
                  'The outlet reported a "$3 million flat fee" [Secondary].\n', encoding="utf-8")
    return md, tx, scan


def test_bind_records_offsets_a_span_hash_and_the_source_digest_and_audit_verifies_them(tmp_path):
    md, tx, scan = _files(tmp_path)
    rows = qt.bind(md, [tx, scan])
    bound = {r["quote"]: r for r in rows}
    t = bound["reserve the right to end that on thirty days notice"]
    assert t["source"] == tx.name and t["time_mark"] == "5:00" and t["provenance"] == "native"
    raw = tx.read_text(encoding="utf-8")
    assert raw[t["start"]:t["end"]].startswith("reserve the right") and raw[t["start"]:t["end"]].endswith("days notice")
    assert t["source_sha256"] == hashlib.sha256(tx.read_bytes()).hexdigest()
    assert len(t["span_hash"]) == 16
    # a quote found nowhere is bound as unlocated, never dropped silently
    assert bound["$3 million flat fee"]["source"] is None
    qt.write(md, rows)
    assert qt.receipt_path(md).name == "doc.quotes.json"
    audit = qt.audit(md)
    assert {a["quote"]: a["status"] for a in audit} == {
        "reserve the right to end that on thirty days notice": "verified",
        "shall file the certificate within thirty days": "verified",
        "$3 million flat fee": "unlocated"}


def test_editing_the_source_after_binding_reads_as_changed_and_a_shift_reads_as_moved(tmp_path):
    md, tx, scan = _files(tmp_path)
    qt.write(md, qt.bind(md, [tx, scan]))
    # the transcript is replaced and the wording of the bound passage changes
    tx.write_text("[00:05:00] Counsel said the companies\n reserve the right to end that on ten days notice.\n"
                  "[00:09:00] No, there's no credit if they finish early.\n", encoding="utf-8")
    status = {a["quote"]: a["status"] for a in qt.audit(md)}
    assert status["reserve the right to end that on thirty days notice"] == "changed"
    # the lease gains a preamble: the passage is intact at a new offset
    scan.write_text("RECITALS\n\nThe Lessee shall file the certificate within thirty days.\n", encoding="utf-8")
    moved = next(a for a in qt.audit(md) if a["quote"].startswith("shall file"))
    assert moved["status"] == "moved" and moved["new_start"] > moved["start"]


def test_a_missing_source_is_missing_and_a_quote_added_after_binding_is_unbound(tmp_path):
    md, tx, scan = _files(tmp_path)
    qt.write(md, qt.bind(md, [tx, scan]))
    scan.unlink()
    assert next(a for a in qt.audit(md) if a["quote"].startswith("shall file"))["status"] == "missing"
    md.write_text(md.read_text(encoding="utf-8") +
                  '\nShe added "no, there\'s no credit if they finish early" [Secondary, the April 21 transcript].\n',
                  encoding="utf-8")
    assert any(a["status"] == "unbound" and a["quote"].startswith("no, there's no credit") for a in qt.audit(md))


def test_a_model_transcription_never_verifies_without_a_recorded_reviewer(tmp_path):
    md, tx, scan = _files(tmp_path)
    rows = qt.bind(md, [tx, scan], provenance={scan.name: "model"})
    qt.write(md, rows)
    fails = dict(qt.check(md, md.read_text(encoding="utf-8")))
    assert "quotes_unreviewed_model" in fails and "lease-ocr.txt" in fails["quotes_unreviewed_model"]
    for r in rows:
        if r["source"] == scan.name:
            r["reviewed_by"] = "the maintainer, page image read 2026-10-03"
    qt.write(md, rows)
    assert qt.check(md, md.read_text(encoding="utf-8")) == []


def test_check_withholds_on_a_failing_row_and_on_unbound_transcript_quotes_from_the_gate_date(tmp_path):
    md, tx, scan = _files(tmp_path)
    text = md.read_text(encoding="utf-8")
    # no binding at all on a standard document dated on the gate: the transcript quotes owe a binding
    kinds = {k for k, _ in qt.check(md, text)}
    assert kinds == {"quotes_unbound"}
    # a document published before the gate owes nothing it does not carry
    old_md, old_tx, old_scan = _files(tmp_path / "old", published="2026-09-20")
    assert qt.check(old_md, old_md.read_text(encoding="utf-8")) == []
    # a legacy memo (no meta) owes nothing
    legacy = tmp_path / "memo.md"
    legacy.write_text('# Memo\n\nShe said "the words are the same words here" [Secondary, the transcript].\n', encoding="utf-8")
    assert qt.check(legacy, legacy.read_text(encoding="utf-8"), standard=False) == []
    # bound and verified: nothing owed; then the source changes under the binding
    qt.write(md, qt.bind(md, [tx, scan]))
    assert qt.check(md, text) == []
    tx.write_text("[00:05:00] Counsel said the companies may end it.\n", encoding="utf-8")
    assert "quotes_unverified" in {k for k, _ in qt.check(md, text)}
    assert qt.GATE_SINCE == date(2026, 10, 3)


def test_a_transcript_named_in_prose_owes_a_binding_like_one_named_in_the_chip(tmp_path):
    # A briefing quoted a video's automatic transcript with the attribution in the
    # sentence and a bare [Secondary] chip; the gate read the chip alone, counted 0 owed and passed.
    md = tmp_path / "briefing.md"
    md.write_text(
        "# Briefing\n\n<!-- meta: label=BRIEFING; published=2026-10-05; version=1.0 -->\n\n"
        'In the video\'s automatic transcript the pilot says the launch is going "to the islands '
        'of the east" for survey [Secondary]. An unseen clerk says that Hale "is a steady hand who has '
        'worked the quay for many years" (5:49) [Secondary].\n\n'
        'The gazette prints the capital as "one hundred and twenty million crowns" [Primary].\n',
        encoding="utf-8")
    rows = qt.quotes_in(md.read_text(encoding="utf-8"))
    owed = [q for _, q, chips, _c in rows if qt.transcript_cited(chips)]
    assert [q[:20] for q in owed] == ["to the islands of th", "is a steady hand who"]
    fails = dict(qt.check(md, md.read_text(encoding="utf-8")))
    assert "quotes_unbound" in fails and fails["quotes_unbound"].startswith("2 transcript-cited")


def test_a_table_row_that_names_a_transcript_does_not_make_the_whole_table_transcript_cited():
    # In one briefing the source ledger is one Markdown paragraph, one row
    # of it read "sentencing transcript", and the gate then owed a binding for every quoted title in the
    # table: ten of the briefing's twenty gated quotes were article titles. A table is scoped by its row.
    md = (
        "| ID | Record | Establishes |\n"
        "| --- | --- | --- |\n"
        '| B4-2 | Harbor Anglers Journal, "Out on the Water: Marisol Okafor and Harbor Safaris" | The 2013 lots |\n'
        '| B4-42 | United States v. Doe, sentencing transcript, "We are here for the sentencing" | The plea |\n'
        '| B4-43 | The Ledger, "A harbor headline this year" | The Northmarch host |\n'
    )
    rows = qt.quotes_in(md)
    assert len(rows) == 3
    owed = [q for _, q, chips, _c in rows if qt.transcript_cited(chips)]
    assert owed == ["We are here for the sentencing"]
