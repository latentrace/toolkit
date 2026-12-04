# Latent Trace decision punch-list - 2026-06-25

_Deterministic aggregation. Tags: [R] red, [Y] yellow, [G] green. Each line cites its source._

## Decisions waiting on you

- [Y] Alpha decision
  - source: docs/Open_Loops.md | Open
- [Y] Beta staging
  - source: docs/Open_Loops.md | Open
- [Y] DEMO-AWAITING: DONE -- staged, awaiting the maintainer apply
  - source: work/RUNNING.md | job DEMO-AWAITING
- [R] DEMO-BLOCKED: BLOCKED -- needs a the maintainer adjudication on the merge
  - source: work/RUNNING.md | job DEMO-BLOCKED
- [Y] Event-vs-Deal modeling convention.
  - source: docs/pending.md | Open questions
- [Y] Open vs gated access model.
  - source: docs/pending.md | Open questions

## Decisions made (FYI)

- [G] Delta ADR
  - source: docs/Open_Loops.md | Open
- [G] Epsilon migration: DONE and committed (abc1234); the lane is closed.
  - source: docs/Open_Loops.md | Closed
- [G] Fixture commit two: staged the demo apply
  - source: git abc1234
- [G] Fixture commit one: built the demo scaffold
  - source: git def5678

## Due this week

- [Y] Call NWRA to confirm RA service
  - source: docs/outreach/Director_Todo.md | This week
- [Y] File the name change and purpose amendment
  - source: docs/outreach/Director_Todo.md | This week

## Red/Yellow flags

- [Y] work/ holds 13628 files / 1067MB -- sweep per wrap-up ritual
  - source: ops_check | work/ size
- [Y] System_Architecture.md has no 'Last reviewed YYYY-MM-DD' line
  - source: ops_check | System architecture doc currency
- [R] dangling edge source O99999 not in nodes+deals+docs
  - source: ops_check | Referential integrity
- [Y] Arm the the canon-write approval model Part B enforcement
  - source: docs/tasks.md | STATE: HIGH priority
