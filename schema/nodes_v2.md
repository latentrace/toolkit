# Schema stub: nodes_v2.csv

Generated from the demo graph by gen_schema_stubs.py. NAVIGATION ONLY -
never a citation; counts go stale on any mutation (re-derive: state.py).

Rows: 54  |  Columns: 40

## Columns

| column | non-empty | distinct | shape | top values |
|---|---|---|---|---|
| id | 54/54 | 54 | id (P###) | P90001; P90002; P90003 |
| name | 54/54 | 53 | text | Merrowgate Marine LLC; Avery Lindqvist; Marisol Okafor |
| schema | 54/54 | 5 | text | Organization (29); Person (11); Security (8); Position (4); Event (2) |
| subtype_legacy | 17/54 | 10 | text | PE_executive (4); event_or_action (2); investment_account (2); bond (2); fund_units (2); engineer (1); political_appointee (1); attorney (1); common_stock (1); note (1) |
| classification | 31/54 | 13 | text | contractor; gov_entity; pe_fund |
| ownership_context | 10/54 | 5 | text | fund_vehicle (5); direct_subsidiary (2); government_component (1); portfolio_company (1); fund_manager (1) |
| person_role | 11/54 | 7 | text | executive (3); executive;revolving_door (2); gov_official (2); gov_official;executive (1); gov_official;revolving_door (1); attorney (1); family_member (1) |
| jurisdiction | 27/54 | 4 | text | US-DE (15); US (9); GB (2); US-NY (1) |
| nationality | 0/54 | 0 | empty |  |
| incorporationDate | 0/54 | 0 | empty |  |
| address | 10/54 | 5 | text | 100 Example Avenue, 11th Floor, Northmarch (5); 300 Example Quay, Northmarch (2); 200 Example Street, Northmarch (1); 400 Example Wharf, Northmarch (1); 500 Example Road, Eastport (1) |
| address_normalized | 0/54 | 0 | empty |  |
| key_identifier | 4/54 | 2 | text | org=O90002 (2); org=O90148 (2) |
| leiCode | 13/54 | 12 | text | DEMO00GRAPH000012931 (2); DEMO00GRAPH000000127 (1); DEMO00GRAPH000000224 (1); DEMO00GRAPH000010118 (1); DEMO00GRAPH000010215 (1); DEMO00GRAPH000013416 (1); DEMO00GRAPH000012155 (1); DEMO00GRAPH000012252 (1); DEMO00GRAPH000011961 (1); DEMO00GRAPH000012058 (1); DEMO00GRAPH000000321 (1); DEMO00GRAPH000000418 (1) |
| taxNumber | 4/54 | 4 | int-like | 000000001 (1); 000000002 (1); 000000021 (1); 000000022 (1) |
| registrationNumber | 5/54 | 5 | text | FARA:9900001;FARA:9900002 (1); CRD:9900001;SEC#:801-000001 (1); PFID:805-000000101;CIK_GP:9900011 (1); PFID:805-000000102 (1); FEC:C99000001 (1) |
| legalForm | 16/54 | 3 | text | limited_partnership (8); LLC (6); gov_entity (2) |
| status | 54/54 | 3 | text | active (49); unknown (4); redirect (1) |
| tier | 43/54 | 5 | text | ground_truth (23); corroborated (10); lead (8); redirect (1); tentative (1) |
| canonical_node_id | 1/54 | 1 | id (O###) | O90133 (1) |
| external_ids | 1/54 | 1 | text | NY_DOS=0000202 (1) |
| notes | 54/54 | 53 | text | Post on the authority's roster; Chair of a harbor commission; ; Former managing director at th |
| alias | 1/54 | 1 | text | Quillmere Partners (Full);QUILLMERE CORP /DE/ (1) |
| topics | 10/54 | 5 | text | role.public_official|role.business (3); role.business (3); role.public_official (2); role.public_official;political_finance (1); role.legal_counsel (1) |
| cikCode | 3/54 | 2 | int-like | 9900102 (2); 9900001 (1) |
| uniqueEntityId | 3/54 | 3 | text | DEMOUEI00001 (1); DEMOUEI00002 (1); DEMOUEI00003 (1) |
| vatCode | 1/54 | 1 | text | NL000000000B01 (1) |
| cageCode | 1/54 | 1 | text | 0DEM0 (1) |
| giiNumber | 0/54 | 0 | empty |  |
| isin | 0/54 | 0 | empty |  |
| isinCode | 0/54 | 0 | empty |  |
| ticker | 1/54 | 1 | text | DEMA (1) |
| wikidataId | 1/54 | 1 | text | Q999900001 (1) |
| dunsCode | 0/54 | 0 | empty |  |
| country | 0/54 | 0 | empty |  |
| amountUsd | 0/54 | 0 | empty |  |
| innCode | 0/54 | 0 | empty |  |
| ogrnCode | 0/54 | 0 | empty |  |
| idNumber | 0/54 | 0 | empty |  |
| id_provenance | 0/54 | 0 | empty |  |

## Sample (first 5 rows, cells capped at 80 chars)

| id | name | schema | subtype_legacy | classification | ownership_context | person_role | jurisdiction | nationality | incorporationDate | address | address_normalized | key_identifier | leiCode | taxNumber | registrationNumber | legalForm | status | tier | canonical_node_id | external_ids | notes | alias | topics | cikCode | uniqueEntityId | vatCode | cageCode | giiNumber | isin | isinCode | ticker | wikidataId | dunsCode | country | amountUsd | innCode | ogrnCode | idNumber | id_provenance |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P90001 | Avery Lindqvist | Person | engineer |  |  | gov_official;executive |  |  |  |  |  |  |  |  |  |  | active |  |  |  | Chair of a harbor commission; founder of a marine-engineering firm; holds an int |  | role.public_official\|role.business |  |  |  |  |  |  |  |  | Q999900001 |  |  |  |  |  |  |  |
| P90002 | Marisol Okafor | Person | PE_executive |  |  | executive;revolving_door |  |  |  |  |  |  |  |  |  |  | active |  |  |  | Former managing director at the adviser; deputy director of the concessions offi |  | role.public_official\|role.business |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| P90003 | Teodor Hale | Person | PE_executive |  |  | executive;revolving_door |  |  |  |  |  |  |  |  | FARA:9900001;FARA:9900002 |  | active |  |  |  | Former head of the adviser's infrastructure team; director of a unit per an offi |  | role.public_official\|role.business |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| P90004 | Ines Varga | Person | PE_executive |  |  | executive |  |  |  |  |  |  |  |  |  |  | unknown |  |  |  | Former managing director; no government role confirmed. [TAG 2025-05-01: src=S90 |  | role.business |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| P90005 | Callum Desrosiers | Person | political_appointee |  |  | gov_official;revolving_door | US |  |  |  |  |  |  |  |  |  | active |  |  |  | Regional transport secretary; appointed the commission's chair. [TAG 2025-05-01: |  | role.public_official;political_finance |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
