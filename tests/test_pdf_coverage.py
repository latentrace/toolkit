"""Canaries for wt.pdf_coverage: how much of a held PDF a text search
can read, so a zero over a scan is never written as an absence. The PDFs are built here by hand
(a text page is a Helvetica content stream; a blank page has none), so no renderer is needed; the
reader is pypdf through wt.pypdf_guard, and the module skips where pypdf is absent (the CI manifest
leaves it out on purpose). tmp_path only."""
import pytest

pytest.importorskip("pypdf")

from wt import pdf_coverage as pc  # noqa


def _pdf(path, pages):
    """A minimal PDF: one page per entry; a string is drawn as text, None leaves the page blank."""
    objs = []                       # object bodies, 1-based ids by position
    objs.append(None)               # 1 catalog, filled below
    objs.append(None)               # 2 pages, filled below
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")   # 3 font
    kids = []
    for text in pages:
        if text is None:
            objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>")
            kids.append(len(objs))
            continue
        stream = "BT /F1 12 Tf 72 700 Td (%s) Tj ET" % text.replace("(", r"\(").replace(")", r"\)")
        objs.append("<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        content = len(objs)
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                    "/Contents %d 0 R >>" % content)
        kids.append(len(objs))
    objs[0] = "<< /Type /Catalog /Pages 2 0 R >>"
    objs[1] = "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % k for k in kids), len(kids))
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, body)).encode("latin-1")
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    for off in offsets:
        out += ("%010d 00000 n \n" % off).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)).encode()
    path.write_bytes(bytes(out))
    return path


def test_a_text_page_and_a_blank_page_read_as_half_covered_and_sparse(tmp_path):
    pdf = _pdf(tmp_path / "half.pdf", ["The Lessee shall file the certificate within thirty days.", None])
    r = pc.coverage(pdf)
    assert r["pages"] == 2 and r["pages_with_text"] == 1 and r["coverage"] == 0.5 and r["verdict"] == "sparse"


def test_all_text_is_native_and_all_blank_is_image_only(tmp_path):
    native = _pdf(tmp_path / "native.pdf", ["Page one carries enough text to count.", "Page two does as well."])
    assert pc.coverage(native)["verdict"] == "native"
    blank = _pdf(tmp_path / "blank.pdf", [None, None, None])
    r = pc.coverage(blank)
    assert r["verdict"] == "image_only" and r["pages_with_text"] == 0 and r["coverage"] == 0.0


def test_the_verdict_thresholds_and_the_short_page_floor():
    assert pc.verdict(1.0) == "native" and pc.verdict(0.7) == "native"
    assert pc.verdict(0.69) == "sparse" and pc.verdict(0.1) == "sparse"
    assert pc.verdict(0.09) == "image_only" and pc.verdict(0.0) == "image_only"
    assert pc.MIN_PAGE_TEXT_CHARS == 20
    assert pc.VERDICTS == ("native", "sparse", "image_only")


def test_a_page_with_only_a_stray_mark_does_not_count_as_text(tmp_path):
    pdf = _pdf(tmp_path / "mark.pdf", ["3", None])
    assert pc.coverage(pdf)["pages_with_text"] == 0


def test_cli_prints_one_verdict_line_per_file(tmp_path, capsys):
    a = _pdf(tmp_path / "a.pdf", ["Enough text on this page to be read."])
    b = _pdf(tmp_path / "b.pdf", [None])
    assert pc.main([str(a), str(b)]) == 0
    out = capsys.readouterr().out
    assert "a.pdf" in out and "native" in out and "b.pdf" in out and "image_only" in out
