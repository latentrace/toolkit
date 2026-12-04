# tools/workflows — the versioned home for recurring fan-out shapes

Recurring dynamic-workflow topologies, kept as first-class repo artifacts
instead of per-session throwaways (stanza, 2026-08-04).
The shape is the part that repeats; the per-run content arrives via `args`.
Structure and content separate on purpose: a brief swaps the prompt text
(lenses, unit briefs, module lists) without touching the topology, and the
topology versions like code.

## Citing a shape

A brief's §1 Fit line cites `name@sha12`, computed from the exact file:

    py -3.13 tools/loops/prompt_hash.py tools/workflows/<file>.workflow.js

(container: `python3`). The brief line is the record of which shape ran: the cycle_log's
`prompt_sha` column is retired (written blank since 2026-10-04) and the close-out no
longer takes `--prompt-sha`. Any edit to a shape changes its sha: re-render the brief line.

## Running a shape

Launch via the Workflow harness with
`{scriptPath: "tools/workflows/<file>.workflow.js", args: {...}}`. Each script
fails closed on a missing arg and documents its args contract in its header
comment. Writers claim scratch paths through `tools/loops/wf_bridge.py`
(exit 3 = a sibling holds it: STOP). Every shape is the autonomy boundary mechanical-class:
stage-and-stop, no adjudication in any node, nothing touches the canonical
CSVs, nothing commits.

## Registry

| shape | provenance | class |
|---|---|---|
| `adversarial-doc-review` | 2026-06-24 legal scrub (55 agents); 2026-07-22 PHOENIX review (29 agents) | read-only/cache/retrieval |
| `port-against-goldens` | Job 2, 2026-06-11 (22 agents, behavior-identical port) | repo-native-code |
| `evidence-sweep-refuted` | Loop_Jobs / dedup-kickoff evidence assembly (2026-06-12 on) | evidence-assembly |

## Conventions (held by tests/test_workflow_registry.py)

- `export const meta = {...}` is the first statement, strings single-quoted,
  closing with a bare `}` line (the registry test parses exactly this form).
- `meta.name` equals the file stem with underscores as dashes.
- Every `phase:`/`phase()` title is declared in `meta.phases`.
- Each script cites the autonomy boundary and carries its own `prompt_hash` citation line.
- No script names a canonical path; scratch lives under the run's `args.out`.
- A new shape earns its row here plus those conventions, or the suite is red.
