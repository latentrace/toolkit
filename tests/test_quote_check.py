"""Canaries for tools/quote_check.py (one report's retro): every quoted passage
found word for word in a named source text, with a transcript's own time mark; a transcript-cited
quote found nowhere fails a --strict run. Tiny files under tmp_path; no live data."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _qc():
    spec = importlib.util.spec_from_file_location("quote_check", ROOT / "tools" / "quote_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _files(tmp_path):
    tx = tmp_path / "meeting-transcript.md"
    tx.write_text("[00:05:00] Counsel said the companies\n reserve the right to end that on thirty days notice.\n"
                  "[00:09:00] No, there's no credit if they finish early.\n", encoding="utf-8")
    cap = tmp_path / "02_resolution.md"
    cap.write_text("the operator has asked the port to hold the deed for the terminal to gain\n\n[page 2]\n\n"
                   "from a rates relief on the quay\n", encoding="utf-8")
    return tx, cap


def test_quotes_are_found_across_page_marks_and_ellipses_with_time_marks(tmp_path):
    qc = _qc()
    tx, cap = _files(tmp_path)
    c = qc.Corpus([tx, cap])
    assert c.find("reserve the right to end that on thirty days notice") == (tx.name, "5:00")
    assert c.find("No, there's no credit if they finish early") == (tx.name, "9:00")
    assert c.find("asked the port to hold the deed ... from a rates relief on the quay,")[0] == cap.name
    assert c.find("so long as the harbor master signs") is None


def test_strict_fails_only_on_a_transcript_cited_quote_found_nowhere(tmp_path):
    qc = _qc()
    tx, cap = _files(tmp_path)
    good = tmp_path / "good.md"
    good.write_text('Counsel said the companies "reserve the right to end that on thirty days notice" '
                    "[Secondary, the April 21 transcript].\n\nThe outlet reported a \"$3 million flat fee\" [Secondary].\n",
                    encoding="utf-8")
    assert qc.main([str(good), "--corpus", str(tx), str(cap), "--strict"]) == 0
    bad = tmp_path / "bad.md"
    bad.write_text('Counsel said "so long as the clerk posts a copy" [Secondary, the April 21 transcript].\n',
                   encoding="utf-8")
    assert qc.main([str(bad), "--corpus", str(tx), str(cap), "--strict"]) == 1
    assert qc.main([str(bad), "--corpus", str(tx), str(cap)]) == 0


def test_a_pdf_ligature_or_soft_hyphen_in_the_source_does_not_hide_a_quote(tmp_path):
    """A PDF text layer sets "fi" as one character (U+FB01) and keeps a soft hyphen (U+00AD) where it
    broke a word; the words are the same words: a text layer
    can come out with U+FB01 in "files" and "verification". Everything else stays
    exact: a changed letter is still a miss, and the time mark still names the right block."""
    qc = _qc()
    lease = tmp_path / "lease.txt"
    lease.write_text("The Lessee shall ﬁle the certiﬁcate of exten­sion within thirty days.\n",
                     encoding="utf-8")
    tx = tmp_path / "board-transcript.md"
    tx.write_text("[00:01:00] The ﬁrst item is the lease.\n[00:02:00] The ﬁnal vote is next week.\n",
                  encoding="utf-8")
    c = qc.Corpus([lease, tx])
    assert c.find("shall file the certificate of extension within thirty days") == (lease.name, None)
    assert c.find("The final vote is next week") == (tx.name, "2:00")
    assert c.find("shall file the certificate of extention") is None


def _paged(tmp_path):
    """A four-page capture in the house form ("[page N]" at the head of each page) and the same
    record as a pdftotext dump, where a form feed ends each page."""
    cap = tmp_path / "04_minutes.md"
    cap.write_text("[page 1]\nThe board met at noon.\n\n[page 2]\nThe chairman moved to approve the\n"
                   "lease on its terms.\n\n[page 3]\nThe motion carried on a vote of four to one,\nwith "
                   "Mr. Ames opposed.\n\n[page 4]\nThe meeting adjourned.\n", encoding="utf-8")
    dump = tmp_path / "minutes.txt"
    dump.write_text("The board met at noon.\n\fThe chairman moved to approve the\nlease on its terms.\n\f"
                    "The motion carried on a vote of four to one,\nwith Mr. Ames opposed.\n\f"
                    "The meeting adjourned.\n", encoding="utf-8")
    return cap, dump


def test_a_quote_carries_the_page_it_was_found_on(tmp_path):
    """FieldGuide's audit (Hagar, 2026) coded a claim cited to the right document and the wrong page
    (C1). The check could not see that class: it named the file and never the page. The page is the
    one the quote's first word sits on; a quote that runs over a page break names both."""
    qc = _qc()
    cap, dump = _paged(tmp_path)
    c = qc.Corpus([cap, dump])
    assert c.locate("moved to approve the lease on its terms").pages == (2, 2)
    assert c.locate("on its terms. The motion carried").pages == (2, 3)
    flat = qc.Corpus([dump])
    assert flat.locate("carried on a vote of four to one, with Mr. Ames opposed").pages == (3, 3)
    tx, _ = _files(tmp_path)
    assert qc.Corpus([tx]).locate("no credit if they finish early").pages is None
    assert c.find("moved to approve the lease on its terms") == (cap.name, None)


def test_the_cited_pages_are_read_from_the_chip(tmp_path):
    qc = _qc()
    assert qc.cited_pages("[Primary, B4-1, page 826]") == {826}
    assert qc.cited_pages("[Primary, the minutes, p. 3]") == {3}
    assert qc.cited_pages("[Primary, the lease, pp. 2-4]") == {2, 3, 4}
    assert qc.cited_pages("[Primary, the lease, pages 2 to 3]") == {2, 3}
    assert qc.cited_pages("[Primary, the lease, p.1162]") == {1162}
    assert qc.cited_pages("[Primary, the board's file]") == set()
    assert qc.cited_pages("[Secondary, the Ledger of September 1]") == set()


def test_a_quote_cited_to_a_page_it_is_not_on_is_flagged(tmp_path, capsys):
    """The chip that follows a quote is the cite for it. A page the quote is not on prints PAGE and
    fails --strict-pages; a cite with no page, or a source with no page marks, is never flagged."""
    qc = _qc()
    cap, _ = _paged(tmp_path)
    right = tmp_path / "right.md"
    right.write_text('The motion "carried on a vote of four to one" [Primary, the minutes, page 3]. The '
                     'chairman "moved to approve the lease" [Primary, the minutes, p. 2].\n', encoding="utf-8")
    assert qc.main([str(right), "--corpus", str(cap), "--strict-pages"]) == 0
    assert "PAGE" not in capsys.readouterr().out
    wrong = tmp_path / "wrong.md"
    wrong.write_text('The motion "carried on a vote of four to one" [Primary, the minutes, page 2].\n',
                     encoding="utf-8")
    assert qc.main([str(wrong), "--corpus", str(cap), "--strict-pages"]) == 1
    out = capsys.readouterr().out
    assert "PAGE" in out and "cited p. 2" in out and "found p. 3" in out
    assert qc.main([str(wrong), "--corpus", str(cap)]) == 0
    unpaged = tmp_path / "unpaged.md"
    unpaged.write_text('The motion "carried on a vote of four to one" [Primary, the minutes].\n',
                       encoding="utf-8")
    assert qc.main([str(unpaged), "--corpus", str(cap), "--strict-pages"]) == 0
    tx, _ = _files(tmp_path)
    no_marks = tmp_path / "no_marks.md"
    no_marks.write_text('Counsel said "there\'s no credit if they finish early" [Secondary, the transcript, '
                        'page 9].\n', encoding="utf-8")
    assert qc.main([str(no_marks), "--corpus", str(tx), "--strict-pages"]) == 0


def test_with_no_corpus_the_sources_bound_beside_the_document_are_read(tmp_path, capsys):
    """A transcript can sit committed beside the documents bound to it. With no --corpus the check reads the
    sources that the .quotes.json receipts in the document's folder already bound, where they exist
    on disk; a new version of a document needs no corpus list."""
    import pytest
    qc = _qc()
    held = tmp_path / "held"
    held.mkdir()
    tx, _cap = _files(held)
    docs = tmp_path / "docs"
    docs.mkdir()
    line = ('Counsel said the companies "reserve the right to end that on thirty days notice" '
            "[Secondary, the April 21 transcript].\n")
    old = docs / "Briefing_2026-10-01.md"
    old.write_text(line, encoding="utf-8")
    assert qc.main([str(old), "--corpus", str(tx), "--bind"]) == 0
    new = docs / "Briefing_2026-10-16.md"
    new.write_text(line + 'He added "so long as the clerk posts a copy" [Secondary, the July 23 '
                   "transcript].\n", encoding="utf-8")
    capsys.readouterr()
    assert qc.main([str(new)]) == 0
    out = capsys.readouterr().out
    assert "CORPUS - 1 source(s) bound beside" in out and "meeting-transcript.md" in out
    assert "FOUND" in out and "meeting-transcript.md" in out
    assert qc.main([str(new), "--strict"]) == 1  # the second quote is in no bound source
    tx.unlink()  # a bound source gone from disk is no corpus
    with pytest.raises(SystemExit):
        qc.main([str(new)])
    alone = tmp_path / "alone"
    alone.mkdir()
    (alone / "x.md").write_text(line, encoding="utf-8")
    with pytest.raises(SystemExit):
        qc.main([str(alone / "x.md")])


def test_a_pdf_in_the_corpus_is_read_page_by_page(tmp_path):
    """A PDF passed as corpus was read as raw bytes and matched nothing; it is now read through
    tools/page_map.py, so its quotes are found with their pages."""
    import pytest
    qc = _qc()
    spec = importlib.util.spec_from_file_location("test_page_map", ROOT / "tests" / "test_page_map.py")
    tpm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tpm)
    if not tpm._pm().pdf_extractor():
        pytest.skip("no PDF text extractor here (pypdf or pdftotext)")
    pdf = tpm._tiny_pdf(tmp_path / "filing.pdf", ["Schedule A filed May 2, 2024", "Total paid to the firm"])
    hit = qc.Corpus([pdf]).locate("total paid to the firm")
    assert hit and hit.name == "filing.pdf" and hit.pages == (2, 2)


# --- the counterfactual copy is never a source ------

def _cf():
    spec = importlib.util.spec_from_file_location("counterfactual", ROOT / "tools" / "loops" / "counterfactual.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CF_PAGE = ROOT / "tests" / "fixtures" / "counterfactual" / "annual_report_p2.txt"
CF_LINE = 'The company paid "a dividend of 3,180,000 euros to its sole shareholder" [Primary, annual report p. 2].\n'


def _altered(tmp_path, monkeypatch):
    """A quote_check whose manifests live under tmp_path, the altered copy of the fixture page, and
    a document quoting the altered value."""
    qc = _qc()
    monkeypatch.setattr(qc, "CF_ROOT", tmp_path)
    out = tmp_path / "work" / "JOB" / "cf" / "annual_report_p2.txt"
    _cf().make(CF_PAGE, "4,750,000", "3,180,000", out, root=tmp_path)
    doc = tmp_path / "draft.md"
    doc.write_text(CF_LINE, encoding="utf-8")
    return qc, out, doc


def test_a_quote_found_only_on_a_counterfactual_copy_is_refused(tmp_path, monkeypatch, capsys):
    qc, out, doc = _altered(tmp_path, monkeypatch)
    assert qc.main([str(doc), "--corpus", str(out)]) == 1
    printed = capsys.readouterr().out
    assert "REFUSED" in printed and "marker" in printed and "FOUND" not in printed


def test_the_manifest_hash_refuses_a_copy_whose_marker_was_cut(tmp_path, monkeypatch, capsys):
    qc, out, doc = _altered(tmp_path, monkeypatch)
    cut = tmp_path / "held" / "page2.txt"
    cut.parent.mkdir()
    cut.write_bytes(out.read_bytes().split(b"\n", 1)[1])
    assert qc.main([str(doc), "--corpus", str(cut)]) == 1
    assert "manifest" in capsys.readouterr().out


def test_a_passage_on_the_real_source_too_is_found_there(tmp_path, monkeypatch, capsys):
    qc, out, _doc = _altered(tmp_path, monkeypatch)
    doc = tmp_path / "board.md"
    doc.write_text('The filing says "the board met six times during the year" [Primary].\n', encoding="utf-8")
    assert qc.main([str(doc), "--corpus", str(out), str(CF_PAGE)]) == 0
    printed = capsys.readouterr().out
    assert "FOUND" in printed and CF_PAGE.name in printed and "REFUSED" not in printed


def test_bind_writes_nothing_when_a_span_is_on_a_counterfactual_copy(tmp_path, monkeypatch):
    qc, out, doc = _altered(tmp_path, monkeypatch)
    assert qc.main([str(doc), "--corpus", str(CF_PAGE), str(out), "--bind"]) == 1
    assert not qc.receipt_path(doc).exists()


def test_audit_fails_a_row_bound_to_a_counterfactual_copy(tmp_path, monkeypatch, capsys):
    qc, out, doc = _altered(tmp_path, monkeypatch)
    from wt.checkers import quotes
    quotes.write(doc, quotes.bind(doc, [out]))       # bound before the guard, or around it
    assert qc.main([str(doc), "--audit"]) == 1
    assert "COUNTERFACTUAL" in capsys.readouterr().out
