"""Canaries for tools/page_map.py: a page map that routes reading and a
capped reader that returns a few pages with their provenance, so a session reads three pages of a
forty-page record instead of all forty, and does it in code rather than by delegating the reading of
fetched text (the model-routing rule keeps that in session). Tiny files under tmp_path; no live data."""
import hashlib
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pm():
    return _load("page_map")


def _capture(tmp_path):
    """A house capture: a provenance header, then "[page N]" at the head of each page."""
    p = tmp_path / "02_resolution.md"
    p.write_text("# Resolution of the council, adopted May 9, 2026\n\nSource file held by Latent Trace.\n\n"
                 "```\n[page 1]\nRESOLUTION\nOn motion of Mr. Ames the following resolution was adopted.\n\n"
                 "[page 2]\nWHEREAS the Operator will pay $90,000 in berth fees from July 1, 2027.\n\n"
                 "[page 3]\nThe Berth Licence is approved. Mr. Ames and Mr. Okoro voted yea.\n\n"
                 "[page 4]\nCERTIFICATE\nCertified on 2026-02-22 by the clerk.\n```\n",
                 encoding="utf-8")
    return p


def _dump(tmp_path):
    """The same shape as pdftotext writes it: a form feed ends each page; page 2 has no text layer."""
    p = tmp_path / "minutes.txt"
    p.write_text("MINUTES of the April 21, 2026 meeting\nThe board met at noon.\n\f\n\f"
                 "The motion carried on a vote of four to one.\n\f", encoding="utf-8")
    return p


def test_the_card_maps_each_page_and_says_it_is_navigation(tmp_path, capsys):
    pm = _pm()
    cap = _capture(tmp_path)
    doc = pm.load(cap)
    assert [n for n, _ in doc.pages] == [1, 2, 3, 4]
    assert doc.method == "page marks"
    assert doc.front_chars > 0
    assert pm.main(["card", str(cap), "--terms", "Ames,Okoro"]) == 0
    out = capsys.readouterr().out
    assert "NAVIGATION ONLY" in out
    assert hashlib.sha256(cap.read_bytes()).hexdigest() in out
    assert "4 pages" in out
    row2 = next(ln for ln in out.splitlines() if ln.startswith("p. 2 "))
    assert "$90,000" in row2 and "July 1, 2027" in row2
    row3 = next(ln for ln in out.splitlines() if ln.startswith("p. 3 "))
    assert "Ames" in row3 and "Okoro" in row3
    assert "2026-02-22" in next(ln for ln in out.splitlines() if ln.startswith("p. 4 "))


def test_a_page_with_no_text_layer_is_warned(tmp_path, capsys):
    pm = _pm()
    dump = _dump(tmp_path)
    doc = pm.load(dump)
    assert doc.method == "form feeds"
    assert [n for n, _ in doc.pages] == [1, 2, 3]
    assert doc.warnings() == ["p. 2: no text layer (a scan needs OCR, or the page is blank)"]
    pm.main(["card", str(dump)])
    assert "no text layer" in capsys.readouterr().out


def test_quiet_pages_collapse_into_runs_on_a_long_record(tmp_path, capsys):
    pm = _pm()
    long = tmp_path / "long.txt"
    pages = ["Plain text with nothing to flag on this page." for _ in range(80)]
    pages[40] = "Paid $5,000 on March 3, 2025."
    long.write_text("\f".join(pages), encoding="utf-8")
    pm.main(["card", str(long), "--max-rows", "20"])
    out = capsys.readouterr().out
    assert "pp. 1-40" in out and "p. 41 " in out and "pp. 42-80" in out
    assert len([ln for ln in out.splitlines() if ln.startswith(("p. ", "pp. "))]) == 3


def test_read_returns_only_the_pages_asked_for_in_capture_form(tmp_path, capsys):
    pm = _pm()
    cap = _capture(tmp_path)
    assert pm.main(["read", str(cap), "--pages", "2-3"]) == 0
    out = capsys.readouterr().out
    assert "[page 2]" in out and "[page 3]" in out
    assert "[page 1]" not in out and "CERTIFICATE" not in out
    assert hashlib.sha256(cap.read_bytes()).hexdigest() in out
    assert "pp. 2-3 of 4" in out


def test_read_is_capped_and_says_where_it_stopped(tmp_path, capsys):
    pm = _pm()
    big = tmp_path / "big.txt"
    big.write_text("word " * 3000 + "\f" + "next page", encoding="utf-8")
    pm.main(["read", str(big), "--pages", "1-2", "--max-chars", "1000"])
    out = capsys.readouterr().out
    body = out.split("[page 1]", 1)[1].split("[cut at", 1)[0]
    assert len(body) <= 1000 + 20
    assert "[cut at 1,000 characters in p. 1" in out
    assert pm.clamp(50000, pm.PAGE_CAP) == pm.PAGE_CAP == 10000
    assert pm.clamp(50000, pm.WINDOW_CAP) == pm.WINDOW_CAP == 6000


def test_read_around_a_phrase_returns_a_window_with_its_page(tmp_path, capsys):
    pm = _pm()
    cap = _capture(tmp_path)
    assert pm.main(["read", str(cap), "--around", "mr. ames", "--hit", "2", "--max-chars", "120"]) == 0
    out = capsys.readouterr().out
    assert "hit 2 of 2" in out and "p. 3" in out
    assert "Okoro" in out and "RESOLUTION" not in out
    assert pm.main(["read", str(cap), "--around", "Mr. Smythe"]) == 1
    assert "not found" in capsys.readouterr().out


def test_find_names_every_file_searched_even_with_no_hit(tmp_path, capsys):
    pm = _pm()
    cap, dump = _capture(tmp_path), _dump(tmp_path)
    assert pm.main(["find", str(cap), str(dump), "--term", "Ames", "--per-file", "1"]) == 0
    out = capsys.readouterr().out
    assert "02_resolution.md: 2 hits (showing 1)" in out
    assert "p. 1" in out
    assert "minutes.txt: 0 hits" in out


def test_a_read_pasted_as_a_capture_gives_quote_check_the_right_page(tmp_path, capsys):
    """The reader prints the house page marks, so its output is a capture quote_check can page."""
    pm, qc = _pm(), _load("quote_check")
    dump = _dump(tmp_path)
    pm.main(["read", str(dump), "--pages", "1-3"])
    cap = tmp_path / "capture.md"
    cap.write_text(capsys.readouterr().out, encoding="utf-8")
    assert qc.Corpus([cap]).locate("carried on a vote of four to one").pages == (3, 3)


def _tiny_pdf(path, pages):
    """A minimal PDF with one line of Helvetica text per page, xref offsets computed."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream.decode('latin-1')}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {len(objs)} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1")
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode("latin-1")
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("latin-1")
    path.write_bytes(bytes(out))
    return path


def test_a_pdf_is_read_page_by_page(tmp_path):
    pm = _pm()
    if not pm.pdf_extractor():
        pytest.skip("no PDF text extractor here (pypdf or pdftotext)")
    pdf = _tiny_pdf(tmp_path / "filing.pdf", ["Schedule A filed May 2, 2024", "Total paid $42,000"])
    doc = pm.load(pdf)
    assert doc.method in ("pypdf", "pdftotext")
    assert [n for n, _ in doc.pages] == [1, 2]
    assert "May 2, 2024" in doc.pages[0][1] and "$42,000" in doc.pages[1][1]


def test_no_extractor_is_a_stop_not_an_empty_document(tmp_path, monkeypatch):
    pm = _pm()
    monkeypatch.setattr(pm, "pdf_extractor", lambda: None)
    with pytest.raises(SystemExit) as e:
        pm.load(_tiny_pdf(tmp_path / "x.pdf", ["text"]))
    assert "no PDF text extractor" in str(e.value)


def test_a_running_head_does_not_hide_each_page_s_first_line(tmp_path, capsys):
    pm = _pm()
    doc = tmp_path / "annex.txt"
    doc.write_text("\f".join(f"LATENT TRACE\nSection {k}: the {w} record and what it shows on this page"
                             for k, w in enumerate(["lease", "minutes", "deed", "board"], 1)), encoding="utf-8")
    pm.main(["card", str(doc)])
    rows = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("p. ")]
    assert [r.split("| ", 1)[1][:16] for r in rows] == ["Section 1: the l", "Section 2: the m",
                                                        "Section 3: the d", "Section 4: the b"]


# ---- a page with no text layer goes to an image first ----
# Two reading legs came back void on scanned PDFs because the reader could not render them. `images` renders
# the pages with no text layer to PNG with a renderer already pinned (pymupdf in requirements-render.txt, or
# poppler's pdftoppm), and with none it stops: the pages are reported unread, never read as empty.

def test_the_pages_with_no_text_layer_are_named(tmp_path):
    pm = _pm()
    doc = pm.load(_dump(tmp_path))
    assert pm.blank_pages(doc) == [2]


def test_a_pdf_page_with_no_text_layer_is_detected(tmp_path):
    pm = _pm()
    if not pm.pdf_extractor():
        pytest.skip("no PDF text extractor here (pypdf or pdftotext)")
    pdf = _tiny_pdf(tmp_path / "scan.pdf", ["Schedule A filed May 2, 2024", "", "Total paid $42,000 on the first of June"])
    assert pm.blank_pages(pm.load(pdf)) == [2]


def test_images_renders_the_page_with_no_text_layer(tmp_path, capsys):
    pm = _pm()
    if not pm.pdf_extractor() or not pm.page_renderer():
        pytest.skip("no PDF text extractor or page renderer here")
    pdf = _tiny_pdf(tmp_path / "scan.pdf", ["Schedule A filed May 2, 2024", ""])
    out = tmp_path / "img"
    assert pm.main(["images", str(pdf), "--out", str(out)]) == 0
    pngs = sorted(p.name for p in out.iterdir())
    assert pngs == ["scan_p2.png"]
    assert (out / "scan_p2.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    printed = capsys.readouterr().out
    assert "scan_p2.png" in printed and hashlib.sha256(pdf.read_bytes()).hexdigest() in printed


def test_images_renders_the_pages_named(tmp_path):
    pm = _pm()
    if not pm.page_renderer():
        pytest.skip("no page renderer here")
    pdf = _tiny_pdf(tmp_path / "f.pdf", ["one", "two", "three"])
    out = tmp_path / "img"
    assert pm.main(["images", str(pdf), "--pages", "1,3", "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["f_p1.png", "f_p3.png"]


def test_images_with_no_renderer_is_a_stop_that_says_report_unread(tmp_path, monkeypatch):
    pm = _pm()
    monkeypatch.setattr(pm, "page_renderer", lambda: None)
    with pytest.raises(SystemExit) as e:
        pm.main(["images", str(_tiny_pdf(tmp_path / "x.pdf", [""])), "--pages", "1", "--out", str(tmp_path / "o")])
    assert "no page renderer" in str(e.value) and "unread" in str(e.value)


def test_images_on_a_file_that_is_not_a_pdf_is_refused(tmp_path, capsys):
    pm = _pm()
    assert pm.main(["images", str(_dump(tmp_path)), "--out", str(tmp_path / "o")]) == 2
    assert "not a PDF" in capsys.readouterr().out


def test_the_card_points_a_page_with_no_text_layer_to_images(tmp_path, capsys):
    pm = _pm()
    pm.main(["card", str(_dump(tmp_path))])
    assert "page_map.py images" in capsys.readouterr().out
