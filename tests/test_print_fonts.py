"""Canary for wt/print_fonts.py, the one lookup the renderer, the render QA and the render tests share
for the print faces. Throwaway folders stand in for both layouts, so it runs
on every lane whatever fonts the box holds (no canon, no network)."""
import pytest

from wt import print_fonts as pf


def test_a_face_is_found_at_the_linux_path_first_then_the_windows_folder(tmp_path, monkeypatch):
    linux, windows = tmp_path / "linux", tmp_path / "windows"
    linux.mkdir()
    windows.mkdir()
    monkeypatch.setattr(pf, "LINUX_DIRS", {n: linux for n in pf.SYSTEM_FACES})
    monkeypatch.setattr(pf, "WINDOWS_DIR", windows)
    monkeypatch.setattr(pf, "CHAKRA_DIR", tmp_path)

    # nowhere: None, a raise naming both places, and the whole set missing
    assert pf.find(pf.SERIF) is None
    with pytest.raises(FileNotFoundError, match="linux.*windows"):
        pf.require(pf.SERIF)
    assert pf.missing() == list(pf.CHAKRA) + list(pf.SYSTEM_FACES)

    # the keyboard's layout: every face in the Windows folder only
    for n in pf.SYSTEM_FACES:
        (windows / n).write_bytes(b"")
    for n in pf.CHAKRA:
        (tmp_path / n).write_bytes(b"")
    assert pf.find(pf.SERIF) == windows / pf.SERIF
    assert pf.missing() == []

    # both layouts: the Linux path wins, as in CI
    (linux / pf.SERIF).write_bytes(b"")
    assert pf.require(pf.SERIF) == linux / pf.SERIF


def test_a_render_build_skips_naming_the_face_where_a_print_face_is_missing(tmp_path, monkeypatch):
    # with DejaVuSerif.ttf gone from the keyboard, the render tests that carry
    # the print-font skip skipped and twelve that reach the renderer through tests/lt_render.py without it failed on
    # FileNotFoundError. The skip sits in the one helper every in-process build calls, and names what is missing.
    from tests import lt_render
    monkeypatch.setattr(pf, "missing", lambda: [pf.SERIF])
    with pytest.raises(pytest.skip.Exception, match=pf.SERIF):
        lt_render.build_pdf(str(tmp_path / "doc.md"), str(tmp_path / "doc.pdf"))
