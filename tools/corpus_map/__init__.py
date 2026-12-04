"""A corpus map for a set of held records: orient, narrow, then read, each bounded (FieldGuide, in house).

on the maintainer's "take a look at the poster and proceed" with the repository
github.com/NHagar/fieldguide named. tools/page_map.py already held FieldGuide's third stage (the
bounded readers) and half its second (a page map per record). This package holds the rest: an index
of a folder of records, a deterministic topic tree over it, cards for the tree, a search that must
be scoped and spreads its hits across records, a coverage ledger, and an MCP server over all of it.

    python3 -m tools.corpus_map build inputs/records --name records      # work/corpus_map/records/index.json
    python3 -m tools.corpus_map orient --name records
    python3 -m tools.corpus_map topic T.2 --name records [--expand]
    python3 -m tools.corpus_map search T.2 "cease and desist" --name records
    python3 -m tools.corpus_map doc doc-0a1b2c3d4e --name records
    python3 -m tools.corpus_map read doc-0a1b2c3d4e --pages 2 --name records
    python3 -m tools.corpus_map.server --index work/corpus_map/records/index.json      (MCP, stdio)

Nothing here is evidence. Every map, card and hit says NAVIGATION ONLY; a claim is quoted from a
read, which prints the house capture form with its pages and the record's SHA-256. The code was
read from the repository as text (its README and api.py through a fetch, 2026-10-03), never run or
installed (Tier D); this is a reimplementation in the standard library, with
no model, no embeddings and no new dependency.
"""
