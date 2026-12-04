<!-- stanza-shard: 2026-01-15/HARBOR-FEES-CACHE.md -->

## Terminal session, HARBOR-FEES-CACHE (the 2025 berth-fee schedule cached beside 2024's, the parser reading both layouts; no canon touch)

**Lane:** remote (Claude Code on the web, `python3`), branch `claude/harbor-fees-cache` off origin/main 0a1b2c3 (PR 71 merged); draft PR 73. Brief: `docs/claude-code/HARBOR-FEES-CACHE_2026-01-15.md`. No canon write, nothing sent.

### Did

- The cache gained the 2025 schedule, 212 rows in the new two-column layout, each row with its page number.
- At the maintainer's "run both years" (asked whether 2024 should wait for the new parser): the 2024 schedule parsed again under the same reader, and its 198 rows match the earlier cache.
- January 16, after PR 73 merged: the fee-schedule fetch done in the remote lane, not as a keyboard job, because the portal answered the container; both years fetched, hashed and checked.

### Findings

- Suite after: 4,112 passed and 9 skipped, the same as before; `git status -- data/` clean.

### Decisions and open items for the maintainer

- the maintainer in session: "run both years" covered the second parse of 2024 and the extra fetch it needed.
- Before the next run (the keyboard's, after the portal's maintenance window): re-run the fee-schedule fetch for both years at the keyboard, where the session cookie is (`tools/fetch_fees.py --year <y>`).
- Left as the schedule prints it, for his eye: the surcharge column's footnote marks, which the parser keeps as text.

### Lesson

- Expected: one layout, read by the existing parser.
- Actual: two layouts, and a footnote column the first pass dropped.
- Delta: at close-out, diff the row count of every cached year against its source page count, not only the year the job added.
<!-- /stanza-shard: 2026-01-15/HARBOR-FEES-CACHE.md -->
