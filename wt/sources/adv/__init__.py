"""SEC Form ADV source package (cache lane).

Job 5 (ADV Schedule D gap-fill) caches SEC's structured Form ADV Part 1 data
set -- firm base files + Schedule D 7.B.1 private-fund files -- to
work/source_cache/adv/. This package is CACHE-ONLY: it never parses into the
graph and never writes canonical CSVs. The hydration that consumes the cache
gets its own hydration-kickoff (Source_Backlog G).
"""
