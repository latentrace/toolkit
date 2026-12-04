# Source: OPM PLUM reporting (political appointee positions and incumbents): operator guide

**STATE: TESTED CLIENT, PROBE HIT AND BASELINE PULL 2026-09-30.** Driver
`wt/sources/plum/`, tests `tests/test_plum.py` over synthetic fixtures. No match against canon,
no canonical write. Catalogue row OFFL-02.

## What it is

The PLUM Act (5 U.S.C. 3330f) has the Office of Personnel Management publish every political
and senior position in the executive branch, PAS, PA, Schedule C and noncareer SES among them,
with its incumbent, appointment type, pay plan and level, location, and the incumbent's start
date, as each agency certifies its data. It replaces the four-yearly Plum Book (OFFL-08) with a
roster that moves. For the revolving door it is the record of who holds which seat now, and a
dated series of snapshots is the record of who left and who arrived.

## Access

- The public page `https://www.opm.gov/about-us/open-government/plum-reporting/plum-data/`
  renders client-side from OPM's own JSON service; the driver calls that service:
  `POST https://escs.opm.gov/escs-net/api/pbpub/filter-records` with the page's filter body
  (`currentPage` 1-based, `recsPerPage`, `textFilter`, `isHistorical` and the rest). The response
  nests agencies, components and positions, with `rowCount` (positions in the whole result).
- Keyless. `www.opm.gov/robots.txt` allows the page; `escs.opm.gov` serves no robots file.
  The driver paces one request a second; a full current roster is 20 pages of 500.
- Driver: `py -3.13 -m wt.sources.plum.run_plum --probe`; `--pull [--historical]` (the whole
  roster to `work/plum/<date>/positions.csv` with a listing, the count check and
  `roster_diff.csv` against the newest earlier snapshot); `--search "<text>"`; `--fetch-only`,
  `--from-raw`, `--resolve-demo`.

## Schema (what we take)

`positions.csv`: record_id, position_id, incumbency_id, individual_id, agency and component
(names and ids), certification_date, position_title, incumbent_name, vacant, position_status,
type_of_appointment, pay_plan, level_grade_pay, location, incumbent begin and vacate dates,
expiration_date, tenure, is_acting, is_performing_duties_of, salary.

`roster_diff.csv`: one row per position whose incumbent changed, or that was added or removed,
keyed on OPM's position id, with the prior and current incumbent and the current begin date.

## Coverage

Executive-branch positions government-wide; each agency's rows are as of its own certification
date, which the rows carry. 9,832 records at the 2026-09-30 pull, 2,848 of them vacant.

## Join keys

| Their key | Our side | Match class |
|---|---|---|
| OPM `positionId`, `individualId` | not carried | deterministic within PLUM; the diff keys on positionId |
| incumbent name | canon Person names | name-grade only: an entity-resolution call, never a match by string |
| agency and component names | canon government organizations | mapped by hand at any kickoff |

## Quality caveats

- `rowCount` counts position records; the pull checks that it staged that many distinct records
  and exits 2 (COUNT-STOP) when it did not.
- An agency's rows are as current as its certification date, which can trail a real change by
  months; a diff row says OPM's roster changed, and the date of the move comes from the agency.
- A blank incumbent or status V is a vacancy in OPM's data, not a finding that the seat is empty.
- Names are upper-case as certified; middle names and suffixes vary by agency.

## Legal / licensing

Public-domain federal data published under the PLUM Act.
