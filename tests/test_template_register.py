"""The two house templates read in the partner register.

Every briefing and report starts from `tools/lt_doc_template/`. Their legends said "we read the record itself" and
"whether we vouch", and the report's cautions said "your own reporting", the forms the maintainer struck from Aldergrove Briefing 1
on 2026-10-14. The templates are dated before that ruling, so the register lints never read them; dated after it, they
must come back clean.
"""
import pathlib
import re

import pytest

from wt.checkers import deliverable as dl

TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "tools" / "lt_doc_template"


@pytest.mark.parametrize("name", ["briefing.md", "report.md"])
def test_a_template_dated_after_the_ruling_passes_the_partner_register(name):
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    dated = re.sub(r"published=\d{4}-\d{2}-\d{2}", "published=2026-10-16", text, count=1)
    doc = dl.parse(dated)
    assert dl.partner_facing(doc), name
    hits = dl.partner_person(doc) + dl.partner_register(doc)
    assert hits == [], hits
    assert "vouch" in text.lower()        # the legend keeps its inoculation line (legend_inoculation reads it)
