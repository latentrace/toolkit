# New Mexico

Built 2026-10-01. Template and rules:
[README.md](README.md).

**1. Courts and rows.** All New Mexico courts through re:SearchNM (LEGAL-22) and Case Lookup
(LEGAL-23); appellate opinions through NMOneSource (LEGAL-24). Registry: Secretary of State
(CORP-05).

**2. Online.**
- re:SearchNM (https://researchnm.tylerhost.net/): case data and documents from all 33 counties,
  searchable by party and business name; data back more than 30 years. Tier 1 covers most civil,
  probate, domestic relations, domestic violence, parentage and criminal cases; Tier 2.1 adds
  Children's Court delinquency; Tier 2.5 (abuse and neglect, adoption, mental health) is law
  enforcement only.
- Case Lookup: case summaries, with an image CAPTCHA on each search (seen 2026-10-01).
- NMOneSource: official full-text appellate opinions, including unpublished Court of Appeals
  decisions (not probed).
- Secretary of State: https://www.sos.nm.gov/business-services/ showed no bulk or download link;
  the page renders mostly in script, so that reading covers one page.

**3. Client route.** pane: re:SearchNM home and FAQ, the courts' public-access page, 2026-10-01.
script: the Press Application and Case Access Policy PDFs, 2026-10-01; the re:SearchNM terms PDF
was served to a script once and refused (HTTP 403) on a second fetch the same day. person: Case
Lookup (manual only). chrome: untested.

**4. Account and gate.** re:SearchNM needs registration through File & Serve. Attorneys, attorney
staff, justice partners, press and law enforcement may register; press access is a Press
Application emailed to the Judicial Information Division, with up to 60 business days to process.
The site screens for bots. Case Lookup has an image CAPTCHA; people handle CAPTCHAs and never
bypass one.

**5. Terms.** Ledger LEGAL-22 and LEGAL-23:
- Tyler terms: use for internal purposes, with insubstantial portions reproducible (2.1); no bulk
  copying, bulk distribution or searchable copy of the portal (2.2(c)); one person per login (4.1).
  Nothing addresses paced queries as such (automation silent; portal_copy no-mirror; handoff
  facts-only).
- Case Access Policy (2023-03-10): bulk record download is prohibited by New Mexico Supreme Court
  Orders 10-8500 (2010-09-15) and 13-8500 (2013-08-28) (automation barred).
- Case facts are public record and enter the index as fact-level rows; documents downloaded through
  re:SearchNM stay out of the cache.

**6. Matching rule and known answers.** Untested: no account yet. The removal-notice route in
[FED.md](FED.md), run against D.N.M. for the First and Second Judicial Districts, supplies the
known-answer pairs before the first name search.

**7. Documents and cost.** re:SearchNM is free to registered users, including case alerts and
in-document search; document downloads are free where the user's tier allows.

**8. Sealed and gaps.** Sealed documents are never online, whatever the tier. Tier 2.5 case types
are closed to press.

**9. Open probes.**
- Register (a Press Application) and test each search field's matching rule.
- NMOneSource access and terms (LEGAL-24).
- Whether document text obtained through re:SearchNM may be held internally (legal desk).
