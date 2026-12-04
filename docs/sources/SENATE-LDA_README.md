# Source: Senate Lobbying Disclosure Act filings (lda.senate.gov / lda.gov)

**STATE: TESTED CLIENT, PROBE HIT 2026-09-30.** Driver `wt/sources/lda/`,
tests `tests/test_lda.py` over synthetic fixtures. Each endpoint detail was verified live at the custodian that day. No hydration kickoff, no
canonical write. Items still
marked ⚠ are unverified.

## What it is

The Senate Office of Public Records publishes every filing made under the Lobbying
Disclosure Act of 1995 as amended: registrations (LD-1), quarterly activity reports (LD-2)
and semiannual contribution reports (LD-203), from registrants (lobbying firms and
in-house lobbying organizations) on behalf of clients. Three fields make it valuable:
each named lobbyist's `covered_position` (the federal positions previously held, the
revolving-door field, structured); each activity's `government_entities` (which agencies
and offices were lobbied, including the White
House Office, the literal "business before the administration" record); and each filing's
`foreign_entities` (any foreign entity holding 20 percent or more of the client or
contributing to the lobbying, the foreign-ownership disclosure the LD-2 form requires).

## Access

- Public web search: `https://lda.senate.gov/filings/public/filing/search/` (filings),
  `.../contribution/search/` (LD-203).
- REST interface: `https://lda.gov/api/v1/` (the driver's base; `lda.senate.gov/api/v1/`
  serves the same API and its robots file is identical, 2026-09-30). Endpoints: `filings/`,
  `contributions/`, `registrants/<id>/`, `clients/<id>/`, `lobbyists/<id>/` and the
  `constants/` lists. An `Accept: application/json` header returns JSON. Paging follows the
  response's `next` link; `page_size` caps at 25. An empty set with `page=1` is HTTP 200 with
  `count: 0` (2026-09-30); the 404 the 2026-09-10 run met on a list is a page past the end, which
  the driver never requests.
- **Filters, each verified to narrow the 2025 count of 109,025 filings on 2026-09-30:**
  `client_name` (contains), `registrant_name`, `lobbyist_name`, `filing_year`, `filing_period`,
  `filing_type`, `client_state`, `client_country` (CN: 89), `lobbyist_covered_position`
  (Secretary: 9,446), `filing_dt_posted_after`, `filing_dt_posted_before`, `registrant_id`,
  `client_id`, `filing_uuid`, `filing_specific_lobbying_issues`. On
  `contributions/` (2025: 40,492): `contribution_payee`, `contribution_honoree`,
  `contribution_contributor`, `contribution_type` (a bad value draws 400), `registrant_id`,
  `registrant_name`, `lobbyist_id`, `lobbyist_name`, `filing_period`, `filing_type`.
  **An unknown filter is ignored and returns the unfiltered set** (a made-up name, and
  `filing_government_entities`, each returned all 109,025), so the client refuses any filter not
  on this list before a request.
- Auth: keyless works at 15 requests a minute (robots.txt: `Crawl-delay: 4`); `LDA_API_KEY`
  (in `.env`) rides the `Authorization: Token <key>`
  header and the robots file states 120 a minute for a registered key. The client paces 0.6
  seconds keyed and 4 seconds keyless.
- Driver: `py -3.13 -m wt.sources.lda.run_lda --probe`;
  `--filings --f key=value [--f ...]` stages `filings.csv` (one row a filing),
  `activities.csv` (one row per lobbyist on each activity, with `covered_position`) and
  `foreign_and_affiliated.csv`; `--contributions --f key=value` stages
  `contribution_items.csv` (one row per LD-203 item, and one row for a report with none);
  `--fetch-only`, `--from-raw`, `--resolve-demo`. The shared stdlib transport
  (`wt/sources/_base/rawcache.py`), not `requests`.
- **The count is a row count.** A filter on activity text returns a filing once per matching
  activity (one sample: 65 rows, 33 distinct filings), so the driver reports rows seen
  against `count` (TRUNCATED only when rows seen fall short) and distinct filings separately.

## Schema (what we take)

Nothing yet. Recorded shape of a `filings/` row, from the 2026-09-10 probe, for the
kickoff to map: `filing_uuid`, `filing_type` / `filing_type_display` (RR, Q1 to Q4,
amendments, terminations), `filing_year`, `filing_period`, `dt_posted`, `income`,
`expenses`, `termination_date`, `registrant{id, house_registrant_id, name, address,
contact_name, ppb_country}`, `client{id, name, general_description, state, country,
ppb_country, effective_date}`, `lobbying_activities[]{general_issue_code, description,
lobbyists[]{lobbyist{id, first_name, last_name}, covered_position, new},
government_entities[]{id, name}, foreign_entity_issues}`, `foreign_entities[]`,
`affiliated_organizations[]`, `conviction_disclosures[]`. The eventual canon landing:
registrant and client organizations as `Organization` with `senate_lda:` identifier
tokens in `external_ids`; a lobbying engagement as an edge in the existing vocabulary
with the filing as its `Document`; a `covered_position` as a `Position`-shaped fact on
the lobbyist `Person`; a `foreign_entities` row as an ownership lead routed through
entity resolution, never an auto-edge.

## Coverage

Federal only; filings from 1999 to the current quarter, posted continuously (a quarter's
LD-2 reports are due 20 days after the quarter ends; LD-203 reports on July 30 and
January 30). Volume: millions of filings platform-wide (the Accountability Project's
frozen copies, 1999 to 2021, count 3.69 million lobbyist-work rows and 1.60 million
client rows, `docs/sources/ACCOUNTABILITY-PROJECT_README.md`).

## Join keys

Deterministic identifiers on the Senate's side, and where each lands on ours:

| Their key | Where it lives | Our side | Match class |
|---|---|---|---|
| Senate registrant id (`registrant.id`) | every filing row | `external_ids` token `senate_lda:registrant:<id>` | deterministic once stamped; the FIRST stamp on a node is an entity-resolution call, never a name auto-match |
| Senate client id (`client.id`) | every filing row; one id per registrant-client pair, so one organization carries several | `external_ids` token `senate_lda:client:<id>` | deterministic once stamped; first stamp ER-routed |
| `house_registrant_id` | registrant object | not carried | crosswalk to the House Clerk's disclosure system ⚠ |
| `filing_uuid` | every filing | `documents_v2` row per cited filing (URL `https://lda.senate.gov/filings/public/filing/<uuid>/print/`) | deterministic |
| `lobbyist.id` | each activity's lobbyist list | a `Person` with `senate_lda:lobbyist:<id>` once minted | deterministic once stamped; the person must earn Person |
| FEC committee id | LD-203 `contribution_items` name the payee committee by name ⚠ (an FEC id field was not confirmed) | `fec:committee:<id>` on the committee node | deterministic only if the id is on the filing; else name-grade, ER-routed |
| FARA registration number | none on the LDA side | `docs/sources/FARA_README.md` registrant fills | name-grade: many firms dual-file; identity through entity resolution |
| `government_entities.id` | each activity | the agency nodes canon already holds (EOP, White House Office, DHS, ...) | a controlled list on their side; map once by hand at the kickoff, never by string |

Everything below a deterministic id (client name to canon organization, registrant name
to a canon law firm, a lobbyist name to a canon person) routes through
lt-entity-resolution. A `client_name` contains-match returns subsidiaries,
affiliates and namesakes together; each returned client is a candidate, never the donor.

## Quality caveats

- `client_name` is a contains filter: "Apple" returns every client whose name contains the
  token. Query the fullest stable form and read the returned `client.name` before counting.
- One organization files under several `client.id`s (one per registrant relationship) and
  under variant names; counts
  by name overstate entities and understate relationships.
- `income` (reported by lobbying firms) and `expenses` (reported by in-house registrants)
  are the filer's rounded figures under two different rules; never sum them together.
- Pagination: `page_size` is honored; a `count` above the page size means the result is a
  page, not the set. Record `count` beside the rows read.
- The keyless rate limit is unpublished here ⚠; a batch of concurrent fetches can 429, and
  a failed fetch is an error row, never a zero.
- The interface's own links now point at `lda.gov`; a stored URL on either host should be
  treated as the same record.

- **Line 14 reaches foreign individuals.** The LDA's foreign entity is a FARA foreign principal (2 U.S.C. 1602(6), 22 U.S.C. 611(b)), and 611(b)(2) takes in any person outside the United States, so a No on LD-1 line 14 answers the threshold (no foreign holder of 20 percent, none financing in major part), not a scope limited to companies (both texts read at GovInfo, 2026-10-15).

## Legal / licensing

U.S. government work product, published by the Senate Office of Public Records
under the Act's public-availability mandate (2 U.S.C. 1605); no licence terms restrict
reuse, and no attribution beyond the filing citation is required. Bulk downloads are also
offered on the site; their terms were not read here ⚠.

## Hunts (lead-emit-only)

`python3 -m wt.sources.lda.lda_hunts --filings <job>/filings.csv --activities <job>/activities.csv
--foreign <job>/foreign_and_affiliated.csv --out work/lda_hunts/<job> [--hunt NAME] [--expect HUNT=UUID]`
runs six deterministic hunts over a staged pull and writes one CSV per hunt, a `RUN_DIGEST.md` and a
sha256 manifest. Every row is a lead carrying `filing_uuid`, `filing_document_url` and `query_json`,
so the row is its own citation; the pattern library (`docs/Investigation_Records_Map.md`) holds each
shape's kill check, which is run before a lead is written down. Nothing here reads canon.

| Hunt | What it returns | Tables |
|---|---|---|
| `peer_anomalies` | a filing whose income sits far from the filer's own baseline (log space, median and MAD, both sides), a doubling or more; quarterly and year-to-date never pooled | filings |
| `one_shot_whales` | a client seen once whose income lands in the top percentile of client totals | filings |
| `boilerplate` | an activity description repeated word for word across filings, split into mill (one registrant, three or more clients), herd (three or more registrants) and repeat | activities |
| `slips` | a high-volume filer's departures from its own template: a rarely filled field filled in, a description far longer than its median, an amendment set beside the filing it amends | filings, activities |
| `revolving_door` | an activity whose covered position names a body the same filing lobbied (`body_named`), or a chamber-level match (`chamber`) | activities |
| `foreign_principals` | each foreign owner or contributor a filing discloses, with the FARA check left `pending` for `run_fara` | filings, foreign |

A hunt whose table was not given is reported NOT RUN, never as empty. `--expect` plants a known
answer; a miss voids the run (exit 2, PROBE-MISS in the digest). Peer baselines cover the pulled population only; a whole-quarter baseline needs the
bulk file, which is the catalogue's call. Tests: `tests/test_lda_hunts.py` over the fictional fixture
`tests/fixtures/lda_hunts/`.
