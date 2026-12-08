"""Where WT_REQUIRE_RENDER is set, the render prerequisites must be present.

The render tests skip without reportlab, pypdf and the print fonts, and an
unattended run without them would not see a template regression. A skip is the quiet failure; under the flag it is a red.

The toolkit's CI sets the flag on its Linux job only. That job installs the system faces with apt
(fonts-dejavu-core fonts-liberation) and the render set from the hashed lock .github/requirements/render.txt,
which uv compiles from requirements-render.txt. The Windows and macOS jobs install neither and leave the flag
unset, so their render tests skip.

The prerequisites leave out PyMuPDF. It is AGPL-3.0 and the toolkit is Apache-2.0, so no requirements file names
it (requirements-render.txt, tests/test_no_agpl.py), and the tests that need it skip without it, under the flag too.

The fonts are the print set the render tests and the renderer look for, through the one lookup
they share (wt/print_fonts.py: the Linux path, then the Windows fonts folder)."""
import importlib.util
import os

import pytest

from wt import print_fonts as pf

MODULES = ("reportlab", "pypdf")


def missing_prerequisites():
    return [m for m in MODULES if importlib.util.find_spec(m) is None] + pf.missing()


@pytest.mark.skipif(not os.environ.get("WT_REQUIRE_RENDER"),
                    reason="render prerequisites are required only where WT_REQUIRE_RENDER is set (CI on Linux)")
def test_render_prerequisites_are_present_where_required():
    missing = missing_prerequisites()
    assert not missing, ("WT_REQUIRE_RENDER is set and the render tests would skip; missing: %s "
                         "(install requirements-render.txt, and the DejaVu and Liberation faces: "
                         "fonts-dejavu-core fonts-liberation on Debian, for all users into "
                         "the Windows fonts folder on Windows)" % missing)
