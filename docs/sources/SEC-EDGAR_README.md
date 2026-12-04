# wt_edgar — SEC EDGAR CIK resolver (Latent Trace T1-A)

> **Layout note:** code lives in `wt/sources/<src>/`; canonical CSVs in `data/` (resolved via `wt.paths`, cwd-independent); run-time extracts/diffs/checkpoints write to `work/` — delete-after-dry-run rules now apply to `work/<file>`. Drivers run `python -m wt.sources.<src>.<driver>` from repo root. Unrewritten path mentions below predate the restructure.

Resolves org names → SEC CIK behind an adjudication gate that encodes the
parent/subsidiary trap and the evidence standard. Built and validated on a small
cohort of fund LPs; intended to scale.

## Files
- `resolver.py`     pure match gate (no network). Unit-tested. **Do not modify logic.**
- `apply.py`        append-only canonical merge + Document minting. Unit-tested. **Do not modify logic.**
- `edgar_client.py` SEC API I/O (UA + rate-limit + retry). Safe to adjust I/O here.
- `test_*.py`       15 tests (gate invariants + append-only mutation rules).

## Setup
```bash
pip install pandas requests pytest
export LT_SEC_UA="Your Name (you@example.org)"   # SEC 403s without a real UA (must contain '@')
# canonical CSVs resolve via wt.paths (data/); no local copies needed.
```

> **Cohort flags:** `run_t1b_a1` takes `--ids` (a comma list or `@file`, optionally a CSV with an `edgar_query` column) to run a worklist cohort instead of the registrationNumber rule (which cannot see a CIK held in `cikCode`), `--out` for the diff path with its runlog beside it (the default `work/t1b_a1_*` paths untouched), and `--form-tolerant` for a query-layer second pass on the zeros: an index title that differs from the query by nothing but a legal-form token goes to the same exact resolver, several such titles are an `ambiguous` HOLD, the title tried is recorded per row; `holding`/`partners`/`trust` are never stripped.

## Run sequence
```bash
python -m pytest -q              # STEP 1 — green. Stop if not.

# STEP 2 — live validation GATE. Use a Form-D *fund* with a known CIK, NOT the adviser.
python -c "from wt.sources.edgar.edgar_client import EdgarClient; r,_=EdgarClient().resolve('<a Form-D fund whose CIK you already hold>'); print(r)"
#   -> expect: matched, and that CIK

# STEP 3 — a run over your own cohort: EdgarClient.resolve per name, then a diff for apply.py.
```

## The validation-gate gotcha
The gate (`resolver._filed_fund_form`) **requires a Form D filing**, and the client
FTS is filtered to `forms=D,D/A`. Therefore the validation target MUST be a Form-D
*fund*, not an adviser:
- ❌ An **adviser** files 13F/13D/SC 13G, never Form D. It can never pass the gate and isn't even
  returned by the D-only search.
- ✅ A Form-D fund round-trips cleanly.

Before trusting any future gate target, confirm it actually filed Form D
(`data.sec.gov/submissions/CIK##########.json` → `filings.recent.form` contains a
`D`). A name match alone is not enough.

## Guardrails (carried from the task + the mutation skill)
- **CIK → `registrationNumber`** in `CIK:#######` form, never `external_ids`; LEI → `leiCode`.
- **`no_match` on a fund LP is the expected default, not a failure.** Most fund LPs
  have no own CIK — they're private-fund lines on the adviser's Form ADV. Resolve those via the ADV Section 7.B.1 schedule, not by loosening
  the gate. The gate never invents a CIK; `no_match`/`ambiguous` are valid outcomes.
- **Stage, don't overwrite.** Per `lt-graph-mutation`, write mutated CSVs to
  an `outputs/` dir with bare filenames for a deliberate copy-over.
- **Provenance every mutation:** append `[ENRICHED …]` / `[TAG …]` notes (never
  overwrite prior notes) AND write a `CHANGELOG_v1_to_v2.md` entry.
- Run the verification checks fresh against your own pre-write snapshot and paste output.

## Standing conditions to expect
- **Concurrency:** these canonical CSVs are a shared surface hydrated by other
  sessions/ingestions (e.g. a GLEIF LEI batch, FARA T2-B). A fresh `state.py` reflects
  ALL of them, so it can't attribute rows to your session — anchor per-session
  attribution to your diff CSVs and `.bak` snapshots. Check file mtime before/after;
  consider snapshotting before any write. Make `.bak` copies.
- **efts flakiness:** `https://efts.sec.gov/LATEST/search-index` intermittently returns
  HTTP 5xx on valid phrase queries. `edgar_client.py` now retries 429/500/502/503/504
  and guards `fulltext_ciks` in `resolve()` so one bad query yields `no_match` instead
  of crashing the batch. Keep that behavior.
- **CIK format inconsistency (open debt):** `apply.py` writes zero-padded
  (`CIK:0000000123`); legacy values are unpadded (`CIK:123`). Tests pin the padded
  form, so don't change `apply.py`; instead surface/normalize format as a separate
  conformance pass if needed.

## Apply (gated)
Review the diff, then apply it through `apply.py`: fills
matched CIKs into `registrationNumber`, records `ENRICH_ATTEMPT` notes on non-matches,
and appends EDGAR-submission Document rows. Then re-run the verification checks fresh.

## Join keys

Our key /
their key / match class, deterministic IDs first. Everything below deterministic
routes through **lt-entity-resolution** — nothing auto-merges on name.

| Peer / surface | Ours | Theirs | Match class |
|---|---|---|---|
| EDGAR record identity | `CIK:#######` token unioned into `registrationNumber` (apply `_add_cik`, zero-padded) + the first-class `cikCode` column (the authoritative OWN-CIK) | CIK | deterministic ID |
| SEC-ADV | adviser CRD and 805- PFIDs; fund LPs with no own CIK resolve via ADV §7.B.1, never by name | CRD / SEC# / PFID | deterministic per filing identifier |
| GLEIF | `leiCode` and the CIK co-resident on one canon node | — | node-mediated (no LEI↔CIK crosswalk loaded) |
| Filing documents | EDGAR-submission Document rows | accession numbers | deterministic per filing |
| Name resolve (the gate itself) | `name` | EDGAR company/fulltext search (`fulltext_ciks`) | gated: a match requires a Form-D filing proof (`resolver._filed_fund_form`); `no_match`/`ambiguous` are valid outcomes, the gate never invents a CIK |

## Enforcement releases (catalogue LEGAL-06)

A sibling of the CIK resolver, not a change to it: `wt/sources/edgar/enforcement.py` (client and
parsers) and `run_enforcement.py` (driver) ride the shared stdlib transport
(`wt/sources/_base/rawcache.py`), so `edgar_client.py` and its golden stay untouched. Tests:
`tests/test_sec_enforcement.py` over synthetic fixtures (`tests/fixtures/sec_enforcement/`).

- **What.** Litigation releases (LR-nnnnn) and administrative proceedings (release and file
  number) at the SEC, Tier A. Month listings at
  `/enforcement-litigation/litigation-releases?year=YYYY&month=M` and
  `/enforcement-litigation/administrative-proceedings?year=YYYY&month=M`, 100 rows a page with a
  `rel="next"` pager link (`&page=N`, 0-based); an empty month renders `class="views-empty"`.
  The two RSS feeds (`.../litigation-releases/rss`, `.../administrative-proceedings/rss`) carry
  the newest items. The legacy `/rss/litigation/litreleases.xml` answers 404;
  `/rss/litigation/admin.xml` still serves.
- **Access.** `LT_SEC_UA` required (SEC answers 403 to a bare User-Agent), paced five a
  second. robots.txt allows these paths. A feed carrying a DTD or entity declaration is refused
  before parsing (no new XML dependency).
- **Driver.** `py -3.13 -m wt.sources.edgar.run_enforcement --probe`;
  `--months YYYY-MM:YYYY-MM [--kinds lr,ap]`; `--feed`; `--screen names.csv` with either (a
  respondent-token containment screen, legal forms dropped; a hit is a lead to read at the
  release); `--fetch-only`, `--from-raw`, `--resolve-demo`. Output `releases.csv`: kind,
  release_no, file_no, date, respondents, url, source.
- **Caveats.** Respondent names are the SEC's caption, not identities; a screen hit never
  resolves a canon node. A month with no releases is empty for that month, not a finding (October
  2025 had no litigation releases in the 2026-09-30 pull).
