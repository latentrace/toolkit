# Test fixtures

`eval_golden_pairs.csv` is a synthetic golden set. Every pair in it is invented. The names are
fictional, the node ids sit in the demo range (a letter and five digits beginning with 9), and each
LEI is built to pass the ISO 17442 check and is registered to no one. No pair models a real entity.

`tests/test_anchor_taxonomy.py` grades each pair from its own columns. A pair labelled DISTINCT
never grades same at decisive. A pair labelled SAME never grades distinct or conflict. A DISTINCT
pair that carries two different LEIs grades distinct at decisive. A pair that fails one of these is
a pair written wrong, and the fix is the pair, never the test.

The columns are `pair_id`, then for each side (`node_a_` and `node_b_`) the `id`, `name`,
`legal_form`, `jurisdiction`, `lei`, `cik` and `ein`, then `ground_truth` (SAME or DISTINCT),
`confidence`, `source`, `reason`, `trap_class` and `eval_tier`. The first line is the header.

`anchor_taxonomy/` holds the same test's other rows and has its own README.
