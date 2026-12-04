"""Refuse a document type or entity declaration in fetched XML before a tree parser reads it.

Fetched XML is fetched content. The feeds and workbook parts the drivers read never
carry a DTD, so any DOCTYPE or ENTITY declaration is refused unread, which closes the external-entity and
entity-expansion routes with the standard library alone. expat does the finding, so a declaration behind a
long comment, in UTF-16 or under another declared encoding is still seen; a byte or text search is not
enough on its own. The OMB SF 133, SEC enforcement and UK FCL parsers use this one check.
"""
from typing import Iterable, Union
from xml.parsers import expat


class Declaration(ValueError):
    """The document carries a DOCTYPE or ENTITY declaration and was not parsed."""


def refuse_declarations(chunks: Iterable[Union[bytes, str]], label: str) -> None:
    """Run expat over the chunks with no element handlers and raise Declaration at the first document type
    or entity declaration. Raise ValueError when they are not well-formed XML. Pass exactly what the tree
    parser will read, text as text and bytes as bytes: expat honours a declared encoding for bytes and
    ignores it for text, the same way ElementTree does."""
    p = expat.ParserCreate()

    def refuse(*_args):
        raise Declaration("%s carries a DOCTYPE or ENTITY declaration; refused unread" % label)

    p.StartDoctypeDeclHandler = refuse
    p.EntityDeclHandler = refuse
    p.UnparsedEntityDeclHandler = refuse
    try:
        for chunk in chunks:
            p.Parse(chunk, False)
        p.Parse("", True)
    except Declaration:
        raise
    except expat.ExpatError as e:
        raise ValueError("%s is not well-formed XML: %s" % (label, e)) from e

