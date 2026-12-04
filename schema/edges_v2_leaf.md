# Schema stub: edges_v2_leaf.csv

Generated from the demo graph by gen_schema_stubs.py. NAVIGATION ONLY -
never a citation; counts go stale on any mutation (re-derive: state.py).

Rows: 20  |  Columns: 19

## Columns

| column | non-empty | distinct | shape | top values |
|---|---|---|---|---|
| edge_id | 20/20 | 20 | id (E###) | E90101; E90102; E90103 |
| source | 20/20 | 8 | id (O###) | O90036 (4); O90032 (3); O90034 (3); O90037 (3); O90033 (2); O90035 (2); O90038 (2); O90031 (1) |
| target | 20/20 | 10 | id (O###) | O90033 (3); P90001 (3); O90157 (3); O90031 (2); O90101 (2); P90013 (2); O90102 (2); O90122 (1); O90133 (1); O90123 (1) |
| relationship_canonical | 20/20 | 1 | text | UNDERLYING_ASSET_OF (20) |
| original_verb | 20/20 | 2 | text | HOLDS_SECURITIES (11); UNDERLYING_ASSET_OF (9) |
| role | 0/20 | 0 | empty |  |
| tier | 20/20 | 1 | text | lead (20) |
| Q | 20/20 | 1 | float-like | 0.85 (20) |
| R | 20/20 | 2 | float-like | 0.55 (11); 0.7 (9) |
| F | 20/20 | 2 | float-like | 0.9 (11); 0.85 (9) |
| C | 20/20 | 1 | float-like | 0.0 (20) |
| confidence_score | 20/20 | 2 | float-like | 0.575 (11); 0.6 (9) |
| source_ids | 20/20 | 5 | id (S###) | S90002 (10); S90011 (3); S90014 (3); S90018 (2); S90012 (2) |
| startDate | 0/20 | 0 | empty |  |
| endDate | 0/20 | 0 | empty |  |
| status | 1/20 | 1 | text | divested (1) |
| extraction_method | 20/20 | 2 | text | statement_parser (10); manual (10) |
| lead_type | 20/20 | 1 | text | AUTO_EXTRACTION (20) |
| notes | 20/20 | 20 | text | [DISCLOSURE_EXTRACT 2025-05-01; [DISCLOSURE_EXTRACT 2025-05-01; [DISCLOSURE_EXTRACT 2025-05-01 |

## Sample (first 5 rows, cells capped at 80 chars)

| edge_id | source | target | relationship_canonical | original_verb | role | tier | Q | R | F | C | confidence_score | source_ids | startDate | endDate | status | extraction_method | lead_type | notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E90101 | O90032 | O90031 | UNDERLYING_ASSET_OF | UNDERLYING_ASSET_OF |  | lead | 0.85 | 0.7 | 0.85 | 0.0 | 0.6 | S90002 |  |  |  | statement_parser | AUTO_EXTRACTION | [DISCLOSURE_EXTRACT 2025-05-01: src=S90002; section=Part 2; row_id=1.1; parent_n |
| E90102 | O90033 | O90031 | UNDERLYING_ASSET_OF | UNDERLYING_ASSET_OF |  | lead | 0.85 | 0.7 | 0.85 | 0.0 | 0.6 | S90002 |  |  |  | statement_parser | AUTO_EXTRACTION | [DISCLOSURE_EXTRACT 2025-05-01: src=S90002; section=Part 2; row_id=1.2; parent_n |
| E90103 | O90034 | O90033 | UNDERLYING_ASSET_OF | UNDERLYING_ASSET_OF |  | lead | 0.85 | 0.7 | 0.85 | 0.0 | 0.6 | S90002 |  |  |  | statement_parser | AUTO_EXTRACTION | [DISCLOSURE_EXTRACT 2025-05-01: src=S90002; section=Part 2; row_id=1.2.1; parent |
| E90104 | O90035 | O90033 | UNDERLYING_ASSET_OF | UNDERLYING_ASSET_OF |  | lead | 0.85 | 0.7 | 0.85 | 0.0 | 0.6 | S90002 |  |  |  | statement_parser | AUTO_EXTRACTION | [DISCLOSURE_EXTRACT 2025-05-01: src=S90002; section=Part 2; row_id=1.2.2; parent |
| E90105 | O90036 | O90033 | UNDERLYING_ASSET_OF | UNDERLYING_ASSET_OF |  | lead | 0.85 | 0.7 | 0.85 | 0.0 | 0.6 | S90002 |  |  |  | statement_parser | AUTO_EXTRACTION | [DISCLOSURE_EXTRACT 2025-05-01: src=S90002; section=Part 2; row_id=1.2.3; parent |
