# Wyoming

Built 2026-10-01. Template and rules:
[README.md](README.md).

**1. Courts and rows.** Chancery Court (LEGAL-20); district and circuit courts; Supreme Court.
Registries: Secretary of State (CORP-05), Division of Banking trust-company list (CORP-08).

**2. Online.**
- Chancery: every published order and decision, at
  https://www.wyocourts.gov/chancery-court-orders-and-decisions/ (Wyo. Stat. 5-13-104(f)). 68
  decisions from 2022 WYCH 1 (2/28/2022) to 2026 WYCH 30 (9/30/2026): 2022: 4, 2023: 7, 2024: 11,
  2025: 16, 2026: 30. PDFs sit on `stwjbopinions.blob.core.usgovcloudapi.net/chancery-opinions/`.
- District and circuit courts: no public online dockets; filings are viewed on PASS terminals in
  each courthouse and at the State Law Library (not probed).
- Secretary of State: search by filing name (starts with or contains) or Filing ID at
  https://wyobiz.wyo.gov/Business/FilingSearch.aspx; no bulk file found on the business pages read.
  The Commercial Registered Agent roster (https://sos.wyo.gov/Business/Docs/CRA-Roster.pdf, as of
  2026-09-01) lists 364 agents.
- Division of Banking: 35 chartered trust companies plus 11 registered trade names, in a Google Sheet
  embedded on the trust-companies page.

**3. Client route.** pane: Chancery listing and party search, the banking list (read through the
sheet's inner frame), 2026-10-01. script: the roster PDF, the business pages and `robots.txt`,
2026-10-01.

**4. Account and gate.** None for Chancery decisions, the Secretary of State or the banking list.
Chancery filings are online to registered users for a fee (not probed).

**5. Terms.** wyocourts.gov has no terms page, and its footer privacy link returned 404 on
2026-10-01. Ledger LEGAL-20: `robots.txt` disallows `/search`, `/*search*`, `/*?*query*` and
`/*?*keyword*` (automation barred for search URLs). Case facts are public record. Sixty-eight
decisions are a one-sitting manual read, so no script is needed.

**6. Matching rule and known answers.**
- Chancery party search: a partial plaintiff string matched, returning every decision on
  one docket. The string is a prefix, so starts-with and contains are not yet told
  apart.
- Secretary of State: the form offers starts-with and contains for the filing name.

**7. Documents and cost.** Chancery decision PDFs are free. District filings need a courthouse
visit (PASS terminal) or the clerk.

**8. Sealed and gaps.** Confidential cases are restricted (not probed). Trial-court dockets are
offline, so a zero on a Wyoming district or circuit court from any online search is structural, not evidentiary.

**9. Open probes.** A mid-name Chancery query to tell starts-with from contains; the Supreme Court docket
  search; Chancery filings access and fee.
