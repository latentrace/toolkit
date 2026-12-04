# CT SEEC (eCRIS) Contributor Discovery — Runbook

Created 2026-06-15.
New source. Read-only retrieval + scaffold; **writes nothing to `data/`** — minting
is Batch 2+, gated. Code lives in `wt/sources/ct_seec/`; run-time evidence writes to
`work/ct_seec/`. Drivers run `py -3.13 -m wt.sources.ct_seec.<driver>`
from repo root.

Maps a contributor's **Connecticut state + municipal** campaign-finance receipts
(party / PAC / independent-expenditure / candidate committees) and classifies each
against a person match key.

---

## Access route — the primary route does not exist; eCRIS is the route

- **Primary (kickoff §2): data.ct.gov Socrata SEEC receipts dataset — ABSENT.**
  Exhaustive catalog probing
  (`https://api.us.socrata.com/api/catalog/v1?domains=data.ct.gov&q=…` for
  `SEEC, campaign finance, contributions, receipts, elections enforcement,
  committee, donor, PAC, candidate`) returns **no** CT SEEC campaign-finance
  dataset. Other states publish theirs on Socrata (two states and two cities among them); CT
  does not. **The queries of 2026-06-15 turned up no dataset id to record.**
- **Fallback used here (kickoff §2): eCRIS Receipt Search → "Export" CSV.**
  `https://seec.ct.gov/eCrisReporting/SearchingContribution.aspx` — a stateful
  ASP.NET WebForms page. Retrieval is a three-step postback over one
  `requests.Session` (the `ASP.NET_SessionId` cookie + `__VIEWSTATE` must carry):

  1. **GET** the page → harvest `__VIEWSTATE` / `__VIEWSTATEGENERATOR`.
  2. **POST** the search → `…$btnSearch=Search` + criteria
     (`txtContributorName`, `txtTransactionStartDate/EndDate`,
     `rblCommitteeType=All`, all `chkContributionType$*` on).
  3. **POST** the export → `ctl00$ucSearchMenu1$btnPrint=Export`,
     `…$rblPageRange=A`, off the **post-search** `__VIEWSTATE` → a real CSV.

- **No credential required** (public search). An optional
  `CT_OPEN_DATA_APP_TOKEN` only raises *Socrata* rate limits and is **unused**
  here (eCRIS, not Socrata) — never hardcode or log it.

---

## Files

| File | Role |
|---|---|
| `ct_seec_client.py` | `ECrisClient` — the GET→Search→Export postback transport. Returns the export CSV text; **raises** if the export is not a CSV (search step failed → the driver STOPs, never reads it as a zero). Does NOT subclass `_base.BaseClient` (that returns `r.json()`; eCRIS returns HTML/CSV). |
| `ct_seec_parse.py` | Pure: `name_parts` (eCRIS FIRST [MIDDLE] LAST order), `parse_amount`, `cycle_of` (Transaction-Date → even-year cycle), `filer_type_of` (Office Sought → state/municipal/non_candidate), `build_colmap` (exact-match the observed header → canonical fields), `parse_export_csv`, `normalize_record`. |
| `run_ct_seec_discovery.py` | Driver: `--validate` / `--dry-run` / live. `classify_receipt`, schema/zero/bleed gates, sha256, dedup-by-`Receipt ID`, stages the evidence CSV + raw cache + `FINDINGS.md` + runlog. |
| `tests/test_ct_seec_discovery.py` (+ `tests/fixtures/ct_seec_export_sample.csv`) | 39 offline tests (no egress). `py -3.13 -m pytest -q tests/test_ct_seec_discovery.py` → **39 passed**. |

---

## Run order

```
py -3.13 -m pytest -q -m "not live_graph"                       # full suite green
py -3.13 -m wt.sources.ct_seec.run_ct_seec_discovery --validate # route + probe description; no egress
py -3.13 -m wt.sources.ct_seec.run_ct_seec_discovery --dry-run  # offline wiring -> throwaway dir
py -3.13 -m wt.sources.ct_seec.run_ct_seec_discovery            # live: probe THEN fetch+classify+stage
```

The live run runs the **known-answer probe first** (a high-frequency CT surname
must return non-empty receipts) and **aborts on an empty probe** — only then can a
target-zero be read at all (verify-any-zero).

Outputs (audit/evidence, NOT canonical), under `work/ct_seec/`:
`ct_seec_contributions_evidence.csv`, `ct_seec_raw_receipts.csv(.sha256)`,
`FINDINGS.md`, `ct_seec_runlog.txt`.

---

## Schema map — DISCOVERED from the live export header (26 columns), not guessed

`Committee, Contributor Name, City, State, District, Office Sought, Employer,
Receipt Type, Committee Type, Transaction Date, File To State, Amount, Receipt
Status, Occupation, Election Year, Contractor Executive Branch, Contractor
Legislative Branch, Contractor, Lobbyist, Receipt ID, (blank), Data Source,
Refiled Electronically, Committee Party Affiliation, Method of Payment,
Contribution ID`

| canonical field | eCRIS column | note |
|---|---|---|
| `receipt_id` | **Receipt ID** | unique per receipt → **idempotency key** for Batch 2 |
| `contributor_name` | Contributor Name | **FIRST [MIDDLE] LAST** order (not FEC's "LAST, FIRST") |
| `city` / `state` | City / **State** | `State` is the contributor's residence state |
| `employer` / `occupation` | Employer / Occupation | |
| `amount` | Amount | `2,900.00` style |
| `receipt_date` | Transaction Date | `MM/DD/YYYY` |
| `committee_name` | **Committee** | (exact-match so it never binds `Committee Type` / `Committee Party Affiliation`) |
| `committee_type` | Committee Type | Candidate / PAC / Party / Independent-Expenditure |
| `office_sought` | Office Sought | source of the filer-type split |
| `election_year` | Election Year | **blank on ~half of rows** (PAC/party) → cycle is derived from Transaction Date instead |
| `committee_id` | — | **absent in the export** (Committee name only) |
| `report_url` | — | **absent in the export** (no per-receipt report link) |
| `filer_type` | *derived* | from Office Sought (below) |
| `cycle` | *derived* | even-year cycle from Transaction Date |

`build_colmap` maps by **exact** (case-insensitive) header match, so `State` never
binds to **File To State** (which is itself a *date* — the date filed to the
state, not a state/local flag) and `Committee` never binds to `Committee Type`.

---

## Filer-type split (State vs County/Local) — one query covers both

eCRIS does **not** require separate State and municipal queries: a single Receipt
Search with **`rblCommitteeType=All`** returns both (a test pull included
Mayor / Judge of Probate alongside Governor / State
Senator / State Representative). `filer_type_of` derives the split from
**Office Sought**:

- **state** — office contains a state keyword (Governor, State Senator/Rep,
  Treasurer, Comptroller, Attorney General, …).
- **municipal** — any other named office (Mayor, Judge of Probate, Selectman,
  Board of Ed, …).
- **non_candidate** — blank office (PAC / party / independent-expenditure committee).

---

## Quirks / gotchas (read before re-running)

1. **Two-step postback is mandatory.** A one-shot `GET → Export` returns the HTML
   page, not a CSV — the Export button needs a prior Search to populate the grid.
2. **Export is always a CSV after a real search; a zero-result search returns a
   HEADER-ONLY CSV** (0 data rows). That is the genuine-zero signal — no
   "no records" string to parse. A *non-CSV* export response means the search
   failed → `ECrisClient` raises → the driver STOPs (a broken query is never read
   as a zero).
3. **No `committee_id`, no `report_url`** in the export. Batch-2 minting must
   resolve committees by name (Committee + Committee Type + Party Affiliation),
   and cite the eCRIS Receipt Search route generally, not a per-receipt URL.
4. **Dirty data.** Misspellings, mixed case and stray suffixes appear
   in Contributor Name — `name_parts` upper-cases and strips suffixes; the match
   key tolerates them.
5. **CEP context — don't over-read absence.** Connecticut's Citizens' Election
   Program publicly finances participating candidates and caps private money to
   them, so a thin candidate-level result for a megadonor is an *expected pattern*,
   not a coverage gap.

---

## Join keys

Our key /
their key / match class, deterministic IDs first. Everything below deterministic
routes through **lt-entity-resolution** — nothing auto-merges on name.

| Peer / surface | Ours | Theirs | Match class |
|---|---|---|---|
| Receipt idempotency (Batch-2, gated) | planned `ct_seec_receipt` Document per receipt (outlet CT SEEC, tier ground_truth) | `Receipt ID` (also `Contribution ID`) | deterministic per receipt |
| Committee identity | planned committee `Organization` nodes | (Committee + Committee Type + Party Affiliation) composite — the eCRIS export carries NO `committee_id` | name-composite; ER |
| Contributor → canon person | a pinned match key (surname, first name, middle initial) AND (city, state or employer) | receipt fields | fuzzy gated (`classify_receipt` → match/review/no_match); human-adjudicated; an all-`no_match` outcome is a zero for these queries |
