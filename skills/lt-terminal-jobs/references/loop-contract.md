# The loop contract and the loop runtime

Read this before an agent drafts its own goal, and before writing a wrapper that drives a bounded loop
or a fan-out.

## Loop Contract: the agent drafts the goal, the human ratifies the exit

When the agent drafts its own goal, it **drafts** the goal-spec block (GOAL, EXIT CRITERIA,
EXPECTED-DELTA, INVARIANTS, STOP-LINE, BUDGET; rounds capped at 5 for evidence and 3 for
canon-adjacent work), **scores** it on the three B1 signals
(`held_for_sharpening` unless overridden), has the investigator **ratify** the exit criteria only (phone-promptable), and
**runs** bounded refine-until-verified: one attempt per round against the
exit criteria, green stages to `work/` and stops, the stop-line hands back, and the cap fails
loudly with the partial work staged. Helper: `tools/loops/loop_contract.py`. The agent drafts
the goal and never the judgment: same or distinct, tier, parent or subsidiary, vocabulary, and
lead to finding stay manual, and no canonical write happens inside the
loop. Round verdicts feed `tools/loops/verdict_log.py` and `cycle_log.success_signal`.

## The runtime

**Code-true run-half primitives.** `[domain]` Any wrapper driving a bounded loop or fan-out
routes through `tools/loops/loop_runtime.py`; non-Python wrappers use
`tools/loops/wf_bridge.py` (`--job-class` required). Both fail closed; branch on exit codes 0,
2, 3 and 4, never on stderr. Adjudication and canonical writes are hard-blocked from any
fan-out, tiers spawn only downward, and a crashed sibling's lock is repaired deliberately, never
auto-cleared. The code and its canaries are the contract (`tests/test_loop_runtime.py`,
`tests/test_wf_bridge.py`).
