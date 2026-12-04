"""A read-only MCP server over the canon projection.

`python3 -m wt.mcp_canon.server` speaks the Model Context Protocol as JSON-RPC 2.0 over stdio
with the standard library alone, so no SDK enters the dependency manifest. Three tools and no
more: `schema`, `query` (read-only SQL with a row and a time limit, one search-log row per call)
and `cite` (an id to its record and source URL). Setup and the Claude Desktop block are in
`docs/canon_beat_book.md`; the server is `wt.mcp_canon.server`.
"""
