# Schema stub: edges_v2.csv

Generated from the demo graph by gen_schema_stubs.py. NAVIGATION ONLY -
never a citation; counts go stale on any mutation (re-derive: state.py).

Rows: 80  |  Columns: 23

## Columns

| column | non-empty | distinct | shape | top values |
|---|---|---|---|---|
| edge_id | 80/80 | 80 | id (E###) | E90001; E90002; E90003 |
| source | 80/80 | 36 | id (P###) | P90001; O90003; O90002 |
| target | 80/80 | 29 | id (O###) | O90133; O90003; D90001 |
| relationship_canonical | 80/80 | 40 | text | HOLDS_POSITION; PARTICIPATED_IN; HOLDS_INTEREST_IN |
| original_verb | 80/80 | 41 | text | HOLDS_POSITION; PARTICIPATED_IN; HOLDS_INTEREST_IN |
| role | 80/80 | 67 | text | donor; minority_investor; founder |
| post | 4/80 | 4 | id (O###) | O90021 (1); O90024 (1); O90022 (1); O90023 (1) |
| tier | 80/80 | 4 | text | ground_truth (55); corroborated (13); tentative (6); lead (6) |
| Q | 80/80 | 4 | float-like | 0.85 (38); 0.95 (17); 0.55 (13); 0.35 (12) |
| R | 80/80 | 3 | float-like | 0.95 (55); 0.3 (13); 0.55 (12) |
| F | 80/80 | 4 | float-like | 0.9 (38); 0.95 (17); 0.65 (13); 0.85 (12) |
| C | 80/80 | 3 | float-like | 0.333333333 (50); 0.85 (17); 0 (13) |
| confidence_score | 80/80 | 5 | float-like | 0.719 (38); 0.9 (17); 0.575 (12); 0.286 (12); 0.333 (1) |
| source_ids | 78/80 | 28 | text | S90005; S90011; S90002 |
| startDate | 67/80 | 36 | text | 2024-05-21; 2022-06; 2024-04-02 |
| endDate | 5/80 | 5 | text | 2021-03-31 (1); 2019 (1); 2024-05 (1); 2023-12 (1); 2022 (1) |
| status | 14/80 | 3 | text | active (9); resigned (4); withdrawn (1) |
| extraction_method | 80/80 | 3 | text | manual (77); inferred (2); safe_merge (1) |
| lead_type | 80/80 | 14 | text | NONE; SOURCED_TIER_B; SOURCED_TIER_B;MISSING_PRIMARY |
| notes | 51/80 | 51 | text | Secondary only: a trade-press ; Chair; confirmed by the counci; The statement of interests lis |
| amountUsd | 5/80 | 5 | int-like | 2500 (1); 412000000 (1); 10000 (1); 1000 (1); 350000 (1) |
| currency | 5/80 | 1 | text | USD (5) |
| sharesValue | 1/80 | 1 | int-like | 100 (1) |

## Sample (first 5 rows, cells capped at 80 chars)

| edge_id | source | target | relationship_canonical | original_verb | role | post | tier | Q | R | F | C | confidence_score | source_ids | startDate | endDate | status | extraction_method | lead_type | notes | amountUsd | currency | sharesValue |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E90001 | P90001 | O90001 | FOUNDED | FOUNDED | founder |  | corroborated | 0.55 | 0.3 | 0.65 | 0 | 0.333 | S90004 | 2009 |  |  | manual | SOURCED_TIER_B | Secondary only: a trade-press profile says the chair founded the firm. The state |  |  |  |
| E90002 | P90001 | O90002 | HOLDS_POSITION | HOLDS_POSITION | officeholder | O90021 | ground_truth | 0.85 | 0.95 | 0.9 | 0.333333333 | 0.719 | S90001 | 3/15/2021 |  |  | manual | NONE | Chair; confirmed by the council's roll call. |  |  |  |
| E90003 | P90001 | O90001 | OWNS | OWNS | sole_member |  | ground_truth | 0.95 | 0.95 | 0.95 | 0.85 | 0.9 | S90002 |  |  | active | manual | NONE | The statement of interests lists the firm as wholly owned. |  |  | 100 |
| E90004 | P90001 | O90101 | HOLDS_INTEREST_IN | HOLDS_EQUITY | equity_holder |  | ground_truth | 0.85 | 0.95 | 0.9 | 0.333333333 | 0.719 | S90002 |  |  | active | manual | NONE | Limited-partner interest, reported in the band of $250,001 to $500,000. The stat |  |  |  |
| E90005 | P90001 | O90031 | HOLDS_ASSET | HOLDS_ASSET | account_holder |  | ground_truth | 0.85 | 0.95 | 0.9 | 0.333333333 | 0.719 | S90002 |  |  | active | manual | NONE | Investment account in Part 2 of the statement. |  |  |  |
