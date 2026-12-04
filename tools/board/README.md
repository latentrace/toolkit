# The Latent Trace work board — contract

The board is a **derived view, never a store**. Task state lives in exactly two
markdown files, and everything else regenerates from them:

| Track    | Source of truth                  | Owner lane       |
|----------|----------------------------------|--------------------------------|
| graph    | `docs/tasks.md`                  | terminal / Claude Code lane    |
| director | `docs/outreach/Director_Todo.md` | Cowork lane (founder track)    |

`tools/board/build_board.py` parses **both** files into one self-contained
`latentrace_board.html` (both tracks, one board; track chips G/D distinguish
them). Cards follow the cold-open standard in the `lt-task-cards`
skill: WHY / DONE WHEN / NEXT / LINKS / STATE.

## Model-agnostic by construction

Nothing in the pipeline requires any particular model, vendor, or harness:

- **State** is plain markdown — readable and editable by any human, any model,
  any editor, including the GitHub web/mobile editor.
- **Generation** is plain Python 3 with no third-party imports:
  `python3 tools/board/build_board.py` (keyboard: `py -3.13`).
- **Write-back** is plain Python over a plain JSON queue:
  `python3 tools/board/apply_board.py --queue <queue.json>` (dry-run by
  default; `--apply` to write; whitelisted to the two files above, exact-match
  + unique-line safety contract, timestamped `.bak`, idempotent).
- **Staleness** is code-checked, not remembered: `tools/loops/board_lag.py`
  (consumed by `closeout.py`, which refuses a commit that touches an open
  card's anchored paths without touching the board). The orient advisory that
  once listed cards whose paths had moved was retired 2026-10-04.

## Viewing the board

The HTML is fully self-contained (no network fetches). Open it from any clone:
double-click `tools/board/latentrace_board.html` or open it in any browser.
From an agent session, have the agent send/render the file.

Optional second copy: set `WT_BOARD_OUTPUTS_DIR` to a directory that should receive a duplicate of the rebuilt
board. Unset or missing, the build writes only the repo copy.

Per-viewer layout (column drags, theme, queued removals) lives in that
browser's localStorage only. It is deliberately not shared state: anything
that must survive belongs in the markdown (STATE lines, section headings).

## Editing tasks — three equivalent routes

1. **Edit the markdown directly** (any tool, any model, any device), then
   rebuild: `python3 tools/board/build_board.py`. This is the primary route.
2. **Board tray → copy**: finishing cards on the board queues them in the
   tray; the copy button emits a plain-English apply command ("remove these
   finished items from their source files…") that can be pasted to any agent.
3. **Board Apply → queue JSON**: the Apply button writes
   `work/board_apply_queue_<id>.json`; run `apply_board.py` on it (route
   above). Done items are deleted, not checked off — history lives in
   `docs/session-handoffs/` and git.

## The one standing obligation

Any session (any lane, any model) that touches `docs/tasks.md` or
`docs/outreach/Director_Todo.md` re-runs `build_board.py` and commits the
regenerated HTML in the same scoped commit, so the committed board is never
stale. `board_lag.py`, through `closeout.py`'s board-touch refusal, is the
tripwire behind this rule.
