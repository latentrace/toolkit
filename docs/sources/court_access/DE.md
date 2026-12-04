# Delaware

Built 2026-10-01. Template and rules: [README.md](README.md).

**1. Courts and rows.** Court of Chancery, Superior Court, Supreme Court, Court of Common Pleas,
Family Court, Justice of the Peace Court. LEGAL-19 (opinions and orders).

**2. Online.** Opinions and orders at https://courts.delaware.gov/opinions/, filterable by court,
revision date (past 7, 30 or 180 days, this year, custom year, custom dates), a text box, and the
tabs All Cases, Civil, Criminal and Complex Commercial Litigation Division. The custom-year list
runs from 2026 back to 1983, with 1984 to 1988, 1990 to 1995 and 1997 absent from it. "All Courts,
2010" returned 1,656 opinions on 67 pages of 25; "this year" returned 1,159 for 2026. A "Civil Case
Search" link (`/docket.aspx`) exists and was not probed.

**3. Client route.** pane: listing, paging and the last 2010 page, 2026-10-01. script: a HEAD on
`opinions/download.aspx?id=132880` returned 200 `application/pdf` (36,820 bytes); the terms page
and `robots.txt` were fetched, 2026-10-01. Paging is an ASP.NET postback that sets a hidden page
number.

**4. Account and gate.** None. No login, no CAPTCHA.

**5. Terms.** Ledger LEGAL-19, two rows:
- `terms.aspx`: says nothing on automated access (automation silent); says the system is
  monitored; reserves the State's rights in site material, with reproduction by permission of the
  State Court Administrator (portal_copy reserved, handoff permission). Case facts are public
  record.
- `robots.txt`: disallows about ten `download.aspx?ID=` numbers, one admin-order PDF and `/_declt`.
  A fetcher honors the list.

**6. Matching rule and known answers.** Listing filters by court and year are exact. The text
box's matching rule is untested. Known answer for paging: the 2010 listing reaches rows dated
01/05/2010 on page 67.

**7. Documents and cost.** Opinion PDFs download free and directly.

**8. Sealed and gaps.** The robots-disallowed IDs are withheld from crawlers. The listing holds
opinions and orders, not dockets; trial filings are not here.

**9. Open probes.**
- The text box's matching rule, with a known answer from a case in the listing.
- The Civil Case Search (`/docket.aspx`): what it shows and its terms.
- Whether the copyright reservation reaches opinion text used outside the index (legal desk).
