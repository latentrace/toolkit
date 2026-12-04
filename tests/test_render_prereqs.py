"""Where WT_REQUIRE_RENDER is set (CI, since 2026-10-03), the render prerequisites must be present.

The render tests skip without reportlab, pypdf, pymupdf and the print fonts, and an
unattended run without them would not see a template regression. A skip is the quiet failure; under the flag it is a red.

The fonts are the print set the render tests and the renderer look for, through the one lookup
they share (wt/print_fonts.py: the Linux path, then the Windows fonts folder)."""
import importlib.util
import os

import pytest

from wt import print_fonts as pf

MODULES = ("reportlab", "pypdf", "fitz")


def missing_prerequisites():
    return [m for m in MODULES if importlib.util.find_spec(m) is None] + pf.missing()


@pytest.mark.skipif(not os.environ.get("WT_REQUIRE_RENDER"),
                    reason="render prerequisites are required only where WT_REQUIRE_RENDER is set (CI)")
def test_render_prerequisites_are_present_where_required():
    missing = missing_prerequisites()
    assert not missing, ("WT_REQUIRE_RENDER is set and the render tests would skip; missing: %s "
                         "(install requirements-render.txt, and the DejaVu and Liberation faces: "
                         "fonts-dejavu-core fonts-liberation on Debian, for all users into "
                         "the Windows fonts folder on Windows)" % missing)
