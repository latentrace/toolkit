"""Screens: registered, deterministic SQL rankings over the canon projection.

A screen is a question asked of `work/canon.db` as SQL, with a one-line baseline (what
"expected" means) and a contrast type; it returns one row per candidate with a numeric `score`.
The registry is `inputs/screens/screens.csv`, the SQL lives beside it, every run is logged to
`inputs/screens/runs.csv` (the multiple-comparisons count), and the shortlist lands under
`work/screens/`. `wt.screens.registry` validates; `wt.screens.run` runs.
"""
