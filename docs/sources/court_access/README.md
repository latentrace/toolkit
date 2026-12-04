# Court-access cards

One card per jurisdiction says how its courts can be searched, by what client, under what terms,
and how each search field matches names. A job reads the card before its first search in that
jurisdiction, and a new jurisdiction gets a card before anyone searches it. Built 2026-10-01. Catalogue umbrella row:
LEGAL-17.

| Card | Courts | Catalogue rows |
|---|---|---|
| [FED.md](FED.md) | Federal district, bankruptcy and appellate courts | LEGAL-01, LEGAL-02, LEGAL-18 |
| [DE.md](DE.md) | Delaware state courts | LEGAL-19 |
| [WY.md](WY.md) | Wyoming state courts and registries | LEGAL-20, CORP-05, CORP-08 |
| [SD.md](SD.md) | South Dakota state courts and registries | LEGAL-21, CORP-05, CORP-09 |
| [NM.md](NM.md) | New Mexico state courts and registries | LEGAL-22, LEGAL-23, LEGAL-24, CORP-05 |

## Case facts and the portal's copy

A portal's terms govern the portal's own copy: its pages, its documents and its bulk data. They
do not govern the public facts of a court case: that the case exists, its number, its court and
county, the parties as captioned, the filing date, type, status and outcome. Those are court
record, held by the clerk and often repeated in other courts' filings, and they are recorded as
fact-level rows with the query, date read and URL. What a portal's terms bar,
the index honors: no mirroring, no bulk copying, no searchable copy of the portal, and no
portal-obtained document in a cache unless the terms allow it. A document that reaches us from the
clerk or as an exhibit to another court's filing comes under that source's terms, not the
portal's.

Privacy is a separate test. Details about people who are not research targets (birth years,
addresses, unrelated cases), including people searched only as known answers, stay out of the
repo.

## Terms ledger

Every terms document a card relies on has a row in a private terms ledger: URL, date
read, sha256 of the bytes read, and verdicts on automation, the portal's copy, case facts and
handoff, with a clause reference instead of quoted text. The bytes are never committed.
A changed hash means the terms
changed and the card needs review. A catalogue row whose evidence names a jurisdiction's card owes
a ledger row.

## Client routes

Each card dates which client reached each host, because hosts differ:

| Route | Meaning |
|---|---|
| script | A keyless or keyed HTTP client (urllib, a `wt/sources` driver) at a polite rate |
| pane | The desktop app's built-in Browser pane, driven by the session |
| person | A person's own browser, with the session preparing queries and recording results |
| chrome | A browser extension driving a person's logged-in Chrome |
| untested | Not tried; never assume a route works |

Known limits of the pane: a Cloudflare Turnstile check stops it (South Dakota eCourts), and a URL
that serves a file opens a save dialog instead of a page.

## The card template

1. Courts covered and catalogue rows.
2. What is online: dockets, documents, opinions, and the period covered.
3. Client route per host, dated.
4. Account and bot gate.
5. Terms: ledger rows and their verdicts.
6. Matching rule per search field (case number, business, person), each with a known-answer pair
   and the record the answer came from.
7. Documents and cost.
8. Sealed regimes and structural gaps.
9. Open probes, each with what would settle it.

## Searching and recording zeros

- Probe each search field's matching rule with a known answer before any name search. A notice of
  removal in the federal district court states the state case number and parties, which makes it
  the ready source of known answers (see [FED.md](FED.md)).
- Search with the exact registered name (from the secretary of state) and its suffix variants:
  Inc, Inc., Incorporated, LLC, L.L.C., Ltd. A portal that matches exactly returns nothing for a
  name missing its suffix.
- Record every query in the job's `work/<job>/search_log.csv` with its matching rule
  (`wt.sources._base.searchlog`, `match_rule`). A zero is a zero for that portal, field, matching
  rule, exact string, account type and date. It is a coverage result, never a finding that no
  case exists.
- A court's own grouping of cases into person records is the court's identity call. It is a lead
  until a Tier 3 review settles identity.
