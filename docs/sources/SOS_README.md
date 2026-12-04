# SoS (Secretary of State registries) — README skeleton

**Status: FEASIBILITY — not hydrated, no tooling, no kickoff yet.** Drafted
2026-06-06. This is a skeleton per
the hydration-kickoff rule: a brand-new source gets an operator guide before a
kickoff.

## What this would do

Fill `registrationNumber` (state file number), `incorporationDate`,
`jurisdiction`, and `legalForm` for orgs with no external ID at all —
the cohort EDGAR and GLEIF structurally cannot reach (private LLCs/LPs that
never filed with SEC and carry no LEI).

## Access routes — UNDECIDED (the blocking question)

1. **OpenCorporates API** — the aggregator route. One schema, all states.
   Needs an API key; free tier is minimal; research/public-benefit access
   exists by application (Latent Trace's accountability mission may qualify).
   ToS restricts bulk redistribution — check against graph publication plans.
2. **State-by-state portals** — free but heterogeneous. DE (the modal
   jurisdiction for fund vehicles) showed **no free API** on the pages read; CA/NY/FL/TX have searchable portals of varying scriptability;
   a few states publish bulk files or Socrata APIs.
3. **Partial proxy already in hand:** EDGAR submissions
   `stateOfIncorporation` (T1-B leg A3) and GLEIF `jurisdiction` cover the
   SEC/LEI-visible slice — SoS is only needed for the residual.

## Open questions for the eventual kickoff

- Which route (OpenCorporates application vs per-state scripts vs hybrid)?
- Name-collision policy: state registries are exact-name searchable and dense
  with near-duplicates ("… LLC" vs "… Holdings LLC") — the parent/subsidiary
  trap applies in full force; gate design must hold out ambiguity.
- Jurisdiction priors: search the org's GLEIF/EDGAR-known state first, or
  DE-first for fund vehicles?
- Cost/ToS: per-call pricing or rate caps; redistribution terms.

## Hard rules (inherited, will apply)

- Resolver gate never invents a match; `no_match`/`ambiguous` are valid.
- Fill-empty only; addendum provenance notes; batch Document per run.
- Kickoff doc (hydration-kickoff skill) before any live fetch.

---

## Join keys

Our key /
their key / match class, deterministic IDs first. Everything below deterministic
routes through **lt-entity-resolution** — nothing auto-merges on name.

| Peer / surface | Ours | Theirs | Match class |
|---|---|---|---|
| State registry identity (planned; no driver exists) | `registrationNumber` (state file number), plus `incorporationDate` / `jurisdiction` / `legalForm` fills | state file number | deterministic (planned) |
| SEC-EDGAR | `jurisdiction` | submissions `stateOfIncorporation` (T1-B leg A3) | corroboration, not identity |
| OpenCorporates | the aggregator route supersedes per-state scraping for the SEC/LEI-visible slice | company number | see docs/sources/OpenCorporates_README.md |
| Resolve gate (inherited rule) | `name` + jurisdiction | state search | fuzzy; `no_match`/`ambiguous` valid; parent/subsidiary trap holds out ambiguity |
