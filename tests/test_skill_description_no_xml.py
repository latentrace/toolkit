"""The skill installer rejects a SKILL.md whose description contains an XML-like tag (2026-10-09:
lt-registry-kit's "tools/<site>/pane.js" refused at install)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG = re.compile(r"<[^<>\s][^<>]*>")


def _description(text):
    m = re.search(r"^description:\s*(.+)$", text, re.M)
    return m.group(1) if m else ""


def test_no_skill_description_contains_an_xml_like_tag():
    bad = []
    for p in sorted((ROOT / "skills").glob("*/SKILL.md")):
        d = _description(p.read_text(encoding="utf-8"))
        if TAG.search(d):
            bad.append("%s: %s" % (p.parent.name, TAG.search(d).group(0)))
    assert bad == []


def test_the_pattern_catches_the_refused_form():
    assert TAG.search('"per site tools/<site>/pane.js"')
    assert not TAG.search("a -> b and x < y > z")
