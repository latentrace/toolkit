# Latent Trace Data-Standard North Star — 2026-06-17

Set by the maintainer 2026-06-17. The frame that governs what we hydrate, how we model, and
what "done" means for the FtM lane.

## Context (why this exists)
- **No customer today.** The graph is not yet adopted by any newsroom or partner.
- **The dataset is, right now, mostly risk:** a large adversarial graph on sitting
  public officials, held by an individual without the legal/editorial backing that
  an established newsroom operates behind.
- **The first subject is a canary**, not the product. The goal is to get the SYSTEM provably
  right on a small, clean subgraph, not to grow the graph.
- **FtM compatibility is handoff-readiness, not a current feature.** A clean,
  standard, sourced canary is what lets us hand the work to an institution (the
  fiscal sponsor or newsroom partner) without a rewrite,
  and what makes the dossier safe to show on a call. That is the through-line for
  all three current priorities: loop engineering (do the work without the maintainer as the
  bottleneck), the clean FtM canary (transferable, de-risked), and the shareable
  dossier (the proof, and the thing safe to share). All three = "make the system
  provably right and transferable," NOT "scale it."

## The locks

### Lock 1 — FtM-export-acceptance is a hydration gate
Nothing enters canon unless it (a) will export to **vanilla FtM** and (b) is either
**ID-matchable** (carries or can get a typed identifier: LEI / CIK / EIN / UEI /
PFID) or is **deliberately marked display-only with a recorded reason**. This is the
direct answer to "don't waste cycles hydrating items that won't cleanly export and
have no customer." It is a rule, not a rebuild. **Add it as a checklist item to the
hydration kickoff** (`lt-hydration-kickoff`): a row that fails clean-export
or matchability is HOLD, not ADD.

### Lock 2 — Keep only the parts of our standard FtM lacks, as vanilla-degrading sidecars
The additional structure worth keeping is exactly the three things FtM has no native
home for:
- **tier / confidence** (the publishability ladder);
- **the accountability verbs** (HAS_CONFLICT_WITH and the conflict spine);
- **statement-level provenance discipline** (every value traces to a source Document).

These ride as Latent Trace-private layers that **degrade gracefully** on export: vanilla
FtM on the wire (accountability verbs flatten to `UnknownLink:role`, tier drops to the
dossier chip layer), our typed semantics retained on our side. **Do NOT custom-extend
FtM.** There is no partner to justify the maintenance, and a custom schema is precisely
what would break a newsroom's ability to cross-reference our bundle against their own
data. Vanilla-xref compatibility wins until a partner needs otherwise.

### Lock 3 — "The system is right" = the round-trip proof (this is an earlier job's definition of done)
canon -> FtM (model-valid) -> local nomenklatura/yente xref resolves the matchable
entities -> the dossier still renders from the same canon. A small clean canary that
survives that round-trip is the artifact we put in front of a newsroom. The signed
schema map (82/82) and the BB-5.8 validator are halfway; the missing half is the
load-and-xref. Re-scoped brief below.

### Lock 4 — Breadth freeze
Hydrate nothing that is not on the canary's critical path or does not export clean.
Specifically: the **pilot is a loop-engineering test only** (it stages
evidence, never touches canon); it is worth running to prove the dispatcher loop, NOT
to grow the graph by 72 entities. If it starts pulling toward hydrating those entities
with no customer, that is the exact cycle-waste this lock exists to stop. Defer any
breadth hydration until a partner is pulling.

### Lock 5 — The FtM-native rewrite is REJECTED for now
Making the canonical store FtM-shaped (statement/entity-native, edges-as-interval-
entities) is the right design ONLY when a partner is pulling on the export. With no
customer, the migration's ROI is negative and the rebuild itself adds risk. **Revival
trigger:** a concrete partner (newsroom / OpenAleph deployment) whose workflow needs
the native shape. Until then, fix losses at the export boundary (classify well), do
not rebuild canonical.

### Lock 6 — Exact-match fidelity to FtM
Where a Latent Trace concept has a 1:1 FtM equivalent, emit FtM's exact schema and
property name; never rename or reclassify a thing FtM already names. Our extra
information still rides on top as sidecars (Lock 2), but a one-for-one match goes on
the wire as vanilla FtM, not a Latent Trace variant. **No customer = no migration debt**,
so realign canonical freely toward FtM wherever it does not already match (this
sharpens Lock 5: fix a pure 1:1 at the source, not only at the export boundary). FtM
has paying customers and a fixed schema; we match it precisely and keep our value-add
as additive layers. First application: the Event mapping (`deal_type` rides in
`Event:description`; no invented `Event:category`).

---

## Re-scoped job — an earlier job (the round-trip proof)
Supersedes the scope in the job brief
(which was "re-validate the map + amendment #7"). New definition of done is the
round-trip, not a map recheck.

**1. Fit:** terminal Claude Code, repo-native + Docker (the BB-5.8 FtM export + xref
stack), read-only over canon. Proves the canary is cleanly exportable and matchable.

**2. Pre-conditions:** suite green; the installed `followthemoney` model available
(env up); the BB-5.8 export + nomenklatura/yente Docker leg runnable; the signed map
`docs/FtM_Schema_Map_2026-06-15.md` as the typing reference; canon committed.

**3. Scope (write ONLY `work/ftm_reval/`; NO canonical write):**
- **Re-validate** every `Schema:property` in the signed map against the INSTALLED
  `followthemoney` model (the map says do this at env stand-up); record drift.
- **Export the canary** to FtM entities (the BB-5.8 path), applying the
  signed decisions (Security tri-split, Org/Company/PublicBody, Payment for
  DONATED_TO/RECEIVED_COMPENSATION with amount/currency, Occupancy/Directorship/
  Employment classifier, Deal->Event, UnknownLink for accountability verbs).
- **Run the local nomenklatura/yente xref** and record: how many entities resolve
  (matchable) vs export-display-only (name-only); the readiness audit said ~70%
  name-only, so **quantify the real matchable fraction on the live canary** as the
  headline metric.
- **Confirm the dossier still renders** from the same canon (the projection holds).
- **Stretch (optional, not blocking):** load the bundle into a local OpenAleph UI.

**4. Live gate:** a known matchable entity (one carrying a CIK/LEI/PFID) resolves in
xref; a zero on a known-matchable entity is a pipeline bug, STOP.

**5. Done:** `work/ftm_reval/` holds the validated FtM bundle + the xref result + the
matchable-vs-display-only split + a one-page "round-trip PASS/FAIL" + the model-drift
note + the 3-line Expected / Actual / Delta. This report is the newsroom-facing proof.

**6. Stop-line:** read-only over canon; stages to `work/ftm_reval/`; NO canonical
write. Model-property drift = record and report, never silently adapt the map.

**7. Parallel-safety:** read-only retrieval/validation (`work/ftm_reval/` only),
parallel-safe beside the suite and other read-only jobs.

> **Paste:** Run job an earlier job (re-scoped per docs/Data_Standard_North_Star_2026-06-17.md Lock 3) from this doc. Binding: CLAUDE.md + the signed FtM schema map docs/FtM_Schema_Map_2026-06-15.md. Repo-native + Docker, read-only over canon. Show your plan, then run unattended. (1) Re-validate every Schema:property in the signed map against the INSTALLED followthemoney model; record drift, never silently adapt. (2) Export the canary to FtM via the BB-5.8 path applying the signed decisions. (3) Run the local nomenklatura/yente xref; record matchable vs export-display-only and quantify the real matchable fraction on the live canary (audit said ~70% name-only). LIVE GATE: a known matchable entity (CIK/LEI/PFID) resolves; a zero on a known-matchable is a pipeline bug -> STOP. (4) Confirm the dossier still renders from the same canon. Write ONLY work/ftm_reval/; NO canonical write. Stop-line: validated bundle + xref result + matchable/display-only split + a one-page round-trip PASS/FAIL + model-drift note. Before closing out, append a 3-line lesson block to work/ftm_reval/FINDINGS.md: Expected — what the brief predicted (1 line); Actual — what happened, incl. any false-zero, scope shift, or gate block; Delta — the one process change that'd make the next job of this class go better. Three lines, no preamble, then stop.
