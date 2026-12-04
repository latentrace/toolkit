# Public-Education Dossier as a Canon Projection — design note

**Status:** proposed (design, not a kickoff). 2026-06-14. Superseded in part: the built claim sheet reads the chip from the source type and suppresses lead and tentative edges (`Claim_Ledger_Profile_2026-10-24.md`, "Drafted from canon").
**Sits in:** `docs/System_Architecture.md` as it stood on 2026-06-14 (since rewritten; the quotations below are from that version) — the dossier is the rightmost box on
the L2 pipeline, the "future output" the architecture already designates "one
more projection, one-way and rebuilt from canon, never a second source of truth."
This note specifies the *how*. **Build path = BB-5** (the on-mission sample
dossier) and the first consumer of the PARKED FtM export lane (tasks §4).

## Premise (inherited from the architecture, not invented here)

The architecture already fixes the *what*: the dossier draws on the same
canonical data, carries "every claim over at its tier, labeled Confirmed,
Alleged, or Inference," its visuals "could be supplied" by the existing read
projections, and it "does not ship until the lawyers clear it." It is one more
one-way projection — never a second source of truth. Everything below is
consistent with that; nothing here lets the dossier originate a fact or a label.

**Intake-side sibling.** The same ER discipline now guards the *other* end of the
graph: the near-miss check's extraction near-miss checker (`wt/graph/near_miss.py`, Phase 0
built 2026-06-14) stops a wrong entity being *minted* at intake; this note's
fidelity gate stops a claim being *mislabeled* at output. Deterministic-ID-first,
trap classifiers, stage-and-stop, never decide — bookending the graph.

## The failure mode this design removes

The app-side `public-education-dossier` skill, used as written, takes a
**hand-authored `content.md`** with **hand-assigned chips**. That makes the
dossier a *second source of truth* — claims and confidence labels originating
outside canon — which is precisely the thing the projection principle forbids
("never a second source of truth"; "a navigation stub that becomes a citation is
a bug"). So the move is not to restyle the renderer. It is to **project
`content.md` from canon instead of authoring it**, which turns `[[Confirmed]]`
from a writer's judgment into a literal read of `tier = ground_truth`.

## Shape: build it like the projections that already exist

Neo4j and the FtM export rebuild from canon on every commit, one-way. The dossier
projector is the same shape:

```
subject anchor (node id)
   → pull subject subgraph from canon (READ-ONLY: nodes/edges-core/edges-leaf/
     deals/documents + source_ids + tier)
   → disposable CLAIM SHEET (scratch in work/, regenerated each build, never stored)
   → LLM phrasing layer (controlled paraphraser: sheet rows → prose, NOTHING else)
   → content.md in the skill's exact line-syntax, chips derived from tier
   → FIDELITY GATE (technical, automatable — refuses the build on any failure)
   → build_all.sh renders the styled .docx/.pdf  [the app-side skill, unchanged]
   → fidelity-checked DRAFT + the claim sheet (the audit trail)
   → LEGAL PUBLISH GATE (human — "does not ship until the lawyers clear it")
```

The projector runs in the **prepare lane** (sandbox): it is read-only over canon,
writes no canonical row, so it is mechanical-class projection work — auto-eligible
like the Neo4j reload. The app-side skill keeps doing the one thing it is good at:
the styled, font-embedded render. We do **not** modify that skill (it is an
app-side read-only cache, not a repo skill); the projector lives in the repo where
the gate discipline applies.

**Phrasing layer + lt-invisible-writing (Phase 2).** v1 renders deterministic templated
prose (no model in the phrasing loop), so AI-tells aren't generated and
lt-invisible-writing is N/A. When the LLM phrasing layer is added (Phase 2), it runs
through the **lt-invisible-writing** skill, *subordinate to the fidelity gate*: it may
vary sentence structure and cadence so the document doesn't read machine-written, but
it may not add a claim, embellish, re-tier, or quote >15 words from one source
(fidelity checks #2/#3/#4/#5). The app-side dossier skill does not itself apply
lt-invisible-writing — that is the repo projector's responsibility, where the gate lives.

## The claim sheet (the contract — "pin it at tee-up")

One row per claim, disposable, regenerated each build. The sheet *is* the
deterministic-facts layer; the LLM may phrase only what is in it.

| column | meaning |
|---|---|
| `claim_id` | stable within a build |
| `subject_anchor` | the node id the dossier is about |
| `statement` | the neutral factual assertion (no characterization) |
| `claim_type` | holding / board_seat / donation / appointment / court / relationship |
| `node_ids` / `edge_ids` | the exact canon rows it rests on |
| `source_ids` | the documents behind those rows |
| `tier` | the canon tier of the supporting edge(s) |
| `chip` | derived from `tier` (next section) — never hand-set |
| `section` | which dossier section it lands in |
| `evidence_note` | the re-openable record reference |

## tier → chip (the projection rule; the one judgment surface flagged)

| canon tier | chip | rule |
|---|---|---|
| `ground_truth` (≥0.69 floor **and** a primary-source `source_id`) | `[[Confirmed]]` | a record the reader can re-open |
| `corroborated` / `tentative` | `[[Inference]]` | a reading the records support; labeled as a reading |
| `lead` (asserted, not in the primary record) | `[[Alleged]]` | never asserted as fact |
| any row under legal hold / withheld | `[[Do Not Publish]]` | tracked, withheld from the product |

`[[Confirmed]]` is strictly a ground_truth edge carrying a **primary** source —
doc strength is not node strength, so a high-confidence edge sourced only to
secondary reporting does **not** earn Confirmed. The `corroborated → Inference`
default is the single line where a human may lift a claim to Confirmed (when a
primary document is on the edge); the projector defaults conservative and flags
those rows rather than upgrading them.

## The fidelity gate (technical — automatable, hard-red on failure)

The projection analogue of the five-check structural gate. Before render, assert:

1. **No Confirmed without primary canon** — every `[[Confirmed]]` traces to a
   ground_truth edge with ≥1 primary `source_id`.
2. **No invented facts** — every factual sentence maps to a claim-sheet row.
3. **No label upgrade** — no chip stronger than its sheet row (no lead→Confirmed).
4. **Every figure traces to a `source_id`.**
5. **Paraphrase** — no quoted span >15 words from one source (Latent Trace invariant).
6. **Framing** — no call-to-action, voting guidance, or verdict phrasing (the
   501(c)(3) line; flag, don't ship).
7. **Verify-any-zero on absence claims** — a negative ("no defense contracts on
   record") carries the systems-searched qualifier, never "has none" (a zero is a
   hypothesis, not a result — research-triage).
8. **Resolved-ID entities only** — power-map edges join on external IDs (CIK / LEI
   / EIN), never name-match, so the projection can't re-import the parent/subsidiary
   trap on the way out.

Any failure refuses the build, as the write gate refuses an
over-reach.

## Two gates — do not conflate

- **Fidelity (technical)** is automatable and mechanical-class. The graph is
  already past its own gates; this gate only enforces faithful carry-over of fact + tier.
- **Publish (legal)** is human and is the one the architecture says is actually
  open: "the open question is what may be published, not whether the graph can be
  trusted." The projector hands the lawyers a fidelity-checked draft **plus the
  claim sheet** — the per-claim audit trail that makes the legal review tractable.

## Connections this unlocks

- **FtM export lane (PARKED, tasks §4, "no consumer yet")** gets its first
  consumer — the dossier's structured power-map edges / extract.
- **Neo4j projection** supplies a rendered subgraph image for the power-map
  section (the architecture explicitly offers this).

## Proposed build (a later kickoff/job, not now)

A repo module `wt/dossier/` — subgraph projector + claim-sheet builder + chip
mapper + fidelity gate — reading canon read-only via `wt.paths`, emitting
`content.md` to `work/` (disposable), then invoking the unchanged
`build_all.sh`. It is **repo-native code under a regression contract, not a
canonical writer**, so it is lower-risk than the hydrations: it stages a draft and
stops; the legal gate is the maintainer's. Tee it as a terminal/Code job once the schema and
the chip rule are signed.

**Open questions for the kickoff:** which subject for the BB-5 sample; the
`corroborated → chip` default (Inference vs human-lift); visuals from Neo4j or FtM
first; legal-review timing.
