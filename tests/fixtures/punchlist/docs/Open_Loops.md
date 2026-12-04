# Open Loops register (fixture)

Frozen fixture for tools/punchlist.py. Mirrors the real docs/Open_Loops.md shape:
a "## Open" markdown table (Loop | Stage | Owner | Next step) plus a "## Closed" list.

## Open

| Loop | Stage | Owner | Next step |
|---|---|---|---|
| Alpha decision | rec (queued) | the maintainer | the maintainer picks A or B |
| Beta staging | action (staged) | the maintainer + ME | the maintainer runs the apply |
| Gamma cleanup | action (in flight) | terminal | terminal finishes the sweep |
| Delta ADR | OUTCOME: minted ADR-099 | done | locked 2026-06-24 |

## Closed

- Epsilon migration: DONE and committed (abc1234); the lane is closed.
