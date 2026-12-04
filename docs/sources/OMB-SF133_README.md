# Source: OMB SF133 Reports on Budget Execution and Budgetary Resources (portal.max.gov)

**STATE: MANUAL PULL, READER AND HUNT BUILT 2026-10-04.** The workbooks are
downloaded at a browser, read into a flat extract
by `wt/sources/omb/sf133.py` (the standard library alone; no openpyxl), and hunted by
`wt/sources/omb/sf133_ratio.py`. Tests `tests/test_sf133_ratio.py` over a fictional fixture with a planted
known answer. No canon, no hydration.

## What it is

The SF133 is the monthly report every federal account files on its budget execution: the budgetary
resources it has (appropriations, spending authority from offsetting collections, balances brought
forward), what it has obligated, and its outlays, in the standard line numbering OMB Circular A-11
sets. OMB posts the reports as one Excel workbook per agency volume and month; the sheet "TAFS
detail" lists every Treasury Appropriation Fund Symbol in the volume with each line's cumulative
value through each month.

## Access

At a browser. The FY2026 volumes sit on the MAX portal page
(`https://portal.max.gov/portal/document/SF133/Budget/FY%202026%20-%20SF%20133%20Reports%20on%20Budget%20Execution%20and%20Budgetary%20Resources.html`),
one workbook per agency volume. The host can refuse automated requests, so the download is a person's
step. The OpenOMB mirror (`openomb.org`) carries the
apportionment files, not the SF133 workbooks. The workbooks are Office Open XML and are read with
the standard library (the zip's sheet XML), so nothing is installed anywhere; a part that carries a
document type or entity declaration is refused by an expat pre-pass, wherever the declaration sits
and in any encoding, before the tree parser reads it, since a downloaded file is fetched content.

## Schema (what we take)

The extract shape:
`workbook, account, tafs, line_no, d_s, line_desc, cum_Nov ... cum_Sep`. `account` is the OMB account
header ("100-10-0000   Example Account"); `tafs` the Treasury label ("11-0000 /X -
Example Account": agency, account, period of availability, title); `line_no` the
SF133 line; `d_s` D for a detail line, S for a subtotal; the eleven monthly columns the cumulative
dollars. Layout read: account header in column B, TAFS label in C to F, line number in H, D/S in I,
description in J, values from K.
The FY index page links more than the monthly volumes: on 2026-10-04 it linked 47 workbooks, 29 of
them `FY2026_SF133_MONTHLY_<volume>.xlsx` with the sheet and 18 summary reports (`Rpt_SS_...`) with one
"Sheet1". The runner reads the volumes and skips the rest, naming each skipped file and its sheets in
`RUN_DIGEST.md`; a set with no volume at all is a SHAPE-STOP. Nothing is read from a file without the
sheet.

## Coverage

Every account that reports to OMB, by month, from the first posting of the fiscal year. A posting
lags the month it covers by about three weeks (the July 2026 report posted August 20). A line can
move between the discretionary and mandatory series mid-year, which is why the hunt reads each account at its latest month and sums the series.

## Join keys

`tafs` agency-account ("11-0000") to the apportionment files' TAFS (GOVM-12, OpenOMB) and to
USAspending's federal account (GOVM-01, `011-0000`, which omits some accounts the SF133 carries). The OMB account
header's agency-bureau-account ("100-10-0000") joins the Budget Appendix.

## Quality caveats

- The extract carries whatever the volume carries; a month with no posting is a column of zeros, so
  the hunt reads the latest month with any value and names it in `month`.
- Totals (S lines) are used before details; a volume that carries details without totals is summed
  from the details, and the two can differ by adjustments (line 1134, appropriations precluded).
- `symbol_group` is read from the account number's range (general, revolving, special, deposit,
  trust), the conventional Treasury fund groups; confirm against the FAST Book before the label is
  quoted. `name_flag` reads the title. Both are flags for the kill check and remove no row.
- The month labels assume the workbook's eleven value columns run November to September; the
  ranking does not depend on the labels.

## Legal / licensing

U.S. government work; public.

## Hunts (lead-emit-only)

`appropriation_ratio`: every account ranked by spending authority from offsetting collections (lines
1750 and 1850; details 1700, 1701, 1740, 1800, 1801, 1840 when no total) over its appropriation
(1160 and 1260; details 1100, 1200), read at the account's latest month and summed over its periods
of availability. Floors: ratio 2 and collections $1,000,000 (`--min-ratio`, `--min-collections`);
`--k` rows. An account with no appropriation goes to `no_appropriation.csv`, ranked by collections.
Each row carries `ratio_collected` (cash only, lines 1700 and 1800), `anticipated`, the account's
`budgetary_resources` and `obligations`, `symbol_group`, `name_flag`, the workbooks it came from, a
`why` sentence and `query_json`. Every row is a lead; the kill check is in the pattern library (a
revolving or working-capital fund built to run on collections, or a supplemental the account was
opened for), and the apportionment's funds-provided-by field is the first record on each. `--expect`
plants a known answer that must sit in the top `--expect-top` rows; a miss voids the run (exit 2).
