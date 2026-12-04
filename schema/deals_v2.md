# Schema stub: deals_v2.csv

Generated from the demo graph by gen_schema_stubs.py. NAVIGATION ONLY -
never a citation; counts go stale on any mutation (re-derive: state.py).

Rows: 3  |  Columns: 16

## Columns

| column | non-empty | distinct | shape | top values |
|---|---|---|---|---|
| id | 3/3 | 3 | id (D###) | D90001 (1); D90002 (1); D90003 (1) |
| name | 3/3 | 3 | text | Harbor Street Terminal Concession (1); Skerrowmere Terminals Senior Loan (1); Quillmere II Purchase of Skerrowmere Terminals (1) |
| type | 3/3 | 1 | text | Deal (3) |
| deal_type | 3/3 | 3 | text | contract (1); debt_finance (1); ma_acquisition (1) |
| instrument_legacy | 3/3 | 3 | text | concession_agreement (1); senior_secured_loan (1); all_cash_acquisition (1) |
| value_usd_low | 2/3 | 2 | int-like | 412000000 (1); 140000000 (1) |
| value_usd_high | 2/3 | 2 | int-like | 412000000 (1); 140000000 (1) |
| date | 3/3 | 3 | date-like | 2024-04-02 (1); 2024-07 (1); 2022-06 (1) |
| legal_authority | 3/3 | 2 | text | private (2); regional_charter (1) |
| cfius_status | 0/3 | 0 | empty |  |
| status | 3/3 | 2 | text | active (2); completed (1) |
| tier | 3/3 | 3 | text | ground_truth (1); corroborated (1); tentative (1) |
| canonical_node_id | 0/3 | 0 | empty |  |
| notes | 3/3 | 3 | text | Thirty-year concession to run the Harbor Street ferry terminal; source_id=S90008 (1); The filing names the lender and no amount; the amount is the Ledger's; source_id=S90018 (1); Price undisclosed; source_id=S90012 (1) |
| amountUsd | 2/3 | 2 | int-like | 412000000 (1); 140000000 (1) |
| currency | 2/3 | 1 | text | USD (2) |

## Sample (first 3 rows, cells capped at 80 chars)

| id | name | type | deal_type | instrument_legacy | value_usd_low | value_usd_high | date | legal_authority | cfius_status | status | tier | canonical_node_id | notes | amountUsd | currency |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| D90001 | Harbor Street Terminal Concession | Deal | contract | concession_agreement | 412000000 | 412000000 | 2024-04-02 | regional_charter |  | active | ground_truth |  | Thirty-year concession to run the Harbor Street ferry terminal; source_id=S90008 | 412000000 | USD |
| D90002 | Skerrowmere Terminals Senior Loan | Deal | debt_finance | senior_secured_loan | 140000000 | 140000000 | 2024-07 | private |  | active | corroborated |  | The filing names the lender and no amount; the amount is the Ledger's; source_id | 140000000 | USD |
| D90003 | Quillmere II Purchase of Skerrowmere Terminals | Deal | ma_acquisition | all_cash_acquisition |  |  | 2022-06 | private |  | completed | tentative |  | Price undisclosed; source_id=S90012 |  |  |
