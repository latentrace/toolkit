# Source: SAM.gov entity registrations and exclusions: operator guide

**STATE: TESTED CLIENT, PROBE HIT 2026-09-30.** Driver `wt/sources/sam/`,
tests `tests/test_sam.py` over synthetic fixtures. No hydration kickoff, no canonical write.
Catalogue rows GOVM-02 (registrations) and LEGAL-11 (exclusions).

## What it is

SAM.gov is the General Services Administration's award-eligibility register. Every entity that
takes a federal contract or grant registers there under its Unique Entity ID (UEI) and CAGE
code, with its legal name, incorporation state, physical address and business types, and every
suspension or debarment is posted to the exclusions list with the excluding agency, the dates
and the cross-referenced affiliates. It is the
identity record under every contract award: USAspending (GOVM-01) reports the award, SAM.gov
reports who the awardee is and whether it may receive one.

## Access

- Entity API: `GET https://api.sam.gov/entity-information/v3/entities?ueiSAM=<UEI>&page=&size=`;
  several UEIs in one call as `ueiSAM=[UEI1~UEI2~...]` (verified 2026-09-30 with two). Also
  `legalBusinessName=`. Page size cap 10.
- Exclusions API: `GET https://api.sam.gov/entity-information/v4/exclusions?ueiSAM=<UEI>` or
  `?q=<text>`. It serves `application/hal+json` and answers **406** to `Accept:
  application/json` alone; the client asks for hal+json first.
- Auth: the SAM.gov account's public API key, `SAM_GOV_API_KEY` in `.env`, sent as
  the `X-Api-Key` header (accepted 2026-09-30), so it never enters a URL, a raw-cache index or a
  traceback. The same key is refused by GovInfo with 401; it is a SAM key,
  not an api.data.gov key.
- **Quota: about ten calls a day on a non-federal key.** The API returns no rate-limit headers. On
  2026-09-30 the key answered 429 on its eleventh call of the day (ten had answered, one of them
  with a 406), which matches the ten-a-day allowance SAM.gov gives a non-federal account with no entity role (prior knowledge of
  SAM's tiers: 1,000 a day with a role). The client treats 429 as a QUOTA-STOP (exit 5), never
  retries it, batches ten UEIs a call, and on a stop part way stages the batches already fetched
  and lists the UEIs never asked in `not_asked.csv`.
- Driver: `py -3.13 -m wt.sources.sam.run_sam --probe` (two calls);
  `--uei U1,U2` or `--uei-file <csv with a uei column>` (`--with-exclusions` adds the exclusion
  records of any entity flagged excluded); `--name "<legal name>"`; `--exclusions-q "<text>"`;
  `--exclusions-uei U1,U2`; `--fetch-only`, `--from-raw <dir>`, `--resolve-demo`.

## Schema (what we take)

`entities.csv`: uei, cage, legal_business_name, dba_name, registration_status, uei_status,
registration, update and expiration dates, exclusion_status_flag, entity_start_date,
entity_url, state and country of incorporation, entity and profit structure, physical address,
congressional district, primary NAICS. Points of contact are never staged: they name the
people who administer a registration, not the entity's control.

`exclusions.csv`: uei, cage, entity or person name, classification, exclusion type and program,
excluding agency code and name, create, activate and termination dates, termination type,
record status, city, state, country, cross-references (the affiliates named in the record),
additional comments.

## Coverage

Every active and expired federal registration, and every current and past exclusion, as of the
moment of the call. Registrations expire yearly; an expired UEI still resolves.

## Join keys

| Their key | Our side | Match class |
|---|---|---|
| UEI (`ueiSAM`) | `external_ids` `UEI=` token | deterministic |
| CAGE code | not carried yet | deterministic once stamped |
| UEI on an award | USAspending (GOVM-01): award-bearing child UEIs differ from the parent UEIs canon stamps | deterministic per UEI; parent and child are an entity-resolution call |
| legal business name | canon organization names | name-grade, entity-resolution only |

## Quality caveats

- A name search returns every registration whose legal name matches; a UEI or CAGE code is the
  identity key, never the name.
- An exclusion names a party, and its cross-references list affiliates by name only. A q
  search can return an unrelated firm beside the one asked for, and two firms can share a name
  under different UEIs.
- The ten-a-day quota makes a sweep of more than about eighty UEIs a multi-day job.

## Legal / licensing

Public-domain federal data. The public API returns public registration fields only.
