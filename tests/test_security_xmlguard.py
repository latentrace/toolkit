"""The three parsers that read fetched XML (SEC enforcement RSS, UK FCL Atom, OMB SF 133
workbook parts) refuse a DOCTYPE or ENTITY declaration through expat, on exactly what the tree parser will read.
The check runs on the bytes the tree parser reads, in whatever encoding they declare, so a UTF-16 feed is
refused like a UTF-8 one. Synthetic documents only; zero network."""
import io
import zipfile

import pytest

from wt.sources._base.rawcache import SchemaMismatch
from wt.sources._base.xmlguard import Declaration, refuse_declarations
from wt.sources.edgar import enforcement
from wt.sources.omb import sf133
from wt.sources.ukfcl import ukfcl_parse

ENTITY = '<!DOCTYPE rss [<!ENTITY a "planted">]><rss version="2.0"><channel><title>&a;</title></channel></rss>'
LONG_COMMENT = "<!--" + "x" * 70000 + "-->"


def test_the_helper_finds_a_declaration_in_any_encoding_and_behind_a_long_comment():
    for data in (ENTITY, ENTITY.encode("utf-8"), ENTITY.encode("utf-16"), ENTITY.encode("utf-16-be"),
                 ('<?xml version="1.0"?>' + LONG_COMMENT + ENTITY).encode("utf-8")):
        with pytest.raises(Declaration):
            refuse_declarations([data], "planted")


def test_the_helper_passes_plain_xml_and_names_malformed_input():
    refuse_declarations([b'<rss version="2.0"><channel/></rss>'], "plain")
    refuse_declarations(['<?xml version="1.0" encoding="UTF-16"?><r/>'], "text ignores the declared encoding")
    with pytest.raises(ValueError) as e:
        refuse_declarations([b"<rss><channel></rss>"], "broken")
    assert not isinstance(e.value, Declaration)


@pytest.mark.parametrize("data", [ENTITY, ENTITY.encode("utf-8"), ENTITY.encode("utf-16")],
                         ids=["text", "utf-8", "utf-16"])
def test_sec_enforcement_refuses_a_declaration_in_every_encoding(data):
    with pytest.raises(SchemaMismatch, match="DTD or entity declaration"):
        enforcement.parse_feed(data, "litigation")


def test_ukfcl_refuses_a_declaration_behind_a_long_comment():
    feed = ('<?xml version="1.0"?>' + LONG_COMMENT +
            '<!DOCTYPE feed [<!ENTITY a "planted">]><feed xmlns="http://www.w3.org/2005/Atom">&a;</feed>')
    with pytest.raises(SchemaMismatch, match="DOCTYPE or ENTITY"):
        ukfcl_parse.parse_feed(feed)


def test_sf133_refuses_a_workbook_part_that_declares_an_entity(tmp_path):
    book = tmp_path / "planted.xlsx"
    with zipfile.ZipFile(book, "w") as z:
        z.writestr("xl/workbook.xml", ENTITY.encode("utf-16"))
    with pytest.raises(Declaration):
        sf133.xlsx_sheet_names(book)
