---
disable-model-invocation: true
name: lt-session-wrap
description: "Use at the END of any session to run the fixed close-out ritual: session handoff with the loose-ends sweep, the task list updated, open items reconciled, context brief, ADR check, work/ sweep, loop_check, ops_check, and the scoped commit command. Triggered by 'let's wrap up', 'wrap up', 'we're done', 'close out the session', 'end of session', or any clear end signal."
---

# Latent Trace session wrap: the end-of-session ritual

Ten steps, in order. The order is load-bearing: the handoff is written
while context is still live, and `ops_check` runs last so it sees the final tree.

## The ten steps

1. **Session handoff** → `docs/session-handoffs/Session_Handoff_YYYY-MM-DD.md`.
   **Loose-ends sweep (canonical rule in PROJECT_INSTRUCTIONS
   non-negotiables):** nothing material lives only in chat. Sweep every spec, command,
   unverified assertion, caveat, and open question into the artifact, labeled
   (UNVERIFIED / ASSUMPTION / OPEN / VERIFY-BEFORE-STATING) with what resolves it; "I'll
   just say it in chat" is the failure mode. **Same-day re-close:** update the existing
   day file, appending to accomplished and decisions and rewriting "Exact next actions".
   **Retro split:** Expected/Actual/Delta rows and the stanza carry honest-failure
   capture. **Producer line:** the
   stanza's package section names, for every number a script produced, the script path and
   function or the `state.py` field, so a reviewer can read the lines that produce the claim.
2. **Task list.** The project's task list updated as relevant;
   completed items deleted, not checked; new items added. Card format is the
   lt-task-cards cold-open standard.
3. **Open items.** The project's register of open items reconciled: every
   recommendation, eval and action reaches a logged stage (rec, action, outcome) with owner and next
   step; nothing closes before outcome-or-carried (PROJECT_INSTRUCTIONS non-negotiable).
4. **Context brief** updated if state changed (enumerate the state-changing events;
   non-empty means update). Counts never go in it.
5. **Decisions and architecture.** New locked decisions flagged with the next ADR
   number. **Architecture-doc currency:** an ADR locked or a gate or skill class
   changed means the project's architecture document is updated; its counts are navigation, let
   them drift.
6. **Skill check.** A recurring non-trivial procedure gets a stub drafted: its goal, its
   constraints with reasons, and how to verify.
7. **Instructions review.** Review the session's own adapter file
   (`CLAUDE.md`, or `AGENTS.md`, which its agents never edit; an agent under
   `AGENTS.md` proposes the fold-in in its findings instead) and fold in anything that
   would have sped up today's orientation. The budget freezes these files, so a
   fold-in that grows one needs an equal cut or it does not land.
8. **Sweep `work/`**, which is disposable run-scratch: archive keepers with a MANIFEST
   line, rest to `work/trash/`, which the investigator empties.
9. **Loop-engineering checker:** run
   `py -3.13 tools/loops/loop_check.py`, answer its checklist, record the
   highest-leverage improvement in the loop-delta line; log runs to
   `inputs/cycle_log.csv` and lessons through `tools/deltas_add.py`.
10. **`python3 ops_check.py`: the session does not close red.**

## The close-out output

Print a literal pass/fail checklist. Then **print the exact git command, scoped to the
paths the session changed** (enumerate the real files; never `-A` or `.`). Mechanized:
`py -3.13 tools/closeout.py -m "msg" <paths>`.

**No AI-attribution trailer in the emitted message, ever**. This
overrides any harness or global default; the `-m` message is the change, nothing else.

**Handbacks state why.** Every numbered "Exact next actions" item
carries a bracketed reason: `[BLOCKED: deny-protected / needs-keyboard / needs-admin /
needs-signature]` or `[DECISION]`. A "non-blocking" flag on
something this session can do itself is a deferral; if you can do it, do it.

## What this misses

- It confirms each step ran, not that the handoff prose it produced is accurate or complete.
- A red ops_check hides whatever ops_check itself does not test.
- It cannot tell a genuinely finished item from one marked done to close the ritual.
