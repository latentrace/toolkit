# GLEIF LEI batch + downstream dedup/schema — operator guide

> **Layout note:** code lives in `wt/sources/<src>/`; canonical CSVs in `data/` (resolved via `wt.paths`, cwd-independent); run-time extracts/diffs/checkpoints write to `work/` — delete-after-dry-run rules now apply to `work/<file>`. Drivers run `python -m wt.sources.<src>.<driver>` from repo root. Unrewritten path mentions below predate the restructure.

Updated after the 2026-06-05 session. This supersedes the original `README.md` for
anyone re-running or extending the GLEIF work. **Do not trust any count written here**
— re-derive current state with `python state.py`. This file is procedure + gotchas,
not a baseline.

---

## What this does
Hydrates `leiCode / jurisdiction / legalForm / address` for active orgs from GLEIF's
JSON:API, then (separately, gated) applies fill-empty into canonical and feeds the
structured `jurisdiction/legalForm` into the dedup parent/subsidiary disambiguator.

## Files
- `gleif_resolver.py` — pure match + status gate (no network). **Do not edit logic.** Unit-tested.
- `gleif_client.py`   — GLEIF JSON:API I/O (60/min limiter, 429 backoff).
- `run_batch.py`      — resumable driver → `gleif_batch_diff.csv`.
- `apply_gleif.py`    — append-only multi-field merge + one batch Document node. **Do not edit logic.** Tested.
- `apply_run.py`      — driver that reads the diff and applies via `apply_gleif` (this is the apply entrypoint; `apply_gleif.py` has functions only, no `__main__`).
- `test_*.py`         — GLEIF tests live in `test_gleif_resolver.py` (7) + `test_apply_gleif.py` (6).
- `test_fixture_nodes.csv`, `test_fixture_documents.csv` — frozen fixtures the apply tests read (see Gotcha #4).

## Run order
```bash
pip install pandas requests pytest
python -m pytest -q tests/test_gleif_resolver.py tests/test_apply_gleif.py   # the 13 GLEIF tests
python -m wt.sources.gleif.run_batch --dry-run --limit 20      # offline wiring proof
python -c "from gleif_client import GleifClient; print(GleifClient().resolve('<a legal name whose LEI you already hold>'))"
#   GATE: expect status=matched and that LEI. If wrong, the JSON:API field paths need fixing, not the gate.
python -m wt.sources.gleif.run_batch --limit 50                # pilot; eyeball gleif_batch_diff.csv
python -m wt.sources.gleif.run_batch                            # full run, resumable
```

> **`python -m pytest -q` (no args) collects the whole repo suite from `tests/`, not 13** — this folder also holds the
> unrelated EDGAR tests (`test_resolver.py`, `test_apply.py`). The GLEIF gate is the 13;
> the 28-count is expected, not a failure.

---

## GOTCHAS (these bit us — read before running)

1. **Windows cp1252 crash (fixed, keep it).** `run_batch.py` reads/writes the diff with
   `encoding="utf-8"`. A GLEIF address with non-Latin chars crashes the default Windows
   cp1252 codec mid-run. Don't remove the explicit UTF-8.

2. **Dry-run pollutes the live checkpoint.** `run_batch.py --dry-run` writes fake
   `no_match` rows into the *same* `gleif_batch_diff.csv` the live run resumes from. The
   live run then **silently skips** those orgs. **Delete `gleif_batch_diff.csv` after any
   dry-run, before the live run.** (Better long-term: point dry-run at a separate file.)
   `run_batch` takes `--ids` (a comma list or `@file` of canon ids, optionally a CSV with a `gleif_query` column) and `--out` (the diff path, which is also the scope of the resumable done-set), so a cohort run or a dry-run points at its own file and never touches the live checkpoint; without the flags nothing changes. A canon name with an abbreviated form token ("… Corp") misses the registry's "… Corporation" at the frozen resolver's legal-form rule; a runner can retry once at the query layer with the token expanded and records both forms, the resolver untouched.

3. **The run is resumable; the diff is the checkpoint.** Safe to Ctrl-C / 429 / crash —
   re-run skips orgs already in the diff. **Do not delete it mid-run.** A reaped
   background process just re-runs and resumes. A transient
   network error logs `status=error` and stays in the diff — to retry, drop the error
   rows and re-run (they become the only TODO).

4. **Apply tests read FROZEN fixtures, not live canonical.** `test_apply_gleif.py` now
   reads `test_fixture_nodes.csv` / `test_fixture_documents.csv`. Earlier it read live
   `nodes_v2.csv`; once the batch was applied, a test that
   assumed an empty field broke even though the apply was correct. If you add apply tests,
   pin preconditions in the frozen fixtures — never the mutating canonical files.

5. **Outcomes are not bugs.** `no_match` / `ambiguous` / `review` are valid. `review` =
   a real LEI exists but is RETIRED/MERGED/INACTIVE → a dedup/successor signal; leave it
   flagged, don't fill. Never loosen matching to raise the hit rate. The gate can still
   produce a *semantic* false positive on an exact-name collision — eyeball matched rows; these are for human
   adjudication, hold them out of apply.

---

- **Level 2 traverses LEI holders only.** Before a who-owns-whom run, count the nodes that hold an LEI: associations, free-zone companies, small US LLCs, Turkish limited companies and Russian AOs mostly hold none. A parent endpoint's 404 has a reporting-exception record (`NO_KNOWN_PERSON`, `NATURAL_PERSONS`, `NON_CONSOLIDATING`, `NO_LEI`), which is a finding, and `registration.status` LAPSED can sit beside `entity.status` ACTIVE.

## Applying (gated, append-only)
`apply_run.py` is the entrypoint. Rules enforced by `apply_gleif.py`:
- **Fill-empty only**; never overwrite a curated field. An `leiCode` that conflicts with
  an existing one is flagged `ENRICH_CONFLICT`, not overwritten.
- Mints **one** batch Document (doc_type `gleif_lei`, tier ground_truth) referenced by every enriched row's provenance note.
- **Defaults used so far:** apply notes to *signal rows
  only* (matched + review + ambiguous), leaving `no_match` rows byte-identical; and **hold
  out** suspected name-collision matches (write no fields, record a review-style note with
  the held LEI for adjudication).
- Always back up canonical before applying (`*.pre_gleif_apply.bak`) and run the
  structural checks fresh afterward.

---

## Join keys

Our key /
their key / match class, deterministic IDs first. Everything below deterministic routes
through **lt-entity-resolution** — nothing auto-merges on name.

| Peer / surface | Ours | Theirs | Match class |
|---|---|---|---|
| GLEIF record identity | `leiCode` | LEI | deterministic ID |
| GLEIF Level-2 RR (who-owns-whom) | `leiCode` on both endpoint nodes | parent/child LEI pair | deterministic ID (edge minting still gated) |
| Company registries (OpenCorporates / state SoS / Companies House) | `registrationNumber` + `jurisdiction` | Registration Authority entity ID (RA code + number) | deterministic ID when the RA matches the registry; otherwise ER |
| SEC EDGAR | `leiCode` and the CIK (first-class `cikCode`, plus the `CIK:` token EDGAR's apply unions into `registrationNumber`) co-resident on one canon node | — | node-mediated: no public LEI↔CIK crosswalk is loaded; the node that carries both is the bridge |
| IRS-TEOS | `leiCode` and the EIN (TEOS maps to `taxNumber`, not yet hydrated) co-resident on one canon node | — | node-mediated, same pattern as CIK |
| ISIN instruments | `isin` / `isinCode` | GLEIF LEI↔ISIN mapping file | deterministic ID (mapping not yet hydrated; candidate) |
| Name resolve (the `run_batch` gate itself) | `name` | GLEIF fulltext search | fuzzy, status-gated → matched rows are eyeballed and collisions HELD for human adjudication (Gotcha #5) |
