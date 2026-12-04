# SEC Form ADV — source operator guide (skeleton)

**Status: skeleton, created 2026-06-13.** This is the operator guide the
hydration-kickoff procedure requires to exist before a run.

## What this source is

SEC **Form ADV Part 1 Data Files** — the structured, cumulative bulk extract of
every investment-adviser registration (IA) and exempt-reporting-adviser (ERA)
filing. Latent Trace uses **Schedule D §7.B.1** (the adviser's private funds: name,
**805- private-fund ID**, jurisdiction, fund type, GAV, master/feeder) and
**§7.B.2** (other advisers to those funds). The 805- PFID is a **new ER
external-ID class** for the graph.

## Dataset identity

- **Landing page:** https://www.sec.gov/foia-services/frequently-requested-documents/form-adv-data
- **Bulk files (two parts):**
  - https://www.sec.gov/files/adv-filing-data-20111105-20241231-part1.zip
  - https://www.sec.gov/files/adv-filing-data-20111105-20241231-part2.zip
- **Coverage:** cumulative, **2011-11-05 → 2024-12-31**. NOT monthly. Server
  `last_modified` is the refresh date (part1 refreshed 2026-05-01); **2025–26
  filings are absent** from this window.
- About 1.08 GB across the two zips. The smaller ~5 MB monthly IA roster is a **different** dataset.

## Members + schema

- Primary tables: `IA_Schedule_D_7B1_*.csv`, `IA_Schedule_D_7B2_*.csv`, and the
  `ERA_Schedule_D_*` equivalents (exempt reporting advisers). **A-suffixed
  sub-tables** (`…_7A_…`, `…_7B1A_…`) are skipped for the fund extract.
- 7B1 columns (verbatim): `FilingID | Fund Name | Fund ID | ReferenceID | State |
  Country | 3(c)(1) | 3(c)(7) | Master Fund | Feeder Fund | Master Fund Name |
  Master Fund ID | Fund of Funds | … | Fund Type | … | Gross Asset Value | …`.
- 7B2 carries Adviser **Name + SEC#** keyed by Fund ID.

## Grain + join rules (load-bearing — do not relax)

- **Recency = max FilingID per 805 PFID.** Rows are per filing/amendment; the
  extract is cumulative and carries no filing-date column. Reduce **per PFID,
  never per name** — same-name/different-PFID registrations stay distinct.
- **Join 7B2 by Fund ID, NOT by (FilingID, Fund ID).** The vintage-strict key
  false-zeroes: the latest 7B1 amendment routinely drops a co-adviser an earlier
  filing named, and 7B1/7B2 rows often come from different filers. (Job-ADV lesson.)

## Hazards

- **A brand name under-catches** abbreviation-only vehicles — recover them via the 7B2 adviser route, not the name needle.
- **Some European AIV/SICAV vehicles surface 7B2-only** (no 7B1 row).
  Why is unresolved without filing-level `IA_ADV_Base` inspection — wire from 7B2
  but mark the provenance gap.
- **Parent/subsidiary trap is dense here:** master vs AIV vs L.P. mirror vs feeders,
  same-name/different-PFID pairs. Distinct 805 PFIDs are
  affirmative DISTINCT evidence; never merge fund vehicles on name.
- Fund *entities* (SICAV-RAIF, S.C.SP, L.P.) are **Organization** in the schema,
  not Security.

## Retrieval (operator commands)

```
UA="research-client/1.0 (you@example.org)"
curl -sL -A "$UA" -o adv-filing-data-20111105-20241231-part1.zip https://www.sec.gov/files/adv-filing-data-20111105-20241231-part1.zip
curl -sL -A "$UA" -o adv-filing-data-20111105-20241231-part2.zip https://www.sec.gov/files/adv-filing-data-20111105-20241231-part2.zip
sha256sum adv-filing-data-*.zip
```

## Mapping to canonical

- Planned: Fund vehicles → Organization; advisers → Organization.
- **805 PFID → `registrationNumber` as `PFID:805-…`** (supersedes the earlier
  `external_ids.sec_805_pfid` default). LEI →
  `leiCode`; LU RCS → `external_ids.lu_rcs`.
- Planned: Edges: 7B2 adviser → `ADVISES` / `SUB_ADVISES`; Master/Feeder → `MASTER_OF` /
  `FEEDER_OF`. Fund administrators (e.g. SALI) are NOT management — exclude.

- **Stamp, don't add.** A fund vehicle may already exist in canon, so each 805 PFID is token-set matched to its node and stamped there (on the LP fund, never its GP LLC); a new node only where no clean match exists, a distinct-PFID variant flagged POSSIBLE_DUPLICATE. `ADVISES` and `SUB_ADVISES` run adviser to fund.

## Join keys

Our key /
their key / match class, deterministic IDs first. Everything below deterministic
routes through **lt-entity-resolution** — nothing auto-merges on name.

| Peer / surface | Ours | Theirs | Match class |
|---|---|---|---|
| Private-fund identity | `PFID:805-…` token in `registrationNumber` (the decided form; supersedes the earlier `external_ids.sec_805_pfid`) | 805- private-fund ID | deterministic ID — and distinct PFIDs are affirmative DISTINCT evidence; fund vehicles are never name-merged |
| ADV internal 7B1↔7B2 | — | Fund ID (join 7B2 by Fund ID, NOT by (FilingID, Fund ID); recency = max FilingID per PFID) | deterministic, internal |
| SEC-EDGAR | adviser CRD / SEC# | CRD / SEC# in 7B2 | deterministic |
| GLEIF | `leiCode` | LEI carried in 7B1 | deterministic |
| Luxembourg RCS | `external_ids.lu_rcs` | RCS number | deterministic |
| Brand-name sweep | `name` | filing text | fuzzy needle (explicitly under-catches); human-adjudicated |
