# Federal courts

Built 2026-10-01. Template and rules: [README.md](README.md).

**1. Courts and rows.** Federal district, bankruptcy and appellate courts. LEGAL-01 (CourtListener
API and MCP), LEGAL-18 (CourtListener bulk data), LEGAL-02 (PACER, access pending).

**2. Online.**
- Bulk (LEGAL-18): quarterly files of courts, dockets (5.14 GB), opinion clusters (2.47 GB),
  opinions (55.25 GB compressed), citations, oral arguments, judges and financial disclosures
  (2026-09-30 set; keys dated back to 2022-08-01). No parties, attorneys or RECAP document text:
  1,111 objects listed, none named for them.
- API and MCP (LEGAL-01): dockets, docket entries, RECAP documents, parties and attorneys.
  `wt/sources/court/court_client.py` is the REST v4 client (`search_dockets`,
  `parties_with_counsel`).

**3. Client route.** script: the bulk storage listing and help page, 2026-10-01. script and MCP:
the API under the shared quota of 5 a minute, 50 an hour, 125 a day.

**4. Account and gate.** A reserved CourtListener token; no bot gate met. PACER needs an account
and fees (LEGAL-02).

**5. Terms.** Ledger LEGAL-18: the bulk files carry a public-domain mark (store-ok, handoff ok).
The help page carries `aws s3 sync` commands and the listing carries `load-bulk-data-*.sh`; both
are Tier D and are never run. The API's own terms are not in the ledger yet.

**6. Matching rule and known answers.** CourtListener search is full-text (Lucene syntax: quoted
phrases, AND, OR, NOT). The removal-notice route: a document search (`type=rd`) limited to the
district, for example `"Circuit Court" AND "Minnehaha County" AND removal AND (CIV OR "Civ.")` with
`court=sdd`, returned 112 matching documents on 2026-10-01, and 9 of the first 10 were notices of
removal or their state-court exhibits. Two of them supplied the South Dakota known answers in
[SD.md](SD.md). The same query shape, with
the state court's name and the district's code, yields known answers for any state portal.

**7. Documents and cost.** RECAP documents are free where someone has bought them from PACER.
PACER charges per page; the PACER exemption request is LEGAL-02.

**8. Sealed and gaps.** Sealed federal dockets and documents are not shown. Bulk has no party
table, so party-level questions go to the API under its quota.

**9. Open probes.**
- Ledger the CourtListener API terms page.
- PACER exemption (LEGAL-02).
- For each state card, run the removal-notice query once and keep two known-answer pairs.
