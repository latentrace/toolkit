# PINS-FIXTURE (2026-10-27): a synthetic job brief for tests/test_session_pins.py

## 0. Goal

The fixture job adds one fixture module.

## 2. Scope

```guardrails
write_surfaces:
  - tools/fixture_module.py
  - tests/test_fixture_module.py
canon_rows: 0
max_new_deps: 0
```

## 6. Stop-line and traps

Stop-line: the fixture job stops at the pull request. No canonical write. Any edit outside the guardrails
block ends the run.

## Findings

(Append-only. Fixture findings that must not ride in the block.)
