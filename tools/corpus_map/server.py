"""The corpus map over MCP: FieldGuide's seven tools and a coverage ledger, read-only, stdlib only.

    python3 -m tools.corpus_map.server --index work/corpus_map/<name>/index.json
    CORPUS_MAP_INDEX=work/corpus_map/<name>/index.json python3 -m tools.corpus_map.server

The index path is set where the server starts, never by the agent, as FieldGuide's README sets
FIELDGUIDE_INDEX: the agent reaches the records only through bounded tools. The transport is the canon
server's (wt/mcp_canon/server.py: JSON-RPC 2.0, one message per line on stdio), so the house runs one
transport for both servers. Every search_within call lands in work/corpus_map/<name>/search_log.csv;
the ledger behind `coverage` sits beside it and is shared with the command line.

The server holds three of the house's rules as properties: a search needs a scope; a zero names the
pages it could not see; every map, card and hit says NAVIGATION ONLY, so the only text an answer may
quote comes from read_pages or read_window, with the record's SHA-256 and the page.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.corpus_map import query as qy  # noqa
from wt.mcp_canon.server import LATEST, PROTOCOL_VERSIONS, _error, _result, _text, _utf8_stdio  # noqa

SERVER_INFO = {"name": "latent-trace-corpus-map", "version": "0.1.0"}
INSTRUCTIONS = (
    "A map of one set of held records. Orient first, then topic_card or search_within with a scope, then "
    "read. Maps, cards and search hits are navigation, not evidence: quote only from read_pages or "
    "read_window and cite the record and page they print. A zero is void for any page search_within names "
    "as having no text layer. Records listed UNPLACED are the odd ones; open some on purpose. Call coverage "
    "before saying the set holds nothing on a question, and report its Read line.")

_ID = {"type": "string", "description": "a record id from a card or a hit, such as doc-0a1b2c3d4e"}
_TOPIC = {"type": "string", "description": "a topic id: T is the whole set, then T.1, T.1.2 and so on"}
TOOLS = [
    {"name": "orient", "description": "The whole set at a glance: counts, extraction faults, the top topics, "
     "the records no topic kept. Call this first.", "inputSchema": {"type": "object", "properties": {},
                                                                   "additionalProperties": False}},
    {"name": "expand_topic", "description": "A topic's subtopics, each with what sets it apart and two records.",
     "inputSchema": {"type": "object", "properties": {"topic_id": _TOPIC}, "required": ["topic_id"],
                     "additionalProperties": False}},
    {"name": "topic_card", "description": "One topic: its terms, subtopics, representative records (central, "
     "diverse, outlier) with a located snippet each, and its unplaced records. Navigation only.",
     "inputSchema": {"type": "object", "properties": {"topic_id": _TOPIC}, "required": ["topic_id"],
                     "additionalProperties": False}},
    {"name": "search_within", "description": "Ranked passages for a query inside a scope (a topic id, or one "
     "record's id; T is the whole set and is flagged). One hit per record first, then the rest. Prints the "
     "records with no hit and the pages it could not see. Every call is logged.",
     "inputSchema": {"type": "object", "properties": {
         "scope": {"type": "string", "description": "a topic id or a record id"},
         "query": {"type": "string"},
         "limit": {"type": "integer", "minimum": 1, "maximum": qy.SEARCH_CAP,
                   "description": "hits to show (default %d)" % qy.SEARCH_DEFAULT}},
         "required": ["scope", "query"], "additionalProperties": False}},
    {"name": "doc_card", "description": "One record's map: per page its dates, amounts and term hits, pages "
     "with no text layer, its topics, its capture partner, and a warning if the file changed since the build.",
     "inputSchema": {"type": "object", "properties": {
         "doc_id": _ID, "terms": {"type": "array", "items": {"type": "string"},
                                  "description": "names or phrases to count per page"}},
         "required": ["doc_id"], "additionalProperties": False}},
    {"name": "read_pages", "description": "The text of chosen pages in the capture form ([page N] marks, the "
     "record's SHA-256): 6,000 characters by default, 10,000 at most. Evidence: quote from here.",
     "inputSchema": {"type": "object", "properties": {
         "doc_id": _ID, "pages": {"type": "string", "description": '"3", "3-5" or "2,7-8"'},
         "max_chars": {"type": "integer", "minimum": 1}}, "required": ["doc_id", "pages"],
         "additionalProperties": False}},
    {"name": "read_window", "description": "A window round a search hit's span (page, char_start, char_end): "
     "3,000 characters by default, 6,000 at most, with its page marks. Evidence: quote from here.",
     "inputSchema": {"type": "object", "properties": {
         "doc_id": _ID, "page": {"type": "integer", "minimum": 1},
         "char_start": {"type": "integer", "minimum": 0}, "char_end": {"type": "integer", "minimum": 1},
         "max_chars": {"type": "integer", "minimum": 1}},
         "required": ["doc_id", "page", "char_start", "char_end"], "additionalProperties": False}},
    {"name": "coverage", "description": "What has been surfaced, opened and read whole, as the search record's "
     "Read column (\"2 of 40 (1 in full)\"), and the records never surfaced.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
]


class ToolError(Exception):
    """A refused call, reported to the client as isError."""


def call_tool(c, name, args):
    a = args or {}
    try:
        if name == "orient":
            return qy.orient(c)
        if name == "expand_topic":
            return qy.expand_topic(c, a.get("topic_id", ""))
        if name == "topic_card":
            return qy.topic_card(c, a.get("topic_id", ""))
        if name == "search_within":
            return qy.search_within(c, a.get("scope", ""), a.get("query", ""), a.get("limit"))
        if name == "doc_card":
            return qy.doc_card(c, a.get("doc_id", ""), a.get("terms") or ())
        if name == "read_pages":
            return qy.read_pages(c, a.get("doc_id", ""), str(a.get("pages", "")), a.get("max_chars"))
        if name == "read_window":
            return qy.read_window(c, a.get("doc_id", ""), a.get("page", 0), a.get("char_start", 0),
                                  a.get("char_end", 0), a.get("max_chars"))
        if name == "coverage":
            return qy.coverage(c)
    except (KeyError, ValueError) as e:
        raise ToolError(e.args[0] if e.args else type(e).__name__)
    raise ToolError("unknown tool %r; the tools are %s" % (name, ", ".join(t["name"] for t in TOOLS)))


def handle(msg, c):
    """One JSON-RPC message in, one response out, or None for a notification."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid request")
    method, mid = msg.get("method"), msg.get("id")
    if method is None or str(method).startswith("notifications/"):
        return None
    params = msg.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return _result(mid, {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else LATEST,
                             "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS})
    if method == "ping":
        return _result(mid, {})
    if method == "tools/list":
        return _result(mid, {"tools": TOOLS})
    if method == "tools/call":
        try:
            return _result(mid, _text(call_tool(c, params.get("name"), params.get("arguments"))))
        except ToolError as e:
            return _result(mid, _text(str(e), is_error=True))
    return _error(mid, -32601, "method not found: %s" % method)


def serve(c, stdin=None, stdout=None, stderr=None):
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            resp = _error(None, -32700, "parse error: %s" % e)
        else:
            try:
                resp = handle(msg, c)
            except Exception as e:  # noqa: BLE001 - a crashed tool is reported, never fatal to the server
                print("corpus-map: %s: %s" % (type(e).__name__, e), file=stderr, flush=True)
                resp = _error(msg.get("id") if isinstance(msg, dict) else None, -32603,
                              "internal error: %s" % type(e).__name__)
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--index", default=os.environ.get("CORPUS_MAP_INDEX", ""),
                    help="the index.json to serve (or CORPUS_MAP_INDEX)")
    a = ap.parse_args(argv)
    if not a.index or not Path(a.index).exists():
        print("corpus-map: no index at %r; build one: python3 -m tools.corpus_map build <folder> --name <n>"
              % a.index, file=sys.stderr)
        return 3
    c = qy.Corpus.open(a.index)
    _utf8_stdio()
    print("corpus-map: serving %s (%d records, tree %s); log %s" % (
        c.ix["name"], len(c.docs), c.ix["fingerprint"], c.log.path), file=sys.stderr, flush=True)
    serve(c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
