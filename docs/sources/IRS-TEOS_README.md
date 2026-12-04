# IRS TEOS (990 + EO-BMF) — source operator guide (skeleton)

**Status: skeleton, created 2026-06-13.** This is the operator guide the
hydration-kickoff procedure requires before a run.

## What this source is

IRS **Tax Exempt Organization Search (TEOS)** bulk data, two complementary feeds:

- **EO Business Master File (EO-BMF)** — the determinations master: every org with
  an IRS determination of exempt status (subsection, ruling date, status,
  foundation type, NTEE). Built from determinations, so **self-declared (c)(4)s,
  pending applicants, and revoked orgs are absent** even when they file.
- **Form 990 series bulk XML** — the actual returns, including **Schedule I**
  (grants/recipients — the mission-relevant payload) and the return header
  (subsection, officers).

## Dataset identity

- **EO-BMF page:** https://www.irs.gov/charities-non-profits/exempt-organizations-business-master-file-extract-eo-bmf
  - Region files: `https://www.irs.gov/pub/irs-soi/eo{1,2,3,4}.csv` (NE / Mid-Atl+GL /
    Gulf+Pacific / Intl+other). Per-state: `…/eo_<st>.csv`.
  - As-of: data posting 2026-05-12; ~1,966,267 records. **28-column schema**, byte-
    identical headers across regions:
    `EIN,NAME,ICO,STREET,CITY,STATE,ZIP,GROUP,SUBSECTION,AFFILIATION,CLASSIFICATION,RULING,DEDUCTIBILITY,FOUNDATION,ACTIVITY,ORGANIZATION,STATUS,TAX_PERIOD,ASSET_CD,INCOME_CD,FILING_REQ_CD,PF_FILING_REQ_CD,ACCT_PD,ASSET_AMT,INCOME_AMT,REVENUE_AMT,NTEE_CD,SORT_NAME`
- **990 series page:** https://www.irs.gov/charities-non-profits/form-990-series-downloads
  - Per processing-year folders: `https://apps.irs.gov/pub/epostcard/990/xml/<YEAR>/`,
    each with ONE `index_<YEAR>.csv` + data ZIPs `<YEAR>_TEOS_XML_NNA.zip`
    (~12 batches/full year; 2019–2020 used `download990xml_<YEAR>_N.zip`).
  - Years available **2019–2026**; latest = 2026.
  - **Index = 10 columns:** `RETURN_ID,FILING_TYPE,EIN,TAX_PERIOD,SUB_DATE,TAXPAYER_NAME,RETURN_TYPE,DLN,OBJECT_ID,XML_BATCH_ID`.

## Grain + join rules (load-bearing)

- **`OBJECT_ID` is the `latest_object_id` join key** — it names the filing's XML and
  the `XML_BATCH_ID` names the data ZIP holding it.
- **EIN is the org join key** and exists from the index **regardless of EO-BMF
  listing** — BMF-absence is a *status* fact, not a missing-data blocker.

## Hazards

- **Per-object 990 XML (S3) is deprecated / 404** (standing PROJECT_INSTRUCTIONS
  condition). Structured 990 retrieval = the **annual bulk ZIP keyed by OBJECT_ID**.
  Do not chase the per-object S3 URL.
- **Third-party mirrors of the filing PDFs can be gated to scripts** — use the IRS bulk
  ZIP, never a scrape.
- **Files-a-990-but-absent-from-EO-BMF** is the expected footprint of a self-declared
  (c)(4) / pending / revoked org — classify, don't treat as error. Confirm
  subsection from the 990 XML header (dispositive), Pub 78, the Form 8976 (c)(4)
  notice list, or the auto-revocation list.
- **Naming-collision / parent-sub caution:** distinct EINs are distinct entities even
  on near-identical names.
- **Posture:** PAC-funding angles are leads, not findings — apolitical, evidence-first;
  an edge lands only if the return states it; paraphrase, never quote >15 words.

## Retrieval (operator commands)

```
UA="research-client/1.0 (you@example.org)"
# EO-BMF region files
curl -sL -A "$UA" -o eo1.csv https://www.irs.gov/pub/irs-soi/eo1.csv
curl -sL -A "$UA" -o eo3.csv https://www.irs.gov/pub/irs-soi/eo3.csv   # (eo2/eo4 likewise)
# 990 index (one file, no ZIPs unless a kickoff scopes a batch)
curl -sL -A "$UA" -o index_2026.csv https://apps.irs.gov/pub/epostcard/990/xml/2026/index_2026.csv
# a scoped data ZIP (only under a signed kickoff)
curl -sL -A "$UA" -o 2026_TEOS_XML_04A.zip https://apps.irs.gov/pub/epostcard/990/xml/2026/2026_TEOS_XML_04A.zip
sha256sum *.csv *.zip
```

## Mapping to canonical

- Planned: Filer / recipient orgs → Organization; the 990 → Document.
- Planned: EIN → identity field (`taxNumber` / `external_ids.ein`); subsection/status →
  identity fields, not edges.
- Planned: Schedule I grant → `GRANTED_TO` / `FUNDED` (confirm verb at kickoff §5);
  tier ceiling = primary-doc grade only when the return states recipient + amount.

## Join keys

Our key /
their key / match class, deterministic IDs first. Everything below deterministic
routes through **lt-entity-resolution** — nothing auto-merges on name.

| Peer / surface | Ours | Theirs | Match class |
|---|---|---|---|
| EIN identity | `taxNumber` / `external_ids.ein` (the stated mapping; no driver yet — skeleton source) | EIN | deterministic ID — distinct EINs are distinct entities even on near-identical names |
| IRS bulk internal | — | `OBJECT_ID` / `latest_object_id` → XML → `XML_BATCH_ID` ZIP | deterministic, internal |
| FEC | EIN-labeled donors | EIN | deterministic where the filing carries it |
| Grant edges (planned) | `GRANTED_TO` / `FUNDED` (verb confirmed at kickoff) | Schedule I | gated Batch-2, human-adjudicated |
