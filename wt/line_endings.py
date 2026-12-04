"""Append to a text file in the file's OWN newline convention.

Why: canon and several docs are CRLF files with a handful of historic bare-LF lines.
Python's read_text/write_text pair (universal newlines) and a hand append both rewrite
such a file as LF, which shows in git as every line changed and silently drops the
convention. This module reads bytes, decides the dominant newline, and
appends the new text converted to it; prior bytes are never rewritten.

Pure helpers plus one writer; explicit UTF-8; no path resolution (callers pass a path).
"""
import collections
import io
from pathlib import Path

Profile = collections.namedtuple("Profile", "crlf bare_lf bom")


def profile(data):
    """(crlf, bare_lf, bom) over raw bytes. Pure."""
    crlf = data.count(b"\r\n")
    return Profile(crlf, data.count(b"\n") - crlf, data.startswith(b"\xef\xbb\xbf"))


def dominant_newline(data):
    """'\\r\\n' when CRLF lines outnumber bare-LF lines, else '\\n' (an empty or new
    file is LF). Pure."""
    p = profile(data)
    return "\r\n" if p.crlf > p.bare_lf else "\n"


def append_text(path, text, encoding="utf-8"):
    """Append `text` (any newline style) to `path` using the file's dominant newline;
    heal a missing final newline first; create a missing file as LF. Prior bytes are
    preserved exactly. Returns the bytes appended."""
    p = Path(path)
    prior = p.read_bytes() if p.exists() else b""
    nl = dominant_newline(prior)
    body = text.replace("\r\n", "\n").replace("\n", nl).encode(encoding)
    glue = nl.encode(encoding) if prior and not prior.endswith(b"\n") else b""
    with io.open(p, "ab") as fh:
        fh.write(glue + body)
    return glue + body
