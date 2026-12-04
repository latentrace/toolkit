"""SQLite projection of canon: a derived, disposable query layer.

The five CSVs in data/ stay canonical. `python3 -m wt.sqlite_export.build` writes
work/canon.db from them in about a second, so SQL and FTS5 over canon are available
in any lane without Neo4j: on a local machine (sqlite3, Datasette), to a Tier 2 query
subagent through the read-only handle `wt.sqlite_export.build.connect_ro`,
or to an MCP tool later. Nothing writes the file but the builder, and a .db is never
a source_id. The API and the CLI both live in `wt.sqlite_export.build`.
"""
