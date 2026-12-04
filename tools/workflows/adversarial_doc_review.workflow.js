// adversarial-doc-review -- lenses x docs, adversarial verify per material
// finding, synthesis over the confirmed set.
//
// Provenance: generalizes the 2026-06-24 legal scrub (wf_2832d285-afc, 55
// agents: 7 lenses each reading all 6 docs -> adversarial verify of every
// material finding -> synthesis; 90 kept / 0 hallucinated) and the 2026-07-22
// PHOENIX adversarial review (29 agents).
// Class: read-only/cache/retrieval (the autonomy boundary mechanical). Agents READ the named
// docs only; nothing writes a file, touches the canonical CSVs, or emits a
// graph verdict. Findings return to the driving session, which stages the memo
// to work/ and routes anything adjudication-shaped (same/distinct, tier,
// parent/sub, vocabulary, lead->finding) to the human gate.
// Cite in a brief as adversarial-doc-review@<sha12>:
//   python3 tools/loops/prompt_hash.py tools/workflows/adversarial_doc_review.workflow.js
// The run's cycle row carries the same value in prompt_sha.
export const meta = {
  name: 'adversarial-doc-review',
  description: 'Review docs across run-supplied lenses; adversarially verify every material finding; synthesize the confirmed set',
  phases: [
    { title: 'Review', detail: 'one agent per lens, each reading every doc' },
    { title: 'Verify', detail: 'one adversarial verifier per material finding' },
    { title: 'Synthesize', detail: 'one agent folds confirmed findings into a memo draft' },
  ],
}

// args contract (fail-closed): docs = repo paths to review; lenses = the run's
// review dimensions (no default set -- the run defines its lenses, the shape
// defines the topology; that split is the point).
if (!args || !Array.isArray(args.docs) || args.docs.length === 0)
  throw new Error('adversarial-doc-review: args.docs must be a non-empty array of repo paths')
if (!Array.isArray(args.lenses) || args.lenses.length === 0)
  throw new Error('adversarial-doc-review: args.lenses must be a non-empty array')

const FINDINGS = {
  type: 'object', required: ['findings'],
  properties: {
    findings: {
      type: 'array', items: {
        type: 'object', required: ['doc', 'claim', 'evidence', 'severity'],
        properties: {
          doc: { type: 'string' }, claim: { type: 'string' },
          evidence: { type: 'string' }, severity: { enum: ['material', 'minor'] },
        },
      },
    },
  },
}
const VERDICT = {
  type: 'object', required: ['confirmed', 'reason'],
  properties: { confirmed: { type: 'boolean' }, reason: { type: 'string' } },
}

const docList = args.docs.join('\n  ')
const results = await pipeline(
  args.lenses,
  lens => agent(
    `Read every one of these repo documents in full:\n  ${docList}\n` +
    `Review them ONLY through the "${lens}" lens. For each finding name the doc, ` +
    `state the claim in one sentence, quote the exact supporting passage as ` +
    `evidence, and grade severity material|minor. Read-only: write no files and ` +
    `never touch the canonical CSVs. This is document review, not graph ` +
    `adjudication -- if a finding implies a same/distinct, tier, or ` +
    `parent/subsidiary call, report it for the human gate; do not decide it.`,
    { label: `review:${lens}`, phase: 'Review', schema: FINDINGS }),
  (rev, lens) => parallel((rev?.findings ?? [])
    .filter(f => f.severity === 'material')
    .map(f => () => agent(
      `Adversarially verify this "${lens}"-lens finding against its source.\n` +
      `Doc: ${f.doc}\nClaim: ${f.claim}\nQuoted evidence: ${f.evidence}\n` +
      `Open the doc and locate the passage. Try to REFUTE the claim: a misquote, ` +
      `an out-of-context reading, or a claim stronger than the passage supports ` +
      `all refute it. Default to confirmed=false when uncertain. Read-only.`,
      { label: `verify:${lens}`, phase: 'Verify', schema: VERDICT })
      .then(v => ({ ...f, lens, verdict: v })))),
)

const flat = results.filter(Boolean).flat().filter(Boolean)
const confirmed = flat.filter(f => f.verdict?.confirmed)
log(`adversarial-doc-review: ${flat.length} material findings verified, ` +
    `${confirmed.length} confirmed, ${flat.length - confirmed.length} refuted. ` +
    `Minor-severity findings were NOT verified and are not returned (the ` +
    `2026-06-24 pattern verifies material only) -- widen severity upstream if ` +
    `the run needs them.`)

const synthesis = confirmed.length === 0 ? '' : await agent(
  `Fold these confirmed review findings into one consolidated memo DRAFT ` +
  `(markdown, grouped by doc, each finding with its lens and quoted evidence). ` +
  `Return the draft as your final text; write no files.\n\n` +
  JSON.stringify(confirmed, null, 2),
  { label: 'synthesize', phase: 'Synthesize' })

return { confirmed, refuted: flat.filter(f => !f.verdict?.confirmed), synthesis }
