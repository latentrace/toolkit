# Schema stub: documents_v2.csv

Generated from the demo graph by gen_schema_stubs.py. NAVIGATION ONLY -
never a citation; counts go stale on any mutation (re-derive: state.py).

Rows: 23  |  Columns: 11

## Columns

| column | non-empty | distinct | shape | top values |
|---|---|---|---|---|
| id | 23/23 | 23 | id (S###) | S90001; S90002; S90003 |
| name | 23/23 | 23 | text | Regional Council: Roll Call Vo; Office of Public Ethics: State; Regional Authority: Key Offici |
| type | 23/23 | 3 | text | Document (21); dataset (1); document (1) |
| doc_type | 23/23 | 17 | text | official_record; official_filing; industry_reporting |
| outlet | 23/23 | 17 | text | Northmarch Harbor Commission; Northmarch Regional Authority; Harbor Trade Weekly |
| sourceUrl | 23/23 | 23 | text | https://example.org/votes/coun; https://example.org/ethics/sta; https://example.org/authority/ |
| archive_url | 1/23 | 1 | text | https://example.org/archive/20250501/votes/council-2021-03-15 (1) |
| date | 23/23 | 23 | date-like | 2021-03-15; 2025-02-03; 2025-04-06 |
| tier | 23/23 | 4 | text | ground_truth (18); tentative (2); corroborated (2); lead (1) |
| notes | 23/23 | 23 | text | Confirms the secretary's nomin; Parts 2 and 3 list the holding; Lists the director of the proj |
| contentHash | 1/23 | 1 | int-like | 0000000000000000000000000000000000000000000000000000000000000001 (1) |

## Sample (first 5 rows, cells capped at 80 chars)

| id | name | type | doc_type | outlet | sourceUrl | archive_url | date | tier | notes | contentHash |
|---|---|---|---|---|---|---|---|---|---|---|
| S90001 | Regional Council: Roll Call Vote 9-4 on Commission Appointments | Document | official_record | Northmarch Regional Council | https://example.org/votes/council-2021-03-15 | https://example.org/archive/20250501/votes/council-2021-03-15 | 2021-03-15 | ground_truth | Confirms the secretary's nominee as chair of the Harbor Commission |  |
| S90002 | Office of Public Ethics: Statement of Financial Interests, Avery Lindqvist, 2024 | Document | official_filing | Northmarch Office of Public Ethics | https://example.org/ethics/statements/lindqvist-2024 |  | 2025-02-03 | ground_truth | Parts 2 and 3 list the holdings and the spouse's holdings, in value bands | 0000000000000000000000000000000000000000000000000000000000000001 |
| S90003 | Regional Authority: Key Officials 2025-04-06 | Document | official_record | Northmarch Regional Authority | https://example.org/authority/key-officials-2025.pdf |  | 2025-04-06 | ground_truth | Lists the director of the project finance unit. Does not list a deputy director  |  |
| S90004 | Harbor Trade Weekly: Engineer who built the east pier takes the commission chair | Document | industry_reporting | Harbor Trade Weekly | https://example.org/trade/engineer-takes-chair |  | 2021-04-02 | tentative | Profile; says the chair founded the firm in 2009 |  |
| S90005 | The Northmarch Ledger: Authority hires from the winning bidder's sponsor | Document | investigation_report | The Northmarch Ledger | https://example.org/ledger/authority-hires-from-sponsor |  | 2025-03-11 | corroborated | Reports the concessions-office hire, the May 2024 departure, the loan amount and |  |
