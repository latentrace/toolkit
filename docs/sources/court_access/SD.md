# South Dakota

Built 2026-10-01. Template and rules:
[README.md](README.md).

**1. Courts and rows.** Circuit courts through eCourts (LEGAL-21); Supreme Court opinions are in
CourtListener (LEGAL-01, LEGAL-18). Registries: Secretary of State (CORP-05), Division of Banking
trust-company list (CORP-09).

**2. Online.**
- eCourts (https://ecourts.sd.gov/): party-name or case-number search; parties, attorneys,
  filings, hearings, judgments and outcomes. Case numbers carry a county code and a case type, for
  example 49CIV23-000000 (49 is Minnehaha County).
- Secretary of State: business search, search by registered agent
  (https://sosenterprise.sd.gov/BusinessServices/Business/RaSearch.aspx), and the Business Filings
  database for sale (form BusinessUCC 20250807: a $1,500 set-up with the full file, then weekly or
  monthly updates).
- Division of Banking: the trust-company list is a PDF
  (https://dlr.sd.gov/banking/licensed_providers/state_chartered_trust_companies.pdf), titled as
  the trust companies chartered to do business in South Dakota as of September 2026 (6 pages;
  sha256 d7f98702f4d92754b4367e81e139c7f14422952bb2c3d5a19ca9f4908d488691). It lists 118 trust companies, 74 public and 44 private, each with a
  credential number, type, first issuance date and street address. Sioux Falls holds 102. The list gives
  city and ZIP, not county, and a city can extend into a neighbouring county.

**3. Client route.**
- eCourts: pane fails (the Cloudflare Turnstile check at login does not complete there),
  2026-10-01; person works (a person's own browser, signed in), 2026-10-01; chrome untested; script
  barred by the bot gate.
- dlr.sd.gov: person saved the trust-company PDF, 2026-10-01, after a script timed out twice
  and the pane loaded the trusts page but opened the PDF as a file
  download, 2026-10-01.
- sdsos.gov: script fetched the database-downloads page and the subscription form, 2026-10-01.

**4. Account and gate.** eCourts needs a registered account. Account types:
Attorney, States Attorney, Abstractor and UJS Justice Partner see open documents and case
information; Public sees case information only. Accounts are disabled after 180 days without a
login, and passwords expire every 180 days. Turnstile at login.

**5. Terms.** Ledger LEGAL-21 (eCourts User Agreement, revised 07/2020): automation silent; bars
reproducing, reselling or redistributing the portal's data except as permitted by law
(portal_copy no-mirror, handoff facts-only). Case facts are public record and enter the index as
fact-level rows. Ledger CORP-05 (the subscription form): the fee is read; reuse clauses are not.

**6. Matching rule and known answers** (eCourts, a person's browser, 2026-10-01; known answers from
the D.S.D. removal notices in [FED.md](FED.md)):

| Field | Rule | Evidence |
|---|---|---|
| Case number | exact | two known case numbers both hit, captions matching the removal notices |
| Business party | exact, suffix included | a business name without its suffix returned no results; with `Inc` it returned the known case |
| Person party (last, first) | broader than exact | a last and first name also returned a longer-named person record, which held the known case |

Person search returns the court's person records (masked date of birth, city, a case list), and
one record listed a case under a different surname: the court links names on its side. That
grouping is a lead, and identity is settled in Tier 3 review.

**7. Documents and cost.** A Public account sees no documents; documents come from a courthouse
terminal or the clerk. A paid statewide civil search by name covers 2006 onward (not probed). The business database costs $1,500.

**8. Sealed and gaps.** Trust cases are sealed by statute (SDCL 21-22-28): reports say they
show as "Confidential" with party names hidden and are searchable by case number only (untested).
A trust-company name search can therefore return nothing for a sealed matter that exists, so that
zero is structural.

**9. Open probes.**
- A browser extension session on eCourts; whether a session holds across searches and a reload.
- The sealed-trust display, with a known sealed case number if one surfaces.
- The subscription form's reuse clauses and its update-fee columns ($750 and $250 are laid out
  ambiguously), before any purchase.
