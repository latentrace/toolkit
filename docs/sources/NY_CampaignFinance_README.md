# NY Campaign Finance — Access Routes + Schema Maps (NYSBOE + NYC CFB)

> **Provenance.** Authored 2026-06-15 from a read-only discovery spike. Routes, schemas and ids below
> were **confirmed live** against the endpoints on that date. This is the access map. The checker stays in
> the maintainers' private tree, and there is no client under `wt/sources/`.

Both NY routes resolve cleanly on **Socrata** (no bulk download or scrape needed). Socrata reads need **no secret**; an
optional `X-App-Token` only raises the rate limit. All endpoints below are read-only
JSON over HTTPS.

---

## 1. Route A — NYSBOE (NY State Board of Elections), state + county/local

- **Host:** `data.ny.gov` (Socrata). The NYSBOE public reporting system
  (`publicreporting.elections.ny.gov`) bulk export is mirrored to Socrata, so the
  queryable API is the cheap route; the bulk ZIP is **not** required.
- **Transactions dataset (the receipts table):** **`e9ss-239a`** — *"Campaign Finance
  Disclosure Reports Data: Beginning 1999"*. **18,085,219 rows**; all schedules
  (contributions received + expenditures + transfers + loans + liabilities), all filer
  scopes in one table. `rowsUpdatedAt` ≈ 2026-06.
- **Filer registry (committee lookup / scope):** **`7x2g-h32p`** — *"Campaign Finance
  Filer Data: Beginning 1974"*, **64,287 rows**. Join `filer_id` → registry to label a
  receipt's **filer scope** and committee metadata.
- **Endpoints:**
  - Query: `https://data.ny.gov/resource/e9ss-239a.json?$where=...&$limit=...&$offset=...`
  - Schema: `https://data.ny.gov/api/views/e9ss-239a.json` (`columns[].fieldName/dataTypeName`)
  - SoQL: `$select`, `$where`, `$group`, `$order`, `count(*)`, `upper()`, `like '%...%'`.

### 1a. Schema map — `e9ss-239a` (45 cols; the columns Latent Trace needs)

| need | field | type | note |
|---|---|---|---|
| contributor (org/full) | `flng_ent_name` | text | populated for **non-individual** contributors (LLC/PAC/firm) |
| contributor first / middle / last | `flng_ent_first_name` / `flng_ent_middle_name` / `flng_ent_last_name` | text | **mixed-case** → match with `upper()`. Middle initial sometimes baked into the *first* field ("Jane Q"). |
| contributor type | `cntrbr_type_desc` | text | Individual / Corporation / Partnership / … |
| contribution type | `cntrbn_type_desc` | text | |
| contributor address | `flng_ent_add1` / `flng_ent_city` / `flng_ent_state` / `flng_ent_zip` / `flng_ent_country` | text | **no employer/occupation column** (see Quirks) |
| amount | `org_amt` | number | `owed_amt` for liabilities |
| date | `sched_date` | calendar_date | dirty tails exist (min 1900, max 2039) — use `election_year` for cycle |
| cycle | `election_year` | number | per-cycle binning key |
| recipient committee id | `filer_id` | number | join → registry `7x2g-h32p` |
| recipient committee name | `cand_comm_name` | text | |
| schedule | `filing_sched_abbrev` / `filing_sched_desc` | text | "A" = *Monetary Contributions Received From Ind. & Part.* (the receipt schedule); B in-kind; C transfers-in; etc. |
| county (if county/local filer) | `county_desc` | text | |
| office / district | `office_desc` / `district` | text | |
| txn id (idempotency key) | `trans_number` | text | per-receipt unique id |

### 1b. Filer scopes (the two filer scopes) — registry `7x2g-h32p.filer_type_desc`

Confirmed distinct values + counts (group-by on the registry): **County = 45,200**,
**State = 18,792**, Federal = 4, (blank) = 291. **Both State and County/Local scopes
are present in the single transactions table** `e9ss-239a`; the scope is a property of
the *filer*, recovered by the registry join — you do **not** query two separate
endpoints. `filer_type_desc` is empty on the transactions table itself.

---

## 2. Route B — NYC CFB (NYC Campaign Finance Board), city races

- **Host:** `data.cityofnewyork.us` (NYC Open Data / Socrata).
- **Main contributions dataset:** **`rjkp-yttg`** — *"Campaign Contributions"*,
  **1,668,351 rows** (Mayor, Comptroller, Public Advocate, Borough President, City
  Council, etc.; primary "follow-the-money" receipts table).
- **Off-year / special elections contributions:** **`kgzj-pjna`** — *"Off-Year and
  Special Elections Contribution"*, **108,590 rows** (same schema, different filing
  universe — query **both** for completeness).
- **Endpoints:** identical Socrata shape (`/resource/<id>.json?$where=...`,
  `/api/views/<id>.json`).

### 2a. Schema map — `rjkp-yttg` / `kgzj-pjna` (54 / 52 cols; needed subset)

| need | field | type | note |
|---|---|---|---|
| contributor name | `name` | text | single field, usually **"LAST, FIRST M"**; uppercase. Match with `upper(name) like '%SURNAME%'`. |
| contributor type | `c_code` | text | IND = individual; PART/CORP/OTHR/etc = organization (entity-giving signal) |
| contributor address | `strno` / `strname` / `apartment` / `boroughcd` / `city` / `state` / `zip` | text | |
| **employer** | `empname` | text | **present** (unlike NYSBOE) — enables an employer match arm |
| occupation | `occupation` | text | |
| amount | `amnt` | number | `matchamnt` = public-match amount; `prevamnt`; refunds via `refunddate` |
| date | `date` | calendar_date | dirty tails (max 5001 on main) — use `election` for cycle |
| cycle | `election` | text | e.g. "2021", "2025", "1997A" |
| recipient id / name | `recipid` / `recipname` (+ `candfirst`,`candmi`) | text | candidate/committee |
| office / class | `officecd` / `canclass` | text | |
| txn ref (idempotency) | `refno` (+ `recipid`) | text | per-receipt reference |
| intermediary (bundler) | `intermname` + `interm*` | text | bundler chain, if any |

---

## 3. Query recipe

- **Individuals (NYSBOE):** `upper(flng_ent_last_name)='SURNAME'` then classify in code
  on `flng_ent_first_name/middle` + `flng_ent_city/state` (no employer available).
- **Individuals (NYC):** `upper(name) like '%SURNAME%'` on both `rjkp-yttg` + `kgzj-pjna`;
  classify on parsed name + `city/state` + `empname`.
- **Entity-giving / LLC loophole:** NYSBOE `upper(flng_ent_name) like '%SURNAME%'`
  (non-individual contributors); NYC `c_code != 'IND'` or `name` contains a firm/LLC token.
- **Known-answer probe (mandatory, per source, BEFORE concluding):** a high-frequency
  surname in a recent cycle must return non-empty — e.g. NYSBOE `upper(flng_ent_last_name)='<COMMON SURNAME>' AND election_year=2024`,
  NYC `upper(name) like '<COMMON SURNAME>,%'`. Confirms the name-filter path **and** recent-cycle coverage.

---

## 4. Quirks / hazards

1. **NYSBOE has NO contributor employer/occupation column.** An employer match arm
   **cannot fire** on NYSBOE individual rows: corroboration is **geo only** (city/state). A bare state is
   *weak* (NY is huge); a real confirmation off NYSBOE alone would need the **address** and a
   `cand_comm_name` consistent with the person's known giving. Treat a NYSBOE-only hit as `review`, never
   auto-`match`.
2. **Common-name false-positive.** Bare state corroboration can match a small donor of the same name in
   another town, a **different person**. Tighten the `match` tier to **city-level** geo + a
   contradicting-employer guard (right name and city but another employer goes to `review`).
3. **Mixed-case + middle-initial drift (NYSBOE).** Names are mixed-case (use `upper()`);
   the middle initial is sometimes inside the *first*-name field ("Jane Q") so a
   test on the middle column alone under-counts — classify on the
   combined tokens.
4. **Dirty date tails.** Both sources carry out-of-range `sched_date`/`date` values
   (1900…5001). Bin cycles on `election_year` (NYSBOE) / `election` (NYC), not the date.
5. **Two NYC tables.** Query `rjkp-yttg` **and** `kgzj-pjna`; off-year/special receipts
   are only in the latter.
6. **Idempotency keys.** NYSBOE `trans_number`; NYC `refno` (+ `recipid`). Use for
   receipt-level dedup.

---

## 5. Adjacent programmatic sources (enumerated only)

Catalog/`/api/views` ids confirmed live 2026-06-15. **A property/entity pass is a
separate job.**

### 5a. Property (the headline next layer)

| dataset | host | id | access shape |
|---|---|---|---|
| **ACRIS – Real Property Master** (deeds/mortgages doc-level) | data.cityofnewyork.us | `bnx9-e6tj` | Socrata; join Master↔Legals↔Parties by `document_id` |
| **ACRIS – Real Property Legals** (BBL ↔ document) | data.cityofnewyork.us | `8h5j-fqxa` | Socrata |
| **ACRIS – Real Property Parties** (names on deeds/mortgages) | data.cityofnewyork.us | `636b-3b5g` | Socrata — **key table for entity/person lookup** |
| ACRIS – Real Property References / Remarks | data.cityofnewyork.us | `pwkr-dpni` / `9p4w-7npp` | Socrata |
| **ACRIS – Personal Property Master** (UCC at city level) | data.cityofnewyork.us | `sv7x-dduq` | Socrata |
| ACRIS – Personal Property Legals / **Parties** | data.cityofnewyork.us | `uqqa-hym2` / `nbbg-wtuz` | Socrata — Parties = UCC debtor/secured-party names |
| ACRIS code tables (doc-type, property-type, UCC collateral, state/country) | data.cityofnewyork.us | `7isb-wh4c`,`94g4-w6xz`,`q9kp-jvxv`,`5c9e-33xj`,`j2iz-mwzu` | Socrata; decode the coded columns |
| **PLUTO** (tax-lot land use; owner name, BBL) | data.cityofnewyork.us | `64uk-42ks` (+ change file `qt5r-nqxp`) | Socrata |

> **ACRIS access-shape gotcha (verify-any-zero):** the Socrata **Discovery catalog
> search returns only the ACRIS *code* tables**, not the Master/Legals/Parties
> transaction tables. The transaction datasets exist and resolve fine by **direct
> dataset id** (all 8 verified live via `/api/views/<id>.json`, 2026-06-15) — a driver
> must address them by id, not by catalog search, or it will false-zero "ACRIS not on
> Socrata."

### 5b. Property — state side

| dataset | host | id | access shape |
|---|---|---|---|
| **NY DOS Business Filings: Beginning 1991** (corp/LLC registry) | data.ny.gov | `m7i3-tv6j` | Socrata; entity existence/agent/address (ER layer, not control) |
| **NY DOS UCC** (statewide UCC financing statements) | dos.ny.gov | *(not on Socrata)* | UCC search portal `appext20.dos.ny.gov/pls/ucc_public/...`; HTML/SPA — no Socrata id |

### 5c. Lobbying

| dataset | host | id | access shape |
|---|---|---|---|
| Registered Lobbyist Disclosures: 7-Year Window (NY COELIG) | data.ny.gov | `djsm-9cw7` | Socrata |
| Lobbyist Statement of Registration: Beginning 2019 | data.ny.gov | `se5j-cmbb` | Socrata |
| Lobbyist Bi-Monthly Reports: Beginning 2019 | data.ny.gov | `t9kf-dqbc` | Socrata |
| Lobbying Clients Disclosures (Four Biannual Window) | data.ny.gov | `8bmh-tuz3` | Socrata |
| Lobbyist Disbursement of Public Monies | data.ny.gov | `scx8-uayk` | Socrata |
| Lobbyist Reportable Business Relationships w/ State Officials | data.ny.gov | `jtad-7m6s` | Socrata |
| NYC City Clerk eLobbyist Data | data.cityofnewyork.us | `fmf3-knd8` | Socrata |
| NYC Lobbyists' Fundraising & Political Consulting Reports | data.cityofnewyork.us | `7arw-dbem` | Socrata |

### 5d. Charities / 990

| source | host | id | access shape |
|---|---|---|---|
| NY AG Charities Bureau registry | charitiesnys.com | *(not on Socrata)* | dedicated AG registration search portal; HTML — no Socrata id |
| (990s themselves) | — | — | covered by the IRS-TEOS source (see `IRS-TEOS_README.md`) |

### 5e. Grants & contracts

| dataset | host | id | access shape |
|---|---|---|---|
| NY State spending / contracts (OSC OpenBook) | openbooknewyork.com | *(separate API)* | OSC OpenBook; Socrata hosts many *program-specific* grant sets (e.g. `5q72-7g66` Arts grants, `n9bu-8eic` CDBG contracts) but not a single unified ledger |
| NYC Checkbook (citywide spending/contracts) | checkbooknyc.com | *(separate API)* | Checkbook NYC has its own XML/JSON API (not Socrata) |
| NYC Doing Business — Entities / People / Contributions Summary | data.cityofnewyork.us | `72mk-a8z7` / `2sps-j9st` / `fbkk-n4e3` | Socrata — **directly relevant**: NYC "Doing Business" donors face lower contribution limits; cross-check any future NYC match |

---

## Join keys

Our key /
their key / match class, deterministic IDs first. Everything below deterministic
routes through **lt-entity-resolution** — nothing auto-merges on name.

| Peer / surface | Ours | Theirs | Match class |
|---|---|---|---|
| Committee identity (no driver yet) | planned committee `Organization` nodes | NYSBOE `filer_id` (registry dataset `7x2g-h32p` recovers filer scope); NYC CFB `recipid` | deterministic per source system |
| Receipt idempotency | planned Documents `nysboe_receipt` / `nyc_cfb_receipt` | NYSBOE `trans_number`; NYC CFB `refno` | deterministic per receipt |
| Contributor → canon person | person nodes | name + city-level geo, plus employer (NYC only; NYSBOE has no employer column) | fuzzy with a contradicting-employer guard → `review`; human-adjudicated |
| Adjacent datasets | — | Socrata ids (transactions `e9ss-239a`, ACRIS, PLUTO, lobbying) | enumerated leads, not joins |
