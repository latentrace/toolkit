// port-against-goldens -- capture per-module goldens (plus an optional shared
// base author), port each module on disjoint paths, adversarially verify each
// port against its golden.
//
// Provenance: generalizes Job 2 (2026-06-11, 22 agents: 7 golden-capture +
// 1 base author + 7 porters + 7 adversarial verifiers -- the "textbook
// dynamic-workflow case", a behavior-identical port converging green).
// Class: repo-native-code under the regression contract (the autonomy boundary mechanical;
// stage-and-stop -- nothing commits, the diff stages for review). Writers stay
// on DISJOINT paths and claim every write target first via
// tools/loops/wf_bridge.py; no agent touches the canonical CSVs; any
// adjudication-shaped call is reported back, never decided.
// Cite in a brief as port-against-goldens@<sha12>:
//   python3 tools/loops/prompt_hash.py tools/workflows/port_against_goldens.workflow.js
export const meta = {
  name: 'port-against-goldens',
  description: 'Behavior-identical port: golden capture per module, optional base author, then port plus adversarial verify per module',
  phases: [
    { title: 'Capture', detail: 'golden output per module' },
    { title: 'Base', detail: 'the single shared-scaffold author (skipped when base_brief is empty)' },
    { title: 'Port', detail: 'one porter per module on disjoint paths' },
    { title: 'Verify', detail: 'one adversarial verifier per module vs its golden' },
  ],
}

// args contract (fail-closed): modules = the enumerated worklist (never model
// recall -- the brief's premise probe owns enumeration); out = the work/<job>
// scratch root; capture_brief / port_brief / verify_brief = the run's prompt
// content (the shape holds the topology, the run supplies the text);
// base_brief = optional single-author scaffold instructions ('' skips Base).
const req = (k, ok) => {
  if (!ok) throw new Error(`port-against-goldens: args.${k} is required`)
}
req('modules', !!args && Array.isArray(args.modules) && args.modules.length > 0)
req('out', !!args && typeof args.out === 'string' && args.out.length > 0)
for (const k of ['capture_brief', 'port_brief', 'verify_brief'])
  req(k, typeof args?.[k] === 'string' && args[k].length > 0)
const baseBrief = (args.base_brief || '')

const GUARD =
  `Hard constraints: write ONLY under ${args.out} or the enumerated target ` +
  `path for your module. Claim each write target FIRST with ` +
  `\`python3 tools/loops/wf_bridge.py claim --dir ${args.out}/.claims ` +
  `--path <target> --owner <your label>\` and STOP on exit 3 (a sibling holds ` +
  `it). Never touch the canonical CSVs, never commit, never push. Mechanical ` +
  `porting under the regression contract (the autonomy boundary): report any ` +
  `adjudication-shaped call back, do not decide it.`

const VERDICT = {
  type: 'object', required: ['identical', 'evidence'],
  properties: { identical: { type: 'boolean' }, evidence: { type: 'string' } },
}

// Captures and the base author are independent (Job 2 ran them as separate
// authors); the barrier before Port is real -- every porter reads the base
// scaffold plus its module's golden.
const captureThunks = args.modules.map(m => () => agent(
  `Module: ${m}\n${args.capture_brief}\n` +
  `Write this module's golden under ${args.out}/goldens/${m}/ .\n${GUARD}`,
  { label: `capture:${m}`, phase: 'Capture' }))
const baseThunk = baseBrief
  ? [() => agent(`${baseBrief}\n${GUARD}`, { label: 'base', phase: 'Base' })]
  : []
const captured = await parallel([...captureThunks, ...baseThunk])
if (captured.some(r => r === null))
  log('port-against-goldens: a capture/base agent died or was skipped -- its ' +
      'module now ports against a MISSING golden; treat its verify verdict as void')

const ported = await pipeline(
  args.modules,
  m => agent(
    `Module: ${m}\n${args.port_brief}\n` +
    `This module's golden is under ${args.out}/goldens/${m}/ .\n${GUARD}`,
    { label: `port:${m}`, phase: 'Port' }),
  (r, m) => agent(
    `Module: ${m}\n${args.verify_brief}\n` +
    `Adversarially verify the port against the golden under ` +
    `${args.out}/goldens/${m}/ . Run the comparison yourself and try to REFUTE ` +
    `behavior-identity; default to identical=false when uncertain, quoting the ` +
    `diff or output as evidence.\n${GUARD}`,
    { label: `verify:${m}`, phase: 'Verify', schema: VERDICT })
    .then(v => ({ module: m, verdict: v })))

const rows = ported.filter(Boolean)
const green = rows.filter(r => r.verdict?.identical)
log(`port-against-goldens: ${green.length}/${args.modules.length} modules ` +
    `verified identical; ${rows.length - green.length} refuted or unproven; ` +
    `${args.modules.length - rows.length} dropped (agent death/skip).`)
return {
  verified: green.map(r => r.module),
  failed: rows.filter(r => !r.verdict?.identical),
  dropped: args.modules.length - rows.length,
}
